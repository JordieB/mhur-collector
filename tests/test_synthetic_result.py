"""Generated result messages for offline integration tests."""

import struct

from mhur_collector.leaderboard import put


def body():
    rank = [(1, 123, 2), (2, 4, 3), (5, 2, 4), (6, 8, 5), (7, 9, 0), (104, 1, 6)]
    rating = [(1, 123.0, 2), (5, 4.0, 3), (2, 9.0, 4), (4, 8.0, 5), (10, 0.0, 0), (11, 0.0, 0)]
    word = put(0, 0, 16, len(rank))
    for i, (key, metric, points) in enumerate(rank):
        pos = 16 + 128 * i
        word = put(put(put(word, pos, 32, key), pos + 32, 32, metric), pos + 64, 32, points)
    tail = 16 + 128 * len(rank)
    word = put(word, tail + 32, 32, sum(row[2] for row in rank))
    start = tail + 96
    word = put(word, start, 16, len(rating))
    for i, (key, metric, points) in enumerate(rating):
        pos = start + 16 + 96 * i
        bits = struct.unpack("<I", struct.pack("<f", metric))[0]
        word = put(put(put(word, pos, 32, key), pos + 32, 32, bits), pos + 64, 32, points)
    return word, start + 16 + 96 * len(rating) + 32


def envelope(body_word, length, part, sequence):
    start = 66
    word = put(0, start + 2, 1, 1)
    word = put(word, start + 4, 7, 2)
    word = put(word, start + 11, 3, 4)
    word = put(word, start + 14, 10, sequence)
    word = put(word, start + 24, 2, part)
    word = put(word, start + 26, 9, 409)
    word = put(word, start + 35, 13, length)
    word = put(word, start + 48, length, body_word)
    word = put(word, start + 48 + length, 2, 3)
    return word.to_bytes((start + 48 + length + 2 + 7) // 8, "little")


def test_synthetic_result_reassembly():
    from mhur_collector import results_v3

    word, size = body()
    split = 600
    first = envelope(word & ((1 << split) - 1), split, 1, 10)
    last = envelope(word >> split, size - split, 2, 11)
    candidates = list(results_v3.candidates([(1, 1, first), (2, 2, last)]))
    assert len(candidates) == 1
    result = results_v3.extract(*candidates[0])
    assert result["values"]["damage"] == 123
    assert result["values"]["KOs"] == 4
    assert result["values"]["place"] == 2
    assert not list(
        results_v3.candidates([(1, 1, first), (2, 2, envelope(word >> split, size - split, 2, 12))])
    )
