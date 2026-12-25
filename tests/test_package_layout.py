"""Verify the installed package can be invoked outside the checkout."""

import subprocess
import sys


def test_installed_cli_away_from_checkout(tmp_path):
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-m", "mhur_collector", "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert "usage:" in result.stdout
