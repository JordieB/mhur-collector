"""Exercise the installed collector using synthetic local roots."""

import json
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


def test_setup_locations(private_roots, monkeypatch):
    tmp_path = private_roots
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


@pytest.mark.parametrize("command", ["start", "history", "reparse", "clear-cache"])
def test_profile_message(tmp_path, command):
    result = installed(tmp_path, command, "--profile", "private.word")
    message = result.stdout + result.stderr
    assert result.returncode == 3
    assert "reason=alias" in message and "1-32" in message
    assert "private.word" not in message and "session=" in message


@pytest.mark.parametrize("cause", ["not-folder", "sqlite-unreadable"])
def test_preflight_files(tmp_path, cause):
    root = tmp_path / "mhur-history"
    if cause == "not-folder":
        root.write_text("foreign")
    else:
        root.mkdir(mode=0o700)
        (root / "history.sqlite").write_bytes(b"unknown")
    for command in ("history", "reparse"):
        result = installed(tmp_path, command)
        assert result.returncode == 3
        assert f"reason={cause}" in result.stderr and str(tmp_path) not in result.stderr


@pytest.mark.parametrize("command", ["reparse", "clear-cache"])
@pytest.mark.parametrize("fault", ["cache-foreign", "cache-checksum"])
def test_cache_safety_advice(tmp_path, command, fault):
    from test_recheck import observe

    observe(tmp_path)
    root = tmp_path / "mhur-diagnostics"
    if fault == "cache-foreign":
        (root / "unknown-secret").write_text("opaque")
    else:
        only = next(root.glob("*-*.json"))
        only.write_bytes(b"private")
    before = {p: p.read_bytes() for p in root.iterdir()}
    result = installed(tmp_path, command, "--profile", "p")
    assert result.returncode == 3
    assert f"reason={fault}" in result.stderr
    assert "preserve" in result.stderr.lower() and "unknown-secret" not in result.stderr
    assert "Run reparse" not in result.stderr and "Traceback" not in result.stderr
    assert all(path.read_bytes() == data for path, data in before.items())


@pytest.mark.parametrize(
    "case", ["archive", "permissions", "writer-busy", "diagnostic-backup", "pending-invalid"]
)
def test_direct_reasons(tmp_path, monkeypatch, capsys, case):
    from mhur_collector import mhur, player

    exception = {
        "archive": ValueError("archive protected"),
        "permissions": ValueError("private access required"),
        "writer-busy": OSError("secret-example"),
        "diagnostic-backup": ValueError("bad backup"),
        "pending-invalid": ValueError("incomplete pending record"),
    }[case]

    def fail(*args):
        raise exception

    if case == "writer-busy":
        monkeypatch.setattr(mhur, "operation_lock", fail)
    else:
        monkeypatch.setattr(player, "operate", fail)
    assert mhur.main(["start"]) == 3
    text = capsys.readouterr().out
    assert "session=" in text and f"reason={case}" in text
    assert "secret-example" not in text


@pytest.mark.parametrize("command", ["start", "reparse", "clear-cache"])
def test_disk_full_before_open(command, tmp_path, monkeypatch, capsys):
    import errno
    from mhur_collector import mhur, storage

    def fail(*args):
        raise OSError(errno.ENOSPC, "hidden-example")

    monkeypatch.setattr(storage, "locations", fail)
    assert mhur.main([command]) == 3
    output = capsys.readouterr()
    text = output.out + output.err
    assert "reason=disk-full" in text and "space" in text
    assert "hidden-example" not in text and "frames=0" not in text


@pytest.mark.parametrize("command", ["clear-cache", "reparse"])
def test_orphaned_diagnostics(tmp_path, command):
    from test_recheck import observe

    observe(tmp_path)
    owner = tmp_path / "mhur-history" / "queue.id"
    owner.unlink()
    response = installed(tmp_path, command)
    assert response.returncode == 3
    assert "reason=cache-identity" in response.stderr
    assert not owner.exists()


@pytest.mark.parametrize("command", ["clear-cache", "reparse"])
def test_bad_status(tmp_path, command):
    from test_recheck import observe

    observe(tmp_path)
    status = tmp_path / "mhur-diagnostics" / "health.json"
    status.write_bytes(b'{"hidden-example":')
    response = installed(tmp_path, command)
    assert response.returncode == 3 and not response.stdout
    assert "reason=cache-status" in response.stderr
    assert "hidden-example" not in response.stderr
    assert status.read_bytes() == b'{"hidden-example":'


def test_retired_start_flag_advice(tmp_path):
    error = installed(tmp_path, "start", "--accept-owned-udp")
    assert error.returncode == 2
    assert "start --help" in error.stderr and "mhur-collector start" in error.stderr


