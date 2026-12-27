"""Exercise the real isolated launcher across independent processes."""

import json
import subprocess
import sys

from test_import import session
from test_workflow import isolated


def output(root, *commands):
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-m",
            "mhur_collector",
            *commands,
            "--profile",
            "p",
        ],
        env=isolated(root),
        capture_output=True,
        text=True,
        timeout=8,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def invoke(root, *commands):
    options = ["--json"] if commands[0] in ("history", "detail") else []
    result = json.loads(output(root, *commands, *options))
    assert isinstance(result, dict)
    return result


def seed(root, raw, side, profile="p", budget=1048576):
    from contextlib import closing
    from mhur_collector import imports, outbox, history, mhur

    home = root / "mhur-history"
    outbox.prepare(home)
    with (
        (home / "writer.lock").open("a+b") as lock,
        closing(history.open_db(home / "history.sqlite")) as db,
    ):
        lock.seek(0)
        mhur.operation_lock(lock)
        queue = outbox.Queue(home, db, budget)
        queue.retry(profile)
        queue.check_space()
        return imports.replay(raw, side, profile, queue)


def test_away_from_sources(tmp_path):
    raw, side = session(tmp_path)
    first = seed(tmp_path, raw, side)
    assert first["observations"] == 3
    raw.unlink()
    side.unlink()
    listing = invoke(tmp_path, "history")
    assert len(listing["history"]) == 2
    assert invoke(tmp_path, "history")["summary"]["positive"] == 2
    key = listing["history"][0]["id"]
    row = invoke(tmp_path, "detail", str(key))
    assert row["cards"]["kos"] == ["own", 4]
    assert not list((tmp_path / "mhur-history" / "pending").iterdir())


def test_interrupted_adapter_retries_from_disk(tmp_path, monkeypatch, capsys):
    from mhur_collector import cli as launch
    from mhur_collector import mhur
    from mhur_collector import watch
    from mhur_collector import history
    import threading
    from test_import import session
    from mhur_collector.owned import Scope

    raw, side = session(tmp_path)
    t0, t1 = Scope.read(side).times

    class Source:
        finished = threading.Event()

        def __init__(self, *args):
            self.source = raw.open("rb")

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.source.close()

        def take(self):
            return [] if self.source.tell() else list(watch.frames(self.source))

    monkeypatch.setattr(mhur, "doctor", lambda: True)
    monkeypatch.setattr(watch, "Feed", Source)
    monkeypatch.setattr(
        watch, "snapshot", lambda meta: (dict(pid=1, started=1, ip="192.0.2.1"), {12345: 1})
    )
    stamps = iter([t0, t1])
    monkeypatch.setattr(watch, "time_ns", lambda: next(stamps))
    (tmp_path / "mhur-history").mkdir(mode=0o700)
    args = ["--profile", "p"]

    def fail(*args):
        raise OSError("simulated write fault")

    with monkeypatch.context() as fault:
        fault.setattr(history, "save", fail)
        assert launch.run(["start", *args]) == 3
    output_log = capsys.readouterr()
    assert "ERROR" in output_log.out and not output_log.err
    debug = (tmp_path / "mhur-history" / "watch-debug.log").read_text()
    assert "save failed: OSError" in debug and "simulated write fault" not in debug
    folder = tmp_path / "mhur-history" / "pending"
    assert len(list(folder.glob("*.failed"))) == 1
    assert invoke(tmp_path, "history")["summary"]["completed"] == 0
    raw.unlink()
    side.unlink()
    assert launch.run(["reparse", *args]) == 0
    assert not list(folder.iterdir())
    assert invoke(tmp_path, "history")["summary"]["completed"] == 1


def test_profile_conflicts_and_budget(tmp_path):
    import pytest

    raw, side = session(tmp_path)
    assert seed(tmp_path, raw, side, "a")
    with pytest.raises(ValueError):
        seed(tmp_path, raw, side, "b")
    assert seed(tmp_path, raw, side, "a")
    assert not list((tmp_path / "mhur-history" / "pending").iterdir())
    with pytest.raises(ValueError):
        seed(tmp_path, raw, side, "a", budget=10)


def test_human_view(tmp_path, capsys):
    from test_example import example

    example(tmp_path)

    def read(*args):
        return output(tmp_path, *args)

    view = read("history")
    assert "2/3 (66.7%)" in view and "3/4 (75.0%)" in view
    from contextlib import closing
    from argparse import Namespace
    from mhur_collector import history, readout

    def window(since, until):
        with closing(history.open_db(tmp_path / "mhur-history" / "history.sqlite")) as db:
            data = history.report(db, "p", since, until)
        args = Namespace(
            profile="p", command="history", from_ns=since, until_ns=until, category=None
        )
        readout.display(data, args)
        return capsys.readouterr().out

    view = window(readout.bound("2026-01-01T00:00:00Z"), 2**63 - 1)
    assert "2/3 (66.7%)" in view and "3/4 (75.0%)" in view and "2026-01-01" in view
    assert "unavailable" in window(0, readout.bound("2024-01-01T00:00:00Z"))
    assert "own 4" in read("detail", "1")


def test_exact_time():
    from mhur_collector import readout
    import pytest

    value = readout.bound("2026-02-04T16:00:02.034000001Z")
    assert value % 10**9 == 34_000_001
    assert readout.bound(readout.utc(value)) == value
    for bad in ("2026-02-04", "2026-02-04T00:00:00.1234567890Z"):
        with pytest.raises(ValueError):
            readout.bound(bad)


def test_watch_checks_and_stop(tmp_path, monkeypatch, capsys):
    from mhur_collector import cli as launch
    from mhur_collector import mhur
    from mhur_collector import watch

    (tmp_path / "mhur-history").mkdir(mode=0o700)
    args = ["start", "--profile", "privatealias"]
    monkeypatch.setattr(mhur.capture, "supported_shutdown", lambda: False)
    assert launch.run(args) == 3
    path = tmp_path / "mhur-history" / "watch-debug.log"
    console = capsys.readouterr()
    assert "ERROR" in console.out and "README" in console.out
    assert not console.err and "Npcap" not in console.out
    assert "Npcap" in path.read_text() and "privatealias" not in path.read_text()
    assert not mhur.doctor()
    assert "Npcap" in capsys.readouterr().out
    monkeypatch.setattr(mhur, "doctor", lambda: True)

    def stop(*args):
        raise KeyboardInterrupt

    monkeypatch.setattr(watch, "follow", stop)
    assert launch.run(args) == 0
    assert "INFO Tracking stopped" in capsys.readouterr().out
    assert "Npcap" not in path.read_text()
