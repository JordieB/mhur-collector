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
    monkeypatch.setattr(
        diagnostics,
        "TOTAL_LIMIT",
        first.stat().st_size + second.stat().st_size + 1536,
        raising=False,
    )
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
    orphan = root / ("health-" + cache.tag("0", b"health") + "-abcdefgh")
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


def test_lookalike_status_work_survives(tmp_path):
    root = tmp_path / "cache"
    root.mkdir(mode=0o700)
    cache = diagnostics.Cache(root, b"owner")
    lookalike = root / (cache.work_prefix + "backup")
    lookalike.mkdir(mode=0o700)
    (lookalike / "health.part").write_bytes(b"private")
    with pytest.raises(ValueError):
        cache.cleanup()
    assert (lookalike / "health.part").read_bytes() == b"private"


def test_idle_start_expires_cache_without_diagnostics(tmp_path, monkeypatch):
    from mhur_collector import mhur, player, watch
    from test_recheck import observe

    observe(tmp_path)
    root = tmp_path / "mhur-diagnostics"
    retained = next(root.glob("*-*.json"))
    now = [int(retained.name.split("-")[0]) + 86399]
    monkeypatch.setattr(diagnostics.time, "time", lambda: now[0])
    monkeypatch.setattr(diagnostics.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(mhur, "doctor", lambda: True)
    monkeypatch.setattr(watch, "snapshot", lambda _: (_ for _ in ()).throw(ValueError("idle")))

    def wait(_):
        now[0] += 20
        if now[0] > int(retained.name.split("-")[0]) + 86450:
            raise KeyboardInterrupt

    monkeypatch.setattr(player.time, "sleep", wait)
    assert mhur.main(["start", "--profile", "p"]) == 0
    assert not retained.exists()


def test_reparse_selection_rechecks_expiry_after_sweep(tmp_path, monkeypatch):
    from mhur_collector import recheck
    from test_recheck import observe

    observe(tmp_path)
    root = tmp_path / "mhur-diagnostics"
    path = next(root.glob("*-*.json"))
    stamp = int(path.name.split("-")[0])
    calls = iter((stamp + 86399, stamp + 86400))
    monkeypatch.setattr(diagnostics.time, "time", lambda: next(calls))
    owner = (tmp_path / "mhur-history" / "queue.id").read_bytes()
    assert list(recheck.selected(root, owner, "p")) == []
    assert not path.exists()


def test_clear_never_deletes_unauthenticated_expired_lookalike(tmp_path):
    from mhur_collector import recheck
    from test_recheck import observe

    observe(tmp_path)
    root = tmp_path / "mhur-diagnostics"
    owner = (tmp_path / "mhur-history" / "queue.id").read_bytes()
    foreign = root / ("1-" + "0" * 64 + ".json")
    foreign.write_bytes(b"private")
    with pytest.raises(ValueError):
        recheck.clear(root, owner, "p")
    assert foreign.read_bytes() == b"private"


def test_settings_stage_orphan_is_disposable(tmp_path):
    from mhur_collector import mhur

    home = tmp_path / "mhur-history"
    home.mkdir(mode=0o700)
    orphan = home / "settings-stage-abcdefgh"
    orphan.mkdir(mode=0o700)
    (orphan / "owner.marker").write_bytes(b"MHUR settings stage v1\n")
    (orphan / "settings.part").write_bytes(b"partial")
    assert mhur.main(["settings"]) == 0
    assert not orphan.exists()
    foreign = home / "settings-stage-backup"
    foreign.mkdir(mode=0o700)
    (foreign / "settings.part").write_bytes(b"private")
    assert mhur.main(["settings"]) == 0
    assert (foreign / "settings.part").read_bytes() == b"private"


@pytest.mark.parametrize("failure_call", [1, 2])
def test_plain_start_retries_failed_cleanup_while_idle(tmp_path, monkeypatch, failure_call):
    from mhur_collector import mhur, player, watch
    from test_recheck import observe

    observe(tmp_path)
    root = tmp_path / "mhur-diagnostics"
    retained = next(root.glob("*-*.json"))
    stamp = int(retained.name.split("-")[0])
    now = [stamp + 86399]
    monkeypatch.setattr(diagnostics.time, "time", lambda: now[0])
    monkeypatch.setattr(diagnostics.time, "monotonic", lambda: now[0])
    original = diagnostics.Cache.cleanup
    calls = [0]

    def flaky(cache, *args, **kwargs):
        calls[0] += 1
        if calls[0] == failure_call:
            raise OSError("private fault")
        return original(cache, *args, **kwargs)

    monkeypatch.setattr(diagnostics.Cache, "cleanup", flaky)
    monkeypatch.setattr(mhur, "doctor", lambda: True)
    monkeypatch.setattr(watch, "snapshot", lambda _: (_ for _ in ()).throw(ValueError("idle")))

    def wait(_):
        now[0] += 20
        if now[0] > stamp + 86500:
            raise KeyboardInterrupt

    monkeypatch.setattr(player.time, "sleep", wait)
    assert mhur.main(["start", "--profile", "p"]) == 0
    assert calls[0] > failure_call and not retained.exists()


def test_clear_recovers_owned_status_work(tmp_path):
    from mhur_collector import mhur
    from test_recheck import observe

    observe(tmp_path)
    root = tmp_path / "mhur-diagnostics"
    owner = (tmp_path / "mhur-history" / "queue.id").read_bytes()
    cache = diagnostics.Cache(root, owner)
    orphan = root / (cache.work_prefix + "abcdefgh")
    orphan.mkdir(mode=0o700)
    (orphan / "health.part").write_bytes(b"partial")
    assert mhur.main(["clear-cache", "--profile", "p"]) == 0
    assert not orphan.exists()


def test_empty_clear_recovers_settings_stage_under_lock(tmp_path):
    from mhur_collector import mhur

    home = tmp_path / "mhur-history"
    home.mkdir(mode=0o700)
    (home / "writer.lock").touch()
    orphan = home / "settings-stage-abcdefgh"
    orphan.mkdir(mode=0o700)
    (orphan / "owner.marker").write_bytes(b"MHUR settings stage v1\n")
    (orphan / "settings.part").write_bytes(b"partial")
    assert mhur.main(["clear-cache"]) == 0
    assert not orphan.exists()
    assert not (tmp_path / "mhur-diagnostics").exists()
