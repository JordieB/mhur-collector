"""Atomic local ingestion. All sources use the same normalized observation."""

import hashlib
import json
import sqlite3
import time
import re

from mhur_collector.collector import FIELDS
from mhur_collector.framing import require
from mhur_collector import migrations
from mhur_collector import statements as queries


def open_db(path):
    db = sqlite3.connect(path, timeout=10)
    try:
        migrations.upgrade(db)
        return db
    except BaseException:
        db.close()
        raise


def identify(db, profile, data, now, parser):
    stream, ns, proof = data["stream"], data["at"], data["link"]
    db.execute(queries.INSERT_INTO_PROFILES, (profile, proof))
    if proof:
        row = db.execute(
            queries.UPDATE_PROFILES,
            (proof, profile, proof),
        )
        require(row.rowcount == 1, "contributor proof changed")
    # A sequence wraps. Collapse only nearby retries within the same socket epoch.
    hits = db.execute(
        queries.NEARBY,
        (stream, ns - 8_000_000_000, ns + 8_000_000_000),
    ).fetchall()
    if hits:
        require(len(hits) == 1 and hits[0][1] == profile, "ambiguous occurrence")
        game = hits[0][0]
        if proof:
            db.execute(queries.UPDATE_MATCHES, (data["supported"], parser, data["supported"], game))
        return game
    quality = "linked" if proof else "unlinked"
    return db.execute(
        queries.INSERT_INTO_MATCHES,
        (profile, stream, ns, now, quality, parser, data["supported"]),
    ).fetchone()[0]


def save(db, profile, data, source, parser=2):
    validate(profile, data, source)
    require(type(parser) is int and parser in (1, 2), "parser version")
    now = time.time_ns()
    digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    with db:
        db.execute("begin immediate")
        game = identify(db, profile, data, now, parser)
        if merge(db, game, data):
            db.execute(queries.UPDATE_PARSER, (parser, game))
        db.execute(
            queries.INSERT_INTO_RECEIPTS,
            (game, digest, source, parser, now),
        )
    return game


CATEGORIES = ("damage", "kos", "recovered", "rescued")
RANK_FAILURES = frozenset(
    (
        "ranked_sum_mismatch",
        "missing_entry_cost",
        "conflicting_entry_costs",
        "invalid_entry_unit",
        "nonnegative_entry_cost",
        "unknown_ranked_key",
    )
)


def merge(db, game, data):
    stronger = False
    old_values = dict(db.execute(queries.GET_FIELDS, (game,)))
    for key in FIELDS:
        value = data["values"][key]
        if old_values.get(key) is not None:
            require(value is None or value == old_values[key], "personal conflict")
            continue
        stronger |= value is not None
        reason = (
            None if value is not None else "unchecked" if key in data["unchecked"] else "absent"
        )
        db.execute(
            queries.INSERT_INTO_FIELDS,
            (game, key, value, reason),
        )
    delta = old_values.get("ranked_points_delta")
    if delta is None:
        delta = data["values"]["ranked_points_delta"]
    (old_basis,) = db.execute(queries.GET_RANK_BASIS, (game,)).fetchone()
    incoming_basis = data.get("rank_basis", "unknown")
    if delta is not None:
        db.execute(queries.DELETE_RANK_FAILURES, (game,))
        if old_basis != "unknown":
            db.execute(queries.CLEAR_RANK_BASIS, (game,))
    elif "rank_failures" in data and (old_basis == "unknown" or incoming_basis != "unknown"):
        db.execute(queries.DELETE_RANK_FAILURES, (game,))
        for code in data["rank_failures"]:
            db.execute(queries.INSERT_RANK_FAILURE, (game, code))
    if delta is None and incoming_basis == "ranked_entry_cost" and old_basis == "unknown":
        stronger = True
        db.execute(queries.UPDATE_RANK_BASIS, (game,))
    existing = {
        key: (outcome, score) for key, outcome, score in db.execute(queries.GET_CARDS, (game,))
    }
    for category, (state, score) in zip(CATEGORIES, data["cards"], strict=True):
        if category in existing and existing[category][0] != "unknown":
            require(state == "unknown" or (state, score) == existing[category], "award conflict")
            continue
        stronger |= state != "unknown"
        db.execute(
            queries.INSERT_INTO_CARDS,
            (game, category, state, score),
        )

    return stronger


