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
            watch.subprocess, "check_output", lambda *a, **kw: json.dumps(result).encode()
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
