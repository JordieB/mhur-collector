"""Offline personal result locator. Use only with trusted closed game ownership logs."""

import base64, collections, hashlib, json
from mhur_collector import owned as o
from mhur_collector import retention as r
from mhur_collector.framing import require, u, signed, at, tables
from mhur_collector import collector as old
from mhur_collector.personal_v2 import total, RATING_AUX


def messages(packets, pending, note=None):
    for frame, t, payload in packets:
        word = int.from_bytes(payload, "little")
        try:
            records = old.decode(word)
        except ValueError:
            if note:
                note("malformed")
            pending.clear()
            continue
        for rec in records:
            if rec.tag != 409 or rec.flags != 4 or not rec.sequenced:
                continue
            prev = pending.pop(rec.channel, None)
            if not rec.body_bits or (prev and note and frame < prev[0][-1][0]):
                if note:
                    note("invalid_fragment")
                continue
            if note and prev:
                _, _, seq, width, _ = prev[0][-1]
                start = rec.start + rec.header_bits
                if seq == rec.sequence:
                    if width == rec.body_bits and u(prev[1], prev[2] - width, width) == u(
                        word, start, width
                    ):
                        pending[rec.channel] = prev
                    else:
                        note("conflicting_fragment")
                    continue
                if rec.part == 1:
                    note("unfinished")
            if rec.part == 1:
                parts, x, n = [], 0, 0
            elif (
                prev
                and rec.part in (0, 2)
                and (prev[0][-1][2] + 1) % 1024 == rec.sequence
                and len(prev[0]) < 16
            ):
                parts, x, n = prev
            else:
                if note:
                    note("missing_fragment")
                continue
            start = rec.start + rec.header_bits
            parts.append((frame, t, rec.sequence, rec.body_bits, start))
            x |= u(word, start, rec.body_bits) << n
            n += rec.body_bits
            if rec.part != 2:
                pending[rec.channel] = (parts, x, n)
                continue
            yield rec.channel, parts, x, n


def pairs(parts, x, n):
    rows = list(tables(x, n))
    for p, w, rank in rows:
        for q, width, rating in rows:
            if w == 128 and width == 96 and q >= p + 128 * len(rank) + 80:
                yield parts, x, n, p, rank, q, rating


def candidates(packets):
    for _, parts, x, n in messages(packets, {}):
        yield from pairs(parts, x, n)


def locate(entries, scope, observe=None):
    groups = collections.defaultdict(list)
    digest = hashlib.sha256()
    count = 0
    epoch = 0
    for row in entries:
        epoch += row.get("truncated_before", 0)
        data = base64.b64decode(row["ethernet"], validate=True)
        info = scope.flow(row["ns"], data)
        require(info is not None, "unowned row")
        key, inbound, end = info
        require(
            row["direction"] == ("in" if inbound else "out")
            and len(data) == row["wire"] == row["captured"],
            "inconsistent record",
        )
        # Preserve the historical normalized stream digest. The checkpoint
        # separately hashes the exact serialized row, including explicit zeros.
        if row.get("truncated_before") == 0:
            row = {k: v for k, v in row.items() if k != "truncated_before"}
        digest.update(r.encoded(row))
        count += 1
        if inbound:
            if observe:
                observe(key, epoch, row["ns"], data[42:end])
            groups[key, epoch].append((row["raw_frame"], row["ns"], data[42:end]))
    hits = []
    for (key, _), rows in groups.items():
        for args in candidates((i, t / 1e9, p) for i, t, p in rows):
            parts = args[0]
            hits.append(
                (key, len(rows), args, [t for i, t, _ in rows if i in {p[0] for p in parts}])
            )
    return hits, dict(owned=count, truncated=epoch, gap=None, stream_sha256=digest.hexdigest())


