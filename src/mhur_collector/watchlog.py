"""Player messages for a single watch session."""

from datetime import datetime
from contextlib import contextmanager
from contextvars import ContextVar
import os
import errno
import subprocess
import sqlite3
from dataclasses import dataclass, field
import secrets
import sys


@dataclass
class Activity:
    command: str
    session_id: str = field(default_factory=lambda: secrets.token_hex(6))
    stage: str = "setup"
    frames: int = 0
    retained: int = 0
    parsed: int = 0
    committed: int = 0
    partial: bool = False
    recovered: int = 0

    def counts(self):
        return (
            f"frames={self.frames} retained={self.retained} "
            f"parsed={self.parsed} committed={self.committed} recovered={self.recovered}"
        )


current: ContextVar[Activity | None] = ContextVar("activity", default=None)


@contextmanager
def invocation(command):
    activity = Activity(command, stage="setup" if command == "start" else command)
    token = current.set(activity)
    try:
        yield activity
    finally:
        current.reset(token)


def outcome():
    activity = current.get()
    if not activity:
        return ""
    if activity.partial or activity.stage in ("processing", "persistence"):
        result = "partial input"
    elif activity.parsed:
        result = "results processed"
    else:
        result = "no result"
    return f"stage={activity.stage} {result} {activity.counts()}"


