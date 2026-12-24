"""Crash boundaries, isolated paths and deterministic pressure."""

import os
from contextlib import closing

import pytest

import history
import outbox
from test_history import sample


def test_private(tmp_path):
    home = tmp_path / "private"
    outbox.prepare(home)
    assert home.is_dir()
    if os.name != "nt":
        assert home.stat().st_mode & 0o077 == 0
    archive = tmp_path / "evidence"
    archive.mkdir()
    (home / "pending").symlink_to(archive, target_is_directory=True)
    with pytest.raises(ValueError):
        outbox.prepare(home)
    assert not list(archive.iterdir())
    (home / "pending").unlink()
    (home / "history.sqlite").symlink_to(archive / "evidence")
    with pytest.raises(ValueError):
        outbox.prepare(home)
    (tmp_path / ".git").mkdir()
    with pytest.raises(ValueError):
        outbox.prepare(home)
