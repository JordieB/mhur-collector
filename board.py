"""Read local contributions using only independently bounded message structures."""

from hashlib import sha256

from framing import require, u


def contributor(x, n, p, q, z):
    start = q - 32 - 217 * 8
    require(start > p > z and q <= n and u(x, start, 16) == 8, "roster")
    slots = {}
    for i in range(8):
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
        len(profiles) == 8
        and {token for _, token in profiles} == slots.keys()
        and profiles[0][0] == 75
        and u(x, 58, 16) == 8,
        "profile equality",
    )
    found = []
    for i, (pos, token) in enumerate(profiles):
        tail = pos + 216
        for _ in range(2):
            length = u(x, tail, 32)
            tail += 32 + 8 * length
            require(0 < length <= 256 and tail <= n and not u(x, tail - 8, 8), "profile span")
        length = u(x, tail + 305, 32)
        boundary = tail + 337 + 8 * length
        require(boundary + 57 <= n, "profile bounds")
        if length == 33 and boundary == z:
            require(u(x, p - 16, 16) and u(x, q - 16, 16), "empty personal tables")
            found.append(token)
        else:
            require(
                not length and not u(x, boundary, 32) and not u(x, boundary + 41, 16),
                "unexpected profile",
            )
            if i < 7:
                require(profiles[i + 1][0] == tail + 701, "profile spacing")
    require(len(found) == 1, "unlinked profile")
    return sha256(found[0].to_bytes(19, "little")).hexdigest(), slots[found[0]]
