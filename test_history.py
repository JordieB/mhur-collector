"""Exercise file-backed history with independent SQLite connections."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing


import history
from occurrence import Stream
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
