"""Scoped Windows adapter. Bound the native stream, send no packets and save no bytes."""

from collections import deque
import struct
import subprocess
import threading

import durable_capture as adapter
from framing import require
import retention


def frames(pipe):
    _, scale = retention.header(pipe)
    while pair := retention.block(pipe):
        kind, block = pair
        if kind == 5:
            continue
        require(kind == 6 and len(block) >= 32, "malformed pipe block")
        index, high, low, size, wire = struct.unpack_from("<5I", block, 8)
        require(index == 0 and size <= len(block) - 32, "invalid record")
        stamp = ((high << 32) + low) * (10**9 // scale)
        yield stamp, block[28 : 28 + size] if size == wire else b""


class Feed:
    def __init__(self, meta, ports):
        self.command = adapter.command(meta, (ports, set()), adapter.LIMIT - 1, adapter.BUDGET)
        self.guard = threading.Lock()
        self.buffer = deque()
        self.size = 0
        self.finished = threading.Event()

    def __enter__(self):
        self.process = subprocess.Popen(
            self.command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.worker = threading.Thread(target=self.pump, daemon=True)
        try:
            self.worker.start()
        except BaseException:
            self.close()
            raise
        return self

    def pump(self):
        try:
            for stamp, frame in frames(self.process.stdout):
                with self.guard:
                    if self.size + len(frame) > 4_000_000 or len(self.buffer) >= 4096:
                        return
                    self.buffer.append((stamp, frame))
                    self.size += len(frame)
        except ValueError, OSError:
            pass
        finally:
            self.finished.set()

    def take(self):
        with self.guard:
            batch = self.buffer
            self.buffer = deque()
            self.size = 0
        return batch

    def close(self):
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait(timeout=5)
        if self.worker.ident is not None:
            self.worker.join(timeout=5)
        self.process.stdout.close()

    def __exit__(self, *exc):
        self.close()
