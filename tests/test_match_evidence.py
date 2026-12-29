"""Synthetic personal totals, card presentation, and independent rank evidence."""

from argparse import Namespace
from contextlib import closing

import pytest

from mhur_collector import history, readout
from mhur_collector.leaderboard import put
from mhur_collector.occurrence import completion
from test_board import message, pair


def changed_rank(*, cost=-6, total=None, extra=None):
    parts, word, bits, first, ranked, _, _ = pair(message())
    fee = first + 128 * [row[0] for row in ranked].index(104)
    word = put(word, fee + 64, 32, cost % (1 << 32))
    if total is not None:
        word = put(word, first + 128 * len(ranked) + 32, 32, total % (1 << 32))
    if extra is not None:
        word = put(word, fee, 32, extra)
    return completion(parts, word, bits)


def test_ranked_fee_survives_bad_total_and_readers(tmp_path, capsys):
    match = changed_rank(total=999)
    assert match and match["rank_basis"] == "ranked_entry_cost"
    assert "ranked_sum_mismatch" in match["rank_failures"]
    assert match["values"]["ranked_points_delta"] is None
    match.update(stream="f" * 64, at=100)
    with closing(history.open_db(tmp_path / "db")) as db:
        game = history.save(db, "p", match, "watch")
        row = history.report(db, "p")["history"][0]
        assert row["is_rank"] is True and row["rank_basis"] == "ranked_entry_cost"
        assert row["rank_failures"] == ["ranked_sum_mismatch"]
        args = Namespace(
            profile="p", command="history", from_ns=0, until_ns=2**63 - 1, category=None
        )
        readout.display(history.report(db, "p"), args)
        args.command = "detail"
        readout.display(row, args)
        output = capsys.readouterr().out
        assert output.count("Personal stats") == 2
        assert output.count("  Last Phase leaderboard cards\n") == 2
        assert "Net RP unknown" in output and "ranked sum mismatch" in output
        assert game == row["id"]


@pytest.mark.parametrize("cost,extra", [(6, None), (-6, 106), (0, None)])
def test_invalid_or_ambiguous_fee_does_not_prove_mode(cost, extra):
    match = changed_rank(cost=cost, total=999, extra=extra)
    assert match and match["rank_basis"] == "unknown"


def test_resolved_delta_supersedes_fee_and_clears_failure(tmp_path):
    weak = changed_rank(total=999)
    strong = changed_rank(total=8)
    assert weak and strong
    weak.update(stream="f" * 64, at=100)
    strong.update(stream="f" * 64, at=100)
    with closing(history.open_db(tmp_path / "db")) as db:
        history.save(db, "p", weak, "watch")
        history.save(db, "p", strong, "watch")
        row = history.report(db, "p")["history"][0]
        assert row["rank_basis"] == "ranked_points_delta"
        assert row["rank_failures"] == []
        history.save(db, "p", weak, "watch")
        assert history.report(db, "p")["history"][0]["rank_failures"] == []


def test_strong_fee_survives_weaker_replay(tmp_path):
    linked = changed_rank(total=999)
    assert linked
    weak = changed_rank(cost=6, total=999)
    assert weak and weak["rank_basis"] == "unknown"
    for match in (linked, weak):
        match.update(stream="f" * 64, at=100)
    with closing(history.open_db(tmp_path / "db")) as db:
        history.save(db, "p", linked, "watch")
        history.save(db, "p", weak, "watch")
        row = history.report(db, "p")["history"][0]
        assert row["rank_basis"] == "ranked_entry_cost"
        assert "nonnegative_entry_cost" not in row["rank_failures"]
