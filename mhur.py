"""Collect one local match or export saved personal results offline."""

import argparse
import re
import sys
from pathlib import Path

import continuous as capture
import retention as r


def doctor():
    checks = {
        "Windows x64 CPython 3.14.11": capture.supported_shutdown(),
        "Pinned dumpcap": capture.d.EXE.is_file() and capture.o.sha(capture.d.EXE) == capture.d.PIN,
        "Npcap library": Path(r"C:\Windows\System32\Npcap\wpcap.dll").is_file(),
    }
    for name, ok in checks.items():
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
    from match_export import replay

    return replay(source, side, recover)
