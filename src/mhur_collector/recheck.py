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


def selected(root, owner, profile, *, maintain=True):
    import json
    from mhur_collector import diagnostics

    if not root.exists() and not root.is_symlink() and not root.is_junction():
        return
    cache = diagnostics.Cache(root, owner, maintain=maintain)
    for path in sorted(cache.root.iterdir()):
        if path.name == "health.json":
            diagnostics.validate_status(path)
            continue
        if path.name == "health.part":
            diagnostics.ordinary(path)
            continue
        require(re.fullmatch(r"[0-9]{1,12}-[a-f0-9]{64}\.json", path.name), "unexpected input")
        blob = cache.read(path)
        if maintain and cache.expired(path):
            path.unlink()
            diagnostics.warn("Expired diagnostic removed.", "Expired diagnostic removed.")
            continue
        record = json.loads(blob)
        if record["profile"] == profile:
            yield cache, path, blob, record


def clear(root, owner, profile):
    # Validate every record before deleting the selected profile's sealed inputs.
    records = list(selected(root, owner, profile, maintain=False))
    for cache, path, blob, _ in records:
        require(cache.read(path) == blob, "changed observation")
        path.unlink()
    return len(records)


def observations(root, owner, profile):
    # A retry can seal the same observation with a different prediction or timestamp.
    # Keep every difference in the input, including fragment timing and proof.
    from mhur_collector.retention import encoded
    from mhur_collector.outbox import warn

    seen = set()
    for cache, path, _, record in selected(root, owner, profile):
        if cache.expired(path):
            cache.read(path)
            path.unlink()
            warn("Expired diagnostic removed.", "Expired diagnostic removed.")
            continue
        proof = encoded({k: v for k, v in record.items() if k != "prediction"})
        if proof not in seen:
            seen.add(proof)
            yield record


def apply(root, queue, profile):
    from mhur_collector import history, watchlog

    activity = watchlog.current.get()

    results = []
    for record in observations(root, queue.owner, profile):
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
        item: dict = dict(status="abstained", issues=issues)
        if match:
            if activity:
                activity.parsed += 1
                activity.stage = "persistence"
            game = history.save(queue.db, profile, match, "watch")
            if activity:
                activity.committed += 1
                activity.stage = "processing"
            item.update(
                history.rank_evidence(match["values"]["ranked_points_delta"], match["rank_basis"])
            )
            item["rank_failures"] = match["rank_failures"]
            item.update(status="completed", id=game, values=match["values"], cards=match["cards"])
        results.append(item)
    return dict(results=results, parser=2)
