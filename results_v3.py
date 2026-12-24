"""Offline personal result locator. Use only with trusted closed game ownership logs."""

import base64, collections, hashlib, json
import owned as o
import retention as r
from framing import require, u, signed, at, tables
import collector as old
from personal_v2 import total, RATING_AUX


def candidates(packets):
    pending = {}
    for frame, t, payload in packets:
        word = int.from_bytes(payload, "little")
        try:
            records = old.decode(word)
        except ValueError:
            pending.clear()
            continue
        for rec in records:
            if rec.tag != 409 or rec.flags != 4 or not rec.sequenced:
                continue
            prev = pending.pop(rec.channel, None)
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
                continue
            start = rec.start + rec.header_bits
            parts.append((frame, t, rec.sequence, rec.body_bits, start))
            x |= u(word, start, rec.body_bits) << n
            n += rec.body_bits
            if rec.part != 2:
                pending[rec.channel] = (parts, x, n)
                continue
            rows = list(tables(x, n))
            for p, w, rank in rows:
                for q, width, rating in rows:
                    if w == 128 and width == 96 and q >= p + 128 * len(rank) + 80:
                        yield parts, x, n, p, rank, q, rating


def locate(entries, scope):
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
            groups[key, epoch].append((row["raw_frame"], row["ns"], data[42:end]))
    hits = []
    for (key, _), rows in groups.items():
        for args in candidates((i, t / 1e9, p) for i, t, p in rows):
            parts = args[0]
            hits.append(
                (key, len(rows), args, [t for i, t, _ in rows if i in {p[0] for p in parts}])
            )
    return hits, dict(owned=count, truncated=epoch, gap=None, stream_sha256=digest.hexdigest())
