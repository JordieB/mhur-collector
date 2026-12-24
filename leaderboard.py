"""Experimental caller-confirmed leaderboard model. No automatic card export."""

from dataclasses import dataclass
from typing import Optional


def require(condition, message):
    if not condition:
        raise ValueError(message)


def put(word, offset, width, value):
    require(offset >= 0 and width > 0 and 0 <= value < 1 << width, "invalid field")
    mask = ((1 << width) - 1) << offset
    return (word & ~mask) | (value << offset)


def get(word, offset, width, size):
    require(0 <= offset and width > 0 and offset + width <= size, "short input")
    return (word >> offset) & ((1 << width) - 1)


CATEGORIES = (1, 2, 5, 6)
LABELS = ("damage", "kos", "recovered", "rescued")


def encode(rows, shift, following_count):
    require(0 <= shift <= 7 and 2 <= len(rows) <= 32, "invalid fixture")
    word = put(0, shift, 16, len(rows))
    for i, row in enumerate(rows):
        require(len(row) == 4, "invalid fixture row")
        start = shift + 16 + 224 * i
        word = put(word, start, 16, 4)
        for j, (slot, value) in enumerate(row):
            word = put(word, start + 16 + 40 * j, 8, slot)
            word = put(word, start + 24 + 40 * j, 32, value)
        word = put(word, start + 176, 32, i)
    end = shift + 16 + 224 * len(rows)
    word = put(word, end, 16, 4)
    for j, category in enumerate(CATEGORIES):
        word = put(word, end + 16 + 32 * j, 32, category)
    # Synthetic following table marker makes the boundary explicit.
    word = put(word, end + 153, 16, following_count)
    return word, end + 169


def fragments(word, size, split):
    # Synthetic packet payloads with deliberately unaligned body offsets.
    bounds = (0, 511, split, size)
    require(0 < bounds[1] < bounds[2] < size, "invalid split")
    parts = []
    for i, offset in enumerate((125, 114, 114)):
        length = bounds[i + 1] - bounds[i]
        body = (word >> bounds[i]) & ((1 << length) - 1)
        payload = body << offset
        parts.append(((1023 + i) % 1024, (1, 0, 2)[i], payload, offset, length, offset + length))
    return parts


def reassemble(parts):
    require(len(parts) >= 2, "missing fragments")
    word = size = 0
    for i, (sequence, kind, payload, offset, length, payload_size) in enumerate(parts):
        require(kind == (1 if i == 0 else 2 if i == len(parts) - 1 else 0), "fragment order")
        if i:
            require(sequence == (parts[i - 1][0] + 1) % 1024, "sequence gap")
        word |= get(payload, offset, length, payload_size) << size
        size += length
    return word, size


def locate(word, size, slots, following_count):
    require(1 <= slots <= 256, "invalid roster size")
    found = []
    for start in range(max(0, size - 16 + 1)):
        count = get(word, start, 16, size)
        if not 2 <= count <= 32:
            continue
        end = start + 16 + 224 * count
        if end + 169 > size:
            continue
        if get(word, end, 16, size) != 4:
            continue
        if tuple(get(word, end + 16 + 32 * j, 32, size) for j in range(4)) != CATEGORIES:
            continue
        if get(word, end + 153, 16, size) != following_count:
            continue
        rows = []
        for i in range(count):
            row_start = start + 16 + 224 * i
            if (
                get(word, row_start, 16, size) != 4
                or get(word, row_start + 176, 32, size) != i
                or get(word, row_start + 208, 16, size) != 0
            ):
                break
            cells = tuple(
                (
                    get(word, row_start + 16 + 40 * j, 8, size),
                    get(word, row_start + 24 + 40 * j, 32, size),
                )
                for j in range(4)
            )
            if any(slot >= slots for slot, value in cells):
                break
            rows.append(cells)
        if len(rows) == count:
            found.append((start, rows))
    require(len(found) == 1, "missing or ambiguous table")
    return found[0]


@dataclass(frozen=True)
class Entry:
    phase: str
    category: str
    state: str
    value: Optional[int]
    confirmed: bool = False


def local_slot(roster, populated_profile):
    # Synthetic opaque tokens model equality with the populated profile.
    require(populated_profile is not None, "missing profile")
    matches = [i for i, token in enumerate(roster) if token == populated_profile]
    require(len(matches) == 1, "missing or ambiguous local slot")
    return matches[0]


def own_entries(phase, rows, row_index, self_slot, slots, confirmed_categories):
    # The caller supplies the phase, local slot and verified card presence.
    require(set(confirmed_categories) <= set(LABELS), "invalid confirmed category")
    require(0 <= self_slot < slots, "ambiguous local slot")
    require(0 <= row_index < len(rows), "missing phase row")
    require(all(len(row) == 4 for row in rows), "invalid rows")
    result = []
    for category, (slot, value) in zip(LABELS, rows[row_index]):
        require(0 <= slot < slots and value >= 0, "invalid card")
        if slot == self_slot and category in confirmed_categories:
            result.append(Entry(phase, category, "value", value, True))
    return result


def tally(events):
    seen = set()
    counts = {}
    for contributor, match, entry in events:
        key = contributor, match, entry.phase, entry.category
        require(key not in seen, "duplicate tally")
        seen.add(key)
        require(entry.state in ("value", "no_result", "unknown"), "invalid state")
        require(entry.state == "unknown" or entry.confirmed is True, "unconfirmed entry")
        require(
            (entry.state == "value" and type(entry.value) is int and entry.value >= 0)
            or (entry.state != "value" and entry.value is None),
            "invalid value",
        )
        if entry.state == "value":
            bucket = contributor, entry.phase, entry.category
            counts[bucket] = counts.get(bucket, 0) + 1
    return counts
