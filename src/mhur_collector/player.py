"""Foreground-only opt-in and private history controls."""

from contextlib import closing, ExitStack
from pathlib import Path
import json
import os
import re
import time
from mhur_collector import outbox
from mhur_collector import storage
from mhur_collector import watch
from mhur_collector import watchlog
from mhur_collector import diagnostics
from mhur_collector import migrations
import sqlite3

from mhur_collector import readout
from mhur_collector import history
from mhur_collector.framing import require


def register(sub):
    commands = {
        "start": "Track owned game traffic until Ctrl+C.",
        "history": "List saved matches.",
        "detail": "Read one match by ID.",
        "reparse": "Retry pending writes and parse retained results.",
        "clear-cache": "Remove this profile's temporary results.",
    }
    for action, description in commands.items():
        cmd = sub.add_parser(action, allow_abbrev=False, help=description)
        cmd.add_argument(
            "--profile", required=True, help="local alias, 1..32 plain letters, digits, - or _"
        )
        cmd.add_argument(
            "--local",
            type=Path,
            help="private parent of mhur-history",
        )
        cmd.set_defaults(pending_bytes=1048576, pending_seconds=86400)
        if action in ("start", "reparse"):
            cmd.add_argument("--pending-bytes", type=int, default=1048576)
            cmd.add_argument("--pending-seconds", type=int, default=86400)
        elif action in ("history", "detail"):
            cmd.add_argument("--from-ns", "--from-utc", type=readout.bound, default=0)
            cmd.add_argument("--text", action="store_true")
            cmd.add_argument("--until-ns", "--until-utc", type=readout.bound, default=2**63 - 1)
            cmd.add_argument("--phase", choices=["last"], default="last")
            cmd.add_argument("--category", choices=history.CATEGORIES)
        if action == "detail":
            cmd.add_argument("id", type=int)
        if action == "start":
            cmd.add_argument("--accept-owned-udp", required=True, action="store_true")
            cmd.add_argument(
                "--diagnostics",
                action="store_true",
                help="temporarily retain private result bodies",
            )


class ReadError(ValueError):
    """Safe to show without disclosing paths or personal data."""


def query(path, args):
    try:
        connection = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    except sqlite3.Error as exc:
        # SQLite can hide a permission failure behind CANTOPEN. Only probe
        # after a failed connect, before acquiring any SQLite read locks.
        if getattr(exc, "sqlite_errorcode", 0) & 255 == sqlite3.SQLITE_CANTOPEN:
            with path.open("rb"):
                pass
        raise
    with closing(connection) as db:
        result = history.report(db, args.profile, args.from_ns, args.until_ns, args.category)
    if args.command == "detail":
        rows = [row for row in result["history"] if row["id"] == args.id]
        if len(rows) != 1:
            raise ReadError("Match not found. Check the ID, profile and UTC window in history.")
        return rows[0]
    result.update(
        profile=args.profile,
        phase=args.phase,
        category=args.category,
        from_ns=args.from_ns,
        until_ns=args.until_ns,
    )
    return result


