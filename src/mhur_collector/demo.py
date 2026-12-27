"""One generated UDP frame using documentation addresses and no game data."""

import json
import struct
import tempfile
from pathlib import Path


def packet():
    def block(kind, body):
        size = len(body) + 12
        return struct.pack("<II", kind, size) + body + struct.pack("<I", size)

    section = block(0x0A0D0D0A, struct.pack("<IHHq", 0x1A2B3C4D, 1, 0, -1))
    interface = block(1, struct.pack("<HHI", 1, 0, 65535))
    frame = bytearray(44)
    frame[12:15] = bytes.fromhex("080045")
    frame[23] = 17
    frame[26:34] = bytes([192, 0, 2, 2, 192, 0, 2, 1])
    struct.pack_into(">H", frame, 16, 30)
    struct.pack_into(">HHH", frame, 34, 12346, 12345, 10)
    ticks = 1767225601 * 1000000
    return (
        section
        + interface
        + block(6, struct.pack("<5I", 0, ticks >> 32, ticks & 0xFFFFFFFF, 44, 44) + frame)
    )


def run():
    from mhur_collector.match_export import replay

    with tempfile.TemporaryDirectory() as directory:
        raw = Path(directory) / "synthetic.pcapng"
        raw.write_bytes(packet())
        samples = [
            dict(
                pid=1,
                started=1,
                local="192.0.2.1",
                udp=[[12345, 1]],
                utc=f"2026-01-01T00:00:0{i}+00:00",
            )
            for i in (0, 5)
        ]
        log = raw.with_name("ownership.jsonl")
        log.write_bytes(b"".join((json.dumps(row) + "\n").encode() for row in samples))
        print("Synthetic test. No match result. Expected exit 2.")
        return replay(raw, log, True, root=Path(directory))
