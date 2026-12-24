"""Foreground-only opt-in and private history controls."""

from contextlib import closing
from pathlib import Path
import os
import sqlite3

import history
from framing import require


def register(sub):
    for action in ("watch", "import-history", "retry", "summary", "history", "detail"):
        cmd = sub.add_parser(action, allow_abbrev=False)
        cmd.add_argument(
            "--profile", required=True, help="local alias, 1..32 plain letters, digits, - or _"
        )
        cmd.add_argument(
            "--local",
            type=Path,
            default=Path(os.environ.get("LOCALAPPDATA", Path.home())).resolve(),
            help="private parent of mhur-history",
        )
        cmd.set_defaults(player=True)
        if action in ("watch", "import-history", "retry"):
            cmd.add_argument("--pending-bytes", type=int, default=1048576)
            cmd.add_argument("--pending-seconds", type=int, default=86400)
        else:
            cmd.add_argument("--from-ns", type=int, default=0)
            cmd.add_argument("--until-ns", type=int, default=2**63 - 1)
            cmd.add_argument("--phase", choices=["last"], default="last")
            cmd.add_argument("--category", choices=history.CATEGORIES)
        if action == "detail":
            cmd.add_argument("id", type=int)
        if action == "watch":
            cmd.add_argument("--accept-owned-udp", required=True, action="store_true")
        if action == "import-history":
            cmd.add_argument("source", type=Path)
            cmd.add_argument("--ownership", type=Path, required=True)
            cmd.add_argument("--closed", action="store_true", required=True)


def query(path, args):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        result = history.report(db, args.profile, args.from_ns, args.until_ns, args.category)
    if args.command == "detail":
        rows = [row for row in result["history"] if row["id"] == args.id]
        require(len(rows) == 1, "missing match")
        return rows[0]
    if args.command == "summary":
        del result["history"]
    result.update(
        profile=args.profile,
        phase=args.phase,
        category=args.category,
        from_ns=args.from_ns,
        until_ns=args.until_ns,
    )
    return result
