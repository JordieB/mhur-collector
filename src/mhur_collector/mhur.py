"""Track and review local match results."""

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


def export(args):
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
    from mhur_collector import player

    cli = argparse.ArgumentParser(prog="mhur-collector", description=__doc__, allow_abbrev=False)
    sub = cli.add_subparsers(dest="command", required=True)
    player.register(sub)
    return player.execute(cli.parse_args(argv), operation_lock, doctor)


if __name__ == "__main__":
    raise SystemExit(main())
