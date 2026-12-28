"""Observe automatic commits through independent readers while the feed is open."""

import json
import re
import threading
from unittest.mock import Mock

import pytest

from mhur_collector import cli, mhur, owned, watch
from test_import import session
from test_occurrence import packets
from test_player import invoke


@pytest.fixture
def scoped(tmp_path, monkeypatch):
    def install(payloads, before_stop=None):
        (tmp_path / "mhur-history").mkdir(mode=0o700, exist_ok=True)
        source, proof = session(tmp_path, payloads)
        timestamps = iter(owned.Scope.read(proof).times)
        feeds = []

        class Feed:
            finished = threading.Event()

            def __init__(self, *args):
                self.pipe = source.open("rb")
                feeds.append(self)

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.pipe.close()

            def take(self):
                if self.pipe.tell():
                    return []
                return list(watch.frames(self.pipe))

        def snapshot(_):
            return dict(pid=1, started=1, ip="192.0.2.1"), {12345: 1}

        def now():
            try:
                return next(timestamps)
            except StopIteration:
                if before_stop:
                    before_stop(feeds[-1])
                raise KeyboardInterrupt from None

        monkeypatch.setattr(mhur, "doctor", lambda: True)
        monkeypatch.setattr(watch, "Feed", Feed)
        monkeypatch.setattr(watch, "snapshot", snapshot)
        monkeypatch.setattr(watch, "time_ns", now)
        return feeds

    return install


def start(root, *options):
    return cli.run(["start", "--profile", "p", *options])


@pytest.mark.parametrize("options", [[], ["--diagnostics"]])
def test_read_while_recording(tmp_path, scoped, options):
    from test_workflow import installed

    def inspect(feed):
        assert not feed.pipe.closed
        (match,) = invoke(tmp_path, "history")["history"]
        assert invoke(tmp_path, "detail", str(match["id"])) == match
        assert match["cards"]["kos"] == ["own", 4]
        assert match["is_rank"] is True and match["rank_basis"] == "ranked_points_delta"
        if options:
            for command in ("clear-cache", "reparse", "settings"):
                flags = ["--reset"] if command == "settings" else ["--profile", "p"]
                blocked = installed(tmp_path, command, *flags)
                assert blocked.returncode == 3
                assert "writer lock" in blocked.stderr and "Ctrl+C" in blocked.stderr
                assert "session=" in blocked.stderr and str(tmp_path) not in blocked.stderr
                assert not blocked.stdout

    reads = Mock(side_effect=inspect)
    feeds = scoped(packets(), reads)
    assert start(tmp_path, *options) == 0
    reads.assert_called_once()
    assert len(feeds) == 1 and feeds[0].pipe.closed
    cache = tmp_path / "mhur-diagnostics"
    assert cache.exists() == bool(options)
    if options:
        state = json.loads((cache / "health.json").read_bytes())
        assert state["committed"] == 1 and state["state"] == "stopped"
        assert list(cache.glob("*-*.json"))


def test_stop_in_parser_preserves_input(tmp_path, scoped, monkeypatch):
    from mhur_collector import occurrence

    feeds = scoped([*packets(), *packets(sequence=4)])
    with monkeypatch.context() as interrupt:
        parser = Mock(side_effect=KeyboardInterrupt)
        interrupt.setattr(occurrence, "completion", parser)
        assert start(tmp_path, "--diagnostics") == 0
    parser.assert_called_once()
    assert len(feeds) == 1 and feeds[0].pipe.closed
    assert not invoke(tmp_path, "history")["history"]
    (path,) = (tmp_path / "mhur-diagnostics").glob("*-*.json")
    before = path.read_bytes()
    assert json.loads(before)["prediction"] == {"status": "pending"}
    for _ in range(2):
        (result,) = invoke(tmp_path, "reparse")["results"]
        assert result["status"] == "completed"
        assert result["is_rank"] is True
        assert path.read_bytes() == before
    assert len(invoke(tmp_path, "history")["history"]) == 1


