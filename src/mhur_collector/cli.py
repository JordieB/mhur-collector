"""Command-line entry points for the local collector."""

import sys
import tempfile
from pathlib import Path

from . import demo, retention
from .mhur import main as collect


def run(args):
    if args == ["demo"]:
        with tempfile.TemporaryDirectory() as directory:
            previous = retention.ROOT
            try:
                retention.ROOT = Path(directory)
                return demo.run(collect)
            finally:
                retention.ROOT = previous
    return collect(args)


def main():
    return run(sys.argv[1:])
