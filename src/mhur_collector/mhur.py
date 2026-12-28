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
    executable = capture.d.EXE
    issues = []
    runtime = capture.supported_shutdown()
    if not runtime:
        issues.append(("runtime", "Use Windows x64 and the required CPython version."))
    try:
        if not executable.is_file():
            issues.append(("recorder-missing", "Install the required Wireshark dumpcap."))
        elif capture.o.sha(executable) != capture.d.PIN:
            issues.append(("recorder-version", "Install the pinned dumpcap version."))
    except OSError:
        issues.append(("recorder-access", "Check permission to read dumpcap."))
    library = Path(r"C:\Windows\System32\Npcap\wpcap.dll").is_file()
    if not library:
        issues.append(("library", "Install or repair the Npcap library."))
    if watchlog.active:
        watchlog.debug(f"Windows x64 CPython 3.14.11: {runtime}")
        watchlog.debug(
            f"Pinned dumpcap: {not any(key.startswith('recorder') for key, _ in issues)}"
        )
        watchlog.debug(f"Npcap library: {library}")
        if issues:
            code, action = issues[0]
            watchlog.show(f"Cannot start. {action} See README. stage=setup reason={code}", "ERROR")
    else:
        for _, hint in issues:
            print(hint)
    return not issues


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


class PublicParser(argparse.ArgumentParser):
    def error(self, message):
        reason = "option"
        remedy = "Check the command and options with --help."
        if "--accept-owned-udp" in message:
            reason = "retired-consent"
            remedy = "Use mhur-collector start to authorize scoped tracking. See start --help."
        elif "invalid choice" in message or "required: command" in message:
            reason = "command"
            remedy = "Choose a command listed by --help."
        elif "argument id:" in message or "required: id" in message:
            reason = "match-id"
            remedy = "Use a numeric match ID from history. See detail --help."
        elif "argument --profile:" in message:
            reason = "profile"
            remedy = "Supply a local alias after --profile. See --help."
        if self.prog.endswith(" settings"):
            remedy = "Use --steam-base with a local drive path and --adapter Wi-Fi, Ethernet or auto. See settings --help."
        if reason == "option" and self.prog.endswith(" start"):
            remedy = "Check start --help. Use mhur-collector start for standard tracking."
        with watchlog.invocation("arguments"):
            watchlog.show(f"stage=arguments reason={reason} {remedy}", "ERROR")
        self.exit(2)


def main(argv=None):
    from mhur_collector import player

    cli = PublicParser(prog="mhur-collector", description=__doc__, allow_abbrev=False)
    sub = cli.add_subparsers(dest="command", required=True)
    player.register(sub)
    return player.execute(cli.parse_args(argv), operation_lock, doctor)


if __name__ == "__main__":
    raise SystemExit(main())
