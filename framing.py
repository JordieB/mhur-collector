import math, re, struct
from typing import NamedTuple


def require(ok, message):
    if not ok:
        raise ValueError(message)


def u(word, pos, width):
    return (word >> pos) & ((1 << width) - 1)


class Record(NamedTuple):
    start: int
    control: int
    pause: int
    sequenced: int
    channel: int
    flags: int
    sequence: int
    part: int
    tag: int
    body_bits: int
    header_bits: int
    stop: int


def decode(word, count_width=13, extension=True):
    """Walk forward only. Never use a target number or a marker to resync."""
    require(word & 1 == 0 and word.bit_length() > 66, "Unexpected envelope")
    h = 65 + 32 * u(word, 1, 4)
    pos = h + 1 + 11 * u(word, h, 1)
    end = word.bit_length() - 2
    require(u(word, end, 2) == 3 and pos <= end, "Unexpected footer")
    rows = []

    def read(width):
        nonlocal pos
        require(pos + width <= end, "Partial header")
        x = u(word, pos, width)
        pos += width
        return x

    while pos < end:
        begin = pos
        control = read(2) if read(1) else 0
        if control & 2:
            read(4)
        pause = read(1)
        sequenced = read(1)
        channel = 0
        for k in range(5):
            b = read(8)
            channel |= (b >> 1) << (7 * k)
            if not b & 1:
                break
        else:
            raise ValueError("Unexpected channel width")
        flags = read(3)
        sequence = read(10) if sequenced else -1
        part = read(2) if flags & 4 else -1
        tag = read(9) if sequenced or control & 1 else -1
        if extension and tag >= 0 and tag & 2:
            tag |= read(8) << 9
        size = read(count_width)
        stop = pos + size
        require(stop <= end, "Body overrun")
        rows.append(
            Record(
                begin,
                control,
                pause,
                sequenced,
                channel,
                flags,
                sequence,
                part,
                tag,
                size,
                pos - begin,
                stop,
            )
        )
        pos = stop
    require(pos == end, "Unconsumed bits")
    return rows
