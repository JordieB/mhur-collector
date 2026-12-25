"""Exercise remaining control paths without launching capture."""

import json
import queue

from mhur_collector import continuous
from mhur_collector import demo
from mhur_collector import durable_capture as d
from mhur_collector import cli as launch
from mhur_collector import retention


def test_demo_is_temporary(tmp_path, monkeypatch):
    monkeypatch.setattr(retention, "ROOT", tmp_path)
    assert launch.run(["demo"]) == 2
    assert retention.ROOT == tmp_path
    assert not list(tmp_path.iterdir())


def test_tail_success_and_failure(tmp_path, monkeypatch):
    raw = tmp_path / "raw.pcapng"
    raw.write_bytes(demo.packet())
    inbox = queue.Queue()
    for i in (0, 5):
        inbox.put(
            dict(
                pid=1,
                started=1,
                local="192.0.2.1",
                udp=[[12345, 1]],
                utc=f"2026-01-01T00:00:0{i}+00:00",
            )
        )
    inbox.put(None)
    calls = []
    monkeypatch.setattr(continuous.o, "store", lambda *args: calls.append(args))
    continuous.tail(raw, tmp_path, inbox)
    assert len(calls) == 1
    empty = queue.Queue()
    empty.put(None)
    continuous.tail(raw, tmp_path, empty)
    assert list(tmp_path.glob("event-*.json"))


def test_sample_and_shutdown(tmp_path, monkeypatch):
    monkeypatch.setattr(d, "scope", lambda _: ({12345: 1}, set()))
    meta = dict(pid=1, started=1, ip="192.0.2.1")
    row = continuous.sample(meta)
    assert row["udp"] == [(12345, 1)]
    from test_controls import StoppedProcess

    proc = StoppedProcess(0)
    inbox = queue.Queue()
    assert continuous.supervise(meta, tmp_path, proc, 0, inbox, clock=lambda: 0) == "native exit"
    assert inbox.get()["pid"] == 1
    assert inbox.get() is None
    (event,) = tmp_path.glob("event-*.json")
    assert json.loads(event.read_text())["reason"] == "native exit"


def test_scoped_rotation(tmp_path, monkeypatch):
    binary = tmp_path / "capture"
    binary.write_bytes(b"test")
    monkeypatch.setattr(d, "EXE", binary)
    monkeypatch.setattr(d, "PIN", retention.digest(b"test"))
    monkeypatch.setattr(d, "identity", lambda: {"ip": "192.0.2.1"})
    monkeypatch.setattr(retention, "ROOT", tmp_path)
    scopes = iter([({12345: 1}, set()), ({12345: 1, 12346: 2}, set()), ({}, set())])
    monkeypatch.setattr(d, "scope", lambda _: next(scopes))

    def segment(root, *_):
        root.mkdir()
        return "scope change", 100

    monkeypatch.setattr(d, "segment", segment)
    d.run()
    (session,) = tmp_path.glob("session-*")
    assert len(list(session.glob("segment-*"))) == 1
    assert len(list(session.glob("event-*.json"))) == 2
