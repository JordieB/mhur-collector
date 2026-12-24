"""Fence fragments by socket and channel. Keep only personal, completed observations."""

from hashlib import sha256

import board
import results_v3 as parser


def completion(parts, x, n):
    valid = []
    for args in parser.pairs(parts, x, n):
        try:
            fields = parser.extract(*args)["values"]
        except ValueError:
            continue
        link, cards = board.read(*args)
        if fields["place"] is not None or link:
            valid.append(dict(values=fields, link=link, cards=cards))
    return valid[0] if len(valid) == 1 else None


class Stream:
    def __init__(self):
        self.pending = {}

    def reset(self):
        self.pending.clear()

    def push(self, flow, ns, payload):
        if len(self.pending) >= 128:
            self.reset()
        channels = self.pending.setdefault(flow, {})
        packet = (ns, ns / 1e9, payload)
        matches = []
        for channel, parts, x, n in parser.messages([packet], channels):
            if not 0 <= ns - parts[0][0] <= 8_000_000_000:
                continue
            match = completion(parts, x, n)
            if match:
                sequence = parts[0][2]
                stream = sha256(repr((flow, channel, sequence)).encode()).hexdigest()
                matches.append(dict(match, stream=stream, at=ns))
        if len(channels) > 32:
            channels.clear()
        return matches
