"""Resolve per-user storage without migrating existing installations."""

import os
from pathlib import Path
import sys


def directory(name, fallback):
    path = Path(os.environ.get(name, ""))
    return path if path.is_absolute() else fallback


def defaults(system, user):
    if system == "win32":
        root = directory("LOCALAPPDATA", user / "AppData/Local") / "MHURCollector"
        return root / "data", root / "cache"
    if system == "darwin":
        data = user / "Library/Application Support"
        cache = user / "Library/Caches"
    else:
        data = directory("XDG_DATA_HOME", user / ".local/share")
        cache = directory("XDG_CACHE_HOME", user / ".cache")
    return data / "MHURCollector", cache / "MHURCollector"


def locations(local=None, system=sys.platform, user=None):
    if local is not None:
        return local / "mhur-history", local / "mhur-diagnostics"
    parent = os.environ.get("MHUR_LEGACY_PARENT")
    if parent is not None:
        root = Path(parent)
        if not root.is_absolute() or not os.path.lexists(root / "mhur-history"):
            raise ValueError("invalid legacy parent")
        return locations(root)
    user = user or Path.home()
    data, cache = defaults(system, user)
    legacy = directory("LOCALAPPDATA", user) if system == "win32" else user
    previous = legacy / "mhur-history"
    if os.path.lexists(previous):
        if os.path.lexists(data):
            raise ValueError("select an explicit history parent")
        return previous, legacy / "mhur-diagnostics"
    return data, cache