def validate(profile, data, source):
    require(re.fullmatch(r"[A-Za-z0-9_-]{1,32}", profile), "local profile required")
    require(source in ("watch", "raw", "journal"), "bad origin")
    require(
        {"at", "stream", "link", "values", "cards", "supported", "unchecked"} <= set(data)
        and set(data)
        <= {
            "at",
            "stream",
            "link",
            "values",
            "cards",
            "supported",
            "unchecked",
            "rank_basis",
            "rank_failures",
        },
        "shape",
    )
    for key in ("stream", "link"):
        if key == "link" and data[key] is None:
            continue
        require(
            isinstance(data[key], str) and re.fullmatch("[a-f0-9]{64}", data[key]), "bad digest"
        )
    require(type(data["at"]) is int and 0 < data["at"] < 2**63, "event time")
    require(
        isinstance(data["unchecked"], list)
        and len(data["unchecked"]) <= len(FIELDS)
        and set(data["unchecked"]) <= set(FIELDS),
        "bad reason",
    )
    values = data["values"]
    require(set(values) == set(FIELDS), "personal fields")
    basis = data.get("rank_basis", "unknown")
    failures = data.get("rank_failures", [])
    require(basis in ("unknown", "ranked_entry_cost", "ranked_points_delta"), "bad rank evidence")
    require(
        isinstance(failures, list)
        and len(failures) <= len(RANK_FAILURES)
        and all(type(code) is str and code in RANK_FAILURES for code in failures)
        and len(set(failures)) == len(failures),
        "bad rank failure",
    )
    require(
        (values["ranked_points_delta"] is None and basis != "ranked_points_delta")
        or (values["ranked_points_delta"] is not None and basis != "ranked_entry_cost"),
        "contradictory rank evidence",
    )
    require(not failures or values["ranked_points_delta"] is None, "contradictory rank failure")
    if basis == "ranked_entry_cost":
        require(
            values["ranked_points_delta"] is None
            and "ranked_points_delta" in data["unchecked"]
            and bool(failures)
            and set(failures) <= {"ranked_sum_mismatch", "unknown_ranked_key"},
            "untrusted entry cost evidence",
        )
    require(values["place"] is not None or data["link"], "no completion")
    for metric, value in values.items():
        if value is None:
            continue
        low, high = {
            "place": (1, 24),
            "ranked_points_delta": (-32_000_000, 32_000_000),
        }.get(metric, (0, 100_000_000))
        require(type(value) is int and low <= value <= high, "invalid personal value")
    require(type(data["supported"]) is bool, "layout flag")
    require(len(data["cards"]) == 4, "missing outcomes")
    for state, score in data["cards"]:
        require(state in ("own", "other", "no_result", "unknown"), "unknown state")
        require((data["link"] and data["supported"]) or state == "unknown", "missing proof")
        if state == "own":
            require(type(score) is int and 0 <= score <= 0xFFFFFFFF, "own score")
        else:
            require(score is None, "unexpected score")


def rank_evidence(delta, basis="unknown"):
    if delta is None:
        return dict(
            is_rank=True if basis == "ranked_entry_cost" else None,
            rank_basis=basis,
        )
    return dict(is_rank=True, rank_basis="ranked_points_delta")


def report(db, profile, since=0, until=2**63 - 1, category=None) -> dict:
    require(category is None or category in CATEGORIES, "category")
    require(0 <= since < until <= 2**63 - 1, "time range")
    games = []
    version = db.execute("pragma user_version").fetchone()[0]
    with db:
        db.execute("begin")
        for game, ns, quality, basis, parser, ingested, supported in db.execute(
            queries.GET_MATCHES,
            (profile, since, until),
        ):
            fields = {
                name: dict(value=value, reason=reason, unit=unit)
                for name, value, reason, unit in db.execute(queries.DETAIL, (game,))
            }
            outcomes = {
                key: (state, score)
                for key, state, score in db.execute(queries.GET_CARDS, (game,))
                if category is None or key == category
            }
            evidence = "balanced_place" if fields["place"]["value"] else "profile_tables"
            rank_basis = "unknown"
            rank_failures = []
            if version >= 5:
                (rank_basis,) = db.execute(queries.GET_RANK_BASIS, (game,)).fetchone()
                rank_failures = [code for (code,) in db.execute(queries.GET_RANK_FAILURES, (game,))]
            games.append(
                dict(
                    id=game,
                    ns=ns,
                    quality=quality,
                    fields=fields,
                    **rank_evidence(fields["ranked_points_delta"]["value"], rank_basis),
                    **({"rank_failures": rank_failures} if version >= 5 else {}),
                    cards=outcomes,
                    basis=basis,
                    parser=parser,
                    ingested=ingested,
                    completion=evidence,
                    eligibility="paired_ranked" if supported else "unknown",
                )
            )
    return dict(history=games, summary=summarize(games, 1 if category else 4))


def summarize(games, expected):
    yes = no = cards = unlinked = eligible = 0
    for game in games:
        unlinked += game["quality"] == "unlinked"
        states = [state for state, _ in game["cards"].values()]
        if game["eligibility"] == "unknown":
            continue
        eligible += 1
        if "own" in states:
            yes += 1
            cards += states.count("own")
        elif len(states) == expected and "unknown" not in states:
            no += 1
    resolved = yes + no
    return dict(
        completed=len(games),
        eligible=eligible,
        unknown_eligibility=len(games) - eligible,
        positive=yes,
        negative=no,
        unknown=eligible - resolved,
        cards=cards,
        resolved=resolved,
        rate=yes / resolved if resolved else None,
        coverage=resolved / eligible if eligible else None,
        unlinked=unlinked,
    )


def preflight(db, profile, data):
    proof = data["link"]
    for alias, bound in db.execute(queries.CHECK_PROFILE, (profile, proof)):
        require(
            alias == profile and (proof is None or bound in (None, proof)),
            "contradictory contributor",
        )
