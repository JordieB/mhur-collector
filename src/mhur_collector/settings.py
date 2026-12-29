"""Per-user recording preferences stored alongside match history."""

import json
import ntpath
import os
import re
import tempfile
from pathlib import Path, PureWindowsPath

from mhur_collector import outbox
from mhur_collector.framing import require
from mhur_collector.durable_capture import GAME

_IMAGE = PureWindowsPath(GAME)
STEAM = str(next(parent.parent for parent in _IMAGE.parents if parent.name == "steamapps"))
SUFFIX = _IMAGE.relative_to(STEAM)
DEFAULT_ADAPTER = "auto"
ADAPTERS = {"wi-fi": 71, "ethernet": 6, "auto": None}
WORK_MARKER = b"MHUR settings stage v1\n"


def cleanup_work(home):
    for path in home.iterdir():
        if not re.fullmatch(r"settings-stage-[A-Za-z0-9_]{8}", path.name):
            continue
        outbox.ordinary(path, True)
        marker = path / "owner.marker"
        if not os.path.lexists(marker):
            continue
        require(outbox.ordinary(marker).st_size == len(WORK_MARKER), "unknown settings work")
        require(marker.read_bytes() == WORK_MARKER, "unknown settings work")
        children = list(path.iterdir())
        require(
            {p.name for p in children} <= {"owner.marker", "settings.part"}, "unknown settings work"
        )
        part = path / "settings.part"
        if os.path.lexists(part):
            require(outbox.ordinary(part).st_size <= 32768, "settings size")
            part.unlink()
        marker.unlink()
        path.rmdir()


def steam_base(value):
    if not isinstance(value, str) or not re.match(r"^[A-Za-z]:[\\/]", value):
        raise ValueError("steam base")
    if len(value) > 4096 or not value.isprintable() or ntpath.isreserved(value[2:]):
        raise ValueError("steam base")
    path = PureWindowsPath(value)
    require(
        ".." not in path.parts and "." not in value.replace("/", "\\").split("\\"), "steam base"
    )
    require(path.suffix.lower() != ".exe", "steam base")
    return str(path)


def unique_keys(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate settings")
    return result


def read(home):
    path = home / "settings.json"
    if not os.path.lexists(path):
        return dict(steam_base=STEAM, adapter=DEFAULT_ADAPTER)
    require(outbox.ordinary(path).st_size <= 32768, "settings size")
    data = json.loads(path.read_bytes(), object_pairs_hook=unique_keys)
    require(isinstance(data, dict) and data.keys() == {"steam_base", "adapter"}, "settings shape")
    require(isinstance(data["adapter"], str) and data["adapter"] in ADAPTERS, "adapter")
    data["steam_base"] = steam_base(data["steam_base"])
    return data


def configure(home, args):
    path = home / "settings.json"
    if args.reset and (args.steam_base or args.adapter):
        raise ValueError("reset conflict")
    if args.reset:
        if os.path.lexists(path):
            outbox.ordinary(path)
            path.unlink()
    data = read(home)
    if args.steam_base or args.adapter:
        if args.steam_base:
            data["steam_base"] = args.steam_base
        if args.adapter:
            data["adapter"] = args.adapter
        with tempfile.TemporaryDirectory(prefix="settings-stage-", dir=home) as work:
            marker = Path(work) / "owner.marker"
            with marker.open("xb") as stream:
                stream.write(WORK_MARKER)
                stream.flush()
                os.fsync(stream.fileno())
            temp = Path(work) / "settings.part"
            with temp.open("xb") as stream:
                stream.write(json.dumps(data, ensure_ascii=False).encode())
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp, path)
    print("Steam base:", data["steam_base"])
    print("Adapter:", {"wi-fi": "Wi-Fi", "ethernet": "Ethernet", "auto": "auto"}[data["adapter"]])
    return 0
