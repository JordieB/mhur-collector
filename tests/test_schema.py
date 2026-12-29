from contextlib import closing
import sqlite3

import pytest

from mhur_collector import migrations


def test_migrations(tmp_path):
    path = tmp_path / "history.db"
    with closing(sqlite3.connect(path)) as db:
        migrations.upgrade(db)
        assert db.execute("pragma user_version").fetchone() == (5,)
        assert db.execute("pragma foreign_keys").fetchone() == (1,)
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("insert into profiles values ('', null)")


def test_upgrade_rollback(tmp_path, monkeypatch):
    with closing(sqlite3.connect(tmp_path / "history.db")) as db:
        steps = migrations.STEPS
        monkeypatch.setattr(migrations, "STEPS", steps[:1])
        migrations.upgrade(db)
        db.execute("insert into profiles values ('player',null)")
        db.commit()
        monkeypatch.setattr(migrations, "STEPS", [*steps, "broken"])
        with pytest.raises(sqlite3.OperationalError):
            migrations.upgrade(db)
        assert db.execute("pragma user_version").fetchone() == (1,)
        assert not db.execute("select name from sqlite_master where name='cards'").fetchall()
        monkeypatch.setattr(migrations, "STEPS", steps)
        migrations.upgrade(db)
        assert db.execute("select profile from profiles").fetchone() == ("player",)


def test_units_are_queryable(tmp_path):
    from test_history import sample
    from mhur_collector.history import open_db, save

    with closing(open_db(tmp_path / "history")) as db:
        save(db, "p", sample(), "watch")
        assert db.execute(
            "select units from personal where metric='survival_seconds'"
        ).fetchone() == ("seconds",)
        assert db.execute(
            "select units from personal where metric='ranked_points_delta'"
        ).fetchone() == ("points",)
