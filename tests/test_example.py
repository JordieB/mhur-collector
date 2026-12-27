"""Reproducible four-match local example. Never contacts an adapter or an account."""

from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sqlite3
from contextlib import closing

from test_board import message
from test_occurrence import packets
from test_import import session
from test_player import invoke, seed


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
        report = seed(root, raw, log)
        assert report["observations"] == 4
    raw.unlink()
    log.unlink()
    assert not list((root / "mhur-history" / "pending").iterdir())
    return invoke(root, "history")["summary"]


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
        from mhur_collector import history

        assert history.report(db, "p", until=1)["summary"]["rate"] is None


def test_example_ignores_inherited_store(tmp_path):
    import subprocess
    import sys
    from test_workflow import isolated
    from test_recheck import observe

    other = tmp_path / "unrelated"
    other.mkdir()
    observe(other)
    env = isolated(tmp_path)
    env["MHUR_LEGACY_PARENT"] = str(other)
    result = subprocess.run(
        [sys.executable, "-B", str(Path(__file__).resolve())],
        cwd=tmp_path,
        env=env,
        text=True,
        capture_output=True,
        timeout=10,
    )
    assert result.returncode == 0
    assert json.loads(result.stdout)["completed"] == 4


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        print(json.dumps(example(Path(directory).resolve()), sort_keys=True))
