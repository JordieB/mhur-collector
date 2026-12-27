"""Private temporary evidence, using only generated observations."""

from contextlib import closing
import json
import sqlite3

import pytest

from mhur_collector import history
from mhur_collector import outbox


def test_backup_before_reset(tmp_path):
    from mhur_collector import diagnostics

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
    from mhur_collector import diagnostics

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


def test_watch_before_history_fault(tmp_path, monkeypatch, capsys):
    from mhur_collector import cli as launch
    from mhur_collector import mhur
    from mhur_collector import watch
    from mhur_collector import owned
    import io
    from test_import import session
    from test_occurrence import packets
    from test_synthetic_result import body
    from mhur_collector.leaderboard import put

    root = tmp_path / "mhur-diagnostics"
    root.mkdir(mode=0o700)
    home = tmp_path / "mhur-history"
    outbox.prepare(home)
    log = home / "watch-debug.log"
    log.write_bytes(b"2026-01-01 00:00:00 DEBUG MHUR watch diagnostics v1\n")
    old = log.read_bytes()
    x, n = body()
    invalid = packets((put(x, 16 + 6 * 128 + 32, 32, 99), n))
    source, side = session(tmp_path, [b"unrelated", *invalid, *packets()])
    stamps = iter(owned.Scope.read(side).times)

    class Feed:
        def __init__(self, *args):
            self.source = io.BytesIO(source.read_bytes())
            self.finished = watch.threading.Event()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.source.close()

        def take(self):
            return [] if self.source.tell() else list(watch.frames(self.source))

    def fail(*args):
        raise OSError("unprinted private fault")

    monkeypatch.setattr(mhur, "doctor", lambda: True)
    monkeypatch.setattr(watch, "Feed", Feed)
    monkeypatch.setattr(watch, "time_ns", lambda: next(stamps))
    monkeypatch.setattr(
        watch, "snapshot", lambda meta: (dict(pid=1, started=1, ip="192.0.2.1"), {12345: 1})
    )
    save = history.save
    monkeypatch.setattr(history, "save", fail)
    assert (
        launch.run(
            [
                "start",
                "--profile",
                "p",
                "--local",
                str(tmp_path),
                "--accept-owned-udp",
                "--diagnostics",
            ]
        )
        == 3
    )
    assert "Backup verified" in capsys.readouterr().out
    assert next(home.glob("before-*/watch-debug.log")).read_bytes() == old
    status = json.loads((root / "health.json").read_bytes())
    assert status["state"] == "error" and status["frames"] == 5 and status["saved"] == 2
    records = [json.loads(p.read_bytes()) for p in root.glob("*-*.json")]
    assert len(records) == 2
    assert status["committed"] == 0
    assert all(r["profile"] == "p" and r["pid"] == 1 for r in records)
    from mhur_collector import diagnostics

    with pytest.raises(ValueError):
        diagnostics.Cache(root, b"different installation")
    assert {r["prediction"]["status"] for r in records} == {"completed", "abstained"}
    for record in records:
        assert all(a < ns <= b for ns, a, b, _, _ in record["parts"])
        assert len(record["parts"]) == 2
        if record["prediction"]["status"] == "abstained":
            assert "profile count" in record["prediction"]["issues"]
            assert any(
                code.startswith("place: unchecked ranked sum")
                for code in record["prediction"]["issues"]
            )
        assert "192.0.2.1" not in str(record)
    assert len(list((home / "pending").glob("*.failed"))) == 1

    # Resume with the same synthetic inputs. Interrupt after the second scope proof.
    from test_player import invoke

    monkeypatch.setattr(history, "save", save)
    stamps = iter(owned.Scope.read(side).times)

    def interrupt():
        try:
            return next(stamps)
        except StopIteration:
            raise KeyboardInterrupt from None

    monkeypatch.setattr(watch, "time_ns", interrupt)
    args = ["--profile", "p", "--local", str(tmp_path)]
    assert launch.run(["start", *args, "--accept-owned-udp", "--diagnostics"]) == 0
    assert "Tracking stopped" in capsys.readouterr().out
    assert not list((home / "pending").iterdir())
    assert len(invoke(tmp_path, "history")["history"]) == 1
    detail = invoke(tmp_path, "detail", "1")
    assert invoke(tmp_path, "reparse")["results"]
    assert launch.run(["clear-cache", *args]) == 0
    assert not list(root.glob("*-*.json"))
    assert invoke(tmp_path, "detail", "1") == detail


