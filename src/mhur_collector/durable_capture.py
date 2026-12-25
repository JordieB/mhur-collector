"""Guarded Windows capture adapter. No parser imports. Explicit authorization only."""

import ctypes as ct
import json
import argparse, ipaddress, struct, subprocess, threading, time, uuid
from pathlib import Path
from mhur_collector import retention as r
from mhur_collector.retention import check as require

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


def endpoints():
    # x64 Windows UDP_TABLE_OWNER_MODULE rows include creation time. Only
    # local address, port, PID and creation time are read from the OS table.
    require(ct.sizeof(ct.c_void_p) == 8, "requires x64")
    rows = []
    for af, width, port, pid, created in ((2, 160, 4, 8, 16), (23, 176, 20, 24, 32)):
        buf = ct.create_string_buffer(262144)
        size = ct.c_ulong(len(buf))
        require(
            ct.windll.iphlpapi.GetExtendedUdpTable(buf, ct.byref(size), False, af, 2, 0) == 0,
            "UDP metadata unavailable",
        )
        count = struct.unpack_from("<I", buf)[0]
        require(8 + count * width <= size.value <= len(buf), "UDP table layout")
        for p in range(8, 8 + count * width, width):
            addr = str(ipaddress.ip_address(bytes(buf[p : p + (4 if af == 2 else 16)])))
            rows.append(
                (
                    af,
                    addr,
                    struct.unpack_from(">H", buf, p + port)[0],
                    struct.unpack_from("<I", buf, p + pid)[0],
                    struct.unpack_from("<Q", buf, p + created)[0],
                )
            )
    return rows


def scope(meta):
    current(meta)
    rows = endpoints()
    local = meta["ip"]
    udp = {
        p: t
        for af, addr, p, pid, t in rows
        if af == 2
        and pid == meta["pid"]
        and addr in (local, "0.0.0.0")
        and t > 0
        and sum(x[2] == p for x in rows) == 1
    }
    buf = ct.create_string_buffer(524288)
    size = ct.c_ulong(len(buf))
    require(
        ct.windll.iphlpapi.GetExtendedTcpTable(buf, ct.byref(size), False, 2, 5, 0) == 0,
        "TCP metadata unavailable",
    )
    tcp = {}
    count = struct.unpack_from("<I", buf)[0]
    require(count * 24 + 4 <= size.value <= len(buf), "TCP layout")
    for p in range(4, 4 + 24 * count, 24):
        state, a, lp, b, rp, pid = struct.unpack_from("<I4s4s4s4sI", buf, p)
        if state == 5 and str(ipaddress.ip_address(a)) == local:
            key = (
                int.from_bytes(lp[:2], "big"),
                str(ipaddress.ip_address(b)),
                int.from_bytes(rp[:2], "big"),
            )
            tcp.setdefault(key, []).append(pid)
    return udp, {k for k, v in tcp.items() if v == [meta["pid"]]}


LIMIT = 1200
BUDGET = 256_000_000


def command(meta, snapshot, seconds, budget):
    udp, tcp = snapshot
    require((udp or tcp) and 1 <= seconds < LIMIT and 1 <= budget <= BUDGET, "empty scope or limit")
    ip = ipaddress.IPv4Address(meta["ip"])
    require(
        ip.is_private and not (ip.is_loopback or ip.is_unspecified or ip.is_link_local),
        "unexpected interface",
    )
    clauses = []
    for a, b in [("src", "dst"), ("dst", "src")]:
        if udp:
            ports = " or ".join(f"{a} port {int(port)}" for port in sorted(udp))
            clauses.append(f"(udp and {a} host {ip} and ({ports}))")
        for lp, remote, rp in sorted(tcp):
            clauses.append(
                f"(tcp and {a} host {ip} and {a} port {int(lp)} and "
                f"{b} host {ipaddress.IPv4Address(remote)} and {b} port {int(rp)})"
            )
    adapter = r"\Device\NPF_{" + str(uuid.UUID(meta["adapter"])).upper() + "}"
    return [
        str(EXE),
        "-i",
        adapter,
        "-p",
        "-s",
        "0",
        "-f",
        "ip and (" + " or ".join(clauses) + ")",
        "-a",
        f"duration:{seconds}",
        "-a",
        f"filesize:{budget // 1000}",
        "-F",
        "pcapng",
        "-w",
        "-",
    ]


def segment(root, meta, snap, deadline, budget, stop):
    seconds = int(deadline - time.monotonic()) - 1
    cmd = command(meta, snap, seconds, budget)
    require(scope(meta) == snap and not stop(), "scope changed before launch")
    start = time.time_ns()
    identity_info = dict(
        local=meta["ip"],
        started_ns=start,
        scope_sha256=r.digest(r.encoded(cmd)),
        udp_count=len(snap[0]),
        tcp_count=len(snap[1]),
    )
    root.mkdir()
    r.publish(root / "identity.json", r.encoded(identity_info))
    result = {}
    with subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    ) as proc:

        def pump():
            try:
                result.update(r.ingest(proc.stdout, root, identity_info, live=True))
            except BaseException as exc:
                result["error"] = type(exc).__name__

        def halt():
            if proc.poll() is None:
                proc.kill()

        timer = threading.Timer(max(0, deadline - time.monotonic()), halt)
        worker = threading.Thread(target=pump, daemon=True)
        reason = "unexpected exit"
        try:
            timer.start()
            worker.start()
            while proc.poll() is None and worker.is_alive():
                if time.monotonic() >= deadline or stop():
                    reason = "stop or deadline"
                    break
                if scope(meta) != snap:
                    reason = "scope change"
                    break
                time.sleep(0.2)
        finally:
            halt()
            timer.cancel()
            proc.wait(timeout=3)
            if worker.ident is not None:
                worker.join(timeout=10)
            r.event(
                root,
                status="partial",
                reason=reason,
                ended_ns=time.time_ns(),
                exit_code=proc.returncode,
                writer_finished=not worker.is_alive(),
            )
    require(
        not worker.is_alive() and "error" not in result and "persisted" in result, "writer failure"
    )
    return reason, result["source_bytes"]


def run():
    require(r.digest(EXE.read_bytes()) == PIN, "dumpcap changed")
    meta = identity()
    directory = r.ROOT / ("session-" + uuid.uuid4().hex)
    directory.mkdir(parents=True)
    print(directory, flush=True)
    stop = lambda: (directory / "STOP").exists()
    deadline = time.monotonic() + LIMIT
    budget = BUDGET
    for i in range(64):
        if stop() or time.monotonic() + 3 >= deadline or budget < 1048576:
            break
        snap = scope(meta)
        if not any(snap):
            break
        root = directory / f"segment-{i:03d}"
        reason, received = segment(root, meta, snap, deadline, budget, stop)
        budget -= max(received, sum(p.stat().st_size for p in root.glob("*.pcapng"))) + r.MAX
        if reason != "scope change" or not snap[0].items() <= scope(meta)[0].items():
            break
        r.event(directory, status="gap", reason="scope rotation", after_segment=i, lost_count=None)
    r.event(directory, status="stopped", match_completeness="unknown")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--authorized-game-session", action="store_true", required=True)
    ap.parse_args()
    run()


if __name__ == "__main__":
    main()
