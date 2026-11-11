# pyright: strict
"""The shared read-only SQL guard, identifier check and row helpers (U06)."""

from __future__ import annotations

import re

import pytest

from maivn_tools.connectors._rows import paginate_summary, row_as_tuple
from maivn_tools.connectors._sql import (
    SELECT_WITH_EXPLAIN,
    check_read_only_sql,
    is_plain_identifier,
)

_FORBIDDEN = re.compile(r'\b(drop|into)\b', re.IGNORECASE)


def _check(sql: object, *, ignore_string_literals: bool = False) -> None:
    check_read_only_sql(
        sql,
        forbidden=_FORBIDDEN,
        statements=SELECT_WITH_EXPLAIN,
        statements_message='only reads',
        ignore_string_literals=ignore_string_literals,
    )


@pytest.mark.parametrize(
    'sql', ['select 1', '  WITH x AS (select 1) select * from x ;;', 'explain select 1']
)
def test_read_statements_pass(sql: str) -> None:
    _check(sql)


@pytest.mark.parametrize(
    ('sql', 'message'),
    [
        (None, 'sql must be a non-empty string'),
        (7, 'sql must be a non-empty string'),
        ('   ', 'sql must be a non-empty string'),
        (' ;; ', 'sql must be a non-empty string'),
        ('select 1; select 2', 'Compound statements are not allowed'),
        ('show tables', 'only reads'),
        ('select * into t from s', 'Query contains a forbidden mutation keyword'),
        ("select 'x' from t where a = 'drop'", 'Query contains a forbidden mutation keyword'),
    ],
)
def test_everything_else_is_refused_in_order(sql: object, message: str) -> None:
    with pytest.raises(ValueError, match=f'^{re.escape(message)}$'):
        _check(sql)


def test_string_literals_can_be_skipped() -> None:
    _check("select 'drop' from t", ignore_string_literals=True)
    with pytest.raises(ValueError, match='forbidden'):
        _check("select 'a' from t drop", ignore_string_literals=True)


@pytest.mark.parametrize(
    ('name', 'ok'),
    [
        ('t', True),
        ('_a9', True),
        ('9a', False),
        ('a.b', False),
        ('a"', False),
        ('', False),
        ('a b', False),
        ('a]', False),
    ],
)
def test_plain_identifier(name: str, ok: bool) -> None:
    assert is_plain_identifier(name) is ok


def test_row_as_tuple_accepts_driver_row_shapes() -> None:
    assert row_as_tuple((1, 2)) == (1, 2)
    assert row_as_tuple([1, 2]) == (1, 2)
    assert row_as_tuple({'a': 1, 'b': 2}) == (1, 2)
    assert row_as_tuple(iter('ab')) == ('a', 'b')


def test_paginate_summary_numbers_refs_and_reports_truncation() -> None:
    rows = [{'c': 1}, {'c': 2}, {'c': 3}]
    assert paginate_summary(rows, key='rows', ref_prefix='row', max_results=2) == {
        'rows': [{'row_ref': 'row_1', 'c': 1}, {'row_ref': 'row_2', 'c': 2}],
        'returned': 2,
        'total': 3,
        'truncated': True,
    }
    assert paginate_summary(rows, key='rows', ref_prefix='row', max_results=3)['truncated'] is False


def test_paginate_summary_can_keep_only_summary_keys_present_in_the_row() -> None:
    rows = [{'a': 1, 'b': 2}, {'b': 3}]
    assert paginate_summary(
        rows, key='t', ref_prefix='t', max_results=5, summary_keys=('a', 'z')
    ) == {
        't': [{'t_ref': 't_1', 'a': 1}, {'t_ref': 't_2'}],
        'returned': 2,
        'total': 2,
        'truncated': False,
    }
