"""Check the executable schema in place without generating database dumps."""

import sqlfluff

from migrations import STEPS


def test_sql_format():
    for statement in STEPS:
        assert sqlfluff.fix(statement, dialect="sqlite") == statement


def test_sql_lint():
    for statement in STEPS:
        assert not sqlfluff.lint(statement, dialect="sqlite")
