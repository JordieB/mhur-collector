"""Read local contributions using only independently bounded message structures."""

from hashlib import sha256

from framing import require, u
from leaderboard import locate


def contributor(x, n, p, q, z):
    require(n >= 75 and q <= n, "short profile header")
    count = u(x, 58, 16)
    require(1 <= count <= 24, "profile count")
    start = q - 32 - 217 * count
    require(start > p > z and q <= n and u(x, start, 16) == count, "roster")
    slots = {}
    for i in range(count):
        pos = start + 16 + 217 * i
        require(not u(x, pos, 1) and u(x, pos + 1, 32) == 19, "slot")
        require(not u(x, pos + 177, 40), "slot trailer")
        token = u(x, pos + 33, 152)
        require(token and token not in slots, "missing or ambiguous slot")
        slots[token] = i

    profiles = []
    for pos in range(1, n - 215):
        if u(x, pos - 1, 33) != 38 or u(x, pos + 176, 40):
            continue
        token = u(x, pos + 32, 152)
        if token in slots and pos != start + 17 + 217 * slots[token]:
            profiles.append((pos, token))
    require(
        len(profiles) == count
        and {token for _, token in profiles} == slots.keys()
        and profiles[0][0] == 75,
        "profile equality",
    )
    found = []
    for i, (pos, token) in enumerate(profiles):
        if found:
            rating_end = q + 96 * u(x, q - 16, 16)
            require(pos - 1 >= rating_end + 32, "overlapping profile")
        else:
            require(pos + 216 <= z, "overlapping board")
        tail = pos + 216
        for _ in range(2):
            length = u(x, tail, 32)
            tail += 32 + 8 * length
            require(
                0 < length <= 256 and tail <= (n if found else z) and not u(x, tail - 8, 8),
                "profile span",
            )
        require(tail + 337 <= (n if found else z), "short profile")
        length = u(x, tail + 305, 32)
        boundary = tail + 337 + 8 * length
        require(boundary + 57 <= n, "profile bounds")
        if length == 33 and boundary == z:
            require(u(x, p - 16, 16) and u(x, q - 16, 16), "empty personal tables")
            found.append(token)
        else:
            require(
                boundary + 57 <= (n if found else z)
                and not length
                and not u(x, boundary, 32)
                and not u(x, boundary + 41, 16),
                "unexpected profile",
            )
            if i + 1 < count:
                require(profiles[i + 1][0] == tail + 701, "profile spacing")
    require(len(found) == 1, "unlinked profile")
    return sha256(found[0].to_bytes(19, "little")).hexdigest(), slots[found[0]]


UNKNOWN = ("unknown", None)


def evaluate(parts, x, n, p, rank, q, rating, issues=None):
    unknown = [UNKNOWN] * 4
    size = 185 + 224 * 8
    start = p - size
    try:
        link, slot = contributor(x, n, p, q, start)
    except ValueError as exc:
        if issues is not None:
            issues.append(str(exc))
        return None, unknown, False
    try:
        offset, rows = locate(u(x, start, size), size, u(x, 58, 16), len(rank))
        require(offset == 0 and len(rows) == 8, "unsupported board")
    except ValueError as exc:
        if issues is not None:
            issues.append(str(exc))
        return link, unknown, False
    personal = {key: value for key, value, _ in rating}
    # A missing rating metric must not hide a contradicting ranked row.
    # Use this only to check the award. Never impute a missing personal field.
    ranked = {key: value for key, value, _ in rank}
    for metric, key in ((1, 1), (5, 2)):
        if key in ranked:
            personal.setdefault(metric, ranked[key])
    outcomes = []
    for index, (ref, score) in enumerate(rows[-1]):
        # Zero and a repeated score with a different reference lack presence proof.
        previous, prior_score = rows[-2][index]
        metric = personal.get((1, 5)[index]) if index < 2 else None
        if (
            not score
            or score > 0x7FFFFFFF
            or (score == prior_score and ref != previous)
            or (metric is not None and (score < metric or (ref == slot and score != metric)))
        ):
            if issues is not None:
                reason = (
                    "zero"
                    if not score
                    else "range"
                    if score > 0x7FFFFFFF
                    else "repeat"
                    if score == prior_score and ref != previous
                    else "personal disagreement"
                )
                issues.append(f"last card {index}: {reason}")
            outcomes.append(UNKNOWN)
        elif ref == slot:
            outcomes.append(("own", score))
        else:
            outcomes.append(("other", None))
    return link, outcomes, True
