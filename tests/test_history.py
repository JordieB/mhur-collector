"""Exercise file-backed history with independent SQLite connections."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing


import pytest
import sqlite3
from mhur_collector import history
from mhur_collector.occurrence import Stream
from test_occurrence import packets


def sample(ns=100, seq=10):
    stream = Stream()
    a, b = packets(sequence=seq)
    stream.push(1, ns - 1, a)
    return stream.push(1, ns, b)[0]


def test_idempotent(tmp_path):
    path = tmp_path / "results.db"
    data = sample()

    def save(_):
        with closing(history.open_db(path)) as db:
            return history.save(db, "player", data, "watch")

    with ThreadPoolExecutor(4) as pool:
        assert len(set(pool.map(save, range(8)))) == 1
    with closing(history.open_db(path)) as db:
        history.save(db, "player", sample(101), "raw")
        history.save(db, "player", sample(102, 12), "journal")
        assert db.execute("select count(*) from matches").fetchone() == (2,)
        assert db.execute("select count(*) from receipts").fetchone() == (3,)
        assert not db.execute("pragma foreign_key_check").fetchall()


def test_facts(tmp_path):
    match = sample()
    weak: dict = dict(match, link=None, cards=[("unknown", None)] * 4)
    weak["values"] = dict(match["values"], damage=None)
    with closing(history.open_db(tmp_path / "results.db")) as db:

        def save(row):
            return history.save(db, "p", row, "raw")

        game = save(weak)
        assert save(match) == save(weak) == game
        assert db.execute("select count(*) from fields").fetchone() == (10,)
        assert db.execute("select count(*) from cards").fetchone() == (4,)
        assert db.execute("select sum(score) from cards").fetchone() == (127,)
        with pytest.raises(ValueError):
            save(dict(match, values=dict(match["values"], damage=6)))
        with pytest.raises(ValueError):
            save(dict(match, link="a" * 64))
        with pytest.raises(ValueError):
            history.save(db, "other", weak, "raw")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("update cards set score=-1")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("update fields set amount=0 where metric='place'")
        assert db.execute("select sum(score) from cards").fetchone() == (127,)


@pytest.mark.parametrize(
    "change",
    [
        {"at": True},
        {"stream": "z" * 64},
        {"link": None},
        {"cards": [("other", 1)] * 4},
        {"cards": [("own", True)] * 4},
        {"cards": [("own", None)] * 4},
        {"extra": {}},
    ],
)
def test_invalid(tmp_path, change):
    with closing(history.open_db(tmp_path / "db")) as db:
        with pytest.raises(ValueError):
            history.save(db, "p", dict(sample(), **change), "watch")
        assert not db.execute("select * from profiles").fetchall()


def test_write_fault(tmp_path):
    path = tmp_path / "db"
    with closing(history.open_db(path)) as db:
        db.execute(
            "create temp trigger stop before insert on cards begin select raise(abort,'broken'); end"
        )
        with pytest.raises(sqlite3.IntegrityError):
            history.save(db, "p", sample(), "watch")
    with closing(history.open_db(path)) as db:
        assert not db.execute("select * from fields").fetchall()
        assert not db.execute("select * from matches").fetchall()


def test_rating_missing_reasons(tmp_path):
    from test_board import pair, message
    from mhur_collector.occurrence import completion
    from mhur_collector.leaderboard import put

    args = list(pair(message()))
    _, x, n, p, rank, q, rating = args
    assert isinstance(q, int) and isinstance(rating, list)
    row = q + 96 * [r[0] for r in rating].index(10)
    altered = put(put(x, row, 32, 32), row + 32, 32, 0xC0800000)
    data = completion(args[0], altered, n)
    assert data is not None
    with closing(history.open_db(tmp_path / "db")) as db:
        history.save(db, "p", dict(data, stream="f" * 64, at=100), "watch")
        details = history.report(db, "p")["history"][0]["fields"]
        from mhur_collector.collector import LABELS

        assert details[LABELS[32]]["reason"] == "unchecked"
        assert details[LABELS[33]]["reason"] == "absent"


def test_enrichment_parser_receipts(tmp_path):
    match = sample()
    partial = dict(match, link=None, cards=[("unknown", None)] * 4, supported=False)
    with closing(history.open_db(tmp_path / "history")) as db:
        history.save(db, "p", partial, "watch")
        with pytest.raises(ValueError):
            history.save(db, "p", partial, "watch", True)
        db.execute("update matches set parser=1")
        db.execute("update receipts set parser=1")
        db.commit()
        history.save(db, "p", partial, "watch")
        assert db.execute("select parser from matches").fetchone() == (1,)
        history.save(db, "p", match, "watch")
        history.save(db, "p", partial, "watch")
        assert db.execute("select parser from matches").fetchone() == (2,)
        assert db.execute("select parser from receipts order by parser").fetchall() == [
            (1,),
            (2,),
            (2,),
        ]


@pytest.mark.parametrize("delta", [23, 0, -15, None])
def test_rank_evidence(tmp_path, delta, capsys):
    match = sample()
    match["values"]["ranked_points_delta"] = delta
    match["rank_basis"] = "ranked_points_delta" if delta is not None else "unknown"
    with closing(history.open_db(tmp_path / "db")) as db:
        history.save(db, "p", match, "watch")
        (row,) = history.report(db, "p")["history"]
        assert row["is_rank"] is (True if delta is not None else None)
        assert row["rank_basis"] == ("ranked_points_delta" if delta is not None else "unknown")
        assert row["fields"]["ranked_points_delta"]["value"] == delta
        from argparse import Namespace
        from mhur_collector import readout

        args = Namespace(
            profile="p", command="detail", from_ns=0, until_ns=2**63 - 1, category=None
        )
        readout.display(row, args)
        label = (
            f"Ranked | Net RP {delta:+d}" if delta is not None else "Mode unknown | Net RP unknown"
        )
        assert label in capsys.readouterr().out


def test_unchecked_ranked_total(tmp_path):
    from test_board import pair, message
    from mhur_collector.occurrence import completion
    from mhur_collector.leaderboard import put

    parts, x, n, p, rank, _, _ = pair(message())
    assert isinstance(p, int) and isinstance(rank, list)
    altered = put(x, p + 128 * len(rank) + 32, 32, 999)
    match = completion(parts, altered, n)
    assert match and match["values"]["ranked_points_delta"] is None
    with closing(history.open_db(tmp_path / "db")) as db:
        history.save(db, "p", dict(match, stream="f" * 64, at=100), "watch")
        (row,) = history.report(db, "p")["history"]
        assert row["is_rank"] is None and row["rank_basis"] == "unknown"
        assert row["fields"]["ranked_points_delta"]["reason"] == "unchecked"
