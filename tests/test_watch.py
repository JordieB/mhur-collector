"""Only fake Windows metadata and finite, synthetic, in-memory packet feeds."""

import io

import pytest

from test_import import session
from mhur_collector import watch


def test_scoped_pipe(tmp_path, monkeypatch, windows_process_flag):
    assert windows_process_flag is None

    source, _ = session(tmp_path)
    blob = source.read_bytes()
    seen = []

    class Process:
        def __init__(self, cmd, **kwargs):
            assert kwargs["stdout"] == watch.subprocess.PIPE
            seen.append(cmd)
            self.stdout = io.BytesIO(blob)
            self.alive = True

        def poll(self):
            return None if self.alive else 1

        def kill(self):
            self.alive = False

        def wait(self, timeout):
            assert not self.alive

    monkeypatch.setattr(watch.subprocess, "Popen", Process)
    meta = dict(ip="10.0.0.1", adapter="00000000-0000-0000-0000-000000000001")
    with watch.Feed(meta, {12345: 1}) as source:
        source.worker.join(timeout=2)
        batch = source.take()
        assert len(batch) == 6 and batch[0][1][23] == 17
    (command,) = seen
    assert "-f" in command and "12345" in command[command.index("-f") + 1]
    assert command[-2:] == ["-w", "-"]
    with pytest.raises(ValueError):
        with watch.Feed(meta, {}):
            raise AssertionError("unscoped launch")


def test_idle_rotate_and_resume(tmp_path, monkeypatch, capsys):
    from contextlib import closing
    from mhur_collector import history
    from mhur_collector import outbox

    source, side = session(tmp_path)
    from mhur_collector.owned import Scope

    times = Scope.read(side).times
    batch = list(watch.frames(io.BytesIO(source.read_bytes())))
    events = []
    ticks = iter(range(10))
    sizes = iter([[], batch[:1], batch[1:4], batch[4:]])

    class Fake:
        def __init__(self, meta, ports):
            events.append(("started", meta["pid"], ports))
            self.finished = watch.threading.Event()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            events.append("closed")

        def take(self):
            return next(sizes, [])

    snapshots = iter([None, 1, 1, 1, 1, None, 2, 2, 2, 2, None])

    def sample(meta):
        pid = next(snapshots)
        if not pid:
            raise ValueError("lost ownership")
        return dict(pid=pid, started=1, ip="192.0.2.1"), {12345: 1}

    clock = iter([times[0], *[times[0] + 2_000_000_000 + j * 1000000 for j in range(3)]] * 2)
    monkeypatch.setattr(watch, "Feed", Fake)
    monkeypatch.setattr(watch, "snapshot", sample)
    monkeypatch.setattr(watch, "time_ns", lambda: next(clock))
    home = tmp_path / "local"
    outbox.prepare(home)
    with closing(history.open_db(home / "history.sqlite")) as db:
        queue = outbox.Queue(home, db)
        watch.follow("player", queue, lambda _: next(ticks, False) is not False)
        assert capsys.readouterr().out.count("Match result saved") == 2
        assert db.execute("select count(*) from matches").fetchone() == (2,)
        assert events == [
            ("started", 1, {12345: 1}),
            "closed",
            ("started", 2, {12345: 1}),
            "closed",
        ]
        assert not list(queue.root.iterdir())