# Map only known validation outcomes to reviewed text. Never print an exception.
CHECKS = {
    "ownership backlog": (
        "recording-backlog",
        "The verified input buffer is full. Close heavy tasks before restarting.",
    ),
    "malformed pipe block": (
        "recording-header",
        "Input framing failed. Verify the pinned recorder before restarting.",
    ),
    "invalid record": (
        "recording-data",
        "Invalid frame size. Check recorder compatibility before restarting.",
    ),
    "storage pressure: watch paused": (
        "pending-limit",
        "The pending queue is near its limit. Check unsaved profiles and available disk space.",
    ),
    "pending limit: capture paused": (
        "pending-limit",
        "The pending queue is full. Resolve older writes with their original profiles.",
    ),
    "history recovery failed; capture paused": (
        "pending-write",
        "Could not commit pending results. Check local writes and free space before using reparse.",
    ),
    "bad queue installation": (
        "queue-format",
        "Queue identity has the wrong length. Preserve pending writes and verify the installation.",
    ),
    "parser version": (
        "pending-version",
        "The pending writer version is unsupported. Use the matching collector version.",
    ),
    "diagnostic verification failed": (
        "cache-write",
        "Retained data failed verification. Preserve the cache and check disk health.",
    ),
    "unexpected debug log": (
        "log-size",
        "The private log exceeds the expected size. Preserve it and check the original installation.",
    ),
    "changed log": (
        "log-changed",
        "Log changed during backup. Close other writers before you try again.",
    ),
    "short backup": ("backup-write", "Incomplete backup. Check disk space and write access."),
    "direct local home required": ("direct", "Select an absolute private folder outside Git."),
    "archive protected": (
        "archive",
        "Storage overlaps the protected archive. Choose separate private folders.",
    ),
    "separate storage": (
        "overlap",
        "History and cache overlap. Check your platform storage settings.",
    ),
    "local only": ("remote", "Use local storage. Network folders are unsupported."),
    "invalid status data": (
        "cache-status",
        "Diagnostic status is malformed. Preserve the cache and check the original installation.",
    ),
    "orphaned cache": (
        "cache-identity",
        "The cache has no installation marker. Preserve both folders and locate the matching history.",
    ),
    "archive protected": (
        "archive",
        "Storage is inside a protected archive. Choose a separate private location.",
    ),
    "direct local home required": (
        "location",
        "Use an absolute private location without parent traversal.",
    ),
    "local only": ("network", "Storage must be local. Select a private folder on this computer."),
    "separate storage": (
        "overlap",
        "History and cache overlap. Check the per-user data and cache roots.",
    ),
    "bad backup": (
        "diagnostic-backup",
        "Backup integrity check failed. Preserve the original history and check disk health.",
    ),
    "log verification failed": (
        "log-backup",
        "Could not verify the previous log backup. Check access and available space.",
    ),
    "backup interrupted": (
        "backup-interrupted",
        "History backup interrupted. Close the other writer and try again.",
    ),
    "incomplete pending record": (
        "pending-invalid",
        "Pending write is incomplete. Preserve the queue and check the original installation.",
    ),
    "oversize pending record": (
        "pending-large",
        "A pending record is too large. Preserve the queue for inspection.",
    ),
    "foreign work": (
        "cache-work",
        "Unexpected diagnostic work file. Preserve the cache and verify ownership.",
    ),
    "foreign status": (
        "cache-status",
        "Unrecognized tracking status. Preserve the cache and verify its source.",
    ),
    "diagnostic limit": (
        "cache-full",
        "Temporary inputs exceed the quota. Stop tracking and review the cache.",
    ),
    "ambiguous occurrence": (
        "match-conflict",
        "Conflicting saved results. Preserve pending data and check the original profile.",
    ),
    "invalid profile": (
        "alias",
        "Use a profile alias of 1-32 ASCII letters, digits, underscores or hyphens.",
    ),
    "invalid directory": (
        "not-folder",
        "A storage folder is a file. Preserve it and check the installation.",
    ),
    "unsafe storage link": (
        "linked-file",
        "Unsafe storage link. Check the original private files.",
    ),
    "unsafe storage object": (
        "shared-file",
        "Check storage for links or shared files. Preserve the originals.",
    ),
    "private access required": (
        "permissions",
        "Use a private storage folder restricted to the current account.",
    ),
    "unexpected evidence": (
        "cache-foreign",
        "Unexpected cache file. Preserve the cache and check its ownership.",
    ),
    "unexpected input": (
        "cache-foreign",
        "Unexpected cache file. Preserve the cache and check its ownership.",
    ),
    "invalid checksum": (
        "cache-checksum",
        "Cache verification failed. Preserve the contents and check the installation marker.",
    ),
    "missing cache identity": (
        "cache-identity",
        "Cache identity unavailable. Preserve the cache and verify its matching history.",
    ),
    "invalid legacy parent": (
        "legacy-parent",
        "MHUR_LEGACY_PARENT must be an absolute parent of existing mhur-history. "
        "Check the location or unset the variable for standard storage.",
    ),
    "select an explicit history parent": (
        "dual-store",
        "Both legacy and current history exist. Set MHUR_LEGACY_PARENT to select the old store. "
        "Keep both intact and see docs/history.md.",
    ),
    "history cannot live in Git": (
        "repository",
        "The storage folder is inside Git. Choose a private location outside the checkout.",
    ),
    "unsafe ancestor": (
        "linked-folder",
        "A folder link or junction blocks access. Use a direct local directory.",
    ),
    "shared queue marker": (
        "shared-queue",
        "The queue identity file is linked or shared. Stop writers and verify the original installation.",
    ),
    "bad queue installation": (
        "queue-format",
        "The queue identity file has the wrong length. Leave pending writes intact. Verify the matching backup before any repair.",
    ),
    "unsupported history version": (
        "schema-version",
        "The history schema is unsupported. Use a compatible collector with this database.",
    ),
}


def storage_error(exc, default):
    if isinstance(exc, OSError) and (
        exc.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", -1))
        or getattr(exc, "winerror", None) in (39, 112)
    ):
        return (
            "disk-full",
            "Local storage is full. Free space outside the collector and keep all pending writes.",
        )
    if isinstance(exc, sqlite3.Error):
        code = getattr(exc, "sqlite_errorcode", 0) & 255
        if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            return (
                "sqlite-busy",
                "SQLite database busy. Wait for the current transaction to finish.",
            )
        if code == sqlite3.SQLITE_FULL:
            return "sqlite-full", "History storage is full. Free local disk space and try again."
        return (
            "sqlite-unreadable",
            "SQLite database unreadable. Check access and collector version.",
        )
    if isinstance(exc, PermissionError):
        return (
            "denied",
            "Access denied. Use the same account and permission level as start. "
            "Only if you ran start as administrator, use a trusted administrator terminal.",
        )
    if isinstance(exc, NotADirectoryError):
        return "not-folder", "Expected a storage folder. Verify the private local installation."
    return default


