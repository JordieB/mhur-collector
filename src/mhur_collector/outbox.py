"""Bounded per-user outbox for minimized results only. Serialize writers externally."""

import os
import stat
import sys
import time
import json
import re
import uuid

from mhur_collector import history
from mhur_collector import watchlog
from mhur_collector.retention import digest, encoded

from mhur_collector.framing import require


def warn(detail, message):
    if watchlog.active:
        watchlog.debug(detail)
    if watchlog.current.get() or watchlog.active:
        watchlog.show(message if watchlog.active else detail, "WARNING")
    else:
        print(detail, file=sys.stderr, flush=True)


def transition(path, stage):
    target = path.with_suffix(stage)
    if path != target:
        require(not os.path.lexists(target), "occupied destination")
        path.rename(target)
    return target


def ordinary(path, directory=False):
    info = path.lstat()
    require(
        not path.is_symlink()
        and not path.is_junction()
        and not (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT),
        "unsafe storage link",
    )
    if directory:
        require(stat.S_ISDIR(info.st_mode), "invalid directory")
        if os.name != "nt":
            require(
                info.st_uid == os.getuid() and not info.st_mode & 0o077, "private access required"
            )
    else:
        require(
            stat.S_ISREG(info.st_mode) and info.st_nlink == 1,
            "shared queue marker" if path.name == "queue.id" else "unsafe storage object",
        )
    return info


def validate_location(home):
    require(home.is_absolute() and ".." not in home.parts, "direct local home required")
    for root in (home, *home.parents):
        require(not (root / ".git").exists(), "history cannot live in Git")
        require(not root.is_symlink() and not root.is_junction(), "unsafe ancestor")


def validate_reader(path):
    validate_location(path.parent)
    ordinary(path.parent, True)
    ordinary(path)
    for suffix in ("-journal", "-shm", "-wal"):
        sidecar = path.with_name(path.name + suffix)
        try:
            ordinary(sidecar)
        except FileNotFoundError:
            continue


def prepare(home):
    validate_location(home)
    if not os.path.lexists(home):
        home.mkdir(mode=0o700, exist_ok=True)
    ordinary(home, True)
    for name in (
        "pending",
        "history.sqlite",
        "history.sqlite-journal",
        "history.sqlite-shm",
        "history.sqlite-wal",
        "writer.lock",
        "queue.id",
    ):
        if os.path.lexists(home / name):
            ordinary(home / name, name == "pending")


class Queue:
    def __init__(self, home, db, budget=1_048_576, age=86400, clock=time.time):
        require(type(budget) is int and 0 < budget <= 256_000_000, "byte budget")
        require(type(age) is int and 0 < age <= 30 * 86400, "age limit")
        prepare(home)
        self.root = home / "pending"
        self.root.mkdir(mode=0o700, exist_ok=True)
        marker = home / "queue.id"
        if not marker.exists():
            with marker.open("xb") as f:
                f.write(uuid.uuid4().bytes)
                f.flush()
                os.fsync(f.fileno())
        require(ordinary(marker).st_size == 16, "bad queue installation")
        self.owner = marker.read_bytes()
        self.db, self.budget, self.age, self.clock = db, budget, age, clock

    def seal(self, profile, data, source):
        history.validate(profile, data, source)
        history.preflight(self.db, profile, data)
        blob = encoded([profile, data, source, 2])
        ordinary(self.root, True)
        used = sum(ordinary(path).st_size for path in self.root.iterdir())
        require(used + len(blob) <= self.budget, "pending limit: capture paused")
        stem = f"{int(self.clock())}-{digest(blob)}"
        tag = digest(self.owner + stem.encode())
        path = self.root / f"{stem}-{tag}.active"
        with path.open("xb") as f:
            f.write(blob)
            f.flush()
            os.fsync(f.fileno())
        return transition(path, ".sealed")

    def retry(self, selected=None):
        ordinary(self.root, True)
        failed = False
        saved = None
        for path in sorted(self.root.iterdir()):
            info = ordinary(path)
            if not re.fullmatch(
                r"[0-9]{1,12}-[a-f0-9]{64}-[a-f0-9]{64}\.(active|sealed|processing|done|failed)",
                path.name,
            ):
                continue
            stem, tag = path.stem.rsplit("-", 1)
            if digest(self.owner + stem.encode()) != tag:
                continue
            require(info.st_size <= 4096, "oversize pending record")
            blob = path.read_bytes()
            stamp, checksum = stem.split("-")
            expired = self.clock() - int(stamp) >= self.age
            if digest(blob) != checksum:
                if expired and path.suffix == ".active":
                    warn(
                        "Removing expired partial write; possible result loss",
                        "An unfinished result expired and may be lost.",
                    )
                    path.unlink()
                    continue
                raise ValueError("incomplete pending record")
            row = json.loads(blob)
            if len(row) == 3:
                row.append(1)
            profile, data, source, parser = row
            require(type(parser) is int and parser in (1, 2), "parser version")
            history.validate(profile, data, source)
            if expired and path.suffix != ".done":
                warn(
                    "Expired pending result. Running final retry for original profile.",
                    "Trying one last time to save an older result.",
                )
            elif selected is not None and profile != selected and path.suffix != ".done":
                warn(
                    "Other profile pending. Use reparse with its alias.",
                    "Another profile has unsaved results. Run reparse with that profile.",
                )
                continue
            if path.suffix != ".done":
                active = transition(path, ".processing")
                try:
                    saved = history.save(self.db, profile, data, source, parser)
                    activity = watchlog.current.get()
                    if activity and activity.stage == "recovery":
                        activity.recovered += 1
                except Exception as exc:
                    watchlog.debug(f"save failed: {watchlog.category(exc)}")
                    failed = True
                    if expired:
                        warn(
                            "Pending result expired after final retry; result lost",
                            "An older match result could not be saved and was lost.",
                        )
                        active.unlink()
                    else:
                        transition(active, ".failed")
                    continue
                path = transition(active, ".done")
            path.unlink()
        if failed:
            raise OSError("history recovery failed; capture paused")
        return saved

    def submit(self, profile, data, source):
        self.seal(profile, data, source)
        return self.retry(profile)

    def check_space(self):
        ordinary(self.root, True)
        used = sum(ordinary(path).st_size for path in self.root.iterdir())
        require(used + 1024 <= self.budget, "storage pressure: watch paused")