def extract(parts, x, n, p, rank, q, rating):
    tail = p + 128 * len(rank)
    require(tail + 64 <= q - 16 and q + 96 * len(rating) <= n, "short tables")
    a = {k: v for k, v, _ in rank}
    b = {k: v for k, v, _ in rating}
    require(len(a) == len(rank) and len(b) == len(rating), "duplicate categories")
    require(
        {1, 2} <= a.keys()
        and len({5, 6, 7, 8, 9, 10} & a.keys()) >= 3
        and 1 in b
        and len(b.keys() & old.LABELS.keys()) >= 4,
        "insufficient personal table anchors",
    )
    require(a[1] == b[1] and a[1] >= 0, "inconsistent personal rows")
    require(a[2] >= 0 and (5 not in b or a[2] == b[5]), "inconsistent KO evidence")
    delta = signed(x, tail + 32)
    balanced = delta == sum(row[2] for row in rank)
    values = dict.fromkeys(old.FIELDS)
    source = {}
    reasons = {}
    if balanced and 1 <= a.get(5, -1) <= 24:
        values["place"] = a[5]
        source["place"] = dict(table="ranked", key=5, **at(parts, p + 128 * list(a).index(5) + 32))
    else:
        reasons["place"] = "unchecked ranked sum or missing/invalid place"
    cost = set(a) & {104, 105}
    failures = []
    failure_codes = []
    if not balanced:
        failures.append("ranked row sum mismatch")
        failure_codes.append("ranked_sum_mismatch")
    if not cost:
        failures.append("missing entry cost")
        failure_codes.append("missing_entry_cost")
    if len(cost) > 1:
        failures.append("conflicting entry costs")
        failure_codes.append("conflicting_entry_costs")
    if 105 in cost:
        if a[105] != 1:
            failures.append("105 invalid unit")
            failure_codes.append("invalid_entry_unit")
        if any(key == 105 and points >= 0 for key, _, points in rank):
            failures.append("105 nonnegative points")
            failure_codes.append("nonnegative_entry_cost")
    for key in sorted(a.keys() - {1, 2, 5, 6, 7, 8, 9, 10, 104, 105}):
        failures.append(f"unknown ranked key {key}")
        failure_codes.append("unknown_ranked_key")
    if not failures:
        values["ranked_points_delta"] = delta
        source["ranked_points_delta"] = dict(
            method="stored, checked against ranked row sum", **at(parts, tail + 32)
        )
    else:
        reasons["ranked_points_delta"] = ", ".join(failures)
    fee = [row for row in rank if row[0] in (104, 105)]
    unknown_negative = any(
        key not in {1, 2, 5, 6, 7, 8, 9, 10, 104, 105} and points < 0 for key, _, points in rank
    )
    independent_fee = len(fee) == 1 and fee[0][1] == 1 and fee[0][2] < 0 and not unknown_negative
    rank_basis = (
        "ranked_points_delta"
        if values["ranked_points_delta"] is not None
        else "ranked_entry_cost"
        if independent_fee
        else "unknown"
    )
    for k, label in old.LABELS.items():
        if k not in b:
            reasons[label] = f"Rating key {k} absent. No count inferred."
    for i, (k, v, points) in enumerate(rating):
        if k not in old.LABELS:
            continue
        label = old.LABELS[k]
        if not v.is_integer() or v < 0 or points < 0:
            reasons[label] = "invalid personal metric or score"
            continue
        values[label] = int(v)
        source[label] = dict(table="rating", key=k, **at(parts, q + 96 * i + 32))
    try:
        unexpected = sorted(b.keys() - old.LABELS.keys() - RATING_AUX)
        require(not unexpected, f"unverified Rating keys {unexpected}")
        require(
            not any(old.LABELS[k] in reasons for k in b if k in old.LABELS), "invalid Rating row"
        )
        require(5 in b or a[2] == 0, "missing Rating KO evidence")
        values["Rating"], source["Rating"] = total(x, n, q, rating)
    except ValueError as exc:
        reasons["Rating"] = str(exc)
    return dict(
        entry_cost_present=len(cost) == 1,
        rank_sum_checked=balanced,
        rank_basis=rank_basis,
        rank_failures=sorted(set(failure_codes)) if failures else [],
        values=values,
        source=source,
        reasons=reasons,
        frames=[part[0] for part in parts],
        sequences=[part[2] for part in parts],
        ranked_first_bit=p,
        rating_first_bit=q,
        span_ms=round((parts[-1][1] - parts[0][1]) * 1000, 3),
    )


