"""Bounded per-user outbox for minimized results only. Serialize writers externally."""

import os
import stat

from framing import require


def ordinary(path, directory=False):
    info = path.lstat()
    require(
        not path.is_symlink()
        and not path.is_junction()
        and not (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT),
        "unsafe storage link",
    )
    if directory:
        require(stat.S_ISDIR(info.st_mode), "invalid directory")
        if os.name != "nt":
            require(
                info.st_uid == os.getuid() and not info.st_mode & 0o077, "private access required"
            )
    else:
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "unsafe storage object")
    return info


def prepare(home):
    require(home.is_absolute() and ".." not in home.parts, "direct local home required")
    for root in (home, *home.parents):
        require(not (root / ".git").exists(), "history cannot live in Git")
        require(not root.is_symlink() and not root.is_junction(), "unsafe ancestor")
    home.mkdir(mode=0o700, exist_ok=True)
    ordinary(home, True)
    for name in (
        "pending",
        "history.sqlite",
        "history.sqlite-journal",
        "history.sqlite-shm",
        "history.sqlite-wal",
        "writer.lock",
    ):
        if os.path.lexists(home / name):
            ordinary(home / name, name == "pending")
