"""Temporary, opt-in local result evidence. Assumes the history writer lock."""

from contextlib import closing, contextmanager
import json
import hmac
import bisect
from mhur_collector import watchlog
import os
import re
import sqlite3
import tempfile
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
TOTAL_LIMIT = 256 * 1024 * 1024
STATUS_RESERVE = 1536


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
        self.work_prefix = "health-" + self.tag("0", b"health") + "-"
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

    @staticmethod
    def expired(path):
        return time.time() - int(path.name.split("-")[0]) >= 86400

    def cleanup(self, protect=()):
        ordinary(self.root, True)
        used = 0
        incomplete = expired = orphaned = blocked = 0

        def visit(path):
            nonlocal used, incomplete, expired, orphaned
            if path.name.startswith(self.work_prefix) and path.name != self.temp.name:
                require(
                    re.fullmatch(re.escape(self.work_prefix) + r"[A-Za-z0-9_]{8}", path.name),
                    "unexpected status work",
                )
                ordinary(path, True)
                children = list(path.iterdir())
                require(len(children) <= 1, "unexpected status work")
                if children:
                    require(children[0].name == "health.part", "unexpected status work")
                    require(ordinary(children[0]).st_size <= 512, "oversize status")
                    children[0].unlink()
                path.rmdir()
                orphaned += 1
                return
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
                blob = path.read_bytes()
                if self.tag(stamp, blob) != checksum:
                    path.unlink()
                    incomplete += 1
                    return
                target = self.root / f"{stamp}-{checksum}.json"
                if os.path.lexists(target):
                    require(self.read(target) == blob, "conflicting result")
                    path.unlink()
                    return
                path.rename(target)
                path = target
            if path == self.temp:
                require(size <= 512, "oversize status")
                path.unlink()
                return
            if path.name == "health.part":
                require(size <= 512, "oversize legacy status")
                return
            if path.name == "health.json":
                validate_status(path)
                return
            require(
                size <= LIMIT and re.fullmatch(r"\d{1,12}-[a-f0-9]{64}\.json", path.name),
                "unexpected evidence",
            )
            self.read(path)
            if self.expired(path):
                path.unlink()
                expired += 1
            else:
                used += size

        for path in self.root.iterdir():
            try:
                visit(path)
            except OSError:
                blocked += 1
        if incomplete:
            warn(
                f"Incomplete diagnostics removed. count={incomplete}",
                f"A result may be missing. count={incomplete}",
            )
        if expired:
            warn(
                f"Expired diagnostics removed. count={expired}",
                f"Expired diagnostics removed. count={expired}",
            )
        if orphaned:
            warn(
                f"Orphaned status work removed. count={orphaned}",
                f"Orphaned status work removed. count={orphaned}",
            )
        if blocked:
            warn(
                f"Temporary cleanup blocked. count={blocked}",
                f"Temporary cleanup blocked. count={blocked}",
            )
            raise OSError("diagnostic cleanup incomplete")
        return self.make_room(used, 0, protect)

    def make_room(self, used, incoming, protect=()):
        if used + incoming + STATUS_RESERVE <= TOTAL_LIMIT:
            return used
        protected = set(protect)
        removed = blocked = 0
        results = sorted(
            self.root.glob("*.json"),
            key=lambda p: int(p.name.split("-")[0]) if p.name[0].isdigit() else 2**63,
        )
        for path in results:
            if used + incoming + STATUS_RESERVE <= TOTAL_LIMIT:
                break
            if path in protected or path.name == "health.json":
                continue
            size = ordinary(path).st_size
            self.read(path)
            try:
                path.unlink()
            except OSError:
                blocked += 1
                continue
            used -= size
            removed += 1
        if removed:
            warn(
                f"Old diagnostics evicted. count={removed}",
                f"Old diagnostics evicted. count={removed}",
            )
        if blocked:
            warn(
                f"Old diagnostics blocked. count={blocked}",
                f"Old diagnostics blocked. count={blocked}",
            )
        require(used + incoming + STATUS_RESERVE <= TOTAL_LIMIT, "diagnostic storage full")
        return used

    def save(self, record, *, created=None, protect=()):
        blob = encoded(record)
        used = self.cleanup(protect)
        stamp = str(int(time.time() if created is None else created))
        require(time.time() - int(stamp) < 86400, "expired diagnostic")
        path = self.root / f"{stamp}-{self.tag(stamp, blob)}.json"
        if os.path.lexists(path):
            require(self.read(path) == blob, "conflicting result")
            return path
        require(len(blob) < LIMIT, "oversize diagnostic")
        self.make_room(used, len(blob), protect)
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


def safe_sweep(cache, warned):
    try:
        cache.cleanup()
    except OSError, ValueError:
        if not warned:
            watchlog.show("Temporary cleanup unavailable. Check private storage.", "WARNING")
        return True
    return False


class Recorder:
    def __init__(self, root, owner):
        self.cache = Cache(root, owner)
        self.started = self.pid = 0
        self.profile = ""
        self.failed = False
        self.next_check = time.monotonic() + 30
        self.cleanup_warned = False
        self.status_warned = False
        self.stage_path = None
        self.path = root / "health.json"
        self.stats = dict(frames=0, saved=0, gaps=0, committed=0)
        self.update("startup")

    def update(self, state):
        now = time.monotonic()
        if now >= self.next_check:
            self.next_check = now + 30
            self.cleanup_warned = safe_sweep(self.cache, self.cleanup_warned)
        ordinary(self.cache.root, True)
        if self.stage_path and os.path.lexists(self.stage_path):
            return
        if os.path.lexists(self.path):
            try:
                validate_status(self.path)
            except OSError:
                if not self.status_warned:
                    watchlog.show("Could not read diagnostic status.", "WARNING")
                    self.status_warned = True
                return
        try:
            self.refresh(state)
            self.status_warned = False
        except OSError:
            if not self.status_warned:
                watchlog.show("Could not refresh diagnostic status.", "WARNING")
                self.status_warned = True

    def refresh(self, state):
        with tempfile.TemporaryDirectory(
            prefix=self.cache.work_prefix, dir=self.cache.root
        ) as work:
            stage = self.cache.root / os.path.basename(work)
            self.stage_path = stage
            temp = stage / "health.part"
            with temp.open("xb") as output:
                info = os.fstat(output.fileno())
                output.write(
                    encoded(
                        dict(self.stats, state=state, timestamp=int(time.time()), kind="watch/1")
                    )
                )
            require(os.path.samestat(info, ordinary(temp)), "changed status")
            validate_status(temp)
            temp.replace(self.path)
        self.stage_path = None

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
            final = self.cache.save(
                dict(record, prediction=prediction),
                created=int(path.name.split("-")[0]),
                protect=(path,),
            )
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
