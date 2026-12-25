"""Apply the current decoder to authenticated watch records on this installation."""

import re

from mhur_collector.framing import require
from mhur_collector.occurrence import completion


def decode(record):
    require(record["version"] == 1, "unsupported result")
    for field in ("pid", "started", "socket", "since", "bits", "at", "channel"):
        require(type(record[field]) is int and 0 <= record[field] < 2**63, "invalid metadata")
    require(record["pid"] > 0 and 0 < record["started"] <= record["socket"], "bad epoch")
    require(re.fullmatch("[a-f0-9]{64}", record["stream"]), "bad observation key")
    parts = []
    cursor = 0
    previous = (0, 0)
    require(2 <= len(record["parts"]) <= 16, "bad assembly")
    for ns, a, b, seq, width in record["parts"]:
        require(all(type(v) is int for v in (ns, a, b, seq, width)), "invalid proof")
        require(0 < record["since"] <= a < ns <= b < 2**63 and b - a <= 8_000_000_000, "bad span")
        require((record["socket"] - 116_444_736_000_000_000) * 100 <= record["since"], "socket age")
        require(0 <= seq < 1024 and 0 < width < 8192, "invalid fragment")
        if parts:
            require((a, b) == previous or a >= previous[1], "overlapping ownership epochs")
            require(parts[-1][0] <= ns <= parts[0][0] + 8_000_000_000, "expired fragment")
            require(seq == (parts[-1][2] + 1) % 1024, "sequence gap")
        parts.append((ns, ns / 1e9, seq, width, cursor))
        previous = a, b
        cursor += width
    require(cursor == record["bits"] and record["at"] == parts[-1][0], "inconsistent completion")
    require(len(record["data"]) == 2 * ((cursor + 7) // 8), "wrong result size")
    x = int.from_bytes(bytes.fromhex(record["data"]), "little")
    require(x.bit_length() <= cursor, "bad result padding")
    issues = []
    match = completion(parts, x, cursor, issues=issues)
    if match:
        match.update(stream=record["stream"], at=record["at"])
    return match, sorted(set(issues))


def apply(home, queue, profile):
    import json
    from mhur_collector import diagnostics
    from mhur_collector import history

    root = home.parent / "mhur-diagnostics"
    if not root.exists() and not root.is_symlink() and not root.is_junction():
        return dict(results=[], parser=2)
    cache = diagnostics.Cache(root, queue.owner)
    results = []
    for path in sorted(cache.root.glob("*-*.json")):
        record = json.loads(cache.read(path))
        if record["profile"] != profile:
            continue
        try:
            match, issues = decode(record)
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            # Earlier writers admitted malformed spans. Only expose fixed
            # decoder classifications, never exception text from input parsing.
            reason = str(exc)
            if reason not in {
                "unsupported result",
                "invalid metadata",
                "bad epoch",
                "bad observation key",
                "bad assembly",
                "invalid proof",
                "bad span",
                "socket age",
                "invalid fragment",
                "overlapping ownership epochs",
                "expired fragment",
                "sequence gap",
                "inconsistent completion",
                "wrong result size",
                "bad result padding",
            }:
                reason = "invalid result structure"
            match, issues = None, [reason]
        item = dict(status="abstained", issues=issues)
        if match:
            game = history.save(queue.db, profile, match, "watch")
            item.update(status="completed", id=game, values=match["values"], cards=match["cards"])
        results.append(item)
    return dict(results=results, parser=2)
