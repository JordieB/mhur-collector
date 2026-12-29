"""Temporary, opt-in local result evidence. Assumes the history writer lock."""

from contextlib import closing, contextmanager
import json
import hmac
import bisect
from mhur_collector import watchlog
import os
import re
import sqlite3
import time
import uuid

from mhur_collector.framing import require
from mhur_collector.outbox import ordinary, validate_location, warn
from mhur_collector.retention import encoded


def preserve(home, db):
    target = home / ("before-" + uuid.uuid4().hex)
    target.mkdir(mode=0o700)
    log = home / "watch-debug.log"
    if os.path.lexists(log):
        info = ordinary(log)
        require(info.st_size <= 1048576, "unexpected debug log")
        with log.open("rb") as src, (target / log.name).open("xb") as dest:
            require(os.path.samestat(info, os.fstat(src.fileno())), "changed log")
            data = src.read()
            require(len(data) == info.st_size and dest.write(data) == len(data), "short backup")
            dest.flush()
            os.fsync(dest.fileno())
        require((target / log.name).read_bytes() == data, "log verification failed")
    path = target / "history.sqlite"
    path.touch(exist_ok=False)

    def progress(status, _remaining, _total):
        require(status in (sqlite3.SQLITE_OK, sqlite3.SQLITE_DONE), "backup interrupted")

    with closing(sqlite3.connect(path)) as copy:
        db.backup(copy, progress=progress)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as check:
        require(check.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "bad backup")


LIMIT = 8 * 1024 * 1024 - 1536


def validate_status(path):
    try:
        check_status(path)
    except ValueError, TypeError, KeyError:
        raise ValueError("invalid status data") from None


def check_status(path):
    require(ordinary(path).st_size <= 512, "oversize status")
    raw = path.read_bytes()
    require(raw.lstrip().startswith(b"{"), "foreign status")
    items = json.loads(raw, object_pairs_hook=list)
    require(type(items) is list and len(items) == 7, "unknown status format")
    status = dict(items)
    counters = {"frames", "saved", "committed", "gaps"}
    require(status.keys() == counters | {"kind", "state", "timestamp"}, "foreign status")
    require(status["kind"] == "watch/1", "foreign status version")
    require(
        status["state"] in ("startup", "tracking", "waiting", "gap", "error", "stopped"),
        "unknown state",
    )
    for key in counters | {"timestamp"}:
        value = status[key]
        require(type(value) is int and 0 <= value < 2**63, "invalid activity counter")
    require(status["timestamp"] > 0, "missing update time")


class Cache:
    def __init__(self, root, owner, *, maintain=True):
        self.owner = owner
        self.temp = root / ("health-" + self.tag("0", b"health") + ".part")
        validate_location(root)
        self.root = root
        ordinary(root, True)
        if maintain:
            self.cleanup()

    def tag(self, stamp, blob):
        return hmac.digest(self.owner, b"result/1:" + stamp.encode() + blob, "sha256").hex()

    def read(self, path):
        ordinary(self.root, True)
        require(path.parent == self.root and ordinary(path).st_size <= LIMIT, "unexpected evidence")
        stamp, checksum = path.stem.split("-")
        blob = path.read_bytes()
        require(self.tag(stamp, blob) == checksum, "invalid checksum")
        return blob

    def cleanup(self):
        ordinary(self.root, True)
        used = 0
        for path in self.root.iterdir():
            size = ordinary(path).st_size
            if path.name.startswith("result-") and path.suffix == ".part":
                require(size <= LIMIT, "oversize temporary result")
                fields = path.stem.split("-")
                require(len(fields) == 4, "unexpected evidence")
                _, stamp, checksum, tag = fields
                require(
                    re.fullmatch(r"[0-9]{1,12}-[0-9a-f]{64}", stamp + "-" + checksum)
                    and self.tag(stamp, checksum.encode()) == tag,
                    "foreign work",
                )
                if self.tag(stamp, path.read_bytes()) != checksum:
                    path.unlink()
                    warn("Incomplete diagnostic removed.", "A result may be missing.")
                    continue
                target = self.root / f"{stamp}-{checksum}.json"
                if os.path.lexists(target):
                    require(self.read(target) == path.read_bytes(), "conflicting result")
                    path.unlink()
                    continue
                path.rename(target)
                path = target
            if path == self.temp:
                require(size <= 512, "oversize status")
                path.unlink()
                continue
            if path.name == "health.part":
                require(size <= 512, "oversize legacy status")
                continue
            if path.name == "health.json":
                validate_status(path)
                continue
            require(
                size <= LIMIT and re.fullmatch(r"\d{1,12}-[a-f0-9]{64}\.json", path.name),
                "unexpected evidence",
            )
            stamp = path.stem.split("-")[0]
            self.read(path)
            if time.time() - int(stamp) >= 86400:
                path.unlink()
                warn("Expired diagnostic removed.", "Expired diagnostic removed.")
            else:
                used += size
        require(used <= LIMIT, "diagnostic limit")
        return used

    def save(self, record):
        blob = encoded(record)
        used = self.cleanup()
        stamp = str(int(time.time()))
        path = self.root / f"{stamp}-{self.tag(stamp, blob)}.json"
        if os.path.lexists(path):
            require(self.read(path) == blob, "conflicting result")
            return path
        require(used + len(blob) <= LIMIT, "diagnostic storage full")
        tag = self.tag(stamp, path.stem.split("-")[1].encode())
        temp = self.root / f"result-{path.stem}-{tag}.part"
        with temp.open("xb") as stream:
            require(stream.write(blob) == len(blob), "short diagnostic write")
            stream.flush()
            os.fsync(stream.fileno())
        require(temp.read_bytes() == blob, "diagnostic verification failed")
        require(not os.path.lexists(path), "occupied result")
        temp.rename(path)
        return path


