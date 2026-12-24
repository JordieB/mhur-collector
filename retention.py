"""Local pcapng retention. No game parser imports. No payload decoding."""

import base64, hashlib, ipaddress, json, os, struct, time, uuid
from pathlib import Path

ROOT = Path.home() / "MHUR-local-archive"
MAX = 262144


def digest(data):
    return hashlib.sha256(data).hexdigest()


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def encoded(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n").encode()


def publish(path, data):
    """Never replace a committed artifact. An orphan .part is never a checkpoint."""
    if path.exists():
        check(digest(path.read_bytes()) == digest(data), "existing artifact differs " + path.name)
        return
    tmp = path.with_name(path.name + "." + uuid.uuid4().hex + ".part")
    with tmp.open("xb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    # Atomic on the local NTFS volume. No overwrite if another writer won.
    os.link(tmp, path)
    tmp.unlink()


def block(src):
    head = src.read(8)
    if not head:
        return None
    check(len(head) == 8, "partial block header")
    kind, size = struct.unpack("<II", head)
    check(12 <= size <= MAX and size % 4 == 0, "malformed block size")
    rest = src.read(size - 8)
    check(len(rest) == size - 8, "partial block")
    check(struct.unpack_from("<I", rest, len(rest) - 4)[0] == size, "block trailer mismatch")
    return kind, head + rest


def header(src):
    sh = block(src)
    check(sh and sh[0] == 0x0A0D0D0A and sh[1][8:12] == b"\x4d\x3c\x2b\x1a", "bad section")
    iface = block(src)
    check(
        iface and iface[0] == 1 and iface[1][8:10] == b"\x01\x00", "expected one Ethernet adapter"
    )
    assert iface is not None
    raw = iface[1]
    off = 16
    scale = 10**6
    while off + 4 <= len(raw) - 4:
        tag, n = struct.unpack_from("<HH", raw, off)
        if not tag:
            break
        check(off + 4 + n <= len(raw) - 4, "invalid interface option")
        if tag == 9:
            check(n == 1 and raw[off + 4] in (6, 7, 8, 9), "unsupported timestamp scale")
            scale = 10 ** raw[off + 4]
        off += 4 + ((n + 3) // 4) * 4
    assert sh is not None
    return sh[1] + raw, scale


def record(raw, num, scale, local):
    check(len(raw) >= 32, "short EPB")
    idx, hi, lo, cap, wire = struct.unpack_from("<5I", raw, 8)
    check(idx == 0 and 34 <= cap == wire <= len(raw) - 32, "truncated record")
    frame = raw[28 : 28 + cap]
    check(
        frame[12:14] == b"\x08\x00" and frame[14] >> 4 == 4 and frame[23] in (6, 17),
        "unexpected transport",
    )
    src, dst = frame[26:30], frame[30:34]
    check((src == local) != (dst == local), "ambiguous local direction")
    return dict(
        frame=num,
        ns=((hi << 32) + lo) * (10**9 // scale),
        direction="out" if src == local else "in",
        wire=wire,
        captured=cap,
        transport="udp" if frame[23] == 17 else "tcp",
        ethernet=base64.b64encode(frame).decode("ascii"),
    )
