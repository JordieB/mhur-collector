"""Atomic local ingestion. All sources use the same normalized observation."""

import hashlib
import json
import sqlite3
import time
import re

from collector import FIELDS
from framing import require
import migrations


def open_db(path):
    db = sqlite3.connect(path, timeout=10)
    try:
        migrations.upgrade(db)
        return db
    except BaseException:
        db.close()
        raise


def identify(db, profile, data, now):
    stream, ns, proof = data["stream"], data["at"], data["link"]
    db.execute(
        "insert into profiles values (?,?) on conflict(profile) do nothing", (profile, proof)
    )
    if proof:
        row = db.execute(
            "update profiles set proof=? where profile=? and (proof is null or proof=?)",
            (proof, profile, proof),
        )
        require(row.rowcount == 1, "contributor proof changed")
    # A sequence wraps. Collapse only nearby retries within the same socket epoch.
    hits = db.execute(
        """select id, profile from matches
           where stream=? and occurred between ? and ?""",
        (stream, ns - 8_000_000_000, ns + 8_000_000_000),
    ).fetchall()
    if hits:
        require(len(hits) == 1 and hits[0][1] == profile, "ambiguous occurrence")
        game = hits[0][0]
        if proof:
            db.execute("update matches set quality='linked' where id=?", (game,))
        return game
    quality = "linked" if proof else "unlinked"
    return db.execute(
        """insert into matches(profile,stream,occurred,ingested,basis,quality,parser)
           values (?,?,?,?,'final_packet_utc_ns',?,1) returning id""",
        (profile, stream, ns, now, quality),
    ).fetchone()[0]


def save(db, profile, data, source):
    validate(profile, data, source)
    now = time.time_ns()
    digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    with db:
        db.execute("begin immediate")
        game = identify(db, profile, data, now)
        merge(db, game, data)
        db.execute(
            "insert into receipts values (?,?,?,1,?) on conflict do nothing",
            (game, digest, source, now),
        )
    return game


CATEGORIES = ("damage", "kos", "recovered", "rescued")


def merge(db, game, data):
    old_values = dict(db.execute("select metric,amount from fields where game=?", (game,)))
    for key in FIELDS:
        value = data["values"][key]
        if old_values.get(key) is not None:
            require(value is None or value == old_values[key], "personal conflict")
            continue
        reason = None if value is not None else "unchecked" if key in FIELDS[-3:] else "absent"
        db.execute(
            """insert into fields values (?,?,?,?) on conflict(game,metric)
               do update set amount=excluded.amount, reason=excluded.reason""",
            (game, key, value, reason),
        )
    existing = {
        key: (outcome, score)
        for key, outcome, score in db.execute(
            "select category,outcome,score from cards where game=?", (game,)
        )
    }
    for category, (state, score) in zip(CATEGORIES, data["cards"], strict=True):
        if category in existing and existing[category][0] != "unknown":
            require(state == "unknown" or (state, score) == existing[category], "award conflict")
            continue
        db.execute(
            """insert into cards values (?,'last',?,?,?) on conflict(game,phase,category)
               do update set outcome=excluded.outcome,score=excluded.score""",
            (game, category, state, score),
        )


def validate(profile, data, source):
    require(re.fullmatch(r"[A-Za-z0-9_-]{1,32}", profile), "local profile required")
    require(source in ("watch", "raw", "journal"), "bad origin")
    require(set(data) == {"at", "stream", "link", "values", "cards"}, "shape")
    for key in ("stream", "link"):
        if key == "link" and data[key] is None:
            continue
        require(
            isinstance(data[key], str) and re.fullmatch("[a-f0-9]{64}", data[key]), "bad digest"
        )
    require(type(data["at"]) is int and 0 < data["at"] < 2**63, "event time")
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
    require(len(data["cards"]) == 4, "missing outcomes")
    for state, score in data["cards"]:
        require(state in ("own", "other", "no_result", "unknown"), "unknown state")
        require(data["link"] or state == "unknown", "missing proof")
        if state == "own":
            require(type(score) is int and 0 <= score <= 0xFFFFFFFF, "own score")
        else:
            require(score is None, "unexpected score")


def report(db, profile, since=0, until=2**63 - 1, category=None):
    require(category is None or category in CATEGORIES, "category")
    require(0 <= since < until <= 2**63 - 1, "time range")
    games = []
    with db:
        db.execute("begin")
        for game, ns, quality in db.execute(
            """select id, occurred, quality from matches
               where profile=? and occurred>=? and occurred<? order by occurred,id""",
            (profile, since, until),
        ):
            fields = {
                name: dict(value=value, reason=reason)
                for name, value, reason in db.execute(
                    "select metric,amount,reason from fields where game=?", (game,)
                )
            }
            outcomes = {
                key: (state, score)
                for key, state, score in db.execute(
                    "select category,outcome,score from cards where game=?", (game,)
                )
                if category is None or key == category
            }
            games.append(dict(id=game, ns=ns, quality=quality, fields=fields, cards=outcomes))
    return dict(history=games, summary=summarize(games, 1 if category else 4))


def summarize(games, expected):
    yes = no = cards = unlinked = eligible = 0
    for game in games:
        unlinked += game["quality"] == "unlinked"
        states = [state for state, _ in game["cards"].values()]
        if game["quality"] == "unlinked" and not game["fields"].get("place", {}).get("value"):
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
