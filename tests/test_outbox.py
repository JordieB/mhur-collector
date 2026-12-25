"""Crash boundaries, isolated paths and deterministic pressure."""

import os
from contextlib import closing

import pytest

from mhur_collector import history
from mhur_collector import outbox
from test_history import sample


def test_private(tmp_path):
    home = tmp_path / "private"
    outbox.prepare(home)
    assert home.is_dir()
    if os.name != "nt":
        assert home.stat().st_mode & 0o077 == 0
    archive = tmp_path / "evidence"
    archive.mkdir()
    (home / "pending").symlink_to(archive, target_is_directory=True)
    with pytest.raises(ValueError):
        outbox.prepare(home)
    assert not list(archive.iterdir())
    (home / "pending").unlink()
    (home / "history.sqlite").symlink_to(archive / "evidence")
    with pytest.raises(ValueError):
        outbox.prepare(home)
    (tmp_path / ".git").mkdir()
    with pytest.raises(ValueError):
        outbox.prepare(home)


def test_pending(tmp_path, monkeypatch):
    home = tmp_path / "local"
    outbox.prepare(home)
    with closing(history.open_db(home / "history.sqlite")) as db:
        queue = outbox.Queue(home, db, 700, 10, lambda: 10)
        sealed = queue.seal("player", sample(), "raw")
        assert sealed and not db.execute("select * from matches").fetchall()
        with pytest.raises(ValueError):
            queue.seal("player", sample(), "watch")
        queue.retry()
        assert not list(queue.root.iterdir())
        assert db.execute("select count(*) from matches").fetchone() == (1,)


def test_crash_both_sides(tmp_path, monkeypatch):
    home = tmp_path / "local"
    outbox.prepare(home)
    now = [20]
    with closing(history.open_db(home / "history.sqlite")) as db:
        queue = outbox.Queue(home, db, clock=lambda: now[0], age=5)
        queue.seal("p", sample(), "watch")
        foreign = queue.root / "original.png"
        foreign.write_bytes(b"unchanged")

        def fail(*args):
            raise OSError("simulated")

        with monkeypatch.context() as mp:
            mp.setattr(history, "save", fail)
            with pytest.raises(OSError):
                queue.retry()
        assert len(list(queue.root.glob("*.failed"))) == 1
        now[0] += 10
        with monkeypatch.context() as mp:
            mp.setattr(type(home), "unlink", fail)
            with pytest.raises(OSError):
                queue.retry()
        assert list(queue.root.glob("*.done"))
        outbox.Queue(home, db).retry()
        assert list(queue.root.iterdir()) == [foreign]
        assert db.execute("select count(*) from matches").fetchone() == (1,)


def test_expiry(tmp_path, monkeypatch, capsys):
    home = tmp_path / "local"
    outbox.prepare(home)
    with closing(history.open_db(home / "history.sqlite")) as db:
        queue = outbox.Queue(home, db, age=10, clock=lambda: 100)
        sealed = queue.seal("p", sample(), "raw")
        sealed.rename(sealed.with_suffix(".active"))
        monkeypatch.setattr(history, "save", lambda *args: (_ for _ in ()).throw(OSError()))
        queue.clock = lambda: 111
        with pytest.raises(OSError):
            queue.retry()
        assert "expired" in capsys.readouterr().err
        assert not list(queue.root.iterdir())


def test_stale_ownership(tmp_path, capsys):
    home = tmp_path / "local"
    outbox.prepare(home)
    with closing(history.open_db(home / "history.sqlite")) as db:
        queue = outbox.Queue(home, db, age=10, clock=lambda: 10)
        sealed = queue.seal("p", sample(), "raw")
        partial = sealed.rename(sealed.with_suffix(".active"))
        partial.write_bytes(partial.read_bytes()[:73])
        foreign = queue.root / ("5-" + "0" * 64 + ".active")
        foreign.touch()
        queue.clock = lambda: 30
        outbox.Queue(home, db, clock=queue.clock, age=10).retry()
        assert "expired" in capsys.readouterr().err
        assert sorted(queue.root.iterdir()) == [foreign]
        sealed = queue.seal("p", sample(), "watch")
        target = sealed.with_suffix(".processing")
        target.write_bytes(b"other")
        with pytest.raises(ValueError):
            queue.retry()
        assert target.read_bytes() == b"other" and sealed.is_file()


def test_pressure_and_links(tmp_path, monkeypatch):
    home = tmp_path / "home"
    outbox.prepare(home)
    with closing(history.open_db(home / "history.sqlite")) as db:
        queue = outbox.Queue(home, db, budget=1024)
        foreign = queue.root / "archive"
        foreign.write_bytes(bytes(1000))
        with pytest.raises(ValueError):
            queue.check_space()
        foreign.unlink()
        queue.check_space()
        foreign.hardlink_to(home / "history.sqlite")
        with pytest.raises(ValueError):
            queue.retry()
        foreign.unlink()
        foreign.symlink_to(home / "history.sqlite")
        with pytest.raises(ValueError):
            queue.check_space()
        foreign.unlink()
        with monkeypatch.context() as mp:

            def full(_):
                raise OSError("full disk")

            mp.setattr(os, "fsync", full)
            with pytest.raises(OSError):
                queue.submit("p", sample(), "watch")
        queue.retry()
        assert db.execute("select count(*) from matches").fetchone() == (1,)


def test_dormant_profile_gets_final_retry(tmp_path, capsys):
    home = tmp_path / "local"
    outbox.prepare(home)
    with closing(history.open_db(home / "history.sqlite")) as db:
        queue = outbox.Queue(home, db, age=10, clock=lambda: 30)
        queue.seal("p", sample(), "watch")
        queue.retry("other")
        assert list(queue.root.iterdir())
        queue.clock = lambda: 40
        queue.retry("other")
        assert not list(queue.root.iterdir())
        assert db.execute("select profile from matches").fetchone() == ("p",)
        assert "final retry" in capsys.readouterr().err
