from mhur_collector.framing import require, u, signed

RATING_AUX = {10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 26, 28, 1000, 1001}


def sections(x, n, q, rows):
    stop = q + 96 * rows
    require(stop + 32 <= n, "short Rating trailer")
    require(u(x, stop, 16) == 0, "unrecognized Rating trailer at message bit " + str(stop))
    count = u(x, stop + 16, 16)
    first = stop + 32
    end = first + 96 * count
    require(count <= 32 and end + 16 <= n, "invalid bonus section")
    assists = u(x, end, 16)
    require(assists <= 32 and end + 16 + 184 * assists <= n, "invalid assist section")
    return first, count, end, assists, end + 16 + 184 * assists


def total(x, n, q, rating):
    first, count, end, assists, _ = sections(x, n, q, len(rating))
    offsets = [q + 96 * i + 64 for i in range(len(rating))]
    offsets.extend(first + 96 * i + 32 for i in range(count))
    offsets.extend(end + 56 + 184 * i for i in range(assists))
    points = [signed(x, z) for z in offsets]
    require(all(0 <= v <= 1000000 for v in points), "invalid Rating score")
    return sum(points), dict(method="row + bonus + assist sum", message_bits=offsets)
