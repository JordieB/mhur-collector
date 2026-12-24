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
    quality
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
    reason
from fields
where game = ?
"""
