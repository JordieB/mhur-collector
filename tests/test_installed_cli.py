"""The installed command exposes one match workflow."""

import subprocess
import sys


def test_installed_help_exposes_player_workflow(tmp_path):
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-m", "mhur_collector", "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0
    assert "{start,history,detail,reparse,clear-cache,settings}" in result.stdout


def test_consent_and_retired_interfaces(monkeypatch):
    import pytest
    from mhur_collector import mhur, player

    calls = []
    monkeypatch.setattr(player, "execute", lambda *args: calls.append(True))
    for command in (
        "watch",
        "import-history",
        "summary",
        "retry",
        "reprocess-diagnostics",
        "stop",
        "replay",
        "capture",
        "demo",
        "doctor",
    ):
        with pytest.raises(SystemExit) as exc:
            mhur.main([command, "--profile", "p"])
        assert exc.value.code == 2
    for flag in (
        "--accept-owned-udp",
        "--accept-owned",
        "--accept-private-raw",
        "--authorized-game-session",
    ):
        with pytest.raises(SystemExit):
            mhur.main(["start", "--profile", "p", flag])
    assert not calls
    mhur.main(["start"])
    assert calls == [True]


def test_console_script_away_from_checkout(tmp_path):
    import os
    from pathlib import Path

    executable = Path(sys.executable).parent / (
        "mhur-collector.exe" if os.name == "nt" else "mhur-collector"
    )
    result = subprocess.run(
        [str(executable), "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0
    assert "{start,history,detail,reparse,clear-cache,settings}" in result.stdout
