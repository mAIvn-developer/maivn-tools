# pyright: strict
"""Read-only SQL guards: literals do not count, SYSTEM$ functions do (U06-D9)."""

from __future__ import annotations

import pytest

from maivn_tools.connectors.bigquery import BigQueryToolSet
from maivn_tools.connectors.metabase import MetabaseToolSet
from maivn_tools.connectors.snowflake import SnowflakeToolSet
from maivn_tools.testing import MockTransport, json_response


def _transport() -> MockTransport:
    transport = MockTransport()
    transport.enqueue(json_response({'jobComplete': True, 'rows': [], 'schema': {'fields': []}}))
    return transport


@pytest.mark.parametrize(
    'sql',
    [
        "SELECT 'please delete me' AS note",
        'SELECT * FROM t WHERE comment = \'drop it\' OR note = "insert"',
        "SELECT 'it''s an update' AS note",
        r"SELECT 'escaped \' quote, then create' AS note",
    ],
)
def test_bigquery_keywords_inside_literals_do_not_count(sql: str) -> None:
    transport = _transport()

    BigQueryToolSet(token='t', project_id='p', transport=transport).run_query(sql)

    assert len(transport.requests) == 1


@pytest.mark.parametrize(
    'sql',
    [
        "SELECT 'a' AS x FROM t; DROP TABLE t",
        "SELECT 'x' AS note FROM t WHERE x = 'y' UNION SELECT 1 FROM t2 WHERE drop",
        "SELECT 'unterminated delete",
        r"SELECT 'a\\' AS x, 1 FROM t WHERE drop",
    ],
)
def test_bigquery_keywords_outside_literals_still_count(sql: str) -> None:
    transport = _transport()

    with pytest.raises(ValueError):
        BigQueryToolSet(token='t', project_id='p', transport=transport).run_query(sql)

    assert transport.requests == []


@pytest.mark.parametrize(
    'sql',
    [
        "SELECT SYSTEM$CANCEL_QUERY('01a2b3c4')",
        'SELECT system$abort_session(42)',
        'WITH x AS (SELECT 1) SELECT SYSTEM$CANCEL_ALL_QUERIES(1) FROM x',
    ],
)
def test_snowflake_system_functions_are_refused(sql: str) -> None:
    transport = _transport()

    with pytest.raises(ValueError, match='SYSTEM'):
        SnowflakeToolSet(account='acme', token='t', transport=transport).run_query(sql)

    assert transport.requests == []


def test_snowflake_keywords_inside_literals_do_not_count() -> None:
    transport = _transport()

    SnowflakeToolSet(account='acme', token='t', transport=transport).run_query(
        "SELECT 'please update the docs' AS note"
    )

    assert len(transport.requests) == 1


def test_metabase_stays_conservative_about_literals() -> None:
    # Metabase forwards to databases whose string escaping differs (Postgres treats
    # backslash literally), so a keyword anywhere still refuses the query.
    transport = _transport()
    metabase = MetabaseToolSet(base_url='https://bi.example.test', api_key='k', transport=transport)

    with pytest.raises(ValueError):
        metabase.query_dataset(
            database=1, query_type='native', native={'query': "SELECT 'drop' AS x"}
        )
