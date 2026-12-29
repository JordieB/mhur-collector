"""SQLite history schema. Append a new step for each compatible upgrade."""

STEPS = [
    """CREATE TABLE profiles (
    profile TEXT PRIMARY KEY CHECK (LENGTH(profile) BETWEEN 1 AND 32),
    proof TEXT UNIQUE CHECK (LENGTH(proof) = 64)
) STRICT;

CREATE TABLE matches (
    id INTEGER PRIMARY KEY,
    profile TEXT NOT NULL REFERENCES profiles (profile),
    stream TEXT NOT NULL CHECK (LENGTH(stream) = 64),
    occurred INTEGER NOT NULL CHECK (occurred > 0),
    ingested INTEGER NOT NULL CHECK (ingested > 0),
    basis TEXT NOT NULL CHECK (basis = 'final_packet_utc_ns'),
    quality TEXT NOT NULL CHECK (quality IN ('linked', 'unlinked')),
    parser INTEGER NOT NULL CHECK (parser > 0),
    UNIQUE (profile, stream, occurred)
) STRICT;
""",
    """CREATE TABLE fields (
    game INTEGER REFERENCES matches (id),
    metric TEXT NOT NULL CHECK (metric IN (
        'damage', 'KOs', 'survival_seconds', 'level_ups', 'items_acquired',
        'team_items_used',
        'teammates_recovered',
        'place',
        'ranked_points_delta',
        'Rating'
    )),
    amount INTEGER CHECK (
        CASE metric
            WHEN 'place' THEN amount BETWEEN 1 AND 24
            WHEN
                'ranked_points_delta'
                THEN amount BETWEEN -32000000 AND 32000000
            ELSE amount BETWEEN 0 AND 100000000
        END
    ),
    reason TEXT CHECK (reason IN ('absent', 'unchecked')),
    PRIMARY KEY (game, metric),
    CHECK ((amount IS NULL) = (reason IS NOT NULL))
) STRICT;

CREATE TABLE cards (
    game INTEGER REFERENCES matches (id),
    phase TEXT NOT NULL CHECK (phase = 'last'),
    category TEXT NOT NULL CHECK (
        category IN ('damage', 'kos', 'recovered', 'rescued')
    ),
    outcome TEXT NOT NULL CHECK (
        outcome IN ('own', 'other', 'no_result', 'unknown')
    ),
    score INTEGER CHECK (score BETWEEN 0 AND 4294967295),
    PRIMARY KEY (game, phase, category),
    CHECK ((score IS NOT NULL) = (outcome = 'own'))
) STRICT;

CREATE TABLE receipts (
    game INTEGER REFERENCES matches (id),
    observation TEXT NOT NULL CHECK (LENGTH(observation) = 64),
    origin TEXT NOT NULL CHECK (origin IN ('watch', 'raw', 'journal')),
    parser INTEGER NOT NULL CHECK (parser > 0),
    accepted INTEGER NOT NULL CHECK (accepted > 0),
    PRIMARY KEY (game, observation, origin, parser)
) STRICT;
""",
    """ALTER TABLE matches ADD COLUMN supported INTEGER NOT NULL DEFAULT 0 CHECK (
    supported IN (0, 1)
);
""",
    """create view personal as
select
    game,
    metric,
    amount,
    reason,
    case metric
        when 'damage' then 'damage' when
            'survival_seconds'
            then 'seconds'
        when 'place' then 'ordinal' when
            'ranked_points_delta'
            then 'points' when
            'Rating'
            then 'points'
        else 'count'
    end as units
from fields;
""",
    """alter table matches add column rank_basis text not null default 'unknown'
check (rank_basis in ('unknown', 'ranked_entry_cost'));

create table rank_failures (
    game integer not null references matches (id),
    code text not null check (code in (
        'ranked_sum_mismatch', 'missing_entry_cost', 'conflicting_entry_costs',
        'invalid_entry_unit', 'nonnegative_entry_cost', 'unknown_ranked_key'
    )),
    primary key (game, code)
) strict;
""",
]


def upgrade(db):
    db.execute("pragma foreign_keys = on")
    db.execute("begin immediate")
    try:
        (version,) = db.execute("pragma user_version").fetchone()
        if not 0 <= version <= len(STEPS):
            raise ValueError("unsupported history version")
        for step in STEPS[version:]:
            for statement in step.strip().removesuffix(";").split(";"):
                db.execute(statement)
        db.execute(f"pragma user_version = {len(STEPS)}")
        db.commit()
    except BaseException:
        db.rollback()
        raise
