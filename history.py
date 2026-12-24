"""Atomic local ingestion. All sources use the same normalized observation."""

import hashlib
import json
import sqlite3
import time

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
    now = time.time_ns()
    digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    with db:
        db.execute("begin immediate")
        game = identify(db, profile, data, now)
        db.execute(
            "insert into receipts values (?,?,?,1,?) on conflict do nothing",
            (game, digest, source, now),
        )
    return game
