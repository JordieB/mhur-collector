"""Feed trusted, sealed synthetic traffic through both legacy replay formats."""

import json
from contextlib import closing

import pytest

from mhur_collector import history
from mhur_collector import owned
from mhur_collector import outbox
from test_cli_positive import packet
from test_occurrence import packets


def session(tmp_path, payloads=None):
    source = tmp_path / "source.pcapng"
    log = tmp_path / "ownership.jsonl"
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
    log.write_text("".join(json.dumps(row) + "\n" for row in rows))
    source.write_bytes(
        packet(b"", 0)[:48]
        + b"".join(
            packet(payload, i)[48:]
            for i, payload in enumerate(payloads or (packets() + packets() + packets(sequence=4)))
        )
    )
    return source, log


def test_closed(tmp_path):
    from mhur_collector import imports

    source, log = session(tmp_path)
    projection = tmp_path / "journal"
    owned.store(source, owned.Scope.read(log), projection)
    home = tmp_path / "local"
    outbox.prepare(home)
    with closing(history.open_db(home / "history.sqlite")) as db:
        queue = outbox.Queue(home, db)
        for path in (source, projection, source):
            imports.replay(path, log, "player", queue)
            assert db.execute("select count(*) from matches").fetchone() == (2,)
        assert db.execute("select count(distinct origin) from receipts").fetchone() == (2,)
        (only,) = projection.glob("*.jsonl")
        only.write_bytes(only.read_bytes() + b" ")
        with pytest.raises(ValueError):
            imports.replay(projection, log, "player", queue)
