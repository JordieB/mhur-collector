"""UDP projection from a trusted local MHUR ownership log. No game decoding."""

import bisect, datetime as dt, hashlib, ipaddress, json, struct
from mhur_collector import retention as r
from mhur_collector.retention import check


def sha(path):
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


class Scope:
    def __init__(self):
        self.times = []
        self.ports = []
        self.gaps = []
        self.identity = None

    def add(self, row):
        stamp = dt.datetime.fromisoformat(row["utc"])
        check(stamp.utcoffset() == dt.timedelta(0), "UTC required")
        ns = int(stamp.timestamp()) * 10**9 + stamp.microsecond * 1000
        ident = (row["pid"], int(row["started"]), row["local"])
        check(ident[0] > 0 and ident[1] > 0 and self.identity in (None, ident), "identity changed")
        self.identity = ident
        self.local = ipaddress.IPv4Address(ident[2]).packed
        ports = dict(row["udp"])
        # Windows FILETIME counts 100 ns ticks since 1601. Subtract the Unix epoch offset.
        check(
            len(ports) == len(row["udp"])
            and all(
                0 < p <= 65535 and c >= ident[1] and (c - 116_444_736_000_000_000) * 100 <= ns
                for p, c in ports.items()
            ),
            "invalid or shared port",
        )
        prev = {}
        if self.times:
            check(ns > self.times[-1], "nonmonotonic ownership")
            if ns - self.times[-1] > 8_000_000_000:
                self.gaps.append([self.times[-1], ns])
            else:
                prev = self.ports[-1]
        self.times.append(ns)
        self.ports.append(
            {p: (c, prev[p][1] if p in prev and prev[p][0] == c else ns) for p, c in ports.items()}
        )

    @classmethod
    def read(cls, path):
        obj = cls()
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            obj.add(json.loads(line))
        check(len(obj.times) >= 2, "need adjacent game ownership samples")
        return obj

    def flow(self, ns, f):
        j = bisect.bisect_left(self.times, ns)
        if not 0 < j < len(self.times) or len(f) < 42 or f[12:15] != b"\x08\x00\x45" or f[23] != 17:
            return
        src, dst = f[26:30], f[30:34]
        if (src == self.local) == (dst == self.local) or int.from_bytes(f[20:22], "big") & 0x3FFF:
            return
        a, b, size = struct.unpack_from(">HHH", f, 34)
        port, peer, other = (b, src, a) if dst == self.local else (a, dst, b)
        token = self.ports[j].get(port)
        if not token or token != self.ports[j - 1].get(port):
            return
        check(
            size >= 8 and 20 + size == int.from_bytes(f[16:18], "big") and len(f) >= 34 + size,
            "bad UDP lengths",
        )
        return (port, *token, bytes(peer), other), dst == self.local, 34 + size