def test_lock_precedes_upgrade_and_log_reset(tmp_path, monkeypatch):
    from mhur_collector import cli as launch
    from mhur_collector import migrations
    from mhur_collector import mhur

    home = tmp_path / "mhur-history"
    outbox.prepare(home)
    path = home / "history.sqlite"
    with closing(sqlite3.connect(path)) as db:
        with monkeypatch.context() as patch:
            patch.setattr(migrations, "STEPS", migrations.STEPS[:1])
            migrations.upgrade(db)
    args = [
        "start",
        "--profile",
        "p",
        "--local",
        str(tmp_path),
        "--accept-owned-udp",
        "--diagnostics",
    ]
    monkeypatch.setattr(mhur, "doctor", lambda: False)
    with (home / "writer.lock").open("a+b") as handle:
        mhur.operation_lock(handle)
        assert launch.run(args) == 3
        with closing(sqlite3.connect(path)) as db:
            assert db.execute("pragma user_version").fetchone() == (1,)
        assert not list(home.glob("before-*"))
    assert launch.run(args) == 3
    with closing(sqlite3.connect(next(home.glob("before-*/history.sqlite")))) as db:
        assert db.execute("pragma user_version").fetchone() == (1,)
    health = tmp_path / "mhur-diagnostics" / "health.json"
    assert json.loads(health.read_bytes())["state"] == "error"


def test_setup_failure(tmp_path, monkeypatch):
    from mhur_collector import cli as launch
    from mhur_collector import mhur

    root = tmp_path / "mhur-diagnostics"
    root.mkdir(mode=0o700)
    monkeypatch.setattr(mhur, "doctor", lambda: False)
    assert (
        launch.run(
            [
                "start",
                "--profile",
                "p",
                "--local",
                str(tmp_path),
                "--accept-owned-udp",
                "--diagnostics",
            ]
        )
        == 3
    )
    assert json.loads((root / "health.json").read_bytes())["state"] == "error"


def test_interrupted_health_update(tmp_path):
    from mhur_collector import diagnostics

    root = tmp_path / "temporary"
    root.mkdir(mode=0o700)
    first = diagnostics.Recorder(root, b"fake")
    stale = root / "health.part"
    stale.write_bytes(first.path.read_bytes())
    second = diagnostics.Recorder(root, b"fake")
    second.update("tracking")
    assert stale.exists() and json.loads(second.path.read_bytes())["state"] == "tracking"
    second.path.unlink()
    second.path.hardlink_to(stale)
    with pytest.raises(ValueError):
        second.update("stopped")
    assert json.loads(stale.read_bytes())["state"] == "startup"


def test_recover_private_write(tmp_path, monkeypatch):
    from mhur_collector import diagnostics
    from pathlib import Path

    root = tmp_path / "cache"
    root.mkdir(mode=0o700)
    stale = root / "health.part"
    stale.touch()
    cache = diagnostics.Cache(root, b"synthetic")

    def crash(*args):
        raise PermissionError()

    with monkeypatch.context() as patch:
        patch.setattr(Path, "rename", crash)
        with pytest.raises(PermissionError):
            cache.save({"fake": True})
    assert not list(root.glob("*.json"))
    cache.cleanup()
    assert json.loads(next(root.glob("*.json")).read_bytes()) == {"fake": True}
    assert stale.read_bytes() == b""
    with monkeypatch.context() as patch:
        patch.setattr(diagnostics.os, "fsync", crash)
        with pytest.raises(PermissionError):
            cache.save({"fake": False})
    next(root.glob("result-*.part")).write_bytes(b"")
    cache.cleanup()
    assert not list(root.glob("result-*.part"))
    assert len(list(root.glob("*.json"))) == 1


