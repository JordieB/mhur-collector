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


def signed(word, pos):
    return u(word, pos, 32) - (u(word, pos + 31, 1) << 32)


def real(word, pos):
    return struct.unpack("<f", struct.pack("<I", u(word, pos, 32)))[0]


def at(parts, pos):
    loc = pos
    for frame, _time, _seq, bits, payload_start in parts:
        if loc < bits:
            return dict(
                frame=frame, message_bit=pos, body_bit=loc, udp_payload_bit=loc + payload_start
            )
        loc -= bits
    raise ValueError("Unmapped offset")


# No target frame, channel, match value or category order is used to locate tables.
# 6..32 rows, followed by a small positive 32-bit key in each row.
PREFIX = re.compile(rb"(?=([\x06-\x20])\x00.[\x00-\x03]\x00\x00)", re.S)


def tables(word, bits):
    if bits < 16 + 6 * 96:
        return
    for shift in range(8):
        n = (bits - shift) // 8
        buf = (word >> shift).to_bytes((bits - shift + 7) // 8, "little")[:n]
        for m in PREFIX.finditer(buf):
            count = m[1][0]
            pos = shift + 8 * m.start() + 16
            for width in (96, 128):
                after = pos + width * count
                if after > bits:
                    continue
                keys = set()
                rows = []
                for z in range(pos, after, width):
                    key = u(word, z, 32)
                    if not 0 < key < 1024 or key in keys:
                        break
                    keys.add(key)
                    if width == 128:
                        if u(word, z + 96, 32) != 0:
                            break
                        metric = signed(word, z + 32)
                    else:
                        metric = real(word, z + 32)
                        if not math.isfinite(metric) or (metric != 0 and abs(metric) < 1e-4):
                            break
                    points = signed(word, z + 64)
                    if abs(metric) > 1_000_000 or abs(points) > 1_000_000:
                        break
                    rows.append((key, metric, points))
                if len(rows) == count:
                    yield pos, width, rows
