"""Synthetic offline checks. No live capture or private files."""

import json
from pathlib import Path

import pytest

from mhur_collector import demo
from mhur_collector import framing
from mhur_collector import leaderboard
from mhur_collector import match_export
from mhur_collector import owned
from mhur_collector import retention
from mhur_collector import results_v3


def test_synthetic_packet_scope(tmp_path: Path):
    raw = tmp_path / "synthetic.pcapng"
    raw.write_bytes(demo.packet())
    log = tmp_path / "ownership.jsonl"
    samples = [
        dict(
            pid=1,
            started=1,
            local="192.0.2.1",
            udp=[[12345, 1]],
            utc=f"2026-01-01T00:00:0{i}+00:00",
        )
        for i in (0, 5)
    ]
    log.write_text("".join(json.dumps(s) + "\n" for s in samples), encoding="utf-8")
    scope = owned.Scope.read(log)
    stats = owned.counters()
    with raw.open("rb") as stream:
        _, scale = retention.header(stream)
        rows = list(owned.blocks(stream, scale, scope, stats))
    assert len(rows) == 1
    assert stats["owned"] == 1
    report = results_v3.run(raw, log)
    assert report["result"]["status"] == "abstain"
    assert report["candidates"] == 0
    assert match_export.normalize(report, "raw", {})["schema"] == "personal-match/1"


def test_synthetic_scope_rejects_identity_change():
    scope = owned.Scope()
    row = dict(pid=1, started=1, local="192.0.2.1", udp=[], utc="2026-01-01T00:00:00+00:00")
    scope.add(row)
    with pytest.raises(ValueError):
        scope.add(dict(row, pid=2, utc="2026-01-01T00:00:01+00:00"))
    with pytest.raises(ValueError):
        scope.add(row)


def test_synthetic_bit_fields():
    word = leaderboard.put(0, 3, 8, 123)
    assert framing.u(word, 3, 8) == 123
    assert framing.signed(0xFFFFFFFF, 0) == -1
    assert framing.real(0x3F800000, 0) == 1.0
    with pytest.raises(ValueError):
        framing.decode(0)
    with pytest.raises(ValueError):
        framing.at([], 0)
    assert framing.at([(1, 0, 2, 10, 5)], 4)["udp_payload_bit"] == 9
    assert list(framing.tables(0, 0)) == []


def test_synthetic_export(tmp_path, monkeypatch):
    monkeypatch.setattr(retention, "ROOT", tmp_path)
    monkeypatch.setattr(
        results_v3,
        "run",
        lambda *_: {
            "result": {
                "status": "abstain",
                "values": {"damage": None},
                "reasons": {"damage": "unknown"},
            },
            "ownership_gaps": [],
            "truncated": 0,
        },
    )
    raw = tmp_path / "synthetic.pcapng"
    raw.write_bytes(b"")
    side = tmp_path / "ownership.jsonl"
    side.write_text("", encoding="utf-8")
    assert match_export.replay(raw, side, False) == 2
    assert len(list((tmp_path / "exports").glob("*.json"))) == 1
