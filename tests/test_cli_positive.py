"""Exercise the complete offline CLI with generated packets."""

import json
import struct

from mhur_collector import demo
from mhur_collector import cli as launch
from mhur_collector import retention
from test_synthetic_result import body, envelope


def packet(payload, frame_number):
    template = demo.packet()
    header = template[:48]
    frame = bytearray(template[76:120])
    frame = frame[:42] + payload
    struct.pack_into(">H", frame, 16, 28 + len(payload))
    struct.pack_into(">H", frame, 38, 8 + len(payload))
    padded = frame + bytes((-len(frame)) % 4)
    ns = 1767225601000000 + frame_number
    content = struct.pack("<5I", 0, ns >> 32, ns & 0xFFFFFFFF, len(frame), len(frame)) + padded
    length = len(content) + 12
    return header + struct.pack("<II", 6, length) + content + struct.pack("<I", length)


def test_positive_cli(tmp_path, monkeypatch):
    monkeypatch.setattr(retention, "ROOT", tmp_path / "archive")
    word, size = body()
    split = 613
    first = envelope(word & ((1 << split) - 1), split, 1, 1023)
    last = envelope(word >> split, size - split, 2, 0)
    a, b = packet(first, 0), packet(last, 1)
    raw = tmp_path / "synthetic.pcapng"
    raw.write_bytes(a + b[48:])
    side = tmp_path / "ownership.jsonl"
    rows = [
        dict(
            pid=1,
            started=1,
            local="192.0.2.1",
            udp=[[12345, 1]],
            utc=f"2026-01-01T00:00:0{i}+00:00",
        )
        for i in (0, 5)
    ]
    side.write_text("".join(json.dumps(row) + "\n" for row in rows))
    args = ["replay", str(raw), "--closed", "--recover"]
    assert launch.run(args) == 0
    archive = retention.ROOT
    exports = list((archive / "exports").glob("*.json"))
    assert len(exports) == 1
    result = json.loads(exports[0].read_text())
    fields = {field["name"]: field["value"] for field in result["fields"]}
    assert fields["damage"] == 123 and fields["KOs"] == 4
    (journal,) = (archive / "recovery").iterdir()
    assert launch.run(["replay", str(journal), "--ownership", str(side), "--closed"]) == 0
