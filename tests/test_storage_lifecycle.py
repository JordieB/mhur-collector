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


def test_installed_reparse_sweeps_expired_input_and_crash_stage(tmp_path):
    from time import time
    from test_recheck import observe
    from test_workflow import installed

    observe(tmp_path)
    root = tmp_path / "mhur-diagnostics"
    home = tmp_path / "mhur-history"
    owner = (home / "queue.id").read_bytes()
    cache = diagnostics.Cache(root, owner)
    current = next(root.glob("*-*.json"))
    blob = current.read_bytes()
    stamp = str(int(time()) - 86400)
    expired = root / f"{stamp}-{cache.tag(stamp, blob)}.json"
    current.rename(expired)
    orphan = home / "settings-stage-abcdefgh"
    orphan.mkdir(mode=0o700)
    (orphan / "owner.marker").write_bytes(b"MHUR settings stage v1\n")
    (orphan / "settings.part").write_bytes(b"partial")
    result = installed(tmp_path, "reparse", "--profile", "p")
    assert result.returncode == 0 and json.loads(result.stdout)["results"] == []
    assert not expired.exists() and not orphan.exists()


def test_diagnostic_idle_cleanup_failure_retries_without_stopping(tmp_path, monkeypatch):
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
    failed = [False]

    def flaky(cache, *args, **kwargs):
        if now[0] >= stamp + 86400 and not failed[0]:
            failed[0] = True
            raise PermissionError("private fault")
        return original(cache, *args, **kwargs)

    monkeypatch.setattr(diagnostics.Cache, "cleanup", flaky)
    monkeypatch.setattr(mhur, "doctor", lambda: True)
    monkeypatch.setattr(watch, "snapshot", lambda _: (_ for _ in ()).throw(ValueError("idle")))

    def wait(_):
        now[0] += 20
        if now[0] > stamp + 86520:
            raise KeyboardInterrupt

    monkeypatch.setattr(player.time, "sleep", wait)
    assert mhur.main(["start", "--profile", "p", "--diagnostics"]) == 0
    assert failed[0] and not retained.exists()


def test_status_stage_failure_keeps_last_status_and_cleans_work(tmp_path, monkeypatch):
    from pathlib import Path

    root = tmp_path / "cache"
    root.mkdir(mode=0o700)
    recorder = diagnostics.Recorder(root, b"owner")
    before = recorder.path.read_bytes()
    replace = Path.replace

    def fail_once(path, target):
        if target == recorder.path:
            raise OSError("synthetic disk full")
        return replace(path, target)

    monkeypatch.setattr(Path, "replace", fail_once)
    recorder.update("tracking")
    assert recorder.path.read_bytes() == before
    assert not list(root.glob(recorder.cache.work_prefix + "*"))


def test_settings_stage_failure_keeps_settings_and_cleans_work(tmp_path, monkeypatch):
    from argparse import Namespace
    from mhur_collector import settings

    home = tmp_path / "data"
    home.mkdir(mode=0o700)
    settings.configure(home, Namespace(reset=False, steam_base=r"D:\Steam", adapter=None))
    before = (home / "settings.json").read_bytes()

    def fail(*_):
        raise OSError("synthetic disk full")

    monkeypatch.setattr(settings.os, "replace", fail)
    with pytest.raises(OSError):
        settings.configure(home, Namespace(reset=False, steam_base=None, adapter="wi-fi"))
    assert (home / "settings.json").read_bytes() == before
    assert not list(home.glob("settings-stage-*"))


def test_locked_status_read_does_not_stop_update(tmp_path, monkeypatch):
    from pathlib import Path

    root = tmp_path / "cache"
    root.mkdir(mode=0o700)
    recorder = diagnostics.Recorder(root, b"owner")
    opening = Path.open

    def locked(path, *args, **kwargs):
        if path == recorder.path and (args and args[0] == "rb" or kwargs.get("mode") == "rb"):
            raise PermissionError("synthetic sharing violation")
        return opening(path, *args, **kwargs)

    with monkeypatch.context() as blocked:
        blocked.setattr(Path, "open", locked)
        recorder.update("tracking")
    recorder.update("tracking")
    assert json.loads(recorder.path.read_bytes())["state"] == "tracking"


def test_locked_oldest_allows_next_eligible_eviction(tmp_path, monkeypatch):
    from pathlib import Path

    root = tmp_path / "cache"
    root.mkdir(mode=0o700)
    cache = diagnostics.Cache(root, b"owner")
    created = int(diagnostics.time.time()) - 100
    first, second, third = [cache.save({"input": n}, created=created + n) for n in range(3)]
    cap = diagnostics.STATUS_RESERVE + sum(p.stat().st_size for p in (first, second, third))
    unlink = Path.unlink

    def locked(path, *args, **kwargs):
        if path == first:
            raise PermissionError("synthetic sharing violation")
        return unlink(path, *args, **kwargs)

    with monkeypatch.context() as blocked:
        blocked.setattr(diagnostics, "TOTAL_LIMIT", cap)
        blocked.setattr(Path, "unlink", locked)
        newest = cache.save({"input": 4})
        assert first.exists() and not second.exists() and third.exists() and newest.exists()
        assert sum(p.stat().st_size for p in root.iterdir()) + diagnostics.STATUS_RESERVE <= cap


