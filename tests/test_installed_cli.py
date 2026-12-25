"""The installed command exposes scoped capture and demo."""

import subprocess
import sys


def test_installed_help_exposes_capture_and_demo(tmp_path):
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-m", "mhur_collector", "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0
    assert "capture" in result.stdout
    assert "demo" in result.stdout


def test_capture_requires_explicit_consent(monkeypatch):
    import pytest
    from mhur_collector import durable_capture, mhur

    calls = []
    monkeypatch.setattr(durable_capture, "run", lambda: calls.append(True))
    with pytest.raises(SystemExit) as exc:
        mhur.main(["capture"])
    assert exc.value.code == 2
    with pytest.raises(SystemExit):
        mhur.main(["capture", "--authorized-game"])
    assert not calls
    assert mhur.main(["capture", "--authorized-game-session"]) == 0
    assert calls == [True]