def test_status_transitions(monkeypatch, capsys, tmp_path):
    from mhur_collector import watchlog
    from contextlib import nullcontext
    from unittest.mock import Mock

    samples = iter([False, False, True, True, True, True, False, False, True])
    reasons = iter(["ownership changed"] * 3 + ["scope lost", "stopped"])
    seconds = iter([1, 2, 31, 32])
    polls = []

    def sample(meta):
        if not next(samples):
            raise ValueError
        return {}, {}

    def start(meta, ports):
        polls.append("start")
        return nullcontext()

    monkeypatch.setattr(watch, "snapshot", sample)
    monkeypatch.setattr(watch, "Feed", start)
    monkeypatch.setattr(watch, "epoch", lambda *_: next(reasons))
    monkeypatch.setattr(watch, "monotonic", lambda: next(seconds), raising=False)
    with watchlog.session(tmp_path):
        watch.follow("player", Mock(), lambda delay: polls.append(delay) is None)
    log = (tmp_path / "watch-debug.log").read_text()
    assert log.count("ownership changed") == 3
    assert log.count("scope lost") == 1
    assert log.count("waiting") == 4
    assert all(line.split()[2] == "DEBUG" for line in log.splitlines())
    assert polls == [1, 1, "start", 1, "start", 1, "start", 1, "start", 1, 1, 1, "start"]
    import re

    lines = capsys.readouterr().out.splitlines()
    assert all(re.match(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d (INFO|WARNING) ", line) for line in lines)
    assert [line.split()[2:4] for line in lines] == [
        ["INFO", "Waiting"],
        ["INFO", "Tracking"],
        ["WARNING", "Some"],
        ["INFO", "Tracking"],
        ["WARNING", "Some"],
        ["INFO", "Tracking"],
        ["INFO", "Waiting"],
        ["INFO", "Tracking"],
    ]
    assert "Ctrl+C" in lines[1] and "resumed" in lines[3]
    assert "ownership" not in " ".join(lines)


def test_private_session_log(tmp_path, monkeypatch, capsys):
    from mhur_collector import watchlog

    path = tmp_path / "watch-debug.log"
    with watchlog.session(tmp_path):
        watchlog.debug("earlier")
    monkeypatch.setattr(watchlog, "LIMIT", 200)
    with watchlog.session(tmp_path):
        for _ in range(12):
            watchlog.debug("current")
    assert path.stat().st_size <= 200
    assert "earlier" not in path.read_text() and "DEBUG current" in path.read_text()
    for kind in ("foreign", "hard", "symbolic"):
        path.unlink()
        other = tmp_path / kind
        other.write_bytes(path_data := b"private data")
        if kind == "foreign":
            path.write_bytes(path_data)
        elif kind == "hard":
            path.hardlink_to(other)
        else:
            path.symlink_to(other)
        with watchlog.session(tmp_path):
            watchlog.debug("ignored")
        assert path.read_bytes() == other.read_bytes() == path_data
        assert "WARNING" in capsys.readouterr().out


def test_debug_categories():
    import sqlite3
    import subprocess
    from mhur_collector import watchlog

    assert watchlog.category(sqlite3.Error("private")) == "sqlite3.Error"
    assert watchlog.category(subprocess.CalledProcessError(1, "private")) == "SubprocessError"


@pytest.mark.parametrize("phase", ["construct", "start", "running"])
def test_interrupt_during_worker_setup(monkeypatch, phase):
    from unittest.mock import Mock

    process = Mock(stdout=io.BytesIO(), poll=Mock(return_value=None))
    monkeypatch.setattr(watch.subprocess, "Popen", Mock(return_value=process))
    worker = Mock(
        ident=1 if phase == "running" else None,
        start=Mock(side_effect=KeyboardInterrupt),
    )
    thread = Mock(
        return_value=worker, side_effect=KeyboardInterrupt if phase == "construct" else None
    )
    monkeypatch.setattr(watch.threading, "Thread", thread)
    meta = dict(ip="192.0.2.1", adapter="00000000-0000-0000-0000-000000000001")
    with pytest.raises(KeyboardInterrupt), watch.Feed(meta, {12345: 1}):
        pytest.fail("unexpected feed")
    process.kill.assert_called_once()
    process.wait.assert_called_once_with(timeout=5)
    assert process.stdout.closed
    assert worker.join.call_count == int(phase == "running")


def test_recorder_early_exit(monkeypatch, tmp_path, capsys):
    from contextlib import nullcontext
    from unittest.mock import Mock
    from mhur_collector import watchlog

    monkeypatch.setattr(watch, "snapshot", lambda meta: ({}, {}))
    monkeypatch.setattr(watch, "Feed", lambda *args: nullcontext())
    monkeypatch.setattr(watch, "epoch", lambda *_: "adapter rotation or interruption")
    with watchlog.invocation("start"), watchlog.session(tmp_path):
        watch.follow("p", Mock(), lambda delay: False)
    warning = capsys.readouterr().out
    assert "reason=feed-ended" in warning and "stage=recording" in warning
    assert "recorder" in warning and "automatically" in warning and "session=" in warning
    assert "reason=feed-ended" in (tmp_path / "watch-debug.log").read_text()


def test_stop_while_waiting(monkeypatch, tmp_path, capsys):
    from mhur_collector import mhur

    def blocked(_):
        raise PermissionError("hidden-example")

    def stop(_):
        raise KeyboardInterrupt

    monkeypatch.setattr(mhur, "doctor", lambda: True)
    monkeypatch.setattr(watch, "snapshot", blocked)
    from mhur_collector import player
    from unittest.mock import Mock

    monkeypatch.setattr(player, "time", Mock(sleep=stop))
    assert mhur.main(["start"]) == 0
    output = capsys.readouterr().out
    assert "reason=game-access" in output and "hidden-example" not in output
    (stopped,) = [line for line in output.splitlines() if "Tracking stopped" in line]
    assert "stage=recording" in stopped
