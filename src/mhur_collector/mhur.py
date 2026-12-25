"""Collect one local match or export saved personal results offline."""

import argparse
import re
import sys
from pathlib import Path

from mhur_collector import continuous as capture
from mhur_collector import retention as r
from mhur_collector import watchlog


def operation_lock(lock):
    if sys.platform == "win32":
        import msvcrt

        getattr(msvcrt, "locking")(lock.fileno(), getattr(msvcrt, "LK_NBLCK"), 1)
    else:
        import fcntl

        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)


def doctor():
    checks = {
        "Windows x64 CPython 3.14.11": capture.supported_shutdown(),
        "Pinned dumpcap": capture.d.EXE.is_file() and capture.o.sha(capture.d.EXE) == capture.d.PIN,
        "Npcap library": Path(r"C:\Windows\System32\Npcap\wpcap.dll").is_file(),
    }
    for name, ok in checks.items():
        if watchlog.active:
            watchlog.debug(f"{name}: {ok}")
            continue
        print(name, "present" if ok else "missing or unsupported")
    return all(checks.values())


def stop(name):
    r.check(re.fullmatch("continuous-[a-f0-9]{32}", name), "invalid session")
    root = r.ROOT / name
    r.check(
        (root / "session.json").is_file()
        and not (root / "STOP").exists()
        and not (root / "closed.json").exists(),
        "unavailable session",
    )
    r.publish(root / "STOP", b"")
    print("Stop requested. Check the start window for shutdown and export.")
    return 0


def operate(args):
    if args.command == "start":
        if not doctor():
            return 3
        print("Private device traffic will be saved locally. Limit 30 minutes.")
        root, reason = capture.capture()
        if reason != "explicit stop":
            print("Partial session. Confirm closure before offline replay.", root)
            return 3
        source, side, recover = root / "device.pcapng", root / "ownership.jsonl", False
    else:
        source = args.source
        side = args.ownership or source.parent / "ownership.jsonl"
        recover = args.recover
        for path in (source, side):
            r.check(
                not str(path.absolute()).startswith("\\\\")
                and not str(path.resolve()).startswith("\\\\"),
                "local files only",
            )
    from mhur_collector.match_export import replay

    return replay(source, side, recover)


def main(argv=None):
    cli = argparse.ArgumentParser(prog="mhur-collector", description=__doc__, allow_abbrev=False)
    sub = cli.add_subparsers(dest="command", required=True)
    sub.add_parser("demo", help="Run a temporary synthetic offline example.")
    capture_parser = sub.add_parser(
        "capture", allow_abbrev=False, help="Record scoped game traffic."
    )
    capture_parser.add_argument("--authorized-game-session", action="store_true", required=True)
    sub.add_parser("doctor", help="Check installed files offline. No game or device access.")
    start = sub.add_parser(
        "start", allow_abbrev=False, help="Save private Wi-Fi traffic for up to 30 minutes."
    )
    start.add_argument(
        "--accept-private-raw",
        action="store_true",
        required=True,
        help="Allow full unfiltered device capture including unrelated private traffic.",
    )
    sub.add_parser("stop", help="Confirm match ended, stop and export.").add_argument("session")
    replay = sub.add_parser("replay", allow_abbrev=False, help="Export a closed local recording.")
    replay.add_argument("source", type=Path, help="Device PCAPNG or scoped journal directory.")
    replay.add_argument(
        "--ownership",
        type=Path,
        help="Matching ownership log. Defaults to adjacent ownership.jsonl.",
    )
    replay.add_argument(
        "--closed",
        action="store_true",
        required=True,
        help="Confirm capture ended and inputs belong to this same trusted session.",
    )
    replay.add_argument(
        "--recover", action="store_true", help="Build a separate journal from raw and compare."
    )
    from mhur_collector import player

    player.register(sub)
    args = cli.parse_args(argv)
    try:
        if args.command == "demo":
            import tempfile
            from . import demo

            with tempfile.TemporaryDirectory() as directory:
                previous = r.ROOT
                try:
                    r.ROOT = Path(directory)
                    return demo.run(main)
                finally:
                    r.ROOT = previous
        if args.command == "capture":
            from . import durable_capture

            durable_capture.run()
            return 0
        if getattr(args, "player", False):
            return player.execute(args, operation_lock, doctor)
        if args.command == "doctor":
            return 0 if doctor() else 3
        if args.command == "stop":
            return stop(args.session)

        r.ROOT.mkdir(parents=True, exist_ok=True)
        with (r.ROOT / ".operation").open("a+b") as lock:
            lock.seek(0)
            operation_lock(lock)
            return operate(args)
    except Exception as exc:
        print(
            "Operation failed.",
            type(exc).__name__,
            "Check active session, inputs and storage.",
            "Keep the originals for offline recovery.",
            file=sys.stderr,
        )
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
