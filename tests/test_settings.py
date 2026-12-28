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
    assert r"C:\Program Files (x86)\Steam" in default and "Adapter: auto" in default
    assert "Adapter: auto" in run("--steam-base", r"D:\Steam Library")
    assert "Wi-Fi" in run("--adapter", "Wi-Fi")
    assert "Wi-Fi" in run() and r"D:\Steam Library" in run()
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


@pytest.mark.parametrize("bad", [r"C:\other.exe", r"C:\fork:extra", r"C:\NUL", "", "D:/a/./b"])
def test_reject_nonlibrary_paths(tmp_path, bad):
    result = installed(tmp_path, "settings", "--steam-base", bad)
    assert result.returncode == 2 and not result.stdout


def test_corrupt_file_and_reset(tmp_path, monkeypatch, capsys):
    from mhur_collector import storage, mhur

    home = storage.locations()[0]
    assert mhur.main(["settings", "--adapter", "Ethernet"]) == 0
    path = home / "settings.json"
    old = path.read_bytes()
    from mhur_collector import settings
    from unittest.mock import Mock

    with monkeypatch.context() as failure:
        failure.setattr(settings.os, "replace", Mock(side_effect=OSError("private-example")))
        assert mhur.main(["settings", "--adapter", "auto"]) == 3
        assert path.read_bytes() == old
    path.write_bytes(b"private-example")
    for command in ("settings", "start"):
        outcome = installed(tmp_path, command)
        assert outcome.returncode == 3 and "settings --reset" in outcome.stderr + outcome.stdout
        assert "private-example" not in outcome.stderr + outcome.stdout
    assert "private-example" not in capsys.readouterr().err
    assert installed(tmp_path, "settings", "--reset").returncode == 0
    assert not path.exists()


def test_bad_file_stops_before_diagnostics(tmp_path, monkeypatch):
    from mhur_collector import storage, mhur
    from unittest.mock import Mock

    home = storage.locations()[0]
    assert mhur.main(["settings", "--adapter", "Ethernet"]) == 0
    (home / "settings.json").write_text(
        '{"adapter":"auto","adapter":"wi-fi","steam_base":"D:/Library"}'
    )
    preflight = Mock(return_value=False)
    monkeypatch.setattr(mhur, "doctor", preflight)
    assert mhur.main(["start", "--diagnostics"]) == 3
    preflight.assert_not_called()
    assert not list(home.glob("before-*"))
    assert not (home / "history.sqlite").exists()
