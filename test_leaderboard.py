from leaderboard import (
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
