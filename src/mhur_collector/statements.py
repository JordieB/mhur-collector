"""SQLite parameterized history statements."""

GET_FIELDS = """select
    metric,
    amount
from fields
where game = ?
"""

GET_MATCHES = """select
    id,
    occurred,
    quality,
    basis,
    parser,
    ingested,
    supported
from matches
where profile = ? and occurred >= ? and occurred < ?
order by occurred, id
"""

GET_CARDS = """select
    category,
    outcome,
    score
from cards
where game = ?
"""

NEARBY = """select
    id,
    profile
from matches
where stream = ? and occurred between ? and ?
"""

DETAIL = """select
    metric,
    amount,
    reason,
    units
from personal
where game = ?
"""

INSERT_INTO_PROFILES = """insert into profiles values (?, ?) on conflict (profile) do nothing
"""

UPDATE_PROFILES = """update profiles set proof = ?
where profile = ? and (proof is null or proof = ?)
"""

INSERT_INTO_RECEIPTS = """insert into receipts values (?, ?, ?, ?, ?) on conflict do nothing
"""

INSERT_INTO_FIELDS = """insert into fields values (?, ?, ?, ?) on conflict (game, metric)
do update set amount = excluded.amount, reason = excluded.reason
"""

INSERT_INTO_CARDS = """insert into cards values (?, 'last', ?, ?, ?) on conflict (
    game, phase, category
)
do update set outcome = excluded.outcome, score = excluded.score
"""

UPDATE_MATCHES = """update matches set
    parser
    = case
        when quality = 'unlinked' or supported < ? then MAX(parser, ?) else
            parser
    end,
    quality = 'linked',
    supported = MAX(supported, ?)
where id = ?
"""

INSERT_INTO_MATCHES = """insert into matches (
    profile, stream, occurred, ingested, basis, quality, parser, supported
)
values (?, ?, ?, ?, 'final_packet_utc_ns', ?, ?, ?) returning id
"""

UPDATE_PARSER = """update matches set parser = MAX(parser, ?)
where id = ?
"""

CHECK_PROFILE = """select
    profile,
    proof
from profiles
where profile = ? or proof = ?
"""

GET_RANK_BASIS = """select rank_basis from matches
where id = ?
"""

GET_RANK_FAILURES = """select code from rank_failures
where game = ?
order by code
"""

DELETE_RANK_FAILURES = """delete from rank_failures
where game = ?
"""

INSERT_RANK_FAILURE = """insert into rank_failures (game, code)
values (?, ?) on conflict do nothing
"""

UPDATE_RANK_BASIS = """update matches set rank_basis = 'ranked_entry_cost'
where id = ?
"""

CLEAR_RANK_BASIS = """update matches set rank_basis = 'unknown'
where id = ?
"""
