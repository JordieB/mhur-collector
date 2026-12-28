import os
from pathlib import Path
import subprocess
import sys

from test_recheck import observe


def isolated(root, legacy=None):
    env = dict(
        os.environ,
        HOME=str(root),
        LOCALAPPDATA=str(root),
        USERPROFILE=str(root),
        XDG_DATA_HOME=str(root / "data"),
        XDG_CACHE_HOME=str(root / "cache"),
    )

    env.pop("MHUR_LEGACY_PARENT", None)
    if legacy is not None:
        env["MHUR_LEGACY_PARENT"] = str(legacy)
    return env


def installed(root, *args, parent=None, legacy=None):
    binary = Path(sys.executable).with_name(
        "mhur-collector.exe" if os.name == "nt" else "mhur-collector"
    )
    return subprocess.run(
        [str(binary), *args],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=10,
        env=isolated(parent or root, legacy),
    )


def test_commands(tmp_path):
    result = installed(tmp_path, "--help")
    assert result.returncode == 0
    assert "{start,history,detail,reparse,clear-cache,settings}" in result.stdout
    assert installed(tmp_path, "start", "--profile", "p", "--accept-owned-udp").returncode == 2


def test_installed_recovery(tmp_path):
    observe(tmp_path)
    for command in (
        "reparse",
        "reparse",
        "history",
        "detail",
        "clear-cache",
        "clear-cache",
        "detail",
    ):
        args = ["1"] if command == "detail" else []
        result = installed(tmp_path, command, *args, "--profile", "p")
        assert result.returncode == 0, result.stderr
        if command == "detail":
            assert "own" in result.stdout
    assert not list((tmp_path / "mhur-diagnostics").glob("*-*.json"))


def test_missing_root(tmp_path):
    for _ in range(2):
        for command in ("clear-cache", "reparse"):
            assert installed(tmp_path, command, "--profile", "p").returncode == 0


def test_parser_fault(tmp_path, monkeypatch):
    from mhur_collector import occurrence
    import pytest

    def fault(*args, **kwargs):
        assert list((tmp_path / "mhur-diagnostics").glob("*-*.json"))
        raise RuntimeError("synthetic fault")

    with monkeypatch.context() as broken:
        broken.setattr(occurrence, "completion", fault)
        with pytest.raises(RuntimeError):
            observe(tmp_path)
    assert list((tmp_path / "mhur-diagnostics").glob("*-*.json"))
    result = installed(tmp_path, "reparse", "--profile", "p")
    assert result.returncode == 0
    assert "completed" in result.stdout


def test_clear_selective(tmp_path):
    from contextlib import closing
    from mhur_collector import diagnostics, history, outbox

    record, _ = observe(tmp_path)
    home = tmp_path / "mhur-history"
    cache = tmp_path / "mhur-diagnostics"
    with closing(history.open_db(home / "history.sqlite")) as db:
        diagnostics.Cache(cache, outbox.Queue(home, db).owner).save(dict(record, profile="other"))
    original = {p: p.read_bytes() for p in cache.iterdir()}
    extra = cache / "private.json"
    extra.write_bytes(b"foreign")
    args = ["clear-cache", "--profile", "p"]
    assert installed(tmp_path, *args).returncode == 3
    assert all(p.read_bytes() == blob for p, blob in original.items())
    assert extra.read_bytes() == b"foreign"
    extra.unlink()
    assert installed(tmp_path, *args).returncode == 0
    (other,) = cache.glob("*-*.json")
    assert other.read_bytes() == original[other]


def test_platforms(tmp_path, monkeypatch):
    from mhur_collector import retention

    assert retention.ROOT.name in {"cache", "MHURCollector"}
    from mhur_collector import storage

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    app = tmp_path / "MHURCollector"
    assert storage.locations(None, "win32", tmp_path) == (app / "data", app / "cache")
    for system, data, cache in [
        ("darwin", "Library/Application Support", "Library/Caches"),
        ("linux", "data", "cache"),
    ]:
        assert storage.locations(None, system, tmp_path) == (
            tmp_path / data / "MHURCollector",
            tmp_path / cache / "MHURCollector",
        )


