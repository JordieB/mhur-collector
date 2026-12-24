"""Commit validated closed inputs only after ownership and continuity checks finish."""

from framing import require
from occurrence import Stream
import results_v3


def replay(source, side, profile, queue):
    for path in (source, side):
        require(
            not str(path.absolute()).startswith("\\\\")
            and not str(path.resolve()).startswith("\\\\"),
            "local only",
        )
    stream = Stream()
    batch = []
    barrier = 0

    def observe(flow, epoch, ns, payload):
        nonlocal barrier
        if epoch != barrier:
            stream.reset()
            barrier = epoch
        batch.extend(stream.push(flow, ns, payload))

    report = results_v3.run(source, side, observe=observe)
    require(report["owned"] is not None, "inconsistent projection")
    stream.reset()
    origin = "journal" if source.is_dir() else "raw"
    for match in batch:
        queue.submit(profile, match, origin)
    return dict(
        observations=len(batch),
        abstentions=stream.reasons,
        gap=report["gap"],
        truncated=report["truncated"],
        ownership_gaps=len(report["ownership_gaps"]),
    )
