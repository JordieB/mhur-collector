"""Exercise the real isolated launcher across independent processes."""

import json
import subprocess
import sys

from test_import import session


def invoke(root, *commands):
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-S",
            "-B",
            "launch.py",
            *commands,
            "--local",
            str(root),
            "--profile",
            "p",
        ],
        capture_output=True,
        text=True,
        timeout=8,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_away_from_sources(tmp_path):
    raw, side = session(tmp_path)
    first = invoke(tmp_path, "import-history", str(raw), "--ownership", str(side), "--closed")
    assert first["observations"] == 3
    raw.unlink()
    side.unlink()
    listing = invoke(tmp_path, "history")
    assert len(listing["history"]) == 2
    assert invoke(tmp_path, "summary")["summary"]["positive"] == 2
    key = listing["history"][0]["id"]
    row = invoke(tmp_path, "detail", str(key))
    assert row["cards"]["kos"] == ["own", 4]
    assert not list((tmp_path / "mhur-history" / "pending").iterdir())
