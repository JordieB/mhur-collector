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
