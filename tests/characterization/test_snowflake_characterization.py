# pyright: strict
"""Characterization tests for the Snowflake connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.snowflake import SnowflakeToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://xy123.us-east-1.snowflakecomputing.com/api/v2'


def _sf(*bodies: Any, **kwargs: Any) -> tuple[SnowflakeToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return (
        SnowflakeToolSet(
            account='xy123.us-east-1', token='sf-token', transport=transport, **kwargs
        ),
        transport,
    )


def _result(columns: list[str], rows: list[Any]) -> dict[str, Any]:
    return {
        'resultSetMetaData': {'rowType': [{'name': name} for name in columns]},
        'data': rows,
    }


# MARK: - Construction and statement submission


def test_headers_defaults_and_statement_body() -> None:
    sf, transport = _sf(
        {'data': []},
        warehouse='WH',
        database='DB',
        schema='PUBLIC',
        role='ANALYST',
        request_timeout_seconds=30,
    )
    sf.run_query('SELECT 1')
    request = transport.requests[0]
    assert (request.method, request.url) == ('POST', f'{BASE}/statements')
    assert request.params == {}
    assert request.json_body == {
        'statement': 'SELECT 1',
        'timeout': 30,
        'warehouse': 'WH',
        'database': 'DB',
        'schema': 'PUBLIC',
        'role': 'ANALYST',
    }
    assert request.headers['Authorization'] == 'Bearer sf-token'
    assert request.headers['X-Snowflake-Authorization-Token-Type'] == 'OAUTH'
    assert sf.client.auth is not None


def test_minimal_statement_body_and_token_type_options() -> None:
    sf, transport = _sf({}, {})
    sf.run_query('SELECT 1', bindings={'1': {'type': 'FIXED', 'value': '5'}})
    assert transport.requests[0].json_body == {
        'statement': 'SELECT 1',
        'timeout': 60,
        'bindings': {'1': {'type': 'FIXED', 'value': '5'}},
    }
    keypair, keypair_transport = _sf({}, token_type='KEYPAIR_JWT')
    keypair.run_query('SELECT 1')
    assert (
        keypair_transport.requests[0].headers['X-Snowflake-Authorization-Token-Type']
        == 'KEYPAIR_JWT'
    )
    none, none_transport = _sf({}, token_type=None)
    none.run_query('SELECT 1')
    assert 'X-Snowflake-Authorization-Token-Type' not in none_transport.requests[0].headers


def test_constructor_validation() -> None:
    with pytest.raises(ValueError, match='account and token are required'):
        SnowflakeToolSet(account='', token='t')
    with pytest.raises(ValueError, match='account and token are required'):
        SnowflakeToolSet(account='a', token='')


def test_async_submission_and_statement_polling() -> None:
    sf, transport = _sf(
        {'statementHandle': 'h1'}, {'status': 'running'}, {'data': []}, {'cancelled': 1}
    )
    sf.submit_async_query('SELECT 1', bindings={'1': {'type': 'TEXT', 'value': 'x'}})
    sf.get_statement('h1')
    sf.get_statement('h1', partition=2)
    sf.cancel_statement('h1')
    submit, first, second, cancel = transport.requests
    assert (submit.url, submit.params) == (f'{BASE}/statements', {'async': 'true'})
    assert submit.json_body['bindings'] == {'1': {'type': 'TEXT', 'value': 'x'}}
    assert (first.method, first.url, first.params) == ('GET', f'{BASE}/statements/h1', {})
    assert second.params == {'partition': 2}
    assert (cancel.method, cancel.url) == ('POST', f'{BASE}/statements/h1/cancel')
    with pytest.raises(ValueError, match='statement_handle must be a non-empty string'):
        sf.get_statement('')
    with pytest.raises(ValueError, match='statement_handle must be a non-empty string'):
        sf.cancel_statement('')


# MARK: - Read-only guard


@pytest.mark.parametrize(
    'sql',
    [
        'SELECT 1',
        'select * from t where a = 1;',
        'WITH x AS (SELECT 1) SELECT * FROM x',
        'SHOW TABLES',
        'DESCRIBE TABLE t',
        'desc table t',
        'EXPLAIN SELECT 1',
        'USE WAREHOUSE wh',
        '  \n select 1 ;;',
    ],
)
def test_read_statements_are_submitted(sql: str) -> None:
    sf, transport = _sf({'data': []}, {'data': []})
    sf.run_query(sql)
    sf.submit_async_query(sql)
    assert len(transport.requests) == 2
    assert transport.requests[0].json_body['statement'] == sql


_REJECTED: list[tuple[Any, str]] = [
    ('', 'sql must be a non-empty string'),
    ('   ', 'sql must be a non-empty string'),
    (None, 'sql must be a non-empty string'),
    (5, 'sql must be a non-empty string'),
    ('SELECT 1; SELECT 2', 'Compound statements are not allowed'),
    ('SELECT 1; DROP TABLE t', 'Compound statements are not allowed'),
    ('INSERT INTO t VALUES (1)', 'Only read statements are allowed'),
    ('DROP TABLE t', 'Only read statements are allowed'),
    ('CALL my_proc()', 'Only read statements are allowed'),
    ('EXECUTE IMMEDIATE $$ select 1 $$', 'Only read statements are allowed'),
    ('/* hi */ DROP TABLE t', 'Only read statements are allowed'),
    ('(SELECT 1)', 'Only read statements are allowed'),
    ('WITH x AS (SELECT 1) INSERT INTO t SELECT * FROM x', 'forbidden mutation keyword'),
    ('SELECT * FROM t WHERE x IN (SELECT 1) AND 1=1 UPDATE', 'forbidden mutation keyword'),
    ('explain delete from t', 'forbidden mutation keyword'),
    ('SELECT * FROM t -- drop', 'forbidden mutation keyword'),
    ('select 1 /*x*/ create /*y*/ table t (a int)', 'forbidden mutation keyword'),
    ('SELECT GET(col, 1) FROM t', 'forbidden mutation keyword'),
    ('SHOW TABLES Merge', 'forbidden mutation keyword'),
    ('SELECT 1 COPY INTO t', 'forbidden mutation keyword'),
    ('SELECT 1 GRANT x', 'forbidden mutation keyword'),
    ('SELECT 1 revoke x', 'forbidden mutation keyword'),
    ('SELECT 1 alter x', 'forbidden mutation keyword'),
    ('SELECT 1 truncate x', 'forbidden mutation keyword'),
    ('SELECT 1 PUT x', 'forbidden mutation keyword'),
]


@pytest.mark.parametrize(('sql', 'message'), _REJECTED)
def test_mutating_or_malformed_sql_is_refused_before_any_request(sql: Any, message: str) -> None:
    sf, transport = _sf()
    with pytest.raises(ValueError, match=message):
        sf.run_query(sql)
    with pytest.raises(ValueError, match=message):
        sf.submit_async_query(sql)
    assert transport.requests == []


def test_keywords_inside_longer_words_are_not_mutations() -> None:
    sf, transport = _sf({'data': []})
    sf.run_query('SELECT updated_at, created_by, dropbox, getdate() FROM t')
    assert len(transport.requests) == 1


# MARK: - Catalog helpers


def test_list_databases_summaries_and_truncation() -> None:
    sf, transport = _sf(
        _result(
            ['created_on', 'name', 'kind', 'owner', 'comment'],
            [
                ['t1', 'DB1', 'STANDARD', 'SYSADMIN', 'c1'],
                ['t2', 'DB2', 'STANDARD', 'R', 'c2'],
                ['t3', 'DB3', 'S', 'R', 'c'],
            ],
        )
    )
    result = sf.list_databases(max_results=2)
    assert transport.requests[0].json_body['statement'] == 'SHOW DATABASES'
    assert result == {
        'databases': [
            {
                'database_ref': 'database_1',
                'name': 'DB1',
                'kind': 'STANDARD',
                'owner': 'SYSADMIN',
                'created_on': 't1',
            },
            {
                'database_ref': 'database_2',
                'name': 'DB2',
                'kind': 'STANDARD',
                'owner': 'R',
                'created_on': 't2',
            },
        ],
        'returned': 2,
        'total': 3,
        'truncated': True,
    }
    with pytest.raises(ValueError, match='max_results must be at least 1'):
        sf.list_databases(max_results=0)


def test_list_schemas_scoping() -> None:
    sf, transport = _sf(
        _result(['name', 'database_name'], [['PUBLIC', 'DB1']]), _result(['name'], [['S1']])
    )
    result = sf.list_schemas(database='DB1', max_results=5)
    assert transport.requests[0].json_body['statement'] == 'SHOW SCHEMAS IN DATABASE DB1'
    assert result['schemas'] == [
        {'schema_ref': 'schema_1', 'name': 'PUBLIC', 'database_name': 'DB1'}
    ]
    assert result['truncated'] is False
    sf.list_schemas()
    assert transport.requests[1].json_body['statement'] == 'SHOW SCHEMAS'
    with pytest.raises(ValueError, match='max_results must be at least 1'):
        sf.list_schemas(max_results=0)


def test_list_tables_and_views_scoping() -> None:
    sf, transport = _sf(
        _result(['name', 'rows', 'extra'], [['T1', 10, 'x']]),
        _result(['name'], []),
        _result(['name'], []),
        _result(['name', 'owner', 'is_secure'], [['V1', 'R', 'false']]),
        _result(['name'], []),
        _result(['name'], []),
    )
    tables = sf.list_tables(database='DB1', schema='PUB')
    sf.list_tables(database='DB1')
    sf.list_tables()
    views = sf.list_views(schema='PUB')
    sf.list_views(database='DB1')
    sf.list_views()
    statements = [r.json_body['statement'] for r in transport.requests]
    assert statements == [
        'SHOW TABLES IN SCHEMA DB1.PUB',
        'SHOW TABLES IN DATABASE DB1',
        'SHOW TABLES',
        'SHOW VIEWS IN SCHEMA PUB',
        'SHOW VIEWS IN DATABASE DB1',
        'SHOW VIEWS',
    ]
    assert tables['tables'] == [{'table_ref': 'table_1', 'name': 'T1', 'rows': 10}]
    assert views['views'] == [
        {'view_ref': 'view_1', 'name': 'V1', 'owner': 'R', 'is_secure': 'false'}
    ]
    for call in (lambda: sf.list_tables(max_results=0), lambda: sf.list_views(max_results=0)):
        with pytest.raises(ValueError, match='max_results must be at least 1'):
            call()


def test_describe_table_qualifies_names() -> None:
    sf, transport = _sf({'data': []}, {'data': []}, {'data': []})
    sf.describe_table('T1', database='DB1', schema='PUB')
    sf.describe_table('T1', schema='PUB')
    sf.describe_table('T1')
    assert [r.json_body['statement'] for r in transport.requests] == [
        'DESCRIBE TABLE DB1.PUB.T1',
        'DESCRIBE TABLE PUB.T1',
        'DESCRIBE TABLE T1',
    ]


def test_list_warehouses_and_server_version() -> None:
    sf, transport = _sf(
        _result(
            ['name', 'state', 'size', 'running', 'queued', 'auto_suspend', 'other'],
            [['WH', 'STARTED', 'XSMALL', 0, 0, 600, 'x']],
        ),
        {'data': [['8.1', 'XY123']]},
    )
    assert sf.list_warehouses()['warehouses'] == [
        {
            'warehouse_ref': 'warehouse_1',
            'name': 'WH',
            'state': 'STARTED',
            'size': 'XSMALL',
            'running': 0,
            'queued': 0,
            'auto_suspend': 600,
        }
    ]
    assert sf.server_version() == {'data': [['8.1', 'XY123']]}
    assert transport.requests[0].json_body['statement'] == 'SHOW WAREHOUSES'
    assert transport.requests[1].json_body['statement'] == (
        'SELECT CURRENT_VERSION() AS version, CURRENT_ACCOUNT() AS account'
    )
    with pytest.raises(ValueError, match='max_results must be at least 1'):
        sf.list_warehouses(max_results=0)


def test_row_decoding_tolerates_odd_payloads() -> None:
    sf, _ = _sf(
        {
            'resultSetMetaData': {'rowType': ['junk', {'name': 'name'}, {'nope': 1}]},
            'data': [['A'], {'name': 'B'}, 'junk'],
        },
        {'resultSetMetaData': None, 'data': None},
    )
    result = sf.list_databases()
    assert [d['name'] for d in result['databases']] == ['A', 'B']
    assert result['total'] == 2
    assert sf.list_databases() == {
        'databases': [],
        'returned': 0,
        'total': 0,
        'truncated': False,
    }


_BAD_IDENTIFIERS: list[str] = [
    '',
    'db; DROP TABLE t',
    'db name',
    'db.schema',
    '"quoted"',
    '1db',
    'db-name',
    "db'",
    'db)',
    'a b',
]


@pytest.mark.parametrize('identifier', _BAD_IDENTIFIERS)
def test_identifiers_are_validated_in_every_position(identifier: str) -> None:
    sf, transport = _sf()
    calls = (
        lambda: sf.list_schemas(database=identifier),
        lambda: sf.list_tables(database=identifier),
        lambda: sf.list_tables(schema=identifier),
        lambda: sf.list_tables(database='DB', schema=identifier),
        lambda: sf.list_views(database=identifier),
        lambda: sf.describe_table(identifier),
        lambda: sf.describe_table('T', database=identifier),
        lambda: sf.describe_table('T', schema=identifier),
    )
    for call in calls:
        with pytest.raises(ValueError, match='identifier must'):
            call()
    assert transport.requests == []


def test_identifiers_allow_dollar_and_underscore() -> None:
    sf, transport = _sf({'data': []})
    sf.describe_table('_T$1', database='DB_1', schema='S$')
    assert transport.requests[0].json_body['statement'] == 'DESCRIBE TABLE DB_1.S$._T$1'
