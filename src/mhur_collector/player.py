"""Foreground-only opt-in and private history controls."""

from contextlib import closing, ExitStack
import json
import os
import re
import time
from mhur_collector import outbox, settings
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
        cmd.add_argument("--profile", default="p1", help="local alias (default p1)")
        cmd.set_defaults(local=None, pending_bytes=1048576, pending_seconds=86400)
        if action in ("history", "detail"):
            cmd.set_defaults(from_ns=0, until_ns=2**63 - 1, phase="last", category=None)
            cmd.add_argument("--json", action="store_false", dest="text", help="print JSON")
        if action == "detail":
            cmd.add_argument("id", type=int)
        if action == "start":
            cmd.add_argument(
                "--diagnostics",
                action="store_true",
                help="temporarily retain private result bodies",
            )

    config = sub.add_parser("settings", allow_abbrev=False, help="Show or save recording settings.")
    config.add_argument("--steam-base", type=settings.steam_base, help="local Steam library root")
    config.add_argument("--adapter", type=str.lower, choices=settings.ADAPTERS)
    config.add_argument("--reset", action="store_true", help="restore both defaults")
    config.set_defaults(
        profile="p1", local=None, pending_bytes=1048576, pending_seconds=86400, diagnostics=False
    )


class ReadError(ValueError):
    """Safe to show without disclosing paths or personal data."""


def maintain_existing(home, cache, *, maintain=True):
    """Sweep only a cache tied to this installation; never create one."""
    marker = home / "queue.id"
    if not os.path.lexists(cache) or not os.path.lexists(marker):
        return None
    outbox.validate_location(cache)
    outbox.ordinary(cache, True)
    require(outbox.ordinary(marker).st_size == 16, "missing cache identity")
    return diagnostics.Cache(cache, marker.read_bytes(), maintain=maintain)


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
            raise ReadError("Match not found. Choose an ID from history using the same profile.")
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
        raise ValueError("invalid profile")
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
        outbox.validate_reader(path)
        lock_path = home / "writer.lock"
        if os.path.lexists(lock_path):
            try:
                outbox.ordinary(lock_path)
                with lock_path.open("r+b") as reader_lock:
                    reader_lock.seek(0)
                    try:
                        lock(reader_lock)
                    except OSError:
                        pass
                    else:
                        try:
                            maintain_existing(home, cache)
                        except OSError, ValueError:
                            watchlog.show(
                                "Temporary cleanup unavailable. Retry after tracking stops.",
                                "WARNING",
                            )
            except OSError, ValueError:
                pass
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
    if args.command in ("clear-cache", "reparse") or args.diagnostics:
        outbox.validate_location(cache)
        exists = os.path.lexists(cache)
        if exists:
            outbox.ordinary(cache, True)
        populated = exists and any(cache.iterdir())
        if (
            args.command == "clear-cache"
            and not populated
            and not os.path.lexists(home / "writer.lock")
        ):
            watchlog.show("No temporary results. cleared=0")
            print(json.dumps(dict(cleared=0)))
            return 0
        if populated:
            require(os.path.lexists(home / "queue.id"), "orphaned cache")
            outbox.ordinary(home, True)
    home.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    outbox.prepare(home)
    with (home / "writer.lock").open("a+b") as handle, ExitStack() as stack:
        handle.seek(0)
        try:
            lock(handle)
        except OSError:
            watchlog.show(
                "Cannot acquire the writer lock. Stop tracking with Ctrl+C or wait for the other writer, then retry. stage=storage reason=writer-busy",
                "ERROR",
            )
            return 3
        try:
            settings.cleanup_work(home)
        except OSError, ValueError:
            watchlog.show("Settings staging cleanup unavailable. Check private storage.", "WARNING")
        maintenance = None
        if args.command in ("start", "settings") and not args.diagnostics:
            try:
                maintenance = maintain_existing(home, cache)
            except OSError, ValueError:
                watchlog.show("Temporary cleanup unavailable. Check private storage.", "WARNING")
                try:
                    maintenance = maintain_existing(home, cache, maintain=False)
                except OSError, ValueError:
                    pass
        preferences = {}
        if args.command == "start":
            try:
                preferences = settings.read(home)
            except (ValueError, TypeError, OSError) as exc:
                raise ReadError("Check settings file access or run settings --reset.") from exc
        if args.command == "settings":
            try:
                return settings.configure(home, args)
            except (ValueError, TypeError, OSError) as exc:
                raise ReadError("Check settings file access or run settings --reset.") from exc
        if args.command == "clear-cache":
            from mhur_collector import recheck

            if not populated:
                watchlog.show("No temporary results. cleared=0")
                print(json.dumps(dict(cleared=0)))
                return 0
            marker = home / "queue.id"
            require(outbox.ordinary(marker).st_size == 16, "missing cache identity")
            owner = marker.read_bytes()
            diagnostics.Cache(cache, owner)
            count = recheck.clear(cache, owner, args.profile)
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
                return 3
            watchlog.debug("Startup checks passed")
            with watch.installation(preferences["steam_base"]):
                next_sweep = time.monotonic() + 30
                cleanup_warned = False

                def wait(delay):
                    nonlocal next_sweep, cleanup_warned
                    time.sleep(delay)
                    if maintenance and time.monotonic() >= next_sweep:
                        try:
                            maintenance.cleanup()
                            cleanup_warned = False
                        except OSError, ValueError:
                            if not cleanup_warned:
                                watchlog.show(
                                    "Temporary cleanup unavailable. Check private storage.",
                                    "WARNING",
                                )
                                cleanup_warned = True
                        next_sweep = time.monotonic() + 30
                    return True

                watch.follow(
                    args.profile,
                    queue,
                    wait,
                    recorder,
                    preferences["adapter"],
                )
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
        if isinstance(exc, ReadError):
            watchlog.show(f"{exc} stage=read reason=selection", "ERROR")
            return 3
        if args.command == "start":
            activity = watchlog.current.get()
            state = "Cannot start" if activity and activity.stage == "setup" else "Tracking stopped"
            watchlog.show(f"{state}. {watchlog.failure(exc)}", "ERROR")
            return 3
        watchlog.show(watchlog.failure(exc), "ERROR")
        return 3