def test_pressure_separate_from_database(tmp_path, monkeypatch, capsys):
    from mhur_collector import diagnostics
    from mhur_collector import watch
    from test_occurrence import packets

    root = tmp_path / "private"
    root.mkdir(mode=0o700)
    recorder = diagnostics.Recorder(root, b"fake")
    monkeypatch.setattr(diagnostics, "LIMIT", 1)
    stream = watch.Stream()
    first, last = packets()
    flow = (1, 2, 3, b"peer", 4)
    assert not stream.push(flow, 5, first, recorder, (5, 3, 9))
    (result,) = stream.push(flow, 6, last, recorder, (6, 3, 9))
    assert result["values"]["place"] == 2 and recorder.stats["saved"] == 0
    assert recorder.stats["gaps"] == 1 and "WARNING" in capsys.readouterr().out


def test_duplicate_at_capacity(tmp_path, monkeypatch):
    from mhur_collector import diagnostics

    root = tmp_path / "dedup"
    root.mkdir(mode=0o700)
    monkeypatch.setattr(diagnostics.time, "time", lambda: 123)
    cache = diagnostics.Cache(root, b"fake")
    cache.save({"synthetic": 1})
    (path,) = root.iterdir()
    data = path.read_bytes()
    monkeypatch.setattr(diagnostics, "LIMIT", len(data))
    cache.save({"synthetic": 1})
    tag = cache.tag("123", path.stem.split("-")[1].encode())
    stale = root / f"result-{path.stem}-{tag}.part"
    stale.write_bytes(data)
    assert cache.cleanup() == len(data)
    assert not stale.exists() and path.read_bytes() == data
    stale.write_bytes(data)
    path.write_bytes(b"foreign")
    with pytest.raises(ValueError):
        cache.cleanup()
    assert stale.read_bytes() == data and path.read_bytes() == b"foreign"


@pytest.mark.parametrize(
    "change",
    [
        {"other": "foreign"},
        {"state": "invalid"},
        {"frames": True},
        {"saved": -1},
        {"committed": 1.5},
        {"timestamp": 0},
        {"gaps": 2**63},
    ],
)
def test_only_replace_complete_status(tmp_path, change):
    from mhur_collector import diagnostics

    root = tmp_path / "private"
    root.mkdir(mode=0o700)
    first = diagnostics.Recorder(root, b"local")
    genuine = first.path.read_bytes()
    foreign = json.dumps(dict(json.loads(genuine), **change)).encode()
    array = json.dumps(list(json.loads(genuine).items())).encode()
    for body in (
        b'{"kind":"watch/1","other":"foreign"}',
        foreign,
        array,
        b'{"frames":0,' + genuine[1:],
    ):
        first.path.write_bytes(body)
        with pytest.raises(ValueError):
            diagnostics.Recorder(root, b"local")
        assert first.path.read_bytes() == body
        with pytest.raises(ValueError):
            first.update("tracking")
        assert first.path.read_bytes() == body
    first.path.write_bytes(genuine)
    diagnostics.Recorder(root, b"local").update("stopped")
    assert json.loads(first.path.read_bytes())["state"] == "stopped"


def test_interrupt_during_status_publication(tmp_path, monkeypatch):
    from pathlib import Path
    from mhur_collector import diagnostics

    home = tmp_path / "home"
    root = tmp_path / "private"
    outbox.prepare(home)
    replace = Path.replace
    status = root / "health.json"

    def interrupt(temp, dest):
        if dest == status and json.loads(temp.read_bytes())["state"] == "tracking":
            raise KeyboardInterrupt
        return replace(temp, dest)

    monkeypatch.setattr(Path, "replace", interrupt)
    with (
        pytest.raises(KeyboardInterrupt),
        diagnostics.session(home, root, b"test", "p") as recorder,
    ):
        recorder.update("tracking")
    assert json.loads(status.read_bytes())["state"] == "stopped"
    assert not list(root.glob("health-*.part"))
    diagnostics.validate_status(status)
