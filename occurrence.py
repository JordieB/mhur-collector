"""Fence fragments by socket and channel. Keep only personal, completed observations."""

from hashlib import sha256

import board
from collector import LABELS
import results_v3 as parser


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
                    values=fields, link=link, cards=cards, supported=supported, unchecked=unchecked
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
        if len(self.pending) >= 128:
            self.reset()
        channels = self.pending.setdefault(flow, {})
        # Sequence numbers can wrap during an idle period or after a lost finish.
        # Expire before duplicate comparison, including a byte-identical next start.
        for channel, (parts, _, _) in list(channels.items()):
            if not 0 <= ns - (parts[0][0][0] if recorder else parts[0][0]) <= 8_000_000_000:
                del channels[channel]
                self.note("fragment_timeout")
        packet = (proof if recorder else ns, ns / 1e9, payload)
        matches = []
        for channel, parts, x, n in parser.messages([packet], channels, self.note):
            issues = [] if recorder else None
            match = completion(parts, x, n, self.note, issues)
            if match or (recorder and next(parser.pairs(parts, x, n), None)):
                sequence = parts[0][2]
                stream = sha256(
                    repr((socket_identity(flow), channel, sequence)).encode()
                ).hexdigest()
                if recorder:
                    recorder.result(flow, channel, parts, x, n, stream, match, issues)
                if match:
                    matches.append(dict(match, stream=stream, at=ns))
        if len(channels) > 32:
            self.note("channel_limit")
            channels.clear()
        return matches
