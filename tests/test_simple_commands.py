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


def test_setup_locations(tmp_path):
    from mhur_collector import storage

    data, _ = storage.defaults(__import__("sys").platform, tmp_path)
    data.mkdir(parents=True)
    (tmp_path / "mhur-history").mkdir()
    result = installed(tmp_path, "start", "--profile", "p1")
    assert result.returncode == 3
    assert "legacy" in result.stdout.lower() and "session=" in result.stdout
    assert str(tmp_path) not in result.stdout
