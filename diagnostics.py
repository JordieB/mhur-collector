"""Temporary, opt-in local result evidence. Assumes the history writer lock."""

from contextlib import closing
import os
import re
import sqlite3
import time
import uuid

from framing import require
from outbox import ordinary, validate_location
from retention import digest, encoded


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


LIMIT = 8 * 1024 * 1024


class Cache:
    def __init__(self, root):
        validate_location(root)
        self.root = root
        self.cleanup()

    def cleanup(self):
        ordinary(self.root, True)
        used = 0
        for path in self.root.iterdir():
            size = ordinary(path).st_size
            require(
                size <= LIMIT and re.fullmatch(r"\d{1,12}-[a-f0-9]{64}\.json", path.name),
                "unexpected evidence",
            )
            stamp, checksum = path.stem.split("-")
            require(digest(path.read_bytes()) == checksum, "invalid checksum")
            if time.time() - int(stamp) >= 86400:
                path.unlink()
                print("WARNING Expired diagnostic removed.", flush=True)
            else:
                used += size
        require(used <= LIMIT, "diagnostic limit")
        return used

    def save(self, record):
        blob = encoded(record)
        require(self.cleanup() + len(blob) <= LIMIT, "diagnostic storage full")
        path = self.root / f"{int(time.time())}-{digest(blob)}.json"
        with path.open("xb") as stream:
            require(stream.write(blob) == len(blob), "short diagnostic write")
            stream.flush()
            os.fsync(stream.fileno())
        require(path.read_bytes() == blob, "diagnostic verification failed")
