"""Run the collector from its source directory, including under isolated Python."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src" / "mhur_collector"))

from mhur import main


def run(args):
    if args == ["demo"]:
        import tempfile

        import demo
        import retention

        with tempfile.TemporaryDirectory() as directory:
            previous = retention.ROOT
            try:
                retention.ROOT = Path(directory)
                return demo.run(main)
            finally:
                retention.ROOT = previous
    return main(args)


if __name__ == "__main__":
    raise SystemExit(run(sys.argv[1:]))
