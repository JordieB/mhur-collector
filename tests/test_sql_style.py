"""Check the executable schema in place without generating database dumps."""

import sqlfluff

from migrations import STEPS
import statements

SQL = STEPS + [x for key, x in vars(statements).items() if key.isupper()]


def test_sql_format():
    for statement in SQL:
        assert sqlfluff.fix(statement, dialect="sqlite") == statement


def test_sql_lint():
    for statement in SQL:
        assert not sqlfluff.lint(statement, dialect="sqlite")
