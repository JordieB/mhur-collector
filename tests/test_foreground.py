"""Observe automatic commits through independent readers while the feed is open."""

import json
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
    return cli.run(
        ["start", "--local", str(root), "--profile", "p", "--accept-owned-udp", *options]
    )


@pytest.mark.parametrize("options", [[], ["--diagnostics"]])
def test_read_while_recording(tmp_path, scoped, options):
    from test_workflow import installed

    def inspect(feed):
        assert not feed.pipe.closed
        (match,) = invoke(tmp_path, "history")["history"]
        assert invoke(tmp_path, "detail", str(match["id"])) == match
        assert match["cards"]["kos"] == ["own", 4]
        if options:
            clear = installed(tmp_path, "clear-cache", "--profile", "p", "--local", str(tmp_path))
            assert clear.returncode == 3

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
        assert path.read_bytes() == before
    assert len(invoke(tmp_path, "history")["history"]) == 1


@pytest.mark.parametrize("payloads", [[b"unrelated"], packets()[:1], [b"malformed"]])
def test_stop_without_match(tmp_path, scoped, payloads):
    feeds = scoped(payloads)
    assert start(tmp_path) == 0
    assert feeds[0].pipe.closed
    assert invoke(tmp_path, "history")["history"] == []
    assert not (tmp_path / "mhur-diagnostics").exists()
