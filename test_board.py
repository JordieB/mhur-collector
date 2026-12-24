"""Generate structurally complete messages using only synthetic roster permutations."""

from leaderboard import encode, put
from test_synthetic_result import body
import results_v3


def message(winners=(3, 3, 5, 6), scores=(123, 4, 1, 1), owner=3):
    ids = [100 + i for i in range(8)]
    word = put(0, 58, 16, 8)
    pos = 75
    tail = 0
    for slot in [i for i in reversed(range(8)) if i != owner] + [owner]:
        word = put(put(word, pos, 32, 19), pos + 32, 152, ids[slot])
        tail = pos + 216
        for length in (3, 1):
            word = put(word, tail, 32, length)
            tail += 32 + 8 * length
        pos = tail + 701
    word = put(word, tail + 305, 32, 33)
    start = tail + 337 + 33 * 8
    rows = [[(i, i + 1)] * 4 for i in range(7)] + [list(zip(winners, scores))]
    personal, bits = body()
    personal_count = personal & 65535
    board, size = encode(rows, 0, personal_count)
    word |= board << start
    p = start + size
    word |= (personal & ((1 << 880) - 1)) << (p - 16)
    roster = p + 864
    word = put(word, roster, 16, 8)
    for i, value in enumerate(ids):
        word = put(put(word, roster + 17 + i * 217, 32, 19), roster + 49 + i * 217, 152, value)
    word |= (personal >> 880) << (roster + 16 + 8 * 217)
    return word, roster + 16 + 8 * 217 + bits - 880


def pair(data):
    x, n = data
    rows = list(results_v3.tables(x, n))
    (hit,) = [
        ([(1, 0, 1, n, 0)], x, n, p, rank, q, rating)
        for p, w, rank in rows
        for q, v, rating in rows
        if w == 128 and v == 96 and q > p
    ]
    return hit


def test_personal_tables_survive_profile_insertion():
    assert results_v3.extract(*pair(message()))["values"]["place"] == 2


def test_linked_profile():
    import board
    import pytest

    parts, x, n, p, rank, q, rating = pair(message())
    z = p - 185 - 224 * 8
    link, slot = board.contributor(x, n, p, q, z)
    assert slot == 3 and len(link) == 64
    for offset in (58, 74, 75, 107, 75 + 216, 75 + 216 + 32 + 16, z - 296, q - 32 - 8 * 217):
        with pytest.raises(ValueError):
            board.contributor(x ^ (1 << offset), n, p, q, z)


def test_intrinsic_cards():
    import board

    def read(data):
        return board.evaluate(*pair(data))[:2]

    x, n = message()
    link, cards = read((x, n))
    assert link and len(link) == 64
    assert cards == [("own", 123), ("own", 4), ("other", None), ("other", None)]
    assert read(message((1, 2, 4, 5)))[1] == [("other", None)] * 4
    assert read(message(scores=(0, 4, 1, 1)))[1][0] == ("unknown", None)
    assert read(message(scores=(123, 9, 1, 1)))[1][1] == ("unknown", None)
    assert read(message(owner=2))[0] != link
    p = pair((x, n))[3]
    start = p - 185 - 224 * 8
    for pos in (start, start + 16, start + 39, start + 192, p - 153, p - 137, 75):
        assert read((x ^ (1 << pos), n))[1] == [("unknown", None)] * 4


def test_missing_kos_check_rank_before_own():
    import board

    def view(kos):
        _, x, n, p, _, q, rating = pair(message(scores=(123, kos, 1, 1)))
        row = q + 96 * [r[0] for r in rating].index(5)
        return board.evaluate(*pair((put(x, row, 32, 45), n)))[1]

    assert view(4)[1] == ("own", 4)
    assert view(19) == [("own", 123), ("unknown", None), ("other", None), ("other", None)]
