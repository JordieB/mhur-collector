"""Isolated history reads against synthetic, private SQLite files."""

from contextlib import closing
import sqlite3

from test_example import example
from test_player import invoke


def test_snapshot_ignores_writer_files(tmp_path):
    expected = example(tmp_path)
    home = tmp_path / "mhur-history"
    (home / "pending").rmdir()
    path = home / "history.sqlite"
    before = path.read_bytes(), path.stat().st_mtime_ns
    assert invoke(tmp_path, "summary")["summary"] == expected
    assert not (home / "pending").exists()
    (home / "pending").write_bytes(b"private")
    for name in ("queue.id", "writer.lock"):
        (home / name).unlink()
        (home / name).mkdir()
    with closing(sqlite3.connect(path)) as db:
        db.execute("begin immediate")
        db.execute("update matches set id = id + 100")
        for extra in ([], ["--from-utc", "2026-01-01T00:00:00Z"]):
            assert invoke(tmp_path, "summary", *extra)["summary"] == expected
            assert len(invoke(tmp_path, "history", *extra)["history"]) == 4
            assert invoke(tmp_path, "detail", "1", *extra)["id"] == 1
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    assert (home / "pending").read_bytes() == b"private"
