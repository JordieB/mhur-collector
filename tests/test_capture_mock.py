"""Mocked capture lifecycles and generated storage."""

import io
import time

import pytest

from mhur_collector import continuous
from mhur_collector import demo
from mhur_collector import durable_capture
from mhur_collector import retention


class Process:
    def __init__(self, *args, **_kwargs):
        self.stdout = io.BytesIO(demo.packet())
        self.returncode = 0
        self.pid = 1

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def poll(self):
        return self.returncode

    def kill(self):
        self.returncode = 1

    def wait(self, timeout):
        assert timeout > 0
        return self.returncode


def test_scoped_segment_and_run(tmp_path, monkeypatch):
    meta = dict(ip="192.0.2.1", adapter="00000000-0000-0000-0000-000000000001")
    snap = ({12345: 1}, set())
    monkeypatch.setattr(durable_capture, "scope", lambda _: snap)
    monkeypatch.setattr(durable_capture.subprocess, "Popen", Process)
    reason, size = durable_capture.segment(
        tmp_path / "segment", meta, snap, time.monotonic() + 30, 1000000, lambda: False
    )
    assert reason == "unexpected exit" and size > 0
    assert retention.audit(tmp_path / "segment")["checkpointed"] == 1
    binary = tmp_path / "dumpcap"
    binary.write_bytes(b"synthetic")
    monkeypatch.setattr(durable_capture, "EXE", binary)
    monkeypatch.setattr(durable_capture, "PIN", retention.digest(b"synthetic"))
    monkeypatch.setattr(durable_capture, "identity", lambda: meta)
    monkeypatch.setattr(durable_capture, "scope", lambda _: ({}, set()))
    monkeypatch.setattr(retention, "ROOT", tmp_path)
    durable_capture.run()
    assert len(list(tmp_path.glob("session-*"))) == 1


def test_continuous_capture_mocked(tmp_path, monkeypatch):
    meta = dict(ip="192.0.2.1", adapter="00000000-0000-0000-0000-000000000001")
    monkeypatch.setattr(retention, "ROOT", tmp_path)
    monkeypatch.setattr(continuous.o, "sha", lambda _: continuous.d.PIN)
    monkeypatch.setattr(continuous.d, "identity", lambda: meta)
    monkeypatch.setattr(continuous.d, "current", lambda _: meta)
    monkeypatch.setattr(continuous, "tail", lambda *_: None)
    monkeypatch.setattr(continuous.subprocess, "Popen", Process)
    monkeypatch.setattr(continuous, "supervise", lambda *_: "explicit stop")
    root, reason = continuous.capture()
    assert reason == "explicit stop" and (root / "closed.json").is_file()


def test_storage_replay_conflict_and_partial(tmp_path):
    identity = {"local": "192.0.2.1"}
    root = tmp_path / "projection"
    first = retention.ingest(io.BytesIO(demo.packet()), root, identity)
    assert first["persisted"] == 1
    assert retention.ingest(io.BytesIO(demo.packet()), root, identity)["persisted"] == 1
    with pytest.raises(ValueError):
        retention.ingest(io.BytesIO(demo.packet()), root, {"local": "192.0.2.2"})
    partial = retention.ingest(io.BytesIO(demo.packet()[:-3]), tmp_path / "partial", identity)
    assert partial["gaps"]