def failure(exc):
    activity = current.get()
    stage = activity.stage if activity else "setup"
    guidance = {
        "recording": ("feed", "Check game setup and scoped access before restarting."),
        "processing": ("parser", "Check parser compatibility. Use reparse for retained inputs."),
        "persistence": ("save", "Check local write permissions and space before restarting."),
        "recovery": (
            "pending",
            "Check pending writes and available space. Use reparse with the original profile.",
        ),
    }
    reason, action = guidance.get(
        stage, ("unexpected", "Report the command, stage, reason and session. See docs/history.md.")
    )
    if type(exc) in (ValueError, OSError) and len(exc.args) == 1 and type(exc.args[0]) is str:
        reason, action = CHECKS.get(exc.args[0], (reason, action))
    reason, action = storage_error(exc, (reason, action))
    if stage == "recording":
        if isinstance(exc, PermissionError):
            reason = "recording-denied"
            action = "Scoped recording access denied. Check recorder permissions and Npcap access."
        elif isinstance(exc, FileNotFoundError):
            reason = "recording-missing"
            action = "A recording prerequisite disappeared. Check the pinned recorder installation."
    if (
        activity
        and activity.command in ("history", "detail")
        and isinstance(exc, FileNotFoundError)
    ):
        reason = "no-history"
        action = "Database not found. Use the same account and storage location as start."
    if activity and reason == "parser" and activity.command == "start" and not activity.retained:
        action = "Processing failed with no retained input. Check parser compatibility before restarting."
    if stage == "persistence":
        action += " Check pending writes before using reparse for the same profile."
    counts = (
        f" {activity.counts()}"
        if activity and (activity.frames or activity.recovered or activity.parsed)
        else ""
    )
    return f"{action} stage={stage} reason={reason}{counts}"


def suffix():
    activity = current.get()
    return f" session={activity.session_id}" if activity else ""


def show(message, level="INFO"):
    activity = current.get()
    output = sys.stderr if activity and activity.command != "start" else sys.stdout
    command = f"command={activity.command} " if activity and activity.command != "start" else ""
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {level} {command}{message}{suffix()}"
    try:
        print(line, flush=True, file=output)
    except OSError, ValueError:
        pass
    if activity:
        debug(f"{level} {message}")


LIMIT = 1_048_576
HEADER = b" DEBUG MHUR watch diagnostics v1\n"
active = False
_stream = None


def reset(stream):
    stream.seek(0)
    stream.truncate()
    stream.write(datetime.now().strftime("%Y-%m-%d %H:%M:%S").encode() + HEADER)


def unavailable():
    show("Details unavailable. Match tracking can still run.", "WARNING")


@contextmanager
def session(home):
    from mhur_collector import outbox

    global _stream, active
    active = True
    path = home / "watch-debug.log"
    stream = None
    try:
        try:
            if os.path.lexists(path):
                info = outbox.ordinary(path)
                stream = path.open("r+b", buffering=0)
                if not os.path.samestat(info, os.fstat(stream.fileno())):
                    raise ValueError
                first = stream.readline(20 + len(HEADER))
                datetime.strptime(first[:19].decode(), "%Y-%m-%d %H:%M:%S")
                if first[19:] != HEADER:
                    raise ValueError
            else:
                stream = path.open("x+b", buffering=0)
            reset(stream)
            _stream = stream
        except OSError, ValueError:
            unavailable()
        try:
            yield
        except KeyboardInterrupt:
            debug(f"Stopped by player. {outcome()}")
            raise
        except Exception as exc:
            debug(f"ERROR {failure(exc)}")
            raise
    finally:
        active = False
        _stream = None
        if stream is not None:
            try:
                stream.close()
            except OSError:
                unavailable()


def debug(event):
    global _stream
    if _stream is None:
        return
    try:
        line = f"{datetime.now():%Y-%m-%d %H:%M:%S} DEBUG {event}{suffix()}\n".encode()
        if _stream.tell() + len(line) > LIMIT:
            reset(_stream)
        _stream.write(line)
    except OSError, ValueError:
        _stream = None
        unavailable()


def category(exc):
    if isinstance(exc, sqlite3.Error):
        return "sqlite3.Error"
    if isinstance(exc, subprocess.SubprocessError):
        return "SubprocessError"
    for kind in (OSError, ValueError, KeyError, RuntimeError):
        if isinstance(exc, kind):
            return kind.__name__
    return "OtherError"
