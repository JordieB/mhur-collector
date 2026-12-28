"""Scoped Windows adapter. Bound the native stream, send no packets and save no bytes."""

from collections import deque
from contextlib import contextmanager
from pathlib import PureWindowsPath
import struct
import json
import ipaddress
from mhur_collector import settings
import subprocess
import threading
from time import monotonic, time_ns
import datetime as dt
from mhur_collector import watchlog

from mhur_collector.owned import Scope
from mhur_collector.occurrence import Stream

from mhur_collector import durable_capture as adapter
from mhur_collector.framing import require
from mhur_collector import retention


def frames(pipe):
    _, scale = retention.header(pipe)
    while pair := retention.block(pipe):
        kind, block = pair
        if kind == 5:
            continue
        require(kind == 6 and len(block) >= 32, "malformed pipe block")
        index, high, low, size, wire = struct.unpack_from("<5I", block, 8)
        require(index == 0 and size <= len(block) - 32, "invalid record")
        stamp = ((high << 32) + low) * (10**9 // scale)
        yield stamp, block[28 : 28 + size] if size == wire else b""


class Feed:
    def __init__(self, meta, ports):
        self.command = adapter.command(meta, (ports, set()), adapter.LIMIT - 1, adapter.BUDGET)
        self.guard = threading.Lock()
        self.buffer = deque()
        self.size = 0
        self.finished = threading.Event()

    def __enter__(self):
        try:
            self.process = subprocess.Popen(
                self.command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            self.worker = threading.Thread(target=self.pump, daemon=True)
            self.worker.start()
            return self
        except BaseException:
            if hasattr(self, "process"):
                self.close()
            raise

    def pump(self):
        try:
            for stamp, frame in frames(self.process.stdout):
                with self.guard:
                    if self.size + len(frame) > 4_000_000 or len(self.buffer) >= 4096:
                        return
                    self.buffer.append((stamp, frame))
                    self.size += len(frame)
        except ValueError, OSError:
            pass
        finally:
            self.finished.set()

    def take(self):
        with self.guard:
            batch = self.buffer
            self.buffer = deque()
            self.size = 0
        return batch

    def close(self):
        try:
            if self.process.poll() is None:
                self.process.kill()
            self.process.wait(timeout=5)
            worker = getattr(self, "worker", None)
            if worker is not None and worker.ident is not None:
                worker.join(timeout=5)
        finally:
            if self.process.stdout is not None:
                self.process.stdout.close()

    def __exit__(self, *exc):
        self.close()


@contextmanager
def installation(base):
    # One foreground session holds the writer lock. The backend checks this
    # exact image both on discovery and during every subsequent scope sample.
    original = adapter.GAME
    try:
        adapter.GAME = str(PureWindowsPath(base) / settings.SUFFIX)
        yield
    finally:
        adapter.GAME = original


def discover(mode):
    script = r"""
    $ErrorActionPreference='Stop'
    $g=@(Get-Process -Name MHUR)
    if ($g.Count -ne 1) {throw 'identity'}
    $ips=@(Get-NetIPAddress -AddressFamily IPv4 -AddressState Preferred)
    $devices=@(foreach ($a in (Get-NetAdapter -Physical | Where-Object Status -eq Up)) {
      if ($a.InterfaceType -notin 6,71) {continue}
      $i=@($ips | Where-Object InterfaceIndex -eq $a.ifIndex)
      if ($i.Count -eq 1) {
        [pscustomobject]@{adapter=$a.InterfaceGuid.ToString();index=$a.ifIndex
          ip=$i[0].IPAddress;kind=[int]$a.InterfaceType}
      }
    })
    [pscustomobject]@{pid=$g[0].Id;started=$g[0].StartTime.ToFileTimeUtc().ToString()
      devices=$devices} | ConvertTo-Json -Depth 3 -Compress
    """
    data = json.loads(
        subprocess.check_output(
            [
                r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                script,
            ],
            stderr=subprocess.DEVNULL,
            timeout=8,
        )
    )
    kind = settings.ADAPTERS[mode]
    devices = []
    for device in data.pop("devices"):
        ip = ipaddress.IPv4Address(device["ip"])
        if ip.is_private and not (ip.is_loopback or ip.is_unspecified or ip.is_link_local):
            if device["kind"] in (6, 71) and kind in (None, device["kind"]):
                devices.append(dict(data, **device))
    require(devices and (mode == "auto" or len(devices) == 1), "adapter selection")
    matches = []
    for device in devices:
        meta = adapter.resolve(device)
        ports, _ = adapter.scope(meta)
        if ports:
            matches.append((meta, ports))
    require(matches, "no exclusive UDP sockets")
    require(len(matches) == 1, "adapter selection")
    return matches[0]


def snapshot(meta):
    if isinstance(meta, str):
        return discover(meta)
    ports, _ = adapter.scope(meta)
    require(ports, "no exclusive UDP sockets")
    return meta, ports


def epoch(meta, ports, feed, wait, emit, recorder=None):
    stream = Stream()
    scope = Scope()
    pending = deque()
    activity = watchlog.current.get()
    while True:
        stamp = time_ns()
        scope.add(
            dict(
                pid=meta["pid"],
                started=meta["started"],
                local=meta["ip"],
                udp=list(ports.items()),
                utc=dt.datetime.fromtimestamp(stamp / 1e9, dt.UTC).isoformat(),
            )
        )
        if scope.gaps:
            return "ownership gap"
        pending.extend(feed.take())
        require(len(pending) <= 8192, "ownership backlog")
        while pending and pending[0][0] <= scope.times[-1]:
            ns, frame = pending.popleft()
            info = scope.flow(ns, frame)
            if not info:
                stream.reset()
                continue
            key, inbound, end = info
            if inbound:
                if activity:
                    activity.frames += 1
                    activity.stage = "processing"
                    if activity.frames == 1:
                        watchlog.show("Checking scoped input. stage=processing")
                proof = recorder.frame(scope, ns) if recorder else None
                matches = stream.push(key, ns, frame[42:end], recorder, proof)
                if activity:
                    activity.partial = bool(stream.pending)
                for match in matches:
                    emit(match)
                if activity:
                    activity.stage = "recording"
        if feed.finished.is_set():
            return "adapter rotation or interruption"
        del scope.times[:-32]
        del scope.ports[:-32]
        if recorder:
            recorder.update("tracking")
        if not wait(0.25):
            return "stopped"
        try:
            fresh = snapshot(meta)
        except ValueError, OSError, subprocess.SubprocessError, KeyError:
            return "scope lost"
        if fresh != (meta, ports):
            return "ownership changed"


def follow(profile, queue, wait, recorder=None, mode=settings.DEFAULT_ADAPTER):
    last_game = None
    activity = watchlog.current.get()

    def emit(match):
        nonlocal last_game
        if activity:
            activity.parsed += 1
            activity.stage = "persistence"
        game = queue.submit(profile, match, "watch")
        if activity:
            activity.committed += 1
            activity.stage = "recording"
        if recorder:
            recorder.stats["committed"] += 1
            recorder.update("tracking")
        if game is None or game != last_game:
            counts = activity.counts() if activity else ""
            watchlog.show(f"Match result saved or updated. stage=persistence {counts}")
        last_game = game

    started = False
    status = None
    warned_at = None
    while True:
        if activity:
            activity.stage = "recording"
        try:
            meta, ports = snapshot(mode)
        except (ValueError, OSError, subprocess.SubprocessError, KeyError) as exc:
            cause = (
                "no exclusive socket"
                if exc.args == ("no exclusive UDP sockets",)
                else watchlog.category(exc)
            )
            if recorder:
                recorder.update("waiting")
            watchlog.debug(f"waiting for game: {cause}")
            waiting = "idle"
            if exc.args in (("adapter selection",), ("game identity changed",)):
                waiting = exc.args[0]
            if status != waiting:
                reason, hint = "game-ready", "Open the game and check scoped UDP access."
                if isinstance(exc, PermissionError):
                    reason, hint = "game-access", "Check permission to read game ownership."
                elif isinstance(exc, FileNotFoundError):
                    reason, hint = "game-tools", "Check the required Windows system tools."
                elif exc.args == ("adapter selection",):
                    reason, hint = (
                        "adapter",
                        "Check the active adapter with mhur-collector settings. Select one with --adapter.",
                    )
                elif exc.args == ("game identity changed",):
                    reason, hint = (
                        "game-path",
                        "Check the Steam library with mhur-collector settings --steam-base.",
                    )
                elif cause == "no exclusive socket":
                    reason, hint = "game-socket", "Wait for a dedicated game connection."
                watchlog.show(
                    f"Waiting for the game. {hint} Press Ctrl+C to stop. stage=recording reason={reason}"
                )
                status = waiting
                warned_at = None
        else:
            queue.check_space()
            with Feed(meta, ports) as feed:
                watchlog.debug("Feed opened")
                if status != "watching":
                    action = "resumed" if started else "started"
                    watchlog.show(f"Tracking {action}. stage=recording Press Ctrl+C to stop.")
                    started = True
                    status = "watching"
                if recorder:
                    recorder.pid = int(meta["pid"])
                    recorder.started = int(meta["started"])
                    recorder.update("tracking")
                reason = epoch(meta, ports, feed, wait, emit, recorder)
            watchlog.debug(f"Feed ended: {reason}")
            if reason == "stopped":
                break
            if recorder:
                recorder.stats["gaps"] += 1
                recorder.update("gap")
            now = monotonic()
            if warned_at is None or now - warned_at >= 30:
                if reason == "adapter rotation or interruption":
                    code, action = "feed-ended", "If repeated, check recorder access."
                else:
                    code, action = "scope-change", "Check the game's dedicated connection."
                watchlog.show(
                    f"Some results may be missed. Reconnecting automatically. {action} "
                    f"stage=recording reason={code}",
                    "WARNING",
                )
                status = "gap"
                warned_at = now
        if not wait(1):
            break
