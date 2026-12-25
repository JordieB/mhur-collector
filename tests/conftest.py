"""Supply the Windows process flag for fake launchers on offline test hosts."""

import subprocess
import pytest


@pytest.fixture(autouse=True)
def windows_process_flag(monkeypatch):
    if not hasattr(subprocess, "CREATE_NO_WINDOW"):
        monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0, raising=False)
