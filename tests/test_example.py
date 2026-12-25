"""Reproducible four-match local example. Never contacts an adapter or an account."""

from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sqlite3
from contextlib import closing

from test_board import message
from test_occurrence import packets
from test_import import session
from test_player import invoke


def example(root):
    corpus = [
        message(),
        message(winners=(0, 3, 4, 5)),
        message(winners=(5, 0, 1, 2)),
        message(scores=(0, 0, 0, 0)),
    ]
    raw, log = session(
        root, [packet for i, data in enumerate(corpus) for packet in packets(data, i * 4)]
    )
    for _ in range(2):
        report = invoke(root, "import-history", str(raw), "--ownership", str(log), "--closed")
        assert report["observations"] == 4
    raw.unlink()
    log.unlink()
    assert not list((root / "mhur-history" / "pending").iterdir())
    return invoke(root, "summary")["summary"]


def test_sql_and_cli_agree(tmp_path):
    summary = example(tmp_path)
    assert summary["completed"] == 4
    assert summary["positive"] == 2 and summary["negative"] == 1 and summary["unknown"] == 1
    assert summary["cards"] == 3 and summary["rate"] == 2 / 3 and summary["coverage"] == 3 / 4
    with closing(sqlite3.connect(tmp_path / "mhur-history" / "history.sqlite")) as db:
        own = db.execute("select game from cards where outcome='own' order by game").fetchall()
        assert own == [(1,), (1,), (2,)]
        assert db.execute("pragma integrity_check").fetchall() == [("ok",)]
        assert not db.execute("pragma foreign_key_check").fetchall()
    assert invoke(tmp_path, "summary", "--until-ns", "1")["summary"]["rate"] is None


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        print(json.dumps(example(Path(directory).resolve()), sort_keys=True))