def test_clear_without_installation(tmp_path):
    root = tmp_path / "absent"
    result = installed(tmp_path, "clear-cache", "--profile", "p", parent=root)
    assert result.returncode == 0
    assert not root.exists()
    cache = root / "mhur-diagnostics"
    cache.mkdir(mode=0o700, parents=True)
    for _ in range(2):
        assert installed(tmp_path, "clear-cache", "--profile", "p", parent=root).returncode == 0
        assert list(root.iterdir()) == [cache]


def test_protected_copies_and_links(tmp_path):
    observe(tmp_path)
    home = tmp_path / "mhur-history"
    cache = tmp_path / "mhur-diagnostics"
    pending = home / "pending" / "uncommitted"
    backup = home / "before-copy" / "history.sqlite"
    backup.parent.mkdir()
    (home / "writer.lock").touch()
    pending.write_bytes(b"synthetic pending")
    backup.write_bytes(b"synthetic backup")
    snapshot = {f: f.read_bytes() for f in home.rglob("*") if f.is_file()}
    args = ["clear-cache", "--profile", "p"]
    (record,) = cache.glob("*-*.json")
    alias = cache / "shared"
    alias.hardlink_to(record)
    assert installed(tmp_path, *args).returncode == 3
    assert record.exists() and alias.exists()
    alias.unlink()
    alternate = tmp_path / "private"
    cache.rename(alternate)
    try:
        cache.symlink_to(alternate, target_is_directory=True)
    except OSError as error:
        if getattr(error, "winerror", None) != 1314:
            raise
    else:
        assert installed(tmp_path, *args).returncode == 3
        cache.unlink()
    alternate.rename(cache)
    assert installed(tmp_path, *args).returncode == 0
    assert not record.exists()
    assert snapshot == {f: f.read_bytes() for f in home.rglob("*") if f.is_file()}


def test_overlapping_roots(tmp_path, monkeypatch):
    from mhur_collector import cli, storage

    monkeypatch.setattr(storage, "locations", lambda _: (tmp_path, tmp_path))
    assert cli.run(["reparse", "--profile", "p"]) == 3
    assert not list(tmp_path.iterdir())


def test_default_storage_keeps_data(tmp_path):
    import json
    from mhur_collector import storage

    args = ["--profile", "p"]
    assert installed(tmp_path, "reparse", *args).returncode == 0
    if sys.platform == "win32":
        data, cache = [tmp_path / "MHURCollector" / name for name in ("data", "cache")]
    elif sys.platform == "darwin":
        data, cache = [
            tmp_path / "Library" / name / "MHURCollector"
            for name in ("Application Support", "Caches")
        ]
    else:
        data, cache = [tmp_path / name / "MHURCollector" for name in ("data", "cache")]
    assert (data / "history.sqlite").is_file()
    assert not cache.exists()
    fixture = tmp_path / "synthetic"
    fixture.mkdir()
    observe(fixture)
    # Simulate one existing installation at the platform locations.
    for name in ("history.sqlite", "queue.id"):
        (data / name).write_bytes((fixture / "mhur-history" / name).read_bytes())
    cache.parent.mkdir(parents=True, exist_ok=True)
    (fixture / "mhur-diagnostics").rename(cache)
    for _ in range(2):
        assert installed(tmp_path, "reparse", *args).returncode == 0
    before = installed(tmp_path, "history", "--json", *args)
    assert len(json.loads(before.stdout)["history"]) == 1
    for _ in range(2):
        assert installed(tmp_path, "clear-cache", *args).returncode == 0
    assert installed(tmp_path, "history", "--json", *args).stdout == before.stdout
    assert not list(cache.glob("*-*.json"))
    assert storage.locations(tmp_path) == (tmp_path / "mhur-history", tmp_path / "mhur-diagnostics")


def test_legacy_default(tmp_path, monkeypatch):
    from mhur_collector import storage
    import pytest

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    observe(tmp_path)
    assert storage.locations(None, "win32", tmp_path) == storage.locations(tmp_path)
    assert installed(tmp_path, "reparse", "--profile", "p").returncode == 0
    data, _ = storage.defaults("win32", tmp_path)
    data.mkdir(parents=True)
    with pytest.raises(ValueError):
        storage.locations(None, "win32", tmp_path)