def test_locked_expired_does_not_strand_other_expired_inputs(tmp_path, monkeypatch):
    from pathlib import Path

    root = tmp_path / "cache"
    root.mkdir(mode=0o700)
    cache = diagnostics.Cache(root, b"owner")
    created = int(diagnostics.time.time()) - 100
    paths = [cache.save({"input": n}, created=created + n) for n in range(3)]
    oldest = paths[0]
    iterdir, unlink = Path.iterdir, Path.unlink

    def ordered(path):
        return iter(paths) if path == root else iterdir(path)

    def locked(path, *args, **kwargs):
        if path == oldest:
            raise PermissionError("synthetic sharing violation")
        return unlink(path, *args, **kwargs)

    with monkeypatch.context() as blocked:
        blocked.setattr(Path, "iterdir", ordered)
        blocked.setattr(Path, "unlink", locked)
        blocked.setattr(diagnostics.time, "time", lambda: created + 86500)
        with pytest.raises(OSError):
            cache.cleanup()
        assert oldest.exists() and not any(p.exists() for p in paths[1:])
    monkeypatch.setattr(diagnostics.time, "time", lambda: created + 86500)
    cache.cleanup()
    assert not list(root.iterdir())


def test_blocked_status_stage_does_not_exceed_reserve(tmp_path, monkeypatch):
    root = tmp_path / "cache"
    root.mkdir(mode=0o700)
    recorder = diagnostics.Recorder(root, b"owner")
    retained = recorder.cache.save({"profile": "synthetic"})
    cap = retained.stat().st_size + diagnostics.STATUS_RESERVE
    unlink, replace = diagnostics.os.unlink, diagnostics.os.replace

    def locked_unlink(path, *args, **kwargs):
        if diagnostics.os.path.basename(path) == "health.part":
            raise PermissionError("synthetic sharing violation")
        return unlink(path, *args, **kwargs)

    def locked_replace(source, target, *args, **kwargs):
        if diagnostics.os.path.basename(source) == "health.part":
            raise PermissionError("synthetic sharing violation")
        return replace(source, target, *args, **kwargs)

    with monkeypatch.context() as blocked:
        blocked.setattr(diagnostics, "TOTAL_LIMIT", cap)
        blocked.setattr(diagnostics.os, "unlink", locked_unlink)
        blocked.setattr(diagnostics.os, "replace", locked_replace)
        for _ in range(20):
            recorder.update("tracking")
        total = sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
        assert total <= cap
    recorder.next_check = 0
    recorder.update("stopped")
    assert retained.exists() and not list(root.glob("*/health.part"))
    assert json.loads(recorder.path.read_bytes())["state"] == "stopped"


@pytest.mark.parametrize("fault", ["sealed", "status", "stage"])
def test_locked_item_does_not_strand_other_expired_input(tmp_path, monkeypatch, fault):
    from pathlib import Path
    from mhur_collector import recheck

    root = tmp_path / "cache"
    root.mkdir(mode=0o700)
    recorder = diagnostics.Recorder(root, b"owner")
    cache = recorder.cache
    created = int(diagnostics.time.time()) - 60
    first = cache.save({"item": 1}, created=created)
    other = cache.save({"item": 2}, created=created + 1)
    if fault == "stage":
        stage = root / (cache.work_prefix + "abcdefgh")
        stage.mkdir(mode=0o700)
        locked = stage / "health.part"
        locked.write_bytes(b"partial")
    else:
        locked = recorder.path if fault == "status" else first
    iterdir, read_bytes, unlink = Path.iterdir, Path.read_bytes, Path.unlink

    def ordered(path):
        return (
            iter(sorted(iterdir(path), key=lambda item: item == other))
            if path == root
            else iterdir(path)
        )

    def read(path):
        if path == locked:
            raise PermissionError("synthetic sharing violation")
        return read_bytes(path)

    def remove(path, *args, **kwargs):
        if path == locked:
            raise PermissionError("synthetic sharing violation")
        return unlink(path, *args, **kwargs)

    with monkeypatch.context() as blocked:
        blocked.setattr(Path, "iterdir", ordered)
        blocked.setattr(Path, "read_bytes", read)
        blocked.setattr(Path, "unlink", remove)
        blocked.setattr(diagnostics.time, "time", lambda: created + 86500)
        with pytest.raises(OSError):
            cache.cleanup()
        assert locked.exists() and not other.exists()
        with pytest.raises(OSError):
            cache.save({"item": 3})
        with pytest.raises(OSError):
            list(recheck.selected(root, b"owner", "p"))