class Recorder:
    def __init__(self, root, owner):
        self.cache = Cache(root, owner)
        self.started = self.pid = 0
        self.profile = ""
        self.failed = False
        self.next_check = 0
        self.path = root / "health.json"
        self.stats = dict(frames=0, saved=0, gaps=0, committed=0)
        self.update("startup")

    def update(self, state):
        now = time.monotonic()
        if now >= self.next_check:
            self.cache.cleanup()
            self.next_check = now + 30
        ordinary(self.cache.root, True)
        if os.path.lexists(self.path):
            validate_status(self.path)
        temp = self.cache.temp
        try:
            self.refresh(temp, state)
        except OSError:
            self.next_check = 0
            watchlog.show("Could not refresh diagnostic status.", "WARNING")

    def refresh(self, temp, state):
        info = None
        output = temp.open("xb")
        try:
            with output:
                info = os.fstat(output.fileno())
                output.write(
                    encoded(
                        dict(self.stats, state=state, timestamp=int(time.time()), kind="watch/1")
                    )
                )
            require(os.path.samestat(info, ordinary(temp)), "changed status")
            validate_status(temp)
            temp.replace(self.path)
        finally:
            # An interrupted publication must leave room for the final stopped status.
            if info and os.path.lexists(temp) and os.path.samestat(info, ordinary(temp)):
                temp.unlink()

    def frame(self, scope, ns):
        self.stats["frames"] += 1
        j = bisect.bisect_left(scope.times, ns)
        return ns, scope.times[j - 1], scope.times[j]

    def annotate(self, retained, match, issues):
        path, record = retained
        prediction: dict = dict(status="abstained", issues=sorted(set(issues)), parser=2)
        if match:
            prediction.update(
                status="completed",
                values=match["values"],
                cards=match["cards"],
                linked=bool(match["link"]),
                supported=match["supported"],
                unchecked=match["unchecked"],
                rank_basis=match["rank_basis"],
                rank_failures=match["rank_failures"],
            )
        # Publish verified predictions before retiring the pending copy.
        try:
            final = self.cache.save(dict(record, prediction=prediction))
            if final != path and self.cache.read(path) == encoded(record):
                path.unlink()
        except ValueError, OSError:
            watchlog.show("Prediction unavailable. Reparse the retained input.", "WARNING")

    def retain(self, flow, channel, parts, x, n, stream):
        record = dict(
            version=1,
            profile=self.profile,
            pid=self.pid,
            data=x.to_bytes((n + 7) // 8, "little").hex(),
            bits=n,
            started=self.started,
            socket=flow[1],
            since=flow[2],
            stream=stream,
            channel=channel,
            parts=[(*proof, seq, width) for proof, _, seq, width, _ in parts],
            at=parts[-1][0][0],
            prediction=dict(status="pending"),
        )
        try:
            path = self.cache.save(record)
        except ValueError, OSError:
            self.stats["gaps"] += 1
            watchlog.show(
                "Private result not retained. Check diagnostic space and access.", "WARNING"
            )
            return
        self.stats["saved"] += 1
        activity = watchlog.current.get()
        if activity:
            activity.retained += 1
        self.update("tracking")
        return path, record


@contextmanager
def session(home, root, owner, profile):
    validate_location(root)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    recorder = Recorder(root, owner)

    recorder.profile = profile
    state = "error"
    try:
        with watchlog.session(home):
            yield recorder
        state = "error" if recorder.failed else "stopped"
    except KeyboardInterrupt:
        state = "error" if recorder.failed else "stopped"
        raise
    finally:
        recorder.update(state)
