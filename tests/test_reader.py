"""Isolated history reads against synthetic, private SQLite files."""

from contextlib import closing
import os
import sqlite3
import subprocess
import sys

import pytest

from mhur_collector import history
from test_example import example
from test_player import invoke
from test_workflow import isolated


def failure(root, *args, alias="private_alias"):
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-m",
            "mhur_collector",
            *args,
            "--profile",
            alias,
        ],
        env=isolated(root),
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 3 and not result.stdout
    assert all(word not in result.stderr for word in (alias, str(root), "retry", "Traceback"))
    return result.stderr


def test_snapshot_ignores_writer_files(tmp_path):
    expected = example(tmp_path)
    home = tmp_path / "mhur-history"
    (home / "pending").rmdir()
    path = home / "history.sqlite"
    before = path.read_bytes(), path.stat().st_mtime_ns
    assert invoke(tmp_path, "history")["summary"] == expected
    assert not (home / "pending").exists()
    (home / "pending").write_bytes(b"private")
    for name in ("queue.id", "writer.lock"):
        (home / name).unlink()
        (home / name).mkdir()
    with closing(sqlite3.connect(path)) as db:
        db.execute("begin immediate")
        db.execute("update matches set id = id + 100")
        assert invoke(tmp_path, "history")["summary"] == expected
        assert len(invoke(tmp_path, "history")["history"]) == 4
        assert invoke(tmp_path, "detail", "1")["id"] == 1
        from argparse import Namespace
        from mhur_collector import player, readout

        window = Namespace(
            profile="p",
            category=None,
            phase="last",
            command="history",
            from_ns=readout.bound("2026-01-01T00:00:00Z"),
            until_ns=2**63 - 1,
        )
        filtered = player.query(path, window)
        assert filtered["summary"] == expected and len(filtered["history"]) == 4
        window.command, window.id = "detail", 1
        assert player.query(path, window)["id"] == 1
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    assert (home / "pending").read_bytes() == b"private"


def test_missing_empty_and_invalid(tmp_path):
    home = tmp_path / "mhur-history"
    for args in (["history"], ["history", "--json"], ["detail", "1"]):
        message = failure(tmp_path, *args)
        assert "account" in message and "storage" in message and "found" in message
    assert not home.exists()
    home.mkdir(mode=0o700)
    path = home / "history.sqlite"
    with closing(history.open_db(path)):
        assert invoke(tmp_path, "history")["summary"]["completed"] == 0
        assert "profile" in failure(tmp_path, "detail", "1")
    assert "alias" in failure(tmp_path, "history", alias="bad.alias")
    from argparse import Namespace
    from mhur_collector import player

    invalid = Namespace(local=tmp_path, profile="p", command="history", from_ns=0, until_ns=0)
    with pytest.raises(player.ReadError, match="UTC"):
        with player.watchlog.invocation("history"):
            player.operate(invalid, None, None)
    path.write_bytes(b"unreadable synthetic file")
    assert "unreadable" in failure(tmp_path, "history") and "busy" not in failure(
        tmp_path, "history"
    )


@pytest.mark.parametrize("suffix", ["", "-journal", "-wal", "-shm"])
def test_no_links(tmp_path, suffix):
    home = tmp_path / "mhur-history"
    home.mkdir(mode=0o700)
    path = home / "history.sqlite"
    history.open_db(path).close()
    if suffix:
        control = home / "control"
        control.touch()
        (home / (path.name + suffix)).hardlink_to(control)
    else:
        (home / "second").hardlink_to(path)
    assert "link" in failure(tmp_path, "history")


def test_active_and_closed_wal(tmp_path):
    example(tmp_path)
    home = tmp_path / "mhur-history"
    path = home / "history.sqlite"
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("pragma journal_mode=wal").fetchone() == ("wal",)
        db.execute("update matches set occurred = occurred + 100")
        db.commit()
        expected = db.execute("select occurred from matches where id = 1").fetchone()[0]
        db.execute("update matches set occurred = occurred + 100")
        assert invoke(tmp_path, "detail", "1")["ns"] == expected
    before = path.read_bytes(), path.stat().st_mtime_ns
    assert invoke(tmp_path, "detail", "1")["ns"] == expected
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before


def test_busy_and_unsafe(tmp_path):
    home = tmp_path / "mhur-history"
    home.mkdir(mode=0o700)
    with closing(history.open_db(home / "history.sqlite")) as db:
        db.execute("begin exclusive")
        assert "busy" in failure(tmp_path, "history")
    (tmp_path / ".git").mkdir()
    assert "Git" in failure(tmp_path, "history")


def test_inaccessible_database(tmp_path, monkeypatch, capsys):
    from mhur_collector import cli as launch
    from mhur_collector import outbox

    def denied(path):
        raise PermissionError("synthetic private text")

    monkeypatch.setattr(outbox, "validate_reader", denied)
    assert launch.run(["history", "--profile", "p"]) == 3
    error = capsys.readouterr().err
    assert "account" in error and "synthetic" not in error


@pytest.mark.skipif(
    os.name == "nt" or getattr(os, "getuid", int)() == 0, reason="needs POSIX permissions"
)
@pytest.mark.parametrize("target", ["folder", "database"])
def test_read_permission_context(tmp_path, target):
    home = tmp_path / "mhur-history"
    home.mkdir(mode=0o700)
    path = home / "history.sqlite"
    history.open_db(path).close()
    item = home if target == "folder" else path
    mode = item.stat().st_mode
    try:
        item.chmod(0)
        message = failure(tmp_path, "history")
        assert "same account" in message and "permission level" in message
        assert "administrator" in message and "trusted" in message
    finally:
        item.chmod(mode)
