"""Guarded Windows capture adapter. No parser imports. Explicit authorization only."""

import ctypes as ct
import json
import argparse, ipaddress, struct, subprocess, threading, time, uuid
from pathlib import Path
import retention as r
from retention import check as require

GAME = r"C:\Program Files (x86)\Steam\steamapps\common\My Hero Ultra Rumble\HerovsGame\Binaries\Win64\MHUR.exe"
EXE = Path(r"C:\Program Files\Wireshark\dumpcap.exe")
PIN = "96fa162d2ad605293e2e4cd5efa4d5b2d2c30cc39e3a934c888aaf4926fc14b7"


def limited(pid):
    k = ct.WinDLL("kernel32", use_last_error=True)
    setattr(k.OpenProcess, "restype", ct.c_void_p)
    h = ct.c_void_p(k.OpenProcess(0x1000, False, pid))
    require(h.value, "process metadata unavailable")
    try:
        buf = ct.create_unicode_buffer(32768)
        n = ct.c_ulong(len(buf))
        require(k.QueryFullProcessImageNameW(h, 0, buf, ct.byref(n)), "path unavailable")
        times = [ct.c_ulonglong() for _ in range(4)]
        require(k.GetProcessTimes(h, *(ct.byref(t) for t in times)), "start time unavailable")
        return buf.value, str(times[0].value)
    finally:
        k.CloseHandle(h)


def resolve(meta):
    game, started = limited(meta["pid"])
    require(game.lower() == GAME.lower() and started == meta["started"], "game identity changed")
    return dict(meta, game=game)


def identity():
    script = r"""
    $ErrorActionPreference='Stop'
    $g=@(Get-Process -Name MHUR)
    $a=@(Get-NetAdapter -Name 'Wi-Fi' -Physical | Where-Object Status -eq Up)
    if ($g.Count -ne 1 -or $a.Count -ne 1) {throw 'identity'}
    $i=@(Get-NetIPAddress -InterfaceIndex $a[0].ifIndex -AddressFamily IPv4 -AddressState Preferred)
    if ($i.Count -ne 1) {throw 'ip'}
    [pscustomobject]@{pid=$g[0].Id;started=$g[0].StartTime.ToFileTimeUtc().ToString()
      adapter=$a[0].InterfaceGuid.ToString();index=$a[0].ifIndex;ip=$i[0].IPAddress} | ConvertTo-Json -Compress
    """
    return resolve(
        json.loads(
            subprocess.check_output(
                [
                    r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    script,
                ],
                stderr=subprocess.DEVNULL,
                timeout=8,
            )
        )
    )


def current(meta):
    api = ct.windll.iphlpapi
    luid = ct.c_ulonglong()
    guid = ct.create_string_buffer(16)
    idx = meta["index"]
    require(
        api.ConvertInterfaceIndexToLuid(idx, ct.byref(luid)) == 0
        and api.ConvertInterfaceLuidToGuid(ct.byref(luid), guid) == 0
        and uuid.UUID(bytes_le=guid.raw) == uuid.UUID(meta["adapter"]),
        "adapter changed",
    )
    buf = ct.create_string_buffer(65536)
    size = ct.c_ulong(len(buf))
    require(api.GetIpAddrTable(buf, ct.byref(size), False) == 0, "address table unavailable")
    ips = [
        str(ipaddress.IPv4Address(buf[p : p + 4]))
        for p in range(4, 4 + 24 * struct.unpack_from("<I", buf)[0], 24)
        if struct.unpack_from("<I", buf, p + 4)[0] == idx
    ]
    require(ips == [meta["ip"]], "interface address changed")
    return resolve(meta)