@pytest.mark.parametrize(
    "command, exception, code, hint",
    [
        ("start", ValueError("storage pressure: watch paused"), "pending-limit", "pending"),
        ("reparse", ValueError("missing cache identity"), "cache-identity", "Preserve"),
        ("clear-cache", PermissionError("hidden-example"), "denied", "Access denied"),
        ("reparse", OSError("history recovery failed; capture paused"), "pending-write", "pending"),
        ("start", ValueError("ambiguous occurrence"), "match-conflict", "profile"),
    ],
)
def test_recovery_messages(tmp_path, monkeypatch, capsys, command, exception, code, hint):
    from mhur_collector import mhur, player

    def fail(*args):
        raise exception

    monkeypatch.setattr(player, "operate", fail)
    assert mhur.main([command]) == 3
    output = capsys.readouterr()
    line = output.out + output.err
    assert f"reason={code}" in line and hint in line
    assert "hidden-example" not in line and "Traceback" not in line


def test_storage_alias_override(tmp_path):
    from test_recheck import observe

    custom = tmp_path / "private"
    custom.mkdir()
    observe(custom)
    result = installed(tmp_path, "reparse", "--profile", "p", legacy=custom)
    assert result.returncode == 0
    assert len(json.loads(result.stdout)["results"]) == 1
    assert not (tmp_path / "mhur-history").exists()
    missing = installed(tmp_path, "detail", "999", "--profile", "p", legacy=custom)
    assert missing.returncode == 3
    assert (
        "UTC" not in missing.stderr and "history" in missing.stderr and "profile" in missing.stderr
    )
    absent = installed(tmp_path, "history", "--profile", "p")
    assert absent.returncode == 3 and "reason=no-history" in absent.stderr


@pytest.mark.parametrize(
    "problem, code",
    [
        (FileNotFoundError("hidden-example"), "recording-missing"),
        (PermissionError("hidden-example"), "recording-denied"),
        (ValueError("ownership backlog"), "recording-backlog"),
    ],
)
def test_recording_repair(monkeypatch, problem, code, capsys):
    from mhur_collector import mhur, watch
    from unittest.mock import Mock

    monkeypatch.setattr(mhur, "doctor", lambda: True)
    monkeypatch.setattr(watch, "snapshot", lambda _: ({}, {1: 1}))
    monkeypatch.setattr(watch, "Feed", Mock(side_effect=problem))
    assert mhur.main(["start"]) == 3
    text = capsys.readouterr().out
    assert f"reason={code}" in text and "stage=recording" in text
    assert "hidden-example" not in text and "saved or updated" not in text


def test_message_for_idle_game(monkeypatch, capsys):
    from mhur_collector import watch

    def unavailable(meta):
        raise PermissionError("hidden-example")

    monkeypatch.setattr(watch, "snapshot", unavailable)
    watch.follow("private_", object(), lambda _: False)
    text = capsys.readouterr().out
    assert "stage=recording" in text and "reason=game-access" in text
    assert "hidden-example" not in text and "private_" not in text


@pytest.mark.parametrize("command", ["start", "reparse", "clear-cache"])
def test_foreign_part_guidance(tmp_path, command, monkeypatch, capsys):
    from test_recheck import observe

    observe(tmp_path)
    root = tmp_path / "mhur-diagnostics"
    foreign = root / "result-private.part"
    foreign.write_bytes(b"hidden-example")
    before = {file: file.read_bytes() for file in root.iterdir()}
    if command == "start":
        from mhur_collector import mhur

        monkeypatch.setattr(mhur, "doctor", lambda: pytest.fail("unexpected live setup"))
        assert mhur.main(["start", "--profile", "p", "--diagnostics"]) == 3
        line = capsys.readouterr().out
    else:
        response = installed(tmp_path, command, "--profile", "p")
        assert response.returncode == 3
        line = response.stdout + response.stderr
    assert "reason=cache-foreign" in line and "Preserve" in line
    assert "result-private" not in line and "hidden-example" not in line
    assert "Use reparse" not in line and "reason=parser" not in line
    assert before == {file: file.read_bytes() for file in root.iterdir()}


@pytest.mark.parametrize("item", ["result", "status", "legacy", "temporary"])
def test_oversized_cache_work(tmp_path, item):
    from mhur_collector import diagnostics
    from test_recheck import observe

    observe(tmp_path)
    root = tmp_path / "mhur-diagnostics"
    owner = (tmp_path / "mhur-history" / "queue.id").read_bytes()
    path = {
        "result": root / "result-secret.part",
        "legacy": root / "health.part",
        "status": root / "health.json",
        "temporary": diagnostics.Cache(root, owner).temp,
    }[item]
    with path.open("wb") as stream:
        stream.truncate(diagnostics.LIMIT + 1 if item == "result" else 513)
    info = path.stat()
    response = installed(tmp_path, "reparse")
    reason = "cache-work" if item == "result" else "cache-status"
    assert response.returncode == 3 and not response.stdout
    assert f"reason={reason}" in response.stderr
    assert "Preserve" in response.stderr and "result-secret" not in response.stderr
    assert "reparse for retained" not in response.stderr
    assert path.stat() == info