def operate(args, lock, doctor):
    activity = watchlog.current.get()
    assert activity is not None
    if not re.fullmatch("[a-zA-Z0-9_-]{1,32}", args.profile):
        raise ReadError(
            "Use a profile alias of 1-32 ASCII letters, digits, underscores or hyphens."
        )
    home, cache = storage.locations(args.local)
    for folder in (home, cache):
        require(
            "mhur-local-archive" not in {name.lower() for name in folder.parts}, "archive protected"
        )
        require(not str(folder).startswith("\\\\"), "local only")
    require(not home.is_relative_to(cache) and not cache.is_relative_to(home), "separate storage")
    path = home / "history.sqlite"
    if args.command in ("history", "detail"):
        if not 0 <= args.from_ns < args.until_ns <= 2**63 - 1:
            raise ReadError(
                "Check the UTC window. Start must precede end, within 1970 to April 2262."
            )
        try:
            outbox.validate_reader(path)
        except ValueError:
            raise ReadError(
                "Unsafe storage. Check for links or shared files and use a private folder outside Git."
            ) from None
        result = query(path, args)
        if args.text:
            readout.display(result, args)
        else:
            print(json.dumps(result, allow_nan=False))
        return 0
    require(
        0 < args.pending_seconds <= 2592000 and 0 < args.pending_bytes <= 256000000,
        "pending limits",
    )
    outbox.validate_location(home)
    if args.command == "clear-cache":
        outbox.validate_location(cache)
        exists = os.path.lexists(cache)
        if exists:
            outbox.ordinary(cache, True)
        if not exists or not any(cache.iterdir()):
            watchlog.show("No temporary results. cleared=0")
            print(json.dumps(dict(cleared=0)))
            return 0
        outbox.ordinary(home, True)
    home.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    outbox.prepare(home)
    with (home / "writer.lock").open("a+b") as handle, ExitStack() as stack:
        handle.seek(0)
        try:
            lock(handle)
        except OSError:
            watchlog.show(
                "Cannot acquire the writer lock. Stop tracking with Ctrl+C or wait for the other writer, then retry.",
                "ERROR",
            )
            return 3
        if args.command == "clear-cache":
            from mhur_collector import recheck

            marker = home / "queue.id"
            require(outbox.ordinary(marker).st_size == 16, "missing cache identity")
            count = recheck.clear(cache, marker.read_bytes(), args.profile)
            watchlog.show(f"Temporary results removed. cleared={count}")
            print(json.dumps(dict(cleared=count)))
            return 0
        db = stack.enter_context(closing(sqlite3.connect(path, timeout=10)))
        if args.command == "start" and args.diagnostics:
            diagnostics.preserve(home, db)
            watchlog.show("Backup verified. Private result diagnostics enabled.")
        migrations.upgrade(db)
        queue = outbox.Queue(home, db, args.pending_bytes, args.pending_seconds)
        if args.command == "reparse":
            from mhur_collector import recheck

            activity.stage = "recovery"
            queue.retry(args.profile)
            activity.stage = "processing"
            replay = recheck.apply(cache, queue, args.profile)
            results = replay["results"]
            assert isinstance(results, list)
            total = len(results)
            watchlog.show(f"Reparse finished. observations={total} {activity.counts()}")
            print(json.dumps(replay, allow_nan=False))
            return 0
        session = (
            diagnostics.session(home, cache, queue.owner, args.profile)
            if args.diagnostics
            else watchlog.session(home)
        )
        with session as recorder:
            watchlog.show("Checking your setup. Press Ctrl+C to stop.")
            activity.stage = "recovery"
            queue.retry(args.profile)
            if activity.recovered:
                watchlog.show(f"Pending writes applied. recovered={activity.recovered}")
            activity.stage = "setup"
            queue.check_space()
            if not doctor():
                if recorder:
                    recorder.failed = True
                watchlog.show(
                    "Setup needs attention. See README setup steps and check the private log.",
                    "ERROR",
                )
                return 3
            watchlog.debug("Startup checks passed")
            watch.follow(args.profile, queue, lambda delay: time.sleep(delay) is None, recorder)
            watchlog.show(f"Tracking stopped. {watchlog.outcome()}")
    return 0


def execute(args, lock, doctor):
    with watchlog.invocation(args.command):
        return dispatch(args, lock, doctor)


def dispatch(args, lock, doctor):

    try:
        return operate(args, lock, doctor)
    except KeyboardInterrupt:
        if args.command != "start":
            raise
        watchlog.show(f"Tracking stopped. {watchlog.outcome()}")
        return 0
    except Exception as exc:
        if args.command in ("history", "detail"):
            if isinstance(exc, ReadError):
                message = str(exc)
            elif isinstance(exc, FileNotFoundError):
                message = "Database not found. Use the same account and --local parent as start."
            elif isinstance(exc, PermissionError):
                message = (
                    "Access denied. Use the same account and permission level as start. "
                    "Only if you ran start as administrator, use a trusted administrator terminal."
                )
            elif isinstance(exc, sqlite3.Error):
                code = getattr(exc, "sqlite_errorcode", 0)
                if code & 255 in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                    message = "SQLite database busy. Wait for the current transaction to finish."
                else:
                    message = "SQLite database unreadable. Check access and collector version."
            elif isinstance(exc, (OSError, ValueError, RuntimeError)):
                message = "Check --local. Use an absolute local folder outside Git and the archive."
            else:
                raise
            watchlog.show(message, "ERROR")
            return 3
        if args.command == "start":
            watchlog.show(f"Tracking stopped. {watchlog.failure(exc)}", "ERROR")
            return 3
        watchlog.show(
            f"{watchlog.failure(exc)} Check local ownership and the original profile.",
            "ERROR",
        )
        return 3