@pytest.mark.parametrize("payloads", [[b"unrelated"], packets()[:1], [b"malformed"]])
def test_stop_without_match(tmp_path, scoped, payloads, capsys):
    feeds = scoped(payloads)
    assert start(tmp_path) == 0
    assert feeds[0].pipe.closed
    assert invoke(tmp_path, "history")["history"] == []
    assert not (tmp_path / "mhur-diagnostics").exists()
    text = capsys.readouterr().out
    assert "parsed=0" in text and "committed=0" in text
    assert ("partial" if payloads == packets()[:1] else "no result") in text


def lines(root, console):
    debug = (root / "mhur-history" / "watch-debug.log").read_text()
    events = [*console.splitlines(), *debug.splitlines()[1:]]
    for event in events:
        assert re.match(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d (DEBUG|INFO|WARNING|ERROR) ", event)
    ids = [re.findall(r"session=([a-f0-9]{12})", event) for event in events]
    assert ids and all(len(items) == 1 for items in ids)
    assert len({items[0] for items in ids}) == 1
    for text in (
        str(root),
        "192.0.2.1",
        "udp=12345",
        "secret-example",
        packets()[0].hex(),
        "hidden_name",
    ):
        assert text not in debug + console
    return debug


@pytest.mark.parametrize("diagnostics", [False, True])
def test_session_events(tmp_path, monkeypatch, scoped, diagnostics, capsys):
    seen = set()
    for _ in range(2):
        scoped(packets())
        options = ["--diagnostics"] if diagnostics else []
        assert start(tmp_path, *options) == 0
        output = capsys.readouterr()
        assert not output.err
        log = lines(tmp_path, output.out)
        for text in (output.out, log):
            assert "recording" in text and "processing" in text and "persistence" in text
            assert "frames=2" in text and "parsed=1" in text and "committed=1" in text
            assert f"retained={int(diagnostics)}" in text
            assert "saved or updated" in text
        seen.add(re.findall(r"session=([a-f0-9]{12})", log)[0])
    assert len(seen) == 2
    assert len(invoke(tmp_path, "history")["history"]) == 1


@pytest.mark.parametrize("stage", ["processing", "persistence"])
def test_private_fault(tmp_path, scoped, monkeypatch, stage, capsys):
    from mhur_collector import history, occurrence

    feeds = scoped(packets())
    target = (history, "save") if stage == "persistence" else (occurrence, "completion")
    with monkeypatch.context() as broken:
        broken.setattr(*target, Mock(side_effect=OSError("secret-example")))
        assert start(tmp_path, "--diagnostics") == 3
    assert feeds[0].pipe.closed
    console = capsys.readouterr().out
    private = lines(tmp_path, console)
    for text in (console, private):
        assert "ERROR" in text and f"stage={stage}" in text
        assert "committed=0" in text and "reparse" in text
        assert "saved or updated" not in text
    assert len(list((tmp_path / "mhur-diagnostics").glob("*-*.json"))) == 1
    assert not invoke(tmp_path, "history")["history"]
    invoke(tmp_path, "reparse")
    assert len(invoke(tmp_path, "history")["history"]) == 1


def test_empty_feed(tmp_path, scoped, monkeypatch, capsys):
    scoped(packets())
    monkeypatch.setattr(watch, "frames", lambda _: iter(()))
    assert start(tmp_path) == 0
    output = capsys.readouterr().out
    assert "frames=0" in output and "no result" in output
    assert "committed=0" in output and "saved or updated" not in output


def test_log_failure_preserves_recording(tmp_path, scoped, capsys):
    scoped(packets())
    home = tmp_path / "mhur-history"
    home.mkdir(mode=0o700, exist_ok=True)
    debug = home / "watch-debug.log"
    debug.write_bytes(b"foreign")
    assert start(tmp_path) == 0
    text = capsys.readouterr().out
    assert "WARNING" in text and "committed=1" in text
    assert len(set(re.findall(r"session=([a-f0-9]{12})", text))) == 1
    assert debug.read_bytes() == b"foreign"
    assert len(invoke(tmp_path, "history")["history"]) == 1


def test_recovery_reports_separately(tmp_path, scoped, capsys, monkeypatch):
    from mhur_collector import history

    scoped(packets())
    with monkeypatch.context() as fault:
        fault.setattr(history, "save", Mock(side_effect=OSError("secret-example")))
        assert start(tmp_path) == 3
    capsys.readouterr()
    args = ["--profile", "hidden_name"]
    assert cli.run(["reparse", *args]) == 0
    unrelated = capsys.readouterr()
    assert json.loads(unrelated.out)["results"] == []
    assert "hidden_name" not in unrelated.err and "recovered=0" in unrelated.err
    args[1] = "p"
    for recovered in (1, 0):
        assert cli.run(["reparse", *args]) == 0
        output = capsys.readouterr()
        assert json.loads(output.out)["results"] == []
        assert f"recovered={recovered}" in output.err
        assert "session=" in output.err and str(tmp_path) not in output.err
    assert cli.run(["clear-cache", *args]) == 0
    cleared = capsys.readouterr()
    assert json.loads(cleared.out) == {"cleared": 0}
    assert "session=" in cleared.err and "cleared=0" in cleared.err
    assert cli.run(["detail", "500", *args]) == 3
    error = capsys.readouterr()
    assert not error.out and "session=" in error.err and "detail" in error.err
    assert len(invoke(tmp_path, "history")["history"]) == 1


def test_stop_during_status_reports_actual_commit(tmp_path, monkeypatch, scoped, capsys):
    from pathlib import Path

    feeds = scoped(packets())
    replace = Path.replace
    interrupted = []

    def interrupt(temp, dest):
        if dest.name == "health.json":
            stats = json.loads(temp.read_bytes())
            if stats["committed"] == 1 and not interrupted:
                interrupted.append(True)
                raise KeyboardInterrupt
        return replace(temp, dest)

    monkeypatch.setattr(Path, "replace", interrupt)
    assert start(tmp_path, "--diagnostics") == 0
    assert interrupted and feeds[0].pipe.closed
    console = capsys.readouterr().out
    debug = lines(tmp_path, console)
    for text in (console, debug):
        assert "committed=1" in text and "partial input" not in text
    status = json.loads((tmp_path / "mhur-diagnostics" / "health.json").read_bytes())
    assert status["state"] == "stopped" and status["committed"] == 1
    assert len(invoke(tmp_path, "history")["history"]) == 1


def test_bare_commands(tmp_path, scoped, capsys):
    from test_workflow import installed

    feeds = scoped(packets())
    assert cli.run(["start"]) == 0 and feeds[0].pipe.closed
    assert "committed=1" in capsys.readouterr().out
    assert not (tmp_path / "mhur-diagnostics").exists()
    saved = installed(tmp_path, "history", "--json")
    assert saved.returncode == 0
    result = json.loads(saved.stdout)
    assert result["profile"] == "p1"
    (match,) = result["history"]
    key = str(match["id"])
    assert json.loads(installed(tmp_path, "detail", key, "--json").stdout) == match
    for command in (["history"], ["detail", key]):
        output = installed(tmp_path, *command)
        assert output.returncode == 0 and "own 4" in output.stdout
        assert "Ranked | Net RP +20" in output.stdout
        assert not output.stdout.lstrip().startswith("{")
    assert json.loads(installed(tmp_path, "reparse").stdout)["results"] == []
    assert json.loads(installed(tmp_path, "clear-cache").stdout)["cleared"] == 0
    assert installed(tmp_path, "history", "--json").stdout == saved.stdout


@pytest.mark.parametrize("stage", ["processing", "persistence"])
def test_actionable_result_errors(tmp_path, scoped, monkeypatch, stage, capsys):
    from mhur_collector import occurrence, history

    scoped(packets())
    module, method = (history, "save") if stage == "persistence" else (occurrence, "completion")
    monkeypatch.setattr(module, method, Mock(side_effect=OSError("secret-example")))
    assert start(tmp_path) == 3
    console = capsys.readouterr().out
    assert "session=" in console and f"stage={stage}" in console
    assert "secret-example" not in console
    if stage == "processing":
        assert "no retained" in console.lower() and "reparse" not in console
    else:
        assert "pending" in console.lower() and "reparse" in console
