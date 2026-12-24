"""One explicitly authorized local raw capture. No game parser dependency."""

import sys
import datetime as dt, os, queue, subprocess, threading, time, uuid
import durable_capture as d
import owned as o
import retention as r

LIMIT = 1800


def supported_shutdown():
    return (
        sys.platform == "win32"
        and sys.implementation.name == "cpython"
        and sys.version_info[:3] == (3, 14, 11)
        and sys.maxsize > 2**32
    )


def command(meta, raw):
    device = r"\Device\NPF_{" + str(uuid.UUID(meta["adapter"])).upper() + "}"
    return [
        str(d.EXE),
        "-i",
        device,
        "-p",
        "-s",
        "0",
        "-F",
        "pcapng",
        "-a",
        f"duration:{LIMIT}",
        "-w",
        str(raw),
    ]


def sample(meta):
    ports, _ = d.scope(meta)
    return dict(
        pid=meta["pid"],
        started=meta["started"],
        local=meta["ip"],
        utc=dt.datetime.now(dt.timezone.utc).isoformat(),
        udp=sorted(ports.items()),
    )


def tail(raw, root, inbox):
    scope = o.Scope()

    def advance():
        row = inbox.get()
        if row is None:
            return False
        scope.add(row)
        return True

    try:
        while advance():
            if len(scope.times) < 2 or not raw.exists():
                continue
            try:
                with raw.open("rb") as src:
                    r.header(src)
            except ValueError:
                continue
            # Do not consume a sentinel twice at the end of the file.
            ended = False

            def more():
                nonlocal ended
                if not ended:
                    ended = not advance()
                return not ended

            o.store(raw, scope, root / "udp", more)
            return
        raise ValueError("missing metadata or header")
    except Exception as exc:
        r.event(root, status="journal partial", error=type(exc).__name__)
