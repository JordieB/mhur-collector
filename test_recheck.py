"""Recompute only sealed synthetic local observations."""

from contextlib import closing
import json
import pytest
import diagnostics
import history
import outbox
from occurrence import Stream
from test_occurrence import packets


def observe(tmp_path):
    root = tmp_path / "mhur-diagnostics"
    root.mkdir(mode=0o700)
    home = tmp_path / "mhur-history"
    outbox.prepare(home)
    with closing(history.open_db(home / "history.sqlite")) as db:
        cache = diagnostics.Recorder(root, outbox.Queue(home, db).owner)
        cache.profile = "p"
        cache.pid = cache.started = 1
        stream = Stream()
        first, last = packets()
        flow = (1, 2, 3, b"peer", 4)
        stream.push(flow, 5, first, cache, (5, 3, 9))
        (expected,) = stream.push(flow, 6, last, cache, (6, 3, 9))
    return json.loads(next(root.glob("*-*.json")).read_bytes()), expected


def test_recheck_requires_verified_ranges(tmp_path):
    import recheck

    record, expected = observe(tmp_path)
    record["prediction"] = {"status": "abstained"}
    assert recheck.decode(record)[0] == expected
    for changes in (dict(at=8), dict(started=3), dict(since=6), dict(bits=1), dict(stream="x")):
        with pytest.raises(ValueError):
            recheck.decode(dict(record, **changes))
    for i in range(5):
        part = record["parts"][1].copy()
        part[i] += 20
        with pytest.raises(ValueError):
            recheck.decode(dict(record, parts=[record["parts"][0], part]))
