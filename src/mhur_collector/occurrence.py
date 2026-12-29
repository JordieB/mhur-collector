"""Fence fragments by socket and channel. Keep only personal, completed observations."""

from hashlib import sha256

from mhur_collector import board
from mhur_collector.collector import LABELS
from mhur_collector import results_v3 as parser


def completion(parts, x, n, note=None, issues=None):
    valid = []
    for args in parser.pairs(parts, x, n):
        try:
            parsed = parser.extract(*args)
            fields = parsed["values"]
            present = {LABELS.get(row[0]) for row in args[-1]}
            unchecked = [k for k in parsed["reasons"] if k in present or k not in LABELS.values()]
            if issues is not None:
                issues.extend(f"{key}: {reason}" for key, reason in parsed["reasons"].items())
        except ValueError as exc:
            if issues is not None:
                issues.append(str(exc))
            continue
        link, cards, supported = board.evaluate(*args, issues=issues)
        if fields["place"] is not None or link:
            valid.append(
                dict(
                    values=fields,
                    link=link,
                    cards=cards,
                    supported=supported,
                    unchecked=unchecked,
                    rank_basis=parsed["rank_basis"],
                    rank_failures=parsed["rank_failures"],
                )
            )
    if len(valid) == 1:
        return valid[0]
    if issues is not None:
        issues.append("ambiguous completion" if valid else "insufficient evidence")
    if note:
        note("ambiguous_completion" if valid else "insufficient_evidence")
    return None


def socket_identity(flow):
    # The first sample after recording starts varies across overlapping inputs.
    return flow[:2] + flow[3:] if isinstance(flow, tuple) else flow


class Stream:
    def __init__(self):
        self.pending = {}
        self.reasons = {}

    def note(self, reason):
        self.reasons[reason] = self.reasons.get(reason, 0) + 1

    def reset(self):
        if any(self.pending.values()):
            self.note("unfinished")
        self.pending.clear()

    def push(self, flow, ns, payload, recorder=None, proof=None):
        # Count only unfinished messages. A full map still accepts continuations.
        for key, waiting in list(self.pending.items()):
            for channel, (parts, _, _) in list(waiting.items()):
                first = parts[0][0]
                start = first[0] if isinstance(first, tuple) else first
                if ns - start > 8_000_000_000 or (key == flow and ns < start):
                    del waiting[channel]
                    self.note("fragment_timeout")
            if not waiting:
                del self.pending[key]
        if flow not in self.pending and len(self.pending) >= 128:
            self.note("flow_limit")
            return []
        channels = self.pending.setdefault(flow, {})
        packet = (proof if recorder else ns, ns / 1e9, payload)
        matches = []
        for channel, parts, x, n in parser.messages([packet], channels, self.note):
            issues = [] if recorder else None
            retained = None
            sequence = parts[0][2]
            stream = sha256(repr((socket_identity(flow), channel, sequence)).encode()).hexdigest()
            if recorder and next(parser.pairs(parts, x, n), None):
                retained = recorder.retain(flow, channel, parts, x, n, stream)
            match = completion(parts, x, n, self.note, issues)
            if recorder and retained:
                recorder.annotate(retained, match, issues)
            if match:
                matches.append(dict(match, stream=stream, at=ns))
        if len(channels) > 32:
            self.note("channel_limit")
            channels.clear()
        if not channels:
            del self.pending[flow]
        return matches
