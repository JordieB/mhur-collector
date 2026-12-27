"""Exercise the installed collector using synthetic local roots."""

import pytest

from test_workflow import installed


@pytest.mark.parametrize("command", ["start", "detail", "history", "reparse", "clear-cache"])
def test_public_flags(tmp_path, command):
    import re

    response = installed(tmp_path, command, "--help")
    assert response.returncode == 0
    allowed = {"--help", "--profile"}
    if command == "start":
        allowed.add("--diagnostics")
    if command in ("history", "detail"):
        allowed.add("--json")
    assert set(re.findall(r"--[a-z-]+", response.stdout)) == allowed


@pytest.mark.parametrize("flag", ["--local", "--accept-owned-udp", "--text", "--pending-bytes"])
def test_retired_flag_is_private(tmp_path, flag):
    response = installed(tmp_path, "history", "--profile", "p1", flag, "hidden-example")
    assert response.returncode == 2
    assert "hidden-example" not in response.stderr
    assert "--help" in response.stderr and "session=" in response.stderr


def test_setup_locations(tmp_path, monkeypatch):
    from mhur_collector import storage

    import sys

    if sys.platform.startswith("linux"):
        monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    data, _ = storage.defaults(sys.platform, tmp_path)
    data.mkdir(parents=True)
    (tmp_path / "mhur-history").mkdir()
    result = installed(tmp_path, "start", "--profile", "p1")
    assert result.returncode == 3
    assert "legacy" in result.stdout.lower() and "session=" in result.stdout
    assert str(tmp_path) not in result.stdout


@pytest.mark.parametrize(
    "reason",
    ["repository", "linked-folder", "shared-queue", "queue-format", "schema-version"],
)
def test_setup_storage_failures(tmp_path, reason, monkeypatch):
    import sys
    import sqlite3
    from contextlib import closing
    from mhur_collector import storage

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    data, _ = storage.defaults(sys.platform, tmp_path)
    data.parent.mkdir(parents=True)
    if reason == "linked-folder":
        private = tmp_path / "private"
        private.mkdir(mode=0o700)
        data.symlink_to(private, target_is_directory=True)
    else:
        data.mkdir(mode=0o700)
    if reason == "repository":
        (tmp_path / ".git").mkdir()
    if reason == "schema-version":
        with closing(sqlite3.connect(data / "history.sqlite")) as db:
            db.execute("pragma user_version = 999")
    if reason in ("queue-format", "shared-queue"):
        marker = data / "queue.id"
        marker.write_bytes(b"bad")
        if reason == "shared-queue":
            (data / "second").hardlink_to(marker)
    response = installed(tmp_path, "start", "--profile", "private_alias")
    assert response.returncode == 3
    assert f"reason={reason}" in response.stdout
    assert "Cannot start" in response.stdout and "frames=0" not in response.stdout
    for text in ("private_alias", str(tmp_path), "Traceback", "ValueError"):
        assert text not in response.stdout + response.stderr
    assert "session=" in response.stdout


def test_explicit_legacy_only(tmp_path, monkeypatch):
    from mhur_collector import storage

    folder = tmp_path / "custom"
    monkeypatch.setenv("MHUR_LEGACY_PARENT", str(folder))
    with pytest.raises(ValueError):
        storage.locations()
    assert not folder.exists()
    (folder / "mhur-history").mkdir(parents=True, mode=0o700)
    assert storage.locations() == storage.locations(folder)
    assert storage.locations(tmp_path) != storage.locations()
    monkeypatch.setenv("MHUR_LEGACY_PARENT", "relative")
    with pytest.raises(ValueError):
        storage.locations()


@pytest.mark.parametrize(
    "args,reason",
    [
        (["hidden-example"], "command"),
        (["detail"], "match-id"),
        (["detail", "hidden-example"], "match-id"),
        (["start", "--profile"], "profile"),
    ],
)
def test_argument_classification(tmp_path, args, reason):
    result = installed(tmp_path, *args)
    assert result.returncode == 2
    assert "hidden-example" not in result.stderr
    assert f"reason={reason}" in result.stderr and "session=" in result.stderr


def test_bare_start_checks_dependencies(tmp_path, monkeypatch, capsys):
    from mhur_collector import mhur

    monkeypatch.setattr(mhur, "Path", lambda _: tmp_path / "missing")
    exe = tmp_path / "hidden_diagnostic"
    monkeypatch.setattr(mhur.capture.d, "EXE", exe)
    monkeypatch.setattr(mhur.capture, "supported_shutdown", lambda: False)
    for index, reason in enumerate(("runtime", "recorder-missing", "recorder-version", "library")):
        if index == 1:
            monkeypatch.setattr(mhur.capture, "supported_shutdown", lambda: True)
        if index == 2:
            exe.write_bytes(b"synthetic")
        if index == 3:
            monkeypatch.setattr(mhur.capture.d, "PIN", mhur.capture.o.sha(exe))
        assert mhur.main(["start"]) == 3
        console = capsys.readouterr().out
        assert f"reason={reason}" in console and "session=" in console
        assert "README" in console and "hidden_diagnostic" not in console


def test_private_usage_and_fallback(tmp_path, capsys, monkeypatch):
    from mhur_collector import mhur, player

    def unexpected(*args):
        raise RuntimeError("hidden_example")

    monkeypatch.setattr(player, "operate", unexpected)
    for command in ("start", "history", "reparse", "clear-cache"):
        assert mhur.main([command]) == 3
        result = capsys.readouterr()
        message = result.out + result.err
        assert "reason=unexpected" in message and "Report" in message and "session=" in message
        assert "hidden_example" not in message and "Traceback" not in message
