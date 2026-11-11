# pyright: strict
"""Metabase native queries run only read statements (U06-D4)."""

from __future__ import annotations

import pytest

from maivn_tools.connectors.metabase import MetabaseToolSet
from maivn_tools.testing import MockTransport, json_response


def _metabase() -> tuple[MetabaseToolSet, MockTransport]:
    transport = MockTransport()
    transport.enqueue(json_response({'data': {'rows': []}}))
    return (
        MetabaseToolSet(base_url='https://bi.example.test', api_key='k', transport=transport),
        transport,
    )


@pytest.mark.parametrize(
    'sql',
    [
        'DROP TABLE users',
        'delete from users',
        'SELECT 1; DROP TABLE users',
        'WITH x AS (SELECT 1) INSERT INTO t SELECT * FROM x',
        '   ',
    ],
)
def test_mutating_native_sql_is_refused_before_any_request(sql: str) -> None:
    metabase, transport = _metabase()

    with pytest.raises(ValueError):
        metabase.query_dataset(database=1, query_type='native', native={'query': sql})

    assert transport.requests == []


def test_read_only_native_sql_is_sent_unchanged() -> None:
    metabase, transport = _metabase()

    metabase.query_dataset(
        database=1, query_type='native', native={'query': 'SELECT id FROM users'}
    )

    assert transport.requests[0].json_body == {
        'database': 1,
        'type': 'native',
        'native': {'query': 'SELECT id FROM users'},
    }


def test_structured_queries_are_not_sql_checked() -> None:
    metabase, transport = _metabase()

    metabase.query_dataset(database=1, query_type='query', query={'source-table': 2})

    assert len(transport.requests) == 1
