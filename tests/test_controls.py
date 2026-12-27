"""Exercise capture controls with mocks and synthetic metadata only."""

import queue
from pathlib import Path

from mhur_collector import continuous
from mhur_collector import durable_capture
import pytest
from mhur_collector import mhur
from mhur_collector import retention


def test_command_scopes():
    meta = dict(adapter="00000000-0000-0000-0000-000000000001", ip="192.0.2.1")
    raw = Path("synthetic.pcapng")
    command = continuous.command(meta, raw)
    assert "-f" not in command
    assert str(raw) in command
    scoped = durable_capture.command(meta, ({12345: 1}, set()), 10, 1000000)
    assert "-f" in scoped and "12345" in scoped[scoped.index("-f") + 1]


class StoppedProcess:
    pid = 1

    def __init__(self, code=None):
        self.returncode = code

    def poll(self):
        return self.returncode

    def kill(self):
        pass

    def wait(self, timeout):
        assert timeout > 0
        self.returncode = 1
        return 1


def test_supervisor_explicit_stop(tmp_path, monkeypatch):
    monkeypatch.setattr(continuous, "sample", lambda meta: {"pid": 1})
    monkeypatch.setattr(continuous, "supported_shutdown", lambda: True)
    proc = StoppedProcess()
    (tmp_path / "STOP").touch()
    inbox = queue.Queue()
    assert continuous.supervise({}, tmp_path, proc, 0, inbox, clock=lambda: 0) == "explicit stop"
    assert inbox.get() == {"pid": 1}
    assert inbox.get() is None


def test_supervisor_cap(tmp_path, monkeypatch):
    proc = StoppedProcess(0)
    inbox = queue.Queue()
    assert continuous.supervise({}, tmp_path, proc, 0, inbox, clock=lambda: 1801) == "cap"
    assert inbox.get() is None


def test_launch_and_doctor(monkeypatch):
    monkeypatch.setattr(mhur.capture, "supported_shutdown", lambda: False)
    assert not mhur.doctor()
    monkeypatch.setattr(mhur.capture, "capture", lambda: (_ for _ in ()).throw(AssertionError()))
    with pytest.raises(SystemExit):
        mhur.main(["start", "--accept-private-raw"])


def test_stop_only_existing_session(tmp_path, monkeypatch):
    monkeypatch.setattr(retention, "ROOT", tmp_path)
    name = "continuous-" + "0" * 32
    root = tmp_path / name
    root.mkdir()
    (root / "session.json").write_text("{}")
    assert mhur.stop(name) == 0
    assert (root / "STOP").exists()
