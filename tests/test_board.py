"""Generate structurally complete messages using only synthetic roster permutations."""

from mhur_collector.leaderboard import encode, put
from test_synthetic_result import body
from mhur_collector import results_v3


def message(winners=(3, 3, 5, 6), scores=(123, 4, 1, 1), owner=3, count=8):
    ids = [100 + i for i in range(count)]
    word = put(0, 58, 16, count)
    pos = 75
    tail = 0
    for slot in [i for i in reversed(range(count)) if i != owner] + [owner]:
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
    word = put(word, roster, 16, count)
    for i, value in enumerate(ids):
        word = put(put(word, roster + 17 + i * 217, 32, 19), roster + 49 + i * 217, 152, value)
    word |= (personal >> 880) << (roster + 16 + count * 217)
    return word, roster + 16 + count * 217 + bits - 880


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
    from mhur_collector import board
    import pytest

    parts, x, n, p, rank, q, rating = pair(message())
    z = p - 185 - 224 * 8
    link, slot = board.contributor(x, n, p, q, z)
    assert slot == 3 and len(link) == 64
    for offset in (58, 74, 75, 107, 75 + 216, 75 + 216 + 32 + 16, z - 296, q - 32 - 8 * 217):
        with pytest.raises(ValueError):
            board.contributor(x ^ (1 << offset), n, p, q, z)


def test_intrinsic_cards():
    from mhur_collector import board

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
    from mhur_collector import board

    def view(kos):
        _, x, n, p, _, q, rating = pair(message(scores=(123, kos, 1, 1)))
        row = q + 96 * [r[0] for r in rating].index(5)
        return board.evaluate(*pair((put(x, row, 32, 45), n)))[1]

    assert view(4)[1] == ("own", 4)
    assert view(19) == [("own", 123), ("unknown", None), ("other", None), ("other", None)]


def test_roster_count_independent_of_phase_count():
    from mhur_collector import board

    def read(count, winner):
        return board.evaluate(*pair(message((winner, 10, 5, 6), owner=10, count=count)))

    proof, cards, supported = read(11, 7)
    assert (
        proof
        and supported
        and cards == [("other", None), ("own", 4), ("other", None), ("other", None)]
    )
    assert read(11, 11) == (proof, [board.UNKNOWN] * 4, False)
    data = message(owner=10, count=11)
    parts, x, n, p, rank, q, rating = pair(data)
    for offset in (58, q - 32 - 11 * 217, 75 + 32, q - 32 - 217 + 177):
        assert board.evaluate(parts, x ^ (1 << offset), n, p, rank, q, rating)[0] is None


def test_personal_tables_can_precede_later_empty_profiles():
    from mhur_collector import board

    for count, index in [(8, 2), (11, 7)]:
        word, bits = message(owner=count - 1, count=count)
        width = 216 + 2 * 32 + 32 + 701
        cut = 75 + index * width - 1
        after = 74 + (count - 1) * width
        empty = (word >> cut) & ((1 << (after - cut)) - 1)
        prefix = (word & ((1 << cut) - 1)) | (word >> after) << cut
        end = bits - (after - cut)
        overlap = prefix | empty << (end + 1)
        assert board.evaluate(*pair((overlap, bits + 1)))[0] is None
        end += 16
        x = prefix | empty << (end + 1)
        n = bits + 17
        link, cards, supported = board.evaluate(*pair((x, n)))
        assert link and supported and cards[0] == ("other", None)
        assert board.evaluate(*pair((x ^ (1 << (end + 2)), n)))[0] is None


def test_report_board_structure_without_foreign_values():
    from mhur_collector import board

    parts, x, n, p, rank, q, rating = pair(message())
    start = p - 185 - 224 * 8
    for bit, expected in [
        (0, "phase count"),
        (16, "row 0 width"),
        (32 + 40 * 2 + 4, "row 0 card 2 reference"),
        (16 + 176, "row 0 ordinal"),
        (16 + 208, "row 0 trailer"),
        (16 + 8 * 224, "category count"),
        (32 + 8 * 224, "category 0 order"),
        (q - 32 - 217 * 8 - start, "roster count"),
    ]:
        issues = []
        board.evaluate(parts, x ^ (1 << (start + bit)), n, p, rank, q, rating, issues=issues)
        assert issues == [expected]


def test_roster_cannot_start_inside_ranked_checksum():
    from mhur_collector import board

    parts, x, n, p, rank, q, rating = pair(message())
    offset = q - 32 - 8 * 217
    low = x & ((1 << offset) - 1)
    for amount in (0, 1, 16, 32, 48, 64):
        overlap = offset - p - 128 * len(rank) - 64 + amount
        changed = (low & ((1 << (offset - overlap)) - 1)) | (x >> offset) << (offset - overlap)
        if not amount:
            assert board.evaluate(parts, changed, n - overlap, p, rank, q - overlap, rating)[2]
            continue
        assert board.evaluate(parts, changed, n - overlap, p, rank, q - overlap, rating) == (
            None,
            [board.UNKNOWN] * 4,
            False,
        )
