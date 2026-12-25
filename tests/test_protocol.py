"""Synthetic protocol and persistence tests."""

import io
import json
from pathlib import Path

import pytest

from mhur_collector import demo
from mhur_collector import framing
from mhur_collector import leaderboard
from mhur_collector import owned
from mhur_collector import personal_v2
from mhur_collector import retention
from mhur_collector import results_v3


def test_record_reader():
    put = leaderboard.put
    word = 0
    start = 66
    word = put(word, start + 2, 1, 1)
    word = put(word, start + 4, 7, 2)
    word = put(word, start + 11, 3, 4)
    word = put(word, start + 14, 10, 5)
    word = put(word, start + 24, 2, 1)
    word = put(word, start + 26, 9, 409)
    word = put(word, start + 35, 13, 8)
    word = put(word, start + 48, 8, 17)
    word = put(word, start + 56, 2, 3)
    records = framing.decode(word)
    assert len(records) == 1
    assert records[0].body_bits == 8
    assert records[0].sequence == 5
    assert framing.at([(1, 0, 0, 8, 10), (2, 0, 1, 8, 20)], 9)["frame"] == 2
    with pytest.raises(ValueError):
        framing.decode(word ^ (1 << (start + 35)))


def test_personal_extraction():
    put = leaderboard.put
    rank = [(1, 123, 2), (2, 4, 3), (5, 2, 4), (6, 8, 5), (104, 9, 6), (7, 0, 0)]
    rating = [(1, 123.0, 2), (5, 4.0, 3), (2, 9.0, 4), (4, 8.0, 5)]
    p, q, n = 100, 1000, 2000
    word = put(0, p + 128 * len(rank) + 32, 32, 20)
    for i, (_, _, points) in enumerate(rating):
        word = put(word, q + 96 * i + 64, 32, points)
    parts = [(1, 0, 0, n, 0)]
    result = results_v3.extract(parts, word, n, p, rank, q, rating)
    assert result["values"]["damage"] == 123
    assert result["values"]["place"] == 2
    assert result["values"]["ranked_points_delta"] == 20
    assert result["values"]["Rating"] == 14
    with pytest.raises(ValueError):
        results_v3.extract(parts, word, n, p, rank, q, rating + [rating[0]])
    assert personal_v2.total(0, 200, 0, [rating[0]])[0] == 0


def test_retention_replay_and_recovery(tmp_path: Path):
    raw = tmp_path / "synthetic.pcapng"
    raw.write_bytes(demo.packet())
    log = tmp_path / "ownership.jsonl"
    rows = [
        dict(
            pid=1,
            started=1,
            local="192.0.2.1",
            udp=[[12345, 1]],
            utc=f"2026-01-01T00:00:0{i}+00:00",
        )
        for i in (0, 5)
    ]
    log.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    dest = tmp_path / "projection"
    owned.store(raw, owned.Scope.read(log), dest)
    assert retention.audit(dest)["checkpointed"] == 1
    assert not retention.audit(dest)["gaps"]
    report = results_v3.run(dest, log)
    assert report["result"]["status"] == "abstain"
    owned.store(raw, owned.Scope.read(log), dest)
    assert retention.audit(dest)["checkpointed"] == 1


def test_malformed_blocks():
    with pytest.raises(ValueError):
        retention.block(io.BytesIO(b"123"))
    assert retention.block(io.BytesIO()) is None
    with pytest.raises(ValueError):
        retention.header(io.BytesIO(b""))


@pytest.mark.parametrize("aux", [[18, 28], [18, 19, 28, 1000, 1001]])
def test_signed_cost_and_rating_points(aux):
    rank = [
        (1, 19, 2),
        (2, 1, 2),
        (5, 6, 3),
        (6, 8, 1),
        (7, 7, 1),
        (8, 1, 1),
        (9, 2, 0),
        (10, 3, 0),
    ]
    rating = [(1, 19.0, 2), (5, 1.0, 1), (2, 1.0, 1), (4, 8.0, 2)]
    rating += [(key, 0.5, 7) for key in aux]

    def parse(cost=(105, 1, -13), other=(), extra=None, show="values"):
        ranked = [*rank, cost, *other]
        ratings = rating + ([extra] if extra else [])
        word = leaderboard.put(
            0, 16 + 128 * len(ranked) + 32, 32, sum(row[2] for row in ranked) % (1 << 32)
        )
        for i, row in enumerate(ratings):
            word = leaderboard.put(word, 1800 + 96 * i + 64, 32, row[2])
        return results_v3.extract([(1, 0, 0, 4000, 0)], word, 4000, 16, ranked, 1800, ratings)[show]

    assert parse()["ranked_points_delta"] == -3
    assert parse()["Rating"] == 6 + 7 * len(aux)
    assert parse(other=[(104, 1, -1)])["ranked_points_delta"] is None
    for row in [(105, 0, -1), (105, 1, 1), (106, 1, -1)]:
        assert parse(row)["ranked_points_delta"] is None
    assert "105" in parse((105, 0, -1), show="reasons")["ranked_points_delta"]
    assert "106" in parse((106, 1, -1), show="reasons")["ranked_points_delta"]
    assert "conflicting" in parse(other=[(104, 1, -1)], show="reasons")["ranked_points_delta"]
    assert "999" in parse(extra=(999, 0.0, 1), show="reasons")["Rating"]
    assert parse(extra=(999, 0.0, 1))["Rating"] is None
