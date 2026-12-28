"""Offline physical interface and process selection."""

import json
import pytest
from mhur_collector import watch

wifi = dict(kind=71, index=1, ip="192.168.0.2", adapter="00000000-0000-0000-0000-000000000001")
lan = dict(kind=6, index=2, ip="10.0.0.2", adapter="00000000-0000-0000-0000-000000000002")


@pytest.fixture
def windows(monkeypatch):
    def install(devices, bindings):
        result = dict(pid=7, started="10", devices=devices)
        monkeypatch.setattr(
            watch.subprocess, "check_output", lambda *a, **_kw: json.dumps(result).encode()
        )
        monkeypatch.setattr(watch.adapter, "limited", lambda _: (watch.adapter.GAME, "10"))
        monkeypatch.setattr(
            watch.adapter, "scope", lambda row: (bindings.get(row["ip"], {}), set())
        )

    return install


def test_physical_selection(windows):
    windows([wifi, lan], {lan["ip"]: {3333: 12}})
    assert watch.snapshot("ethernet")[0]["index"] == 2
    assert watch.snapshot("auto")[0]["index"] == 2
    with pytest.raises(ValueError):
        watch.snapshot("wi-fi")
    windows([wifi], {wifi["ip"]: {4444: 13}})
    assert watch.snapshot("auto")[0]["index"] == 1
    with pytest.raises(ValueError):
        watch.snapshot("ethernet")
    windows([wifi, lan], {wifi["ip"]: {3333: 12}, lan["ip"]: {3333: 12}})
    with pytest.raises(ValueError):
        watch.snapshot("auto")
    assert watch.snapshot("wi-fi")[0]["index"] == 1


@pytest.mark.parametrize("mode", ["Ethernet", "auto", pytest.param(None, id="fresh-ethernet-only")])
def test_saved_selection_reaches_filter(tmp_path, monkeypatch, mode, capsys):
    from mhur_collector import mhur, player, settings
    from test_workflow import installed
    from unittest.mock import Mock
    from pathlib import PureWindowsPath

    base = r"D:\Steam Library"
    if mode:
        assert (
            installed(tmp_path, "settings", "--steam-base", base, "--adapter", mode).returncode == 0
        )
    else:
        base = settings.STEAM
    expected = str(PureWindowsPath(base) / settings.SUFFIX)
    default = watch.adapter.GAME
    result = dict(pid=7, started="10", devices=[wifi, lan] if mode else [lan])
    ps = Mock(return_value=json.dumps(result).encode())
    monkeypatch.setattr(watch.subprocess, "check_output", ps)
    monkeypatch.setattr(mhur, "doctor", lambda: True)
    monkeypatch.setattr(player.time, "sleep", Mock(side_effect=KeyboardInterrupt))
    monkeypatch.setattr(watch.adapter, "limited", lambda _: (expected, "10"))
    monkeypatch.setattr(watch.adapter, "endpoints", lambda: [(2, lan["ip"], 3333, 7, 12)])
    from uuid import UUID
    from struct import pack_into
    from ipaddress import IPv4Address

    class Api:
        index = 0

        def ConvertInterfaceIndexToLuid(self, index, _ptr):
            self.index = index
            return 0

        def ConvertInterfaceLuidToGuid(self, _ptr, guid):
            guid.raw = UUID(str([wifi, lan][self.index - 1]["adapter"])).bytes_le
            return 0

        def GetIpAddrTable(self, buf, *args):
            pack_into("<I", buf, 0, 2)
            for offset, device in enumerate([wifi, lan]):
                pack_into(
                    "<4sI",
                    buf,
                    4 + 24 * offset,
                    IPv4Address(str(device["ip"])).packed,
                    device["index"],
                )
            return 0

        def GetExtendedTcpTable(self, *args):
            return 0

    monkeypatch.setattr(watch.adapter.ct, "windll", Mock(iphlpapi=Api()), raising=False)
    opened = Mock(side_effect=KeyboardInterrupt)
    monkeypatch.setattr(watch.Feed, "__enter__", lambda feed: opened(feed.command))
    assert mhur.main(["start"]) == 0
    opened.assert_called_once()
    command = opened.call_args.args[0]
    assert command[2].endswith(str(lan["adapter"]) + "}")
    assert lan["ip"] in command[7] and "3333" in command[7] and wifi["ip"] not in command[7]
    assert base not in str(ps.call_args) and base not in capsys.readouterr().out
    if mode is None:
        return
    assert watch.adapter.GAME == default
    assert str(PureWindowsPath(settings.STEAM) / settings.SUFFIX) == default
    with watch.installation(base):
        saved = dict(lan, pid=7, started="10")
        assert watch.snapshot(saved)[1] == {3333: 12}
        for image, stamp in [(default, "10"), (expected + ".other", "10"), (expected, "11")]:
            monkeypatch.setattr(watch.adapter, "limited", lambda _: (image, stamp))
            with pytest.raises(ValueError):
                watch.snapshot(saved)


def test_waiting_advice_tracks_settings_errors(monkeypatch, capsys):
    from unittest.mock import Mock
    from subprocess import CalledProcessError

    missing = CalledProcessError(1, "hidden")
    ambiguous = ValueError("adapter selection")
    changed = ValueError("game identity changed")
    attempts = [missing, ambiguous, ambiguous, changed, changed, missing]
    probe = Mock(side_effect=attempts)
    monkeypatch.setattr(watch, "snapshot", probe)
    watch.follow("p", object(), Mock(side_effect=[True] * 5 + [False]))
    assert probe.call_args.args == ("auto",)
    text = capsys.readouterr().out
    assert text.count("--adapter") == text.count("--steam-base") == 1
    assert text.count("reason=game-ready") == 2 and "hidden" not in text
