"""Exercise the closed and streaming decoders with synthetic complete UDP messages."""

from test_board import message, pair
from test_synthetic_result import body, envelope
from mhur_collector.leaderboard import put


def packets(data=None, sequence=1023):
    word, bits = data or message()
    split = bits // 2
    return [
        envelope(word & ((1 << split) - 1), split, 1, sequence),
        envelope(word >> split, bits - split, 2, (sequence + 1) % 1024),
    ]


def test_completions():
    from mhur_collector.occurrence import Stream

    stream = Stream()
    first, last = packets()
    assert not stream.push(1, 100, first)
    assert not stream.push(2, 101, last)
    (match,) = stream.push(1, 102, last)
    assert match["at"] == 102 and match["values"]["place"] == 2
    assert match["cards"][0] == ("own", 123)
    assert not stream.push(1, 103, last)
    assert not stream.push(1, 104, first)
    stream.reset()
    assert not stream.push(1, 105, last)


def test_completion_boundary():
    from mhur_collector.occurrence import Stream

    stream = Stream()

    def run(data):
        first, last = packets(data)
        stream.push(1, 20, first)
        return stream.push(1, 21, last)

    x, n = body()
    assert not run((put(x, 16 + 6 * 128 + 32, 32, 99), n))
    (partial,) = run((x, n))
    assert partial["link"] is None and partial["values"]["place"] == 2
    data = message()
    _, x, n, p, _, q, _ = pair(data)
    (partial,) = run((put(x, p - 185 - 224 * 8, 16, 1), n))
    assert partial["cards"] == [("unknown", None)] * 4
    assert not run((x % (1 << q), q))
    small, width = body()
    assert not run((small | (small << width), 2 * width))


def test_overlap_key():
    from mhur_collector.occurrence import Stream

    def key(epoch):
        stream = Stream()
        a, b = packets()
        flow = (12345, 30, epoch, b"peer", 42)
        stream.push(flow, 10, a)
        return stream.push(flow, 11, b)[0]["stream"]

    assert key(1) == key(2)


def test_reasons_and_partial_retransmit():
    from mhur_collector.occurrence import Stream

    stream = Stream()
    a, b = packets()
    stream.push(1, 10, b)
    stream.push(1, 12, a)
    assert not stream.push(1, 13, b"short")
    stream.push(1, 14, a)
    assert not stream.push(1, 15, b[:40])
    assert stream.reasons["missing_fragment"] == 1
    assert stream.reasons["malformed"] == 2
    stream.push(1, 20, a)
    assert not stream.push(1, 21, a)
    assert len(stream.push(1, 22, b)) == 1
    stream.push(1, 100, a)
    assert not stream.push(1, 10_000_000_000, b)
    assert stream.reasons["fragment_timeout"] == 1


def test_reused_sequence_after_incomplete_match():
    from mhur_collector.occurrence import Stream

    first, last = packets()
    for stale in (first, packets(message(owner=4))[0]):
        feed = Stream()
        assert not feed.push(1, 1_000_000_000, stale)
        assert not feed.push(1, 600_000_000_000, first)
        (game,) = feed.push(1, 600_001_000_000, last)
        assert game["values"]["place"] == 2
        assert feed.reasons == {"fragment_timeout": 1}


def test_limit_applies_to_unfinished_flows_only():
    from mhur_collector.occurrence import Stream

    stream = Stream()
    first, last = packets()
    for port in range(130):
        key = (1, 2, 3, b"test", port)
        assert not stream.push(key, 10, first)
        assert len(stream.push(key, 11, last)) == 1
    assert not stream.pending
    for port in range(128):
        assert not stream.push(port, 20, first)
    assert not stream.push(128, 21, first)
    assert len(stream.pending) == 128
    assert len(stream.push(127, 22, last)) == 1
    assert not stream.push(128, 23, last)
    assert not stream.push(129, 9_000_000_000, first)
    assert len(stream.push(129, 9_000_000_000, last)) == 1
    assert not stream.pending


def test_stream_and_retained_fragments_agree(tmp_path):
    from mhur_collector.occurrence import Stream
    from mhur_collector import diagnostics

    recorder = diagnostics.Recorder(tmp_path, b"local")
    flow = (1, 2, 3, b"test", 4)
    data, bits = message()
    for times, middle, expected in [
        ((10, 30, 20), 6000, 0),
        ((10, 20, 30), 0, 0),
        ((10, 10, 10), 6000, 1),
    ]:
        cut = 7200 if not middle else 6000
        start = envelope(data % (1 << cut), cut, 1, 1)
        if middle:
            mid = envelope((data >> cut) % (1 << middle), middle, 0, 2)
        else:
            header = int.from_bytes(envelope(0, 1, 0, 2), "little") & ((1 << 101) - 1)
            mid = (header | (3 << 114)).to_bytes(15, "little")
        stop = envelope(data >> (cut + middle), bits - cut - middle, 2, 3)
        for sink in (None, recorder):
            count = recorder.stats["saved"]
            stream = Stream()
            results = []
            for ns, frame in zip(times, (start, mid, stop), strict=True):
                results.extend(stream.push(flow, ns, frame, sink, (ns, 3, 99)))
            assert len(results) == expected
            assert recorder.stats["saved"] == count + (expected if sink else 0)
