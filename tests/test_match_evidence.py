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


def test_invalid_rank_metadata_rejected(tmp_path):
    match = changed_rank(total=999)
    assert match
    match.update(stream="f" * 64, at=100)
    with closing(history.open_db(tmp_path / "db")) as db:
        for change in (
            {"rank_failures": ["unexpected text"]},
            {"rank_basis": "ranked_entry_cost", "rank_failures": ["missing_entry_cost"]},
            {"rank_basis": "ranked_entry_cost", "rank_failures": []},
        ):
            with pytest.raises(ValueError):
                history.save(db, "p", dict(match, **change), "watch")
        assert not db.execute("select * from matches").fetchall()


def test_installed_readers_separate_personal_and_cards(tmp_path):
    from test_player import invoke, output

    home = tmp_path / "mhur-history"
    home.mkdir(mode=0o700)
    match = changed_rank(total=999)
    assert match
    match.update(stream="f" * 64, at=100)
    with closing(history.open_db(home / "history.sqlite")) as db:
        game = history.save(db, "p", match, "watch")
    listing = invoke(tmp_path, "history")
    detail = invoke(tmp_path, "detail", str(game))
    assert listing["history"][0] == detail
    for command in (("history",), ("detail", str(game))):
        shown = output(tmp_path, *command)
        assert "Personal stats" in shown and "Last Phase leaderboard cards" in shown
        assert "Damage 123" in shown and "K.O.: own 4" in shown
        assert "Ranked (entry cost) | Net RP unknown (ranked sum mismatch)" in shown


def test_unknown_positive_rank_row_keeps_independent_fee(monkeypatch):
    from mhur_collector import board, occurrence, results_v3

    ranked = [
        (1, 19, 2),
        (2, 1, 2),
        (5, 6, 3),
        (6, 8, 1),
        (7, 7, 1),
        (8, 1, 1),
        (105, 1, -13),
        (106, 1, 2),
    ]
    rating = [(1, 19.0, 2), (5, 1.0, 1), (2, 1.0, 1), (4, 8.0, 2)]
    parts = [(1, 0, 0, 4000, 0)]
    first, last = 16, 1800
    word = put(0, first + 128 * len(ranked) + 32, 32, sum(row[2] for row in ranked) % (1 << 32))
    candidate = (parts, word, 4000, first, ranked, last, rating)
    parsed = results_v3.extract(*candidate)
    assert parsed["values"]["ranked_points_delta"] is None
    assert parsed["rank_basis"] == "ranked_entry_cost"
    assert parsed["rank_failures"] == ["unknown_ranked_key"]
    monkeypatch.setattr(results_v3, "pairs", lambda *_: [candidate])
    monkeypatch.setattr(
        board, "evaluate", lambda *args, **kwargs: (None, [("unknown", None)] * 4, False)
    )
    match = occurrence.completion(parts, word, 4000)
    assert match and match["link"] is None and match["rank_basis"] == "ranked_entry_cost"
    for fee in ((105, 0, -13), (105, 1, 0)):
        malformed = (*ranked[:6], fee, ranked[-1])
        assert (
            results_v3.extract(parts, word, 4000, first, malformed, last, rating)["rank_basis"]
            == "unknown"
        )


def test_installed_reader_preserves_v4_file(tmp_path, monkeypatch):
    import sqlite3

    from mhur_collector import migrations
    from test_player import invoke, output

    home = tmp_path / "mhur-history"
    home.mkdir(mode=0o700)
    path = home / "history.sqlite"
    steps = migrations.STEPS
    monkeypatch.setattr(migrations, "STEPS", steps[:4])
    with closing(sqlite3.connect(path)) as db:
        migrations.upgrade(db)
        db.execute("insert into profiles values ('p', null)")
        db.execute(
            "insert into matches values (1, 'p', ?, 100, 100, 'final_packet_utc_ns', 'unlinked', 2, 0)",
            ("f" * 64,),
        )
        for key in history.FIELDS:
            value = 2 if key == "place" else None
            db.execute(
                "insert into fields values (1, ?, ?, ?)",
                (key, value, None if value is not None else "unchecked"),
            )
        db.commit()
    before = path.read_bytes()
    assert invoke(tmp_path, "history")["history"][0]["rank_basis"] == "unknown"
    assert "Personal stats" in output(tmp_path, "detail", "1")
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "supported, eligibility, eligible, notice",
    [
        (False, "unknown", 0, "Eligibility unknown: unlinked personal result"),
        (
            True,
            "paired_ranked",
            1,
            "Eligible Last Phase layout. Card attribution unknown: unlinked personal result",
        ),
    ],
)
def test_unlinked_text_keeps_personal_stats_without_unknown_card_block(
    tmp_path, supported, eligibility, eligible, notice
):
    from test_player import invoke, output

    home = tmp_path / "mhur-history"
    home.mkdir(mode=0o700)
    match = changed_rank(total=8)
    assert match
    match.update(stream="f" * 64, at=100, link=None, supported=supported)
    match["cards"] = [("unknown", None)] * 4
    with closing(history.open_db(home / "history.sqlite")) as db:
        game = history.save(db, "p", match, "watch")
    listing = invoke(tmp_path, "history")
    assert listing["history"][0]["eligibility"] == eligibility
    assert listing["summary"]["eligible"] == eligible
    assert listing["summary"]["unknown_eligibility"] == 1 - eligible
    assert invoke(tmp_path, "detail", str(game))["eligibility"] == eligibility
    for command in (("history",), ("detail", str(game))):
        shown = output(tmp_path, *command)
        assert "Damage 123" in shown and "KOs 4" in shown
        assert notice in shown
        if supported:
            assert "Eligibility unknown" not in shown
        assert "Damage: unknown" not in shown


def test_unsupported_cards_have_one_explanation(tmp_path):
    from test_player import output

    home = tmp_path / "mhur-history"
    home.mkdir(mode=0o700)
    match = changed_rank(total=8)
    assert match
    match.update(stream="f" * 64, at=100, supported=False)
    match["cards"] = [("unknown", None)] * 4
    with closing(history.open_db(home / "history.sqlite")) as db:
        game = history.save(db, "p", match, "watch")
    for command in (("history",), ("detail", str(game))):
        shown = output(tmp_path, *command)
        assert "Damage 123" in shown
        assert "Eligibility unknown: Last Phase layout unsupported or unverified" in shown
        assert "Damage: unknown" not in shown
