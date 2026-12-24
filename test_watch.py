"""Only fake Windows metadata and finite, synthetic, in-memory packet feeds."""

import io

import pytest

from test_import import session
import watch


def test_scoped_pipe(tmp_path, monkeypatch):

    source, _ = session(tmp_path)
    blob = source.read_bytes()
    seen = []

    class Process:
        def __init__(self, cmd, **kwargs):
            seen.append(cmd)
            self.stdout = io.BytesIO(blob)
            self.alive = True

        def poll(self):
            return None if self.alive else 1

        def kill(self):
            self.alive = False

        def wait(self, timeout):
            assert not self.alive

    monkeypatch.setattr(watch.subprocess, "Popen", Process)
    meta = dict(ip="10.0.0.1", adapter="00000000-0000-0000-0000-000000000001")
    with watch.Feed(meta, {12345: 1}) as source:
        source.worker.join(timeout=2)
        batch = source.take()
        assert len(batch) == 6 and batch[0][1][23] == 17
    (command,) = seen
    assert "-f" in command and "12345" in command[command.index("-f") + 1]
    assert command[-2:] == ["-w", "-"]
    with pytest.raises(ValueError):
        with watch.Feed(meta, {}):
            raise AssertionError("unscoped launch")