def blocks(src, scale, scope, stats, advance=None):
    skipped = 0
    while True:
        pos = src.tell()
        try:
            pair = r.block(src)
        except ValueError as e:
            if advance and str(e).startswith("partial"):
                # A completed write can precede the terminal signal.
                if not advance():
                    advance = None
                src.seek(pos)
                continue
            stats["gap"] = str(e)
            return
        if not pair:
            if advance:
                if advance():
                    continue
                advance = None
                continue
            return
        kind, data = pair
        if kind == 5:
            continue
        check(kind == 6 and len(data) >= 32, "unsupported pcapng structure")
        idx, hi, lo, n, wire = struct.unpack_from("<5I", data, 8)
        check(idx == 0 and n <= len(data) - 32, "bad EPB")
        ns = ((hi << 32) + lo) * (10**9 // scale)
        while advance and ns > scope.times[-1] and advance():
            pass
        stats["frames"] += 1
        if n != wire:
            stats["truncated"] += 1
            skipped += 1
            continue
        info = scope.flow(ns, memoryview(data)[28 : 28 + n])
        if info:
            stats["owned"] += 1
            entry = r.record(data, stats["owned"], scale, scope.local)
            entry["raw_frame"] = stats["frames"]
            if skipped:
                # Missing headers may prevent flow attribution. Fence all flows.
                entry["truncated_before"] = skipped
                skipped = 0
            yield data, entry


def counters():
    return dict(frames=0, owned=0, truncated=0, gap=None)


def store(raw, scope, root, advance=None):
    root.mkdir(parents=True, exist_ok=True)
    spans = r.boundaries(root)
    path = root / "identity.json"
    identity = dict(game=scope.identity, raw=raw.name, first=scope.times[0])
    # Never certify legacy rows by restarting an existing projection.
    if not path.exists():
        check(not spans, "missing projection identity, use a fresh directory")
        identity["continuity"] = "truncated_before_v2"
    else:
        version = json.loads(path.read_bytes()).get("continuity")
        check(version in (None, "truncated_before_v1", "truncated_before_v2"), "unknown projection")
        if version:
            identity["continuity"] = version
    r.publish(path, r.encoded(identity))
    stats = counters()
    rows = []
    with raw.open("rb") as src:
        head, scale = r.header(src)
        for pair in blocks(src, scale, scope, stats, advance):
            if identity.get("continuity") == "truncated_before_v2":
                # The checkpoint hashes every count, including evidence of zero.
                pair[1].setdefault("truncated_before", 0)
            rows.append(pair)
            first = rows[0][1]["frame"]
            if pair[1]["frame"] == spans.get(first, first + 255):
                r.commit(root, head, rows, spans)
                rows = []
        check((stats["owned"] or 0) >= max(spans.values(), default=0), "shorter than checkpoints")
        if rows:
            r.commit(root, head, rows, spans)
    checkpoints = [json.loads(p.read_bytes()) for p in sorted(root.glob("*.checkpoint"))]
    gaps: list[dict] = [dict(reason=stats["gap"])] if stats["gap"] else []
    if stats["truncated"]:
        gaps.append(dict(reason="truncated raw records", count=stats["truncated"], barriers=True))
    if not checkpoints:
        gaps.append(dict(reason="no verified packets"))
    r.finalize(
        root,
        dict(
            status="partial",
            scope="owned UDP projection only",
            records_seen=stats["owned"],
            persisted=sum(c["count"] for c in checkpoints),
            checkpoint_digest=r.digest(r.encoded(checkpoints)),
            gaps=gaps,
        ),
    )
    r.event(
        root, status="projection only, completeness unknown", **stats, ownership_gaps=scope.gaps
    )
    return stats


def journal(root, scope, proof=None):
    ident = json.loads((root / "identity.json").read_bytes())
    check(
        tuple(ident["game"]) == scope.identity and ident["first"] == scope.times[0],
        "wrong ownership log",
    )
    if proof is None:
        proof = {}
    version = ident.get("continuity")
    dense = version == "truncated_before_v2"
    proof.update(
        valid=version in (None, "truncated_before_v1", "truncated_before_v2"),
        unmarked=False,
        summary=None,
    )
    prev = num = 0
    checkpoints = []
    for path in sorted(root.glob("*.checkpoint")):
        cp = json.loads(path.read_bytes())
        checkpoints.append(cp)
        data = path.with_suffix(".jsonl").read_bytes()
        check(
            r.digest(data) == cp["jsonl"] and cp["first"] == num + 1, "journal gap or hash mismatch"
        )
        marked = False
        for line in data.splitlines():
            entry = json.loads(line)
            num += 1
            check(entry["frame"] == num and entry["raw_frame"] > prev, "journal order")
            if "truncated_before" in entry:
                n = entry["truncated_before"]
                check(type(n) is int and 0 <= n < entry["raw_frame"] - prev, "invalid barrier")
                if n == 0 and not dense:
                    proof["valid"] = False
                marked = True
            elif dense:
                proof["valid"] = False
            prev = entry["raw_frame"]
            yield entry
        if not marked:
            proof["unmarked"] = True
        check(cp["last"] == num and num + 1 - cp["first"] == cp["count"], "checkpoint count")
    check(num > 0, "no journal rows")
    if (root / "summary.json").exists():
        summary = json.loads((root / "summary.json").read_bytes())
        proof["summary"] = summary
        check(
            summary["checkpoint_digest"] == r.digest(r.encoded(checkpoints))
            and summary["persisted"] == num,
            "incomplete journal, retry projection",
        )
