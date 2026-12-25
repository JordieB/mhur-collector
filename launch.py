"""Run the collector from a source checkout."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from mhur_collector.cli import run

if __name__ == "__main__":
    raise SystemExit(run(sys.argv[1:]))
