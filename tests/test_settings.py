"""Synthetic per-user CLI preferences."""

import pytest


def test_settings_storage(tmp_path):
    from mhur_collector import settings
    from argparse import Namespace

    settings.configure(tmp_path, Namespace(reset=False, steam_base=r"D:\Games", adapter="ethernet"))
    assert settings.read(tmp_path) == dict(steam_base=r"D:\Games", adapter="ethernet")
    (tmp_path / "settings.json").write_text("{}")
    with pytest.raises(ValueError):
        settings.read(tmp_path)
