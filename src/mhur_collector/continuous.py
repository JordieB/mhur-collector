"""One explicitly authorized local raw capture. No game parser dependency."""

import sys
import datetime as dt, os, queue, subprocess, threading, time, uuid
from mhur_collector import durable_capture as d
from mhur_collector import owned as o
from mhur_collector import retention as r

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


def supervise(meta, root, proc, start, inbox, clock=time.monotonic, sleep=time.sleep):
    due = start
    errors = 0

    def record():
        nonlocal errors
        try:
            row = sample(meta)
            with (root / "ownership.jsonl").open("ab") as f:
                f.write(r.encoded(row))
                f.flush()
                os.fsync(f.fileno())
            inbox.put(row)
        except Exception:
            errors += 1

    reason = "interrupted"
    try:
        while True:
            now = clock()
            if now - start >= LIMIT:
                reason = "cap"
                break
            if proc.poll() is not None:
                reason = "native exit"
                break
            if (root / "STOP").exists():
                reason = "explicit stop"
                break
            if now >= due:
                due = now + 5
                record()
            sleep(0.25)
    finally:
        try:
            running = proc.poll() is None
            if running:
                proc.kill()
            # CPython 3.14.11 on Windows sets returncode inside kill() if
            # TerminateProcess was denied because the child already exited.
            requested = running and proc.returncode is None and supported_shutdown()
            code = proc.wait(timeout=5)
            if reason == "explicit stop" and not (
                requested and code == proc.returncode == proc.poll() == 1
            ):
                reason = "native exit"
            if reason in ("explicit stop", "native exit"):
                record()
        except Exception:
            reason = "shutdown error"
            raise
        finally:
            inbox.put(None)
            r.event(
                root,
                status="partial",
                reason=reason,
                elapsed=clock() - start,
                sample_errors=errors,
                exit_code=proc.poll(),
                pid=proc.pid,
            )
    return reason


def capture():
    r.check(o.sha(d.EXE) == d.PIN, "dumpcap changed")
    meta = d.identity()
    d.current(meta)
    root = r.ROOT / ("continuous-" + uuid.uuid4().hex)
    root.mkdir(parents=True, exist_ok=False)
    raw = root / "device.pcapng"
    r.publish(
        root / "session.json", r.encoded(dict(meta=meta, cap=LIMIT, status="partial until audited"))
    )
    inbox = queue.Queue()
    worker = threading.Thread(target=tail, args=(raw, root, inbox), daemon=True)
    worker.start()
    print(root, flush=True)
    print("After the match run in a second window: python -B launch.py stop", root.name, flush=True)
    start = time.monotonic()
    try:
        proc = subprocess.Popen(
            command(meta, raw),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError:
        inbox.put(None)
        worker.join(5)
        r.event(root, status="launch failed")
        raise
    try:
        reason = supervise(meta, root, proc, start, inbox)
    finally:
        worker.join(30)
    if worker.is_alive():
        r.event(root, status="journal timeout, replay closed raw")
    r.publish(root / "closed.json", r.encoded(dict(reason=reason)))
    return root, reason