def decide(hits):
    try:
        require(len(hits) == 1, "ambiguous candidates" if hits else "no complete paired candidate")
        key, count, args, times = hits[0]
        out = extract(*args)
        out.update(
            status="partial" if out["reasons"] else "candidate",
            local_port=key[0],
            remote_port=key[-1],
            inbound=count,
            ns=times,
        )
        return out
    except ValueError as exc:
        return dict(
            status="abstain",
            values=dict.fromkeys(old.FIELDS),
            reasons=dict.fromkeys(old.FIELDS, str(exc)),
        )


def report(hits, stats, scope):
    # Never choose a winner between multiple results. Distinct sockets
    # can be reviewed separately, repeated hits on one socket stay ambiguous.
    out = dict(
        stats,
        candidates=len(hits),
        ownership_gaps=scope.gaps,
        coverage_ns=[scope.times[0], scope.times[-1]],
        completeness="unknown",
        result=decide(hits),
    )
    if len(hits) > 1:
        buckets = collections.defaultdict(list)
        for hit in hits:
            buckets[hit[0][:3]].append(hit)
        out["separate_sockets"] = [decide(batch) for batch in buckets.values()]
    return out


def continuity(root, proof, stats):
    """A summary can veto recovery. It cannot certify an unmarked interruption."""
    require(proof["valid"], "inconsistent journal format")
    summary = proof["summary"]
    if summary is None:
        require(not proof["unmarked"], "missing projection summary and barrier evidence")
        stats["gap"] = "missing projection summary"
        return
    require(
        summary["status"] == "partial"
        and summary["scope"] == "owned UDP projection only"
        and summary["records_seen"] == stats["owned"]
        and isinstance(summary["gaps"], list),
        "invalid projection summary",
    )
    total = 0
    for gap in summary["gaps"]:
        if gap["reason"] == "truncated raw records":
            require(
                not total
                and gap.get("barriers") is True
                and type(gap["count"]) is int
                and gap["count"] > 0
                and set(gap) == {"reason", "barriers", "count"},
                "unlocated truncation",
            )
            total = gap["count"]
        else:
            require(
                gap in ({"reason": "partial block"}, {"reason": "partial block header"})
                and stats["gap"] is None,
                "unknown gap evidence",
            )
            stats["gap"] = gap["reason"]
    require(total >= stats["truncated"], "inconsistent truncation count")
    if proof["unmarked"] or total != stats["truncated"]:
        # A completed older clean projection also wrote an independent end event.
        # A sparse legacy truncation without positions cannot prove continuity.
        require(not proof["unmarked"] or total == 0, "unmarked checkpoint with gaps")
        events = [json.loads(p.read_bytes()) for p in root.glob("event-*.json")]
        matching = [
            e
            for e in events
            if e.get("status") == "projection only, completeness unknown"
            and e.get("owned") == stats["owned"]
        ]
        require(
            matching
            and all(e["truncated"] == total and e["gap"] == stats["gap"] for e in matching),
            "uncorroborated projection summary",
        )
    stats["truncated"] = total


def run(source, side, project=None, observe=None):
    side_sha = o.sha(side)
    scope = o.Scope.read(side)
    if source.is_dir():
        require(project is None, "project requires raw file")
        proof = {}
        try:
            hits, stats = locate(o.journal(source, scope, proof), scope, observe)
            continuity(source, proof, stats)
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            hits = []
            reason = str(exc) if type(exc) is ValueError else "invalid journal provenance"
            stats = dict(
                owned=None, truncated=None, gap=reason + ", reproject to a fresh directory"
            )
    else:
        raw_sha = o.sha(source)
        if project:
            o.store(source, scope, project)
        counts = o.counters()
        with source.open("rb") as src:
            head, scale = r.header(src)
            hits, stats = locate(
                (entry for _, entry in o.blocks(src, scale, scope, counts)), scope, observe
            )
        require(o.sha(source) == raw_sha, "source changed")
        stats.update(counts, raw_sha256=raw_sha)
    require(o.sha(side) == side_sha, "ownership log changed")
    stats.update(ownership_sha256=side_sha)
    return report(hits, stats, scope)
