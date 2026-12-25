"""Windows metadata paths tested with in-memory fake APIs."""

import ctypes as ct
import json
import struct
from unittest.mock import Mock

from mhur_collector import durable_capture as d


def test_scope_and_resolution(monkeypatch):
    meta = dict(
        pid=7, started="10", ip="192.0.2.1", adapter="00000000-0000-0000-0000-000000000001", index=1
    )
    monkeypatch.setattr(d, "limited", lambda _: (d.GAME, "10"))
    assert d.resolve(meta)["game"] == d.GAME
    monkeypatch.setattr(d.subprocess, "check_output", lambda *_a, **_kw: json.dumps(meta).encode())
    assert d.identity()["pid"] == 7
    monkeypatch.setattr(d, "current", lambda x: x)
    monkeypatch.setattr(
        d, "endpoints", lambda: [(2, "192.0.2.1", 12345, 7, 10), (2, "192.0.2.1", 12346, 9, 10)]
    )

    class Api:
        def GetExtendedTcpTable(self, buf, size, _ordered, family, kind, _reserved):
            ct.memmove(buf, struct.pack("<I", 0), 4)
            return 0

    monkeypatch.setattr(d.ct, "windll", Mock(iphlpapi=Api()), raising=False)
    assert d.scope(meta) == ({12345: 10}, set())


def test_endpoint_table(monkeypatch):
    class Api:
        def GetExtendedUdpTable(self, buf, size, _ordered, family, kind, _reserved):
            if family == 2:
                struct.pack_into("<I", buf, 0, 1)
                buf[8:12] = bytes([192, 0, 2, 1])
                struct.pack_into(">H", buf, 12, 12345)
                struct.pack_into("<I", buf, 8 + 8, 7)
                struct.pack_into("<Q", buf, 8 + 16, 10)
            return 0

    monkeypatch.setattr(d.ct, "windll", Mock(iphlpapi=Api()), raising=False)
    assert d.endpoints() == [(2, "192.0.2.1", 12345, 7, 10)]
