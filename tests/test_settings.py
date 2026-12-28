"""Synthetic per-user CLI preferences."""

import pytest
from test_workflow import installed


def test_settings_storage(tmp_path):
    from mhur_collector import settings
    from argparse import Namespace

    settings.configure(tmp_path, Namespace(reset=False, steam_base=r"D:\Games", adapter="ethernet"))
    assert settings.read(tmp_path) == dict(steam_base=r"D:\Games", adapter="ethernet")
    (tmp_path / "settings.json").write_text("{}")
    with pytest.raises(ValueError):
        settings.read(tmp_path)


def test_persistent_settings(tmp_path):
    def run(*args):
        result = installed(tmp_path, "settings", *args)
        assert result.returncode == 0, result.stderr
        return result.stdout

    default = run()
    assert r"C:\Program Files (x86)\Steam" in default and "Wi-Fi" in default
    assert "Ethernet" in run("--adapter", "eThErNeT")
    assert "Ethernet" in run("--steam-base", r"D:\Steam Library")
    assert r"D:\Steam Library" in run("--adapter", "auto")
    changed = run()
    assert "auto" in changed
    conflict = installed(tmp_path, "settings", "--reset", "--adapter", "Ethernet")
    assert conflict.returncode and run() == changed
    assert run("--reset") == run() == default


@pytest.mark.parametrize("bad", ["relative", r"\\host\secret", r"C:\..\secret", "C:\\bad\tpath"])
def test_bad_base(tmp_path, bad):
    result = installed(tmp_path, "settings", "--steam-base", bad)
    assert result.returncode and bad not in result.stderr and not result.stdout
    assert "steam-base" in result.stderr
