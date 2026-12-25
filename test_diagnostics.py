"""Private temporary evidence, using only generated observations."""

from contextlib import closing
import json
import sqlite3

import pytest

import history
import outbox


def test_backup_before_reset(tmp_path):
    import diagnostics

    home = tmp_path / "mhur-history"
    outbox.prepare(home)
    log = home / "watch-debug.log"
    log.write_bytes(b"synthetic previous log")
    with closing(history.open_db(home / "history.sqlite")) as db:
        diagnostics.preserve(home, db)
        diagnostics.preserve(home, db)
        copies = list(home.glob("before-*/history.sqlite"))
        assert len(copies) == 2
        for path in copies:
            assert (path.parent / log.name).read_bytes() == log.read_bytes()
            with closing(sqlite3.connect(path)) as copy:
                assert copy.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
                assert copy.execute("SELECT count(*) FROM matches").fetchone() == (0,)
        log.unlink()
        log.hardlink_to(copies[0])
        with pytest.raises(ValueError):
            diagnostics.preserve(home, db)


def test_retention(tmp_path, monkeypatch):
    import diagnostics

    root = tmp_path / "mhur-diagnostics"
    root.mkdir(mode=0o700)
    clock = [100]
    monkeypatch.setattr(diagnostics.time, "time", lambda: clock[0])
    cache = diagnostics.Cache(root, b"synthetic")
    cache.save({"version": 1})
    (file,) = root.glob("*.json")
    assert json.loads(file.read_bytes()) == {"version": 1}
    monkeypatch.setattr(diagnostics, "LIMIT", file.stat().st_size)
    with pytest.raises(ValueError):
        cache.save({"version": 2})
    clock[0] += 86400
    cache.cleanup()
    assert not file.exists()
    foreign = root / "foreign.json"
    foreign.write_bytes(b"unrelated")
    with pytest.raises(ValueError):
        diagnostics.Cache(root, b"synthetic")
    assert foreign.read_bytes() == b"unrelated"
