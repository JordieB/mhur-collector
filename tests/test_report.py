from contextlib import closing
from mhur_collector import history
from test_history import sample


def test_independent_example(tmp_path):
    other = ("other", None)
    uncertain = ("unknown", None)
    inputs = [
        [("own", 0), ("own", 4), other, other],
        [other, ("own", 3), other, uncertain],
        [other, other, ("no_result", None), other],
        [uncertain] * 4,
    ]
    with closing(history.open_db(tmp_path / "db")) as db:
        for index, cards in enumerate(inputs):
            data = dict(sample(100 + index, 100 + index), cards=cards)
            history.save(db, "p", data, "raw")
            history.save(db, "p", data, "journal")
        result = history.report(db, "p")
        assert result["summary"] == dict(
            completed=4,
            eligible=4,
            unknown_eligibility=0,
            positive=2,
            negative=1,
            unknown=1,
            cards=3,
            resolved=3,
            rate=2 / 3,
            coverage=3 / 4,
            unlinked=0,
        )
        assert result["history"][0]["cards"]["damage"] == ("own", 0)
        assert history.report(db, "p", 101, 103, "kos")["summary"]["rate"] == 0.5
        assert history.report(db, "q")["summary"]["coverage"] is None
        assert history.report(db, "p", 103)["summary"]["rate"] is None
        assert db.execute(
            "select count(distinct game),count(*) from cards where outcome='own'"
        ).fetchone() == (2, 3)


def test_completion_without_supported_mode(tmp_path):
    from mhur_collector.board import UNKNOWN

    with closing(history.open_db(tmp_path / "db")) as db:
        raw = dict(sample(), supported=False, link=None, cards=[UNKNOWN] * 4)
        history.save(db, "p", raw, "journal")
        result = history.report(db, "p")
        assert result["summary"]["unknown_eligibility"] == 1
        assert result["summary"]["eligible"] == 0
        row = result["history"][0]
        assert (
            row["basis"] == "final_packet_utc_ns"
            and row["parser"] == 2
            and row["ingested"] > row["ns"]
        )
        assert row["fields"]["survival_seconds"]["unit"] == "seconds"
        assert row["completion"] == "balanced_place"


def test_bad_layout_with_proof(tmp_path):
    from test_board import pair, message
    from mhur_collector.occurrence import completion

    parts, x, n, p, rank, q, rating = pair(message())
    data = completion(parts, x ^ (1 << (p - 153)), n)
    assert data and data["link"]
    match = dict(data, stream="c" * 64, at=100)
    with closing(history.open_db(tmp_path / "db")) as db:
        history.save(db, "p", match, "watch")
        report = history.report(db, "p")
        assert report["summary"]["unlinked"] == 0
        assert report["summary"]["unknown_eligibility"] == 1
