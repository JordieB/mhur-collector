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
        set(data) == {"at", "stream", "link", "values", "cards", "supported", "unchecked"}, "shape"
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


def rank_evidence(delta):
    if delta is None:
        return dict(is_rank=None, rank_basis="unknown")
    return dict(is_rank=True, rank_basis="ranked_points_delta")


def report(db, profile, since=0, until=2**63 - 1, category=None) -> dict:
    require(category is None or category in CATEGORIES, "category")
    require(0 <= since < until <= 2**63 - 1, "time range")
    games = []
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
            games.append(
                dict(
                    id=game,
                    ns=ns,
                    quality=quality,
                    fields=fields,
                    **rank_evidence(fields["ranked_points_delta"]["value"]),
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
