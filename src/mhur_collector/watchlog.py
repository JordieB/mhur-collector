"""Player messages for a single watch session."""

from datetime import datetime
from contextlib import contextmanager
import os
import subprocess
import sqlite3


def show(message, level="INFO"):
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {level} {message}", flush=True)


LIMIT = 1_048_576
HEADER = b" DEBUG MHUR watch diagnostics v1\n"
active = False
_stream = None


def reset(stream):
    stream.seek(0)
    stream.truncate()
    stream.write(datetime.now().strftime("%Y-%m-%d %H:%M:%S").encode() + HEADER)


def unavailable():
    show("Details unavailable. Match tracking can still run.", "WARNING")


@contextmanager
def session(home):
    from mhur_collector import outbox

    global _stream, active
    active = True
    path = home / "watch-debug.log"
    stream = None
    try:
        try:
            if os.path.lexists(path):
                info = outbox.ordinary(path)
                stream = path.open("r+b", buffering=0)
                if not os.path.samestat(info, os.fstat(stream.fileno())):
                    raise ValueError
                first = stream.readline(20 + len(HEADER))
                datetime.strptime(first[:19].decode(), "%Y-%m-%d %H:%M:%S")
                if first[19:] != HEADER:
                    raise ValueError
            else:
                stream = path.open("x+b", buffering=0)
            reset(stream)
            _stream = stream
        except OSError, ValueError:
            unavailable()
        try:
            yield
        except KeyboardInterrupt:
            debug("Stopped by player")
            raise
        except Exception as exc:
            debug(f"watch failed: {category(exc)}")
            raise
    finally:
        active = False
        _stream = None
        if stream is not None:
            try:
                stream.close()
            except OSError:
                unavailable()


def debug(event):
    global _stream
    if _stream is None:
        return
    try:
        line = f"{datetime.now():%Y-%m-%d %H:%M:%S} DEBUG {event}\n".encode()
        if _stream.tell() + len(line) > LIMIT:
            reset(_stream)
        _stream.write(line)
    except OSError, ValueError:
        _stream = None
        unavailable()


def category(exc):
    if isinstance(exc, sqlite3.Error):
        return "sqlite3.Error"
    if isinstance(exc, subprocess.SubprocessError):
        return "SubprocessError"
    for kind in (OSError, ValueError, KeyError, RuntimeError):
        if isinstance(exc, kind):
            return kind.__name__
    return "OtherError"
