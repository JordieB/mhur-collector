"""Recompute only sealed synthetic local observations."""

from contextlib import closing
import json
import pytest
from mhur_collector import diagnostics
from mhur_collector import history
from mhur_collector import outbox
from mhur_collector.occurrence import Stream
from test_occurrence import packets


def observe(tmp_path):
    root = tmp_path / "mhur-diagnostics"
    root.mkdir(mode=0o700, exist_ok=True)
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
    from mhur_collector import recheck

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


def test_private_recheck_cli(tmp_path, capsys):
    from test_player import invoke
    from mhur_collector import cli as launch

    record, expected = observe(tmp_path)
    home = tmp_path / "mhur-history"
    with closing(history.open_db(home / "history.sqlite")) as db:
        weak = dict(expected, link=None, cards=[("unknown", None)] * 4, supported=False)
        history.save(db, "p", weak, "watch", 1)

    args = ["reparse", "--local", str(tmp_path), "--profile"]
    assert launch.run([*args, "other"]) == 0
    assert json.loads(capsys.readouterr().out)["results"] == []
    for _ in range(2):
        result = invoke(tmp_path, "reparse")
        assert result["results"][0]["status"] == "completed"
        assert record["stream"] not in json.dumps(result)
    with closing(history.open_db(home / "history.sqlite")) as db:
        assert db.execute("SELECT parser, quality, supported FROM matches").fetchall() == [
            (2, "linked", 1)
        ]
        assert db.execute("SELECT count(*) FROM receipts WHERE parser=2").fetchone() == (1,)
        assert db.execute("SELECT count(*) FROM cards WHERE outcome='own'").fetchone() == (2,)
    path = next((tmp_path / "mhur-diagnostics").glob("*-*.json"))
    path.write_bytes(path.read_bytes() + b" ")
    assert launch.run([*args, "p"]) == 3


def test_expired_observation_still_yields_machine_output(tmp_path, capsys, monkeypatch):
    from mhur_collector import cli as launch

    args = ["reparse", "--local", str(tmp_path), "--profile", "p"]
    assert launch.run(args) == 0
    assert json.loads(capsys.readouterr().out)["results"] == []
    observe(tmp_path)
    now = diagnostics.time.time()
    monkeypatch.setattr(diagnostics.time, "time", lambda: now + 86401)
    assert launch.run(args) == 0
    output = capsys.readouterr()
    assert json.loads(output.out)["results"] == [] and "Expired" in output.err


def test_abstain_only_on_authenticated_structural_failure(tmp_path):
    from test_player import invoke
    from pathlib import Path
    from hashlib import sha256

    record, _ = observe(tmp_path)
    root = tmp_path / "mhur-diagnostics"
    home = tmp_path / "mhur-history"
    with closing(history.open_db(home / "history.sqlite")) as db:
        cache = diagnostics.Cache(root, outbox.Queue(home, db).owner)
        a, b = record["parts"]
        for bad in [[4, 3, 9, b[3], b[4]], [6, 3, 9, b[3], 0]]:
            cache.save(dict(record, parts=[a, bad], at=bad[0]))

    def snapshot():
        return {p: sha256(p.read_bytes()).digest() for p in root.glob("*-*.json")}

    original: dict[Path, bytes] = snapshot()
    for _ in range(2):
        items = invoke(tmp_path, "reparse")["results"]
        assert len(items) == 3
        assert sorted(r["status"] for r in items) == ["abstained", "abstained", "completed"]
        assert {s for r in items if r["status"] == "abstained" for s in r["issues"]} == {
            "invalid fragment",
            "expired fragment",
        }
    assert snapshot() == original
    with closing(history.open_db(home / "history.sqlite")) as db:
        assert db.execute("select count(*) from matches").fetchone() == (1,)
        assert db.execute("select count(*) from receipts").fetchone() == (1,)


def test_interrupt_after_prediction_publish(tmp_path, monkeypatch):
    from pathlib import Path
    from test_player import invoke

    root = tmp_path / "mhur-diagnostics"
    unlink = Path.unlink

    def interrupt(path, *args, **kwargs):
        if path.parent == root and path.match("*-*.json"):
            raise KeyboardInterrupt
        return unlink(path, *args, **kwargs)

    with monkeypatch.context() as interrupted:
        interrupted.setattr(Path, "unlink", interrupt)
        with pytest.raises(KeyboardInterrupt):
            observe(tmp_path)
    before = {path: path.read_bytes() for path in root.glob("*-*.json")}
    assert sorted(json.loads(blob)["prediction"]["status"] for blob in before.values()) == [
        "completed",
        "pending",
    ]
    for _ in range(2):
        (result,) = invoke(tmp_path, "reparse")["results"]
        assert result["status"] == "completed"
    assert all(path.read_bytes() == blob for path, blob in before.items())
    assert len(invoke(tmp_path, "history")["history"]) == 1


def test_repeated_seals_report_one_observation(tmp_path, monkeypatch):
    from test_player import invoke

    record, _ = observe(tmp_path)
    root = tmp_path / "mhur-diagnostics"
    home = tmp_path / "mhur-history"
    now = diagnostics.time.time()
    monkeypatch.setattr(diagnostics.time, "time", lambda: now + 2)
    with closing(history.open_db(home / "history.sqlite")) as db:
        cache = diagnostics.Cache(root, outbox.Queue(home, db).owner)
        cache.save(record)
        cache.save(dict(record, prediction={"status": "pending"}))
    originals = {path: path.read_bytes() for path in root.glob("*-*.json")}
    assert len(originals) == 3
    for _ in range(2):
        (only,) = invoke(tmp_path, "reparse")["results"]
        assert only["status"] == "completed"
        assert all(path.read_bytes() == blob for path, blob in originals.items())
