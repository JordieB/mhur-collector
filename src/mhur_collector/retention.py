"""Local pcapng retention. No game parser imports. No payload decoding."""

import base64, hashlib, ipaddress, json, os, struct, time, uuid
from pathlib import Path

from mhur_collector.storage import defaults
import sys

ROOT = defaults(sys.platform, Path.home())[1]
MAX = 262144


def digest(data):
    return hashlib.sha256(data).hexdigest()


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def encoded(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n").encode()


def publish(path, data):
    """Never replace a committed artifact. An orphan .part is never a checkpoint."""
    if path.exists():
        check(digest(path.read_bytes()) == digest(data), "existing artifact differs " + path.name)
        return
    tmp = path.with_name(path.name + "." + uuid.uuid4().hex + ".part")
    with tmp.open("xb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    # Atomic on the local NTFS volume. No overwrite if another writer won.
    os.link(tmp, path)
    tmp.unlink()


def block(src):
    head = src.read(8)
    if not head:
        return None
    check(len(head) == 8, "partial block header")
    kind, size = struct.unpack("<II", head)
    check(12 <= size <= MAX and size % 4 == 0, "malformed block size")
    rest = src.read(size - 8)
    check(len(rest) == size - 8, "partial block")
    check(struct.unpack_from("<I", rest, len(rest) - 4)[0] == size, "block trailer mismatch")
    return kind, head + rest


def header(src):
    sh = block(src)
    check(sh and sh[0] == 0x0A0D0D0A and sh[1][8:12] == b"\x4d\x3c\x2b\x1a", "bad section")
    iface = block(src)
    check(
        iface and iface[0] == 1 and iface[1][8:10] == b"\x01\x00", "expected one Ethernet adapter"
    )
    assert iface is not None
    raw = iface[1]
    off = 16
    scale = 10**6
    while off + 4 <= len(raw) - 4:
        tag, n = struct.unpack_from("<HH", raw, off)
        if not tag:
            break
        check(off + 4 + n <= len(raw) - 4, "invalid interface option")
        if tag == 9:
            check(n == 1 and raw[off + 4] in (6, 7, 8, 9), "unsupported timestamp scale")
            scale = 10 ** raw[off + 4]
        off += 4 + ((n + 3) // 4) * 4
    assert sh is not None
    return sh[1] + raw, scale


def record(raw, num, scale, local):
    check(len(raw) >= 32, "short EPB")
    idx, hi, lo, cap, wire = struct.unpack_from("<5I", raw, 8)
    check(idx == 0 and 34 <= cap == wire <= len(raw) - 32, "truncated record")
    frame = raw[28 : 28 + cap]
    check(
        frame[12:14] == b"\x08\x00" and frame[14] >> 4 == 4 and frame[23] in (6, 17),
        "unexpected transport",
    )
    src, dst = frame[26:30], frame[30:34]
    check((src == local) != (dst == local), "ambiguous local direction")
    return dict(
        frame=num,
        ns=((hi << 32) + lo) * (10**9 // scale),
        direction="out" if src == local else "in",
        wire=wire,
        captured=cap,
        transport="udp" if frame[23] == 17 else "tcp",
        ethernet=base64.b64encode(frame).decode("ascii"),
    )


def event(root, **detail):
    item = dict(at_ns=time.time_ns(), **detail)
    publish(
        root / ("event-" + str(item["at_ns"]) + "-" + uuid.uuid4().hex + ".json"), encoded(item)
    )


def boundaries(root):
    # Include orphan sinks left by a crash between data and checkpoint publication.
    spans = set()
    for path in root.iterdir():
        if path.suffix not in (".checkpoint", ".pcapng", ".jsonl"):
            continue
        first, last = map(int, path.stem.split("-"))
        check(1 <= first <= last and path.stem == f"{first:09d}-{last:09d}", "invalid range name")
        if path.suffix == ".checkpoint":
            cp = json.loads(path.read_bytes())
            check(
                (cp["first"], cp["last"], cp["count"]) == (first, last, last - first + 1),
                "invalid checkpoint boundary",
            )
        spans.add((first, last))
    previous = 0
    for first, last in sorted(spans):
        check(first > previous, "overlapping existing ranges")
        previous = last
    return dict(sorted(spans))


def finalize(root, out):
    path = root / "summary.json"
    data = encoded(out)
    if not path.exists() or path.read_bytes() == data:
        publish(path, data)
        return
    original = path.read_bytes()
    prior = json.loads(original)
    if out["status"] == "partial" and prior["records_seen"] >= out["records_seen"]:
        event(root, status="interrupted", attempt=out)
        return
    check(
        prior["status"] == "partial" and prior["records_seen"] <= out["records_seen"],
        "cannot supersede verified or longer summary",
    )
    publish(root / ("summary-history-" + digest(original) + ".json"), original)
    tmp = root / ("summary-" + uuid.uuid4().hex + ".part")
    publish(tmp, data)
    os.replace(tmp, path)


def commit(root, head, rows, spans=None):
    first, last = rows[0][1], rows[-1][1]
    stem = f"{first['frame']:09d}-{last['frame']:09d}"
    if spans is None:
        spans = boundaries(root)
    lo, hi = first["frame"], last["frame"]
    check(all(entry["frame"] == lo + i for i, (_, entry) in enumerate(rows)), "noncontiguous batch")
    check(
        all(hi < a or lo > b or (a, b) == (lo, hi) for a, b in spans.items()),
        "overlapping publication",
    )
    raw = head + b"".join(r for r, _ in rows)
    journal = b"".join(encoded(entry) for _, entry in rows)
    cp: dict = dict(
        first=first["frame"],
        last=last["frame"],
        count=len(rows),
        start_ns=first["ns"],
        end_ns=last["ns"],
        pcapng=digest(raw),
        jsonl=digest(journal),
    )
    checkpoint = root / (stem + ".checkpoint")
    if checkpoint.exists():
        check(checkpoint.read_bytes() == encoded(cp), "checkpoint disagrees with source")
        if all(
            (root / (stem + "." + ext)).exists()
            and digest((root / (stem + "." + ext)).read_bytes()) == cp[ext]
            for ext in ("pcapng", "jsonl")
        ):
            return cp
    # Independent sinks. Always attempt both before reporting a storage failure.
    faults = []
    for ext, blob in ((".pcapng", raw), (".jsonl", journal)):
        try:
            publish(root / (stem + ext), blob)
        except (OSError, ValueError) as e:
            faults.append(ext + " " + type(e).__name__)
    if len(faults) == 2:
        raise ValueError("both independent sinks failed")
    publish(checkpoint, encoded(cp))
    spans[lo] = hi
    if faults:
        event(root, status="degraded", first=cp["first"], last=cp["last"], faults=faults)
        cp["faults"] = faults

    return cp


def audit(root):
    """Review both independent copies without modifying them."""
    gaps = []
    report = {"status": "partial"}
    total = 0
    prev = 0
    checkpoints = []
    for cpfile in sorted(root.glob("*.checkpoint")):
        try:
            cp = json.loads(cpfile.read_bytes())
            check(
                all(k in cp for k in ("first", "last", "count", "pcapng", "jsonl"))
                and cp["last"] - cp["first"] + 1 == cp["count"],
                "invalid checkpoint",
            )
        except ValueError, TypeError, KeyError, OSError:
            gaps.append("bad checkpoint " + cpfile.name)
            continue
        checkpoints.append(cp)
        if cp["first"] != prev + 1:
            gaps.append("discontinuity before " + cpfile.stem)
        prev = cp["last"]
        total += cp["count"]
        for ext in ("pcapng", "jsonl"):
            p = cpfile.with_suffix("." + ext)
            if not p.exists() or digest(p.read_bytes()) != cp[ext]:
                gaps.append(p.name)
    for ext in ("*.pcapng", "*.jsonl"):
        for p in root.glob(ext):
            if not p.with_suffix(".checkpoint").exists():
                gaps.append("uncheckpointed " + p.name)
    summary = root / "summary.json"
    if not summary.exists():
        gaps.append("no final summary")
    else:
        try:
            report = json.loads(summary.read_bytes())
            gaps.extend(report["gaps"])
            if (
                report["checkpoint_digest"] != digest(encoded(checkpoints))
                or report["persisted"] != total
            ):
                gaps.append("checkpoint mismatch")
        except ValueError, TypeError, KeyError, OSError:
            gaps.append("bad summary")
    return dict(
        status="partial" if gaps or not summary.exists() else report["status"],
        checkpointed=total,
        gaps=gaps,
        interruption_events=len(list(root.glob("event-*"))),
        orphan_parts=len(list(root.glob("*.part"))),
    )


def ingest(src, root, identity, live=False):
    root.mkdir(parents=True, exist_ok=True)
    # Serialize writers on Windows. The OS releases this lock even after a crash.
    with (root / ".writer.lock").open("a+b") as lock:
        lock.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return _ingest(src, root, identity, live)


def _ingest(src, root, identity, live):
    publish(root / "identity.json", encoded(identity))
    spans = boundaries(root)
    # Revalidate every prior batch against the verified source at its actual
    # boundary. A short last batch is sealed, never extended on restart.
    previous_end = max(spans.values(), default=0)
    local = ipaddress.IPv4Address(identity["local"]).packed
    pending = []
    chunks = []
    gaps = []
    number = 0
    size = 0
    source_bytes = 0
    last = time.monotonic()

    def flush():
        nonlocal last, size
        if pending:
            chunks.append(commit(root, head, pending, spans))
            pending.clear()
            last = time.monotonic()
            size = 0

    try:
        head, scale = header(src)
        source_bytes = len(head)
        while True:
            try:
                item = block(src)
            except (ValueError, OSError) as e:
                gaps.append(
                    dict(
                        after_frame=number,
                        reason=str(e) if isinstance(e, ValueError) else "read interrupted",
                        lost_count=None,
                    )
                )
                break
            if not item:
                break
            kind, raw = item
            source_bytes += len(raw)
            if kind == 5:
                continue  # statistics, never evidence of zero loss
            if kind != 6:
                gaps.append(dict(after_frame=number, reason="unsupported block", lost_count=None))
                break
            number += 1
            try:
                entry = record(raw, number, scale, local)
            except ValueError as e:
                flush()
                gaps.append(dict(frame=number, reason=str(e), lost_count=1))
                continue
            if number in spans and pending:
                flush()
            pending.append((raw, entry))
            size += len(raw)
            existing_end = spans.get(pending[0][1]["frame"])
            if existing_end is not None:
                if number == existing_end:
                    flush()
            elif size >= MAX or len(pending) >= 256 or (live and time.monotonic() - last >= 1):
                flush()
        if number < previous_end:
            # A shorter interrupted retry must never republish a committed prefix.
            event(root, status="interrupted", records_seen=number, prior_end=previous_end)
            return dict(
                status="partial",
                records_seen=number,
                persisted=sum(x["count"] for x in chunks),
                gaps=gaps or [dict(reason="retry shorter than prior range")],
            )
        flush()
        return _finish_ingest(root, chunks, gaps, number, source_bytes, live)
    except BaseException as exc:
        try:
            event(
                root,
                status="interrupted",
                after_committed=sum(x["count"] for x in chunks),
                error=type(exc).__name__,
                uncommitted=len(pending),
            )
        except OSError:
            pass
        raise


def _finish_ingest(root, chunks, gaps, number, source_bytes, live):
    if not chunks:
        gaps.append(dict(reason="no packets"))
    out: dict = dict(
        status="partial" if gaps or live else "source_replayed",
        scope="one segment only; match completeness unknown",
        records_seen=number,
        persisted=sum(x["count"] for x in chunks),
        chunks=len(chunks),
        gaps=gaps,
        checkpoint_digest=digest(encoded(chunks)),
    )
    if live:
        out["source_bytes"] = source_bytes
    failed = [x["first"] for x in chunks if "faults" in x]
    if failed:
        out.update(status="partial", degraded_chunk_starts=failed)
    else:
        finalize(root, out)
    return out
