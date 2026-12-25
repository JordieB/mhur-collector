from mhur_collector.leaderboard import (
    Entry,
    encode,
    fragments,
    local_slot,
    locate,
    own_entries,
    put,
    reassemble,
    tally,
)


def rejects(call):
    try:
        call()
    except ValueError:
        return
    raise AssertionError("Expected rejection")


def test_synthetic_tables():
    for phase, shift, slots, self_slot, count in (
        ("early", 0, 4, 2, 3),
        ("middle", 3, 6, 4, 5),
        ("last", 7, 8, 6, 8),
    ):
        rows = [[((i + j) % slots, 10 * i + j) for j in range(4)] for i in range(count)]
        # The other slot has the same value as the local slot.
        rows[-1][0] = ((self_slot + 1) % slots, 25)
        rows[-1][1] = (self_slot, 25)
        rows[-1][2] = (self_slot, 0)
        following_count = 9  # Synthetic marker only.
        word, size = encode(rows, shift, following_count)
        # Split inside the category list and cross the sequence wrap.
        split = shift + 16 + 224 * count + 16 + 32 * 2 + 7
        parts = fragments(word, size, split)
        restored, restored_size = reassemble(parts)
        assert (restored, restored_size) == (word, size)
        rejects(lambda: reassemble([parts[0], parts[2]]))
        rejects(lambda: reassemble([parts[0], parts[0], parts[2]]))
        bad = list(parts)
        bad[1] = (*bad[1][:4], bad[1][4] + 1, bad[1][5])
        rejects(lambda: reassemble(bad))
        start, decoded = locate(restored, restored_size, slots, following_count)
        assert start == shift and decoded == [tuple(row) for row in rows]
        roster = [100 + ((i + 1) % slots) for i in range(slots)]
        profile = roster[self_slot]
        assert local_slot(roster, profile) == self_slot
        rejects(lambda: local_slot(roster, None))
        rejects(lambda: local_slot(roster, 999))
        rejects(lambda: local_slot(roster + [profile], profile))
        # These synthetic cards have been independently confirmed by the caller.
        present = {"damage", "kos", "recovered", "rescued"}
        own = own_entries(phase, decoded, count - 1, local_slot(roster, profile), slots, present)
        assert [(e.category, e.value) for e in own] == [("kos", 25), ("recovered", 0)]
        without_zero = own_entries(phase, decoded, count - 1, self_slot, slots, {"kos"})
        assert [(e.category, e.value) for e in without_zero] == [("kos", 25)]
        assert own_entries(phase, decoded, count - 1, self_slot, slots, set()) == []
        rejects(lambda: locate(word, size - 1, slots, following_count))
        rejects(lambda: locate(word, size, slots, following_count + 1))
        rejects(lambda: locate(put(word, shift + 16 + 176, 32, 99), size, slots, following_count))
        rejects(lambda: locate(put(word, shift + 16, 16, 3), size, slots, following_count))
        rejects(lambda: locate(put(word, shift + 16 + 16, 8, 255), size, slots, following_count))
        rejects(lambda: own_entries(phase, decoded, count - 1, -1, slots, present))
        rejects(lambda: own_entries(phase, decoded, count - 1, self_slot, slots, {"invalid"}))
        duplicate = word | (word << size)
        rejects(lambda: locate(duplicate, size * 2, slots, following_count))
        # Equal personal and displayed KO values do not establish ownership.
        personal_kos = 25
        other = (self_slot + 1) % slots
        tied_rows = [[(other, 25) for _ in range(4)] for _ in range(count)]
        tied_word, tied_size = encode(tied_rows, shift, following_count)
        _, tied_decoded = locate(tied_word, tied_size, slots, following_count)
        assert tied_decoded[-1][1] == (other, personal_kos)
        assert own_entries(phase, tied_decoded, count - 1, self_slot, slots, present) == []
        events = [("synthetic-owner", "synthetic-match", e) for e in own]
        events += [
            ("synthetic-owner", "synthetic-match", Entry(phase, "damage", "no_result", None, True)),
            ("synthetic-owner", "synthetic-match", Entry(phase, "rescued", "unknown", None)),
        ]
        counts = tally(events)
        assert counts == {
            ("synthetic-owner", phase, "kos"): 1,
            ("synthetic-owner", phase, "recovered"): 1,
        }
        rejects(lambda: tally(events + [events[0]]))
        rejects(
            lambda: tally(
                [("synthetic-owner", "synthetic-match", Entry(phase, "damage", "no_result", None))]
            )
        )
        rejects(
            lambda: tally(
                [("synthetic-owner", "synthetic-match", Entry(phase, "damage", "value", 0))]
            )
        )
        rejects(
            lambda: tally(
                [
                    (
                        "synthetic-owner",
                        "synthetic-match",
                        Entry(phase, "damage", "no_result", 0, True),
                    )
                ]
            )
        )
    print("PASS synthetic tables, ownership, rejection and contributor tally")
