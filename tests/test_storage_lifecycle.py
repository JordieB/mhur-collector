"""Synthetic boundaries for disposable work and opted-in recovery inputs."""

import json

import pytest

from mhur_collector import diagnostics


def test_oldest_evicted_for_total_budget(tmp_path, monkeypatch):
    root = tmp_path / "cache"
    root.mkdir(mode=0o700)
    now = [100]
    monkeypatch.setattr(diagnostics.time, "time", lambda: now[0])
    cache = diagnostics.Cache(root, b"owner")
    first = cache.save({"item": 1})
    now[0] += 1
    second = cache.save({"item": 2})
    monkeypatch.setattr(diagnostics, "TOTAL_LIMIT", first.stat().st_size + second.stat().st_size)
    now[0] += 1
    third = cache.save({"item": 3})
    assert not first.exists() and second.exists() and third.exists()
    assert cache.cleanup() <= diagnostics.TOTAL_LIMIT


def test_annotation_keeps_creation_time_and_pending_copy(tmp_path, monkeypatch):
    root = tmp_path / "cache"
    root.mkdir(mode=0o700)
    now = [100]
    monkeypatch.setattr(diagnostics.time, "time", lambda: now[0])
    cache = diagnostics.Cache(root, b"owner")
    pending = cache.save({"profile": "p", "prediction": {"status": "pending"}})
    now[0] = 200
    recorder = diagnostics.Recorder(root, b"owner")
    original = json.loads(pending.read_bytes())
    recorder.annotate((pending, original), None, ["synthetic"])
    (sealed,) = [p for p in root.glob("*.json") if p != recorder.path]
    assert sealed.name.startswith("100-")
    now[0] = 100 + 86400
    assert cache.cleanup() == 0
    assert not sealed.exists()


def test_orphaned_disposable_directory_recovered_without_foreign_deletion(tmp_path):
    root = tmp_path / "cache"
    root.mkdir(mode=0o700)
    cache = diagnostics.Cache(root, b"owner")
    orphan = root / (cache.work_prefix + "orphan")
    orphan.mkdir(mode=0o700)
    (orphan / "health.part").write_bytes(b"partial")
    cache.cleanup()
    assert not orphan.exists()
    foreign = root / "health-other-orphan"
    foreign.mkdir(mode=0o700)
    (foreign / "health.part").write_bytes(b"private")
    with pytest.raises(ValueError):
        cache.cleanup()
    assert (foreign / "health.part").read_bytes() == b"private"
