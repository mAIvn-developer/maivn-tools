# pyright: strict
"""Characterization tests for the read-only database connectors.

The connectors drive DB-API connections through an injected factory; these
tests use an in-process fake (no driver, no server) and file-backed stdlib
SQLite under ``tmp_path``. The security focus is the read-only statement gate,
identifier validation and the row limits.
"""

from __future__ import annotations

import sqlite3
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from maivn_tools.connectors.databases import (
    MySQLToolSet,
    PostgresToolSet,
    SQLiteToolSet,
    SQLServerToolSet,
)

# MARK: Fakes

_NO_PARAMS = object()
_SESSION_PREFIXES = ('SET TRANSACTION', 'SET SESSION')


class Recorder:
    """Records every statement and plays one canned result set per query."""

    def __init__(self, *results: tuple[list[str], list[Any]]) -> None:
        self.results: list[tuple[list[str], list[Any]]] = list(results)
        self.executed: list[tuple[str, Any]] = []
        self.session: list[str] = []
        self.fetch_sizes: list[int] = []
        self.connections = 0
        self.closed = 0
        self.fail_session_statement = False

    def factory(self) -> Any:
        self.connections += 1
        return _FakeConnection(self)

    @property
    def sql(self) -> list[str]:
        return [sql for sql, _ in self.executed]

    @property
    def params(self) -> list[Any]:
        return [params for _, params in self.executed]


class _FakeConnection:
    def __init__(self, recorder: Recorder) -> None:
        self._recorder = recorder

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self._recorder)

    def close(self) -> None:
        self._recorder.closed += 1


class _FakeCursor:
    def __init__(self, recorder: Recorder) -> None:
        self._recorder = recorder
        self.description: list[tuple[str, ...]] | None = None
        self._rows: list[Any] = []

    def execute(self, query: str, params: Any = _NO_PARAMS) -> None:
        if query.startswith(_SESSION_PREFIXES):
            self._recorder.session.append(query)
            if self._recorder.fail_session_statement:
                msg = 'driver does not support this'
                raise RuntimeError(msg)
            return
        self._recorder.executed.append((query, None if params is _NO_PARAMS else params))
        columns, rows = self._recorder.results.pop(0)
        self.description = [(column,) for column in columns] if columns else None
        self._rows = rows

    def fetchmany(self, size: int) -> list[Any]:
        self._recorder.fetch_sizes.append(size)
        return self._rows[:size]

    def close(self) -> None:
        return None


def _rs(*columns: str, rows: Sequence[Any] = ()) -> tuple[list[str], list[Any]]:
    return list(columns), list(rows)


def _pg(recorder: Recorder, **kwargs: Any) -> PostgresToolSet:
    return PostgresToolSet(connection_factory=recorder.factory, **kwargs)


def _my(recorder: Recorder, **kwargs: Any) -> MySQLToolSet:
    return MySQLToolSet(connection_factory=recorder.factory, **kwargs)


def _ms(recorder: Recorder, **kwargs: Any) -> SQLServerToolSet:
    return SQLServerToolSet(connection_factory=recorder.factory, **kwargs)


_Builder = Callable[..., Any]
_BUILDERS: list[tuple[str, _Builder, str]] = [
    ('postgres', _pg, 'SET TRANSACTION READ ONLY'),
    ('mysql', _my, 'SET SESSION TRANSACTION READ ONLY'),
    ('sqlserver', _ms, 'SET TRANSACTION ISOLATION LEVEL READ UNCOMMITTED'),
]
_SERVER_BUILDERS = [(name, build) for name, build, _ in _BUILDERS]


# MARK: Server engines: read-only gate


@pytest.mark.parametrize(('name', 'build'), _SERVER_BUILDERS)
@pytest.mark.parametrize(
    'sql',
    [
        'DELETE FROM users',
        'INSERT INTO t VALUES (1)',
        'UPDATE t SET a = 1',
        'DROP TABLE t',
        'SELECT 1; DROP TABLE t',
        'select 1; select 2',
    ],
)
def test_server_run_query_rejects_mutations_and_compound_statements(
    name: str, build: _Builder, sql: str
) -> None:
    recorder = Recorder()
    with pytest.raises(ValueError):
        build(recorder).run_query(sql)
    assert recorder.connections == 0, f'{name} must reject before opening a connection'


@pytest.mark.parametrize(('name', 'build'), _SERVER_BUILDERS)
def test_server_run_query_rejects_compound_statement_and_names_the_reason(
    name: str, build: _Builder
) -> None:
    with pytest.raises(ValueError, match='Compound statements are not allowed'):
        build(Recorder()).run_query('select 1; select 2')


@pytest.mark.parametrize(('name', 'build'), _SERVER_BUILDERS)
def test_server_run_query_rejects_mutation_keyword_inside_a_select(
    name: str, build: _Builder
) -> None:
    recorder = Recorder()
    with pytest.raises(ValueError, match='forbidden mutation keyword'):
        build(recorder).run_query('SELECT * FROM t WHERE x = 1 OR delete = 1')
    assert recorder.connections == 0


@pytest.mark.parametrize(('name', 'build'), _SERVER_BUILDERS)
@pytest.mark.parametrize('sql', ['', '   '])
def test_server_run_query_rejects_blank_sql(name: str, build: _Builder, sql: str) -> None:
    recorder = Recorder()
    with pytest.raises(ValueError):
        build(recorder).run_query(sql)
    assert recorder.connections == 0


@pytest.mark.parametrize(('name', 'build'), _SERVER_BUILDERS)
def test_server_run_query_rejects_non_read_statement_kinds(name: str, build: _Builder) -> None:
    with pytest.raises(ValueError, match='allowed'):
        build(Recorder()).run_query('call do_things()')


def test_sqlserver_run_query_rejects_exec_and_explain_but_postgres_allows_explain() -> None:
    with pytest.raises(ValueError):
        _ms(Recorder()).run_query('EXEC sp_who')
    with pytest.raises(ValueError):
        _ms(Recorder()).run_query('EXPLAIN SELECT 1')
    recorder = Recorder(_rs('QUERY PLAN', rows=[('Seq Scan',)]))
    result = _pg(recorder).run_query('EXPLAIN SELECT 1')
    assert result['rows'] == [{'QUERY PLAN': 'Seq Scan'}]


def test_mysql_run_query_allows_show_describe_and_desc() -> None:
    for sql in ('SHOW TABLES', 'describe t', 'DESC t'):
        recorder = Recorder(_rs('x', rows=[(1,)]))
        assert _my(recorder).run_query(sql)['rows'] == [{'x': 1}]
        assert recorder.sql == [sql]


def test_non_string_sql_is_rejected_by_postgres_and_sqlserver() -> None:
    with pytest.raises(ValueError, match='non-empty string'):
        _pg(Recorder()).run_query(123)  # pyright: ignore[reportArgumentType]
    with pytest.raises(ValueError, match='non-empty string'):
        _ms(Recorder()).run_query(None)  # pyright: ignore[reportArgumentType]


@pytest.mark.parametrize(('name', 'build', 'session_sql'), _BUILDERS)
def test_server_run_query_binds_params_and_shapes_rows(
    name: str, build: _Builder, session_sql: str
) -> None:
    recorder = Recorder(_rs('id', 'name', rows=[(1, 'a'), (2, 'b')]))
    result = build(recorder).run_query('select id, name from t where id > %s;', [0])
    assert result == {
        'columns': ['id', 'name'],
        'rows': [{'id': 1, 'name': 'a'}, {'id': 2, 'name': 'b'}],
        'row_count': 2,
        'truncated': False,
    }
    assert recorder.sql == ['select id, name from t where id > %s;']
    assert recorder.params == [(0,)]
    assert recorder.session == [session_sql]
    assert recorder.closed == 1


@pytest.mark.parametrize(('name', 'build'), _SERVER_BUILDERS)
def test_server_run_query_passes_named_params_through_and_omits_when_none(
    name: str, build: _Builder
) -> None:
    recorder = Recorder(_rs('x', rows=[(1,)]), _rs('x', rows=[(1,)]))
    tool = build(recorder)
    tool.run_query('select 1 where :uid', {'uid': 7})
    tool.run_query('select 1')
    assert recorder.params == [{'uid': 7}, None]


@pytest.mark.parametrize(('name', 'build'), _SERVER_BUILDERS)
def test_server_run_query_default_limit_is_100_and_flags_truncation(
    name: str, build: _Builder
) -> None:
    rows = [(i,) for i in range(150)]
    recorder = Recorder(_rs('n', rows=rows))
    result = build(recorder).run_query('select n from t')
    assert recorder.fetch_sizes == [101]
    assert result['row_count'] == 100
    assert result['truncated'] is True
    assert result['rows'][-1] == {'n': 99}


@pytest.mark.parametrize(('name', 'build'), _SERVER_BUILDERS)
def test_server_run_query_row_limit_is_clamped_to_connector_ceiling(
    name: str, build: _Builder
) -> None:
    recorder = Recorder(_rs('n', rows=[(i,) for i in range(50)]))
    result = build(recorder, row_limit=10).run_query('select n from t', row_limit=40)
    assert recorder.fetch_sizes == [11]
    assert result['row_count'] == 10
    assert result['truncated'] is True


@pytest.mark.parametrize(('name', 'build'), _SERVER_BUILDERS)
def test_server_run_query_small_ceiling_lowers_the_default_limit(
    name: str, build: _Builder
) -> None:
    recorder = Recorder(_rs('n', rows=[(1,), (2,), (3,)]))
    result = build(recorder, row_limit=2).run_query('select n from t')
    assert recorder.fetch_sizes == [3]
    assert result['rows'] == [{'n': 1}, {'n': 2}]


@pytest.mark.parametrize(('name', 'build'), _SERVER_BUILDERS)
def test_server_run_query_explicit_limit_can_widen_up_to_ceiling(
    name: str, build: _Builder
) -> None:
    recorder = Recorder(_rs('n', rows=[(i,) for i in range(300)]))
    result = build(recorder).run_query('select n from t', row_limit=250)
    assert recorder.fetch_sizes == [251]
    assert result['row_count'] == 250
    assert result['truncated'] is True


@pytest.mark.parametrize(('name', 'build'), _SERVER_BUILDERS)
def test_server_run_query_rejects_non_positive_row_limit(name: str, build: _Builder) -> None:
    recorder = Recorder()
    with pytest.raises(ValueError, match='row_limit must be at least 1'):
        build(recorder).run_query('select 1', row_limit=0)
    assert recorder.connections == 0


@pytest.mark.parametrize(('name', 'build'), _SERVER_BUILDERS)
def test_server_run_query_accepts_list_dict_and_tuple_row_shapes(
    name: str, build: _Builder
) -> None:
    recorder = Recorder(_rs('a', 'b', rows=[[1, 2], {'x': 3, 'y': 4}, (5, 6)]))
    result = build(recorder).run_query('select a, b from t')
    assert result['rows'] == [{'a': 1, 'b': 2}, {'a': 3, 'b': 4}, {'a': 5, 'b': 6}]


class _DriverRow:
    """A driver-specific row object that is only iterable (pyodbc.Row style)."""

    def __init__(self, *values: Any) -> None:
        self._values = values

    def __iter__(self) -> Any:
        return iter(self._values)


@pytest.mark.parametrize(('name', 'build'), _SERVER_BUILDERS)
def test_server_run_query_accepts_driver_specific_row_objects(name: str, build: _Builder) -> None:
    recorder = Recorder(_rs('a', 'b', rows=[_DriverRow(1, 2)]))
    assert build(recorder).run_query('select a, b from t')['rows'] == [{'a': 1, 'b': 2}]


@pytest.mark.parametrize(('name', 'build'), _SERVER_BUILDERS)
def test_server_run_query_without_result_description_returns_no_rows(
    name: str, build: _Builder
) -> None:
    recorder = Recorder(_rs(rows=[(1,)]))
    result = build(recorder).run_query('select 1')
    assert result == {'columns': [], 'rows': [], 'row_count': 0, 'truncated': False}


# U06-D14: Postgres and MySQL now refuse to run without their read-only session
# (tests/connectors/test_database_read_only_gate.py); SQL Server's isolation-level
# statement is not a read-only guard and stays best-effort.
@pytest.mark.parametrize(('name', 'build'), [('sqlserver', _ms)])
def test_server_run_query_survives_a_driver_that_rejects_the_session_statement(
    name: str, build: _Builder
) -> None:
    recorder = Recorder(_rs('x', rows=[(1,)]))
    recorder.fail_session_statement = True
    assert build(recorder).run_query('select 1')['rows'] == [{'x': 1}]
    assert recorder.closed == 1


@pytest.mark.parametrize(('name', 'build'), _SERVER_BUILDERS)
def test_server_each_call_opens_and_closes_a_fresh_connection(name: str, build: _Builder) -> None:
    recorder = Recorder(_rs('x', rows=[(1,)]), _rs('x', rows=[(1,)]))
    tool = build(recorder)
    tool.run_query('select 1')
    tool.run_query('select 1')
    assert recorder.connections == 2
    assert recorder.closed == 2


# MARK: Server engines: construction


def test_constructors_validate_row_limit_and_connection_inputs() -> None:
    with pytest.raises(ValueError, match='row_limit'):
        PostgresToolSet(dsn='postgresql://x', row_limit=0)
    with pytest.raises(ValueError, match='dsn or connection_factory'):
        PostgresToolSet()
    with pytest.raises(ValueError, match='row_limit'):
        MySQLToolSet(dsn='mysql://x', row_limit=0)
    with pytest.raises(ValueError, match='Provide dsn'):
        MySQLToolSet()
    with pytest.raises(ValueError, match='row_limit'):
        SQLServerToolSet(connection_string='x', row_limit=0)
    with pytest.raises(ValueError, match='Provide connection_string'):
        SQLServerToolSet()
    with pytest.raises(ValueError, match='row_limit'):
        SQLiteToolSet(':memory:', row_limit=0)
    with pytest.raises(ValueError, match='query_timeout_seconds'):
        SQLiteToolSet(':memory:', query_timeout_seconds=0)


# MARK: Server engines: identifier injection


_HOSTILE_NAMES = [
    'users"; DROP TABLE users; --',
    'a`b',
    'a]b',
    'a b',
    'a.b',
    '1abc',
    '',
    "x'--",
]


@pytest.mark.parametrize(('name', 'build'), _SERVER_BUILDERS)
@pytest.mark.parametrize('hostile', _HOSTILE_NAMES)
def test_server_sample_and_count_reject_hostile_table_names(
    name: str, build: _Builder, hostile: str
) -> None:
    recorder = Recorder()
    tool = build(recorder)
    with pytest.raises(ValueError, match='Invalid'):
        tool.sample_table(hostile)
    with pytest.raises(ValueError, match='Invalid'):
        tool.count_rows(hostile)
    assert recorder.connections == 0


@pytest.mark.parametrize(('name', 'build'), _SERVER_BUILDERS)
@pytest.mark.parametrize('hostile', _HOSTILE_NAMES)
def test_server_sample_and_count_reject_hostile_schema_names(
    name: str, build: _Builder, hostile: str
) -> None:
    recorder = Recorder()
    tool = build(recorder)
    with pytest.raises(ValueError, match='Invalid'):
        tool.sample_table('t', schema=hostile)
    with pytest.raises(ValueError, match='Invalid'):
        tool.count_rows('t', schema=hostile)
    assert recorder.connections == 0


@pytest.mark.parametrize(('name', 'build'), _SERVER_BUILDERS)
@pytest.mark.parametrize('limit', [0, -1, 501])
def test_server_sample_table_rejects_out_of_range_limit(
    name: str, build: _Builder, limit: int
) -> None:
    with pytest.raises(ValueError, match='limit must be between 1 and 500'):
        build(Recorder()).sample_table('t', limit=limit)


@pytest.mark.parametrize(('name', 'build'), _SERVER_BUILDERS)
@pytest.mark.parametrize('method', ['list_tables'])
def test_server_list_tools_reject_non_positive_max_results(
    name: str, build: _Builder, method: str
) -> None:
    with pytest.raises(ValueError, match='max_results must be at least 1'):
        getattr(build(Recorder()), method)(max_results=0)


# MARK: PostgreSQL


def test_postgres_list_tables_summarizes_and_paginates() -> None:
    recorder = Recorder(
        _rs(
            'name',
            'type',
            rows=[('accounts', 'BASE TABLE'), ('orders', 'BASE TABLE'), ('v_rev', 'VIEW')],
        )
    )
    result = _pg(recorder).list_tables('sales', max_results=2)
    assert recorder.params == [('sales',)]
    assert 'information_schema.tables' in recorder.sql[0]
    assert result == {
        'tables': [
            {'table_ref': 'table_1', 'name': 'accounts', 'type': 'BASE TABLE', 'schema': 'sales'},
            {'table_ref': 'table_2', 'name': 'orders', 'type': 'BASE TABLE', 'schema': 'sales'},
        ],
        'returned': 2,
        'total': 3,
        'truncated': True,
    }


def test_postgres_list_tables_defaults_to_public_schema() -> None:
    recorder = Recorder(_rs('name', 'type'))
    result = _pg(recorder).list_tables()
    assert recorder.params == [('public',)]
    assert result == {'tables': [], 'returned': 0, 'total': 0, 'truncated': False}


def test_postgres_list_schemas_views_indexes_reject_non_positive_max_results() -> None:
    tool = _pg(Recorder())
    with pytest.raises(ValueError, match='max_results'):
        tool.list_schemas(max_results=0)
    with pytest.raises(ValueError, match='max_results'):
        tool.list_views(max_results=0)
    with pytest.raises(ValueError, match='max_results'):
        tool.list_indexes(max_results=0)


def test_postgres_list_schemas_excludes_system_schemas() -> None:
    recorder = Recorder(_rs('name', rows=[('public',), ('sales',)]))
    result = _pg(recorder).list_schemas()
    assert "NOT IN ('pg_catalog', 'information_schema')" in recorder.sql[0]
    assert recorder.params == [None]
    assert result['schemas'] == [
        {'schema_ref': 'schema_1', 'name': 'public'},
        {'schema_ref': 'schema_2', 'name': 'sales'},
    ]


def test_postgres_list_views_binds_schema_twice_and_tags_rows() -> None:
    recorder = Recorder(_rs('name', rows=[('v1',)]))
    result = _pg(recorder).list_views('reporting')
    assert recorder.params == [('reporting', 'reporting')]
    assert 'pg_matviews' in recorder.sql[0]
    assert result['views'] == [{'view_ref': 'view_1', 'name': 'v1', 'schema': 'reporting'}]


def test_postgres_list_indexes_with_and_without_table() -> None:
    recorder = Recorder(
        _rs('schema', 'table', 'name', 'definition', rows=[('public', 't', 'i', 'CREATE INDEX')]),
        _rs('schema', 'table', 'name', 'definition'),
    )
    tool = _pg(recorder)
    result = tool.list_indexes(schema='public')
    tool.list_indexes(schema='sales', table='orders')
    assert recorder.params == [('public',), ('sales', 'orders')]
    assert 'tablename = %s' not in recorder.sql[0]
    assert 'tablename = %s' in recorder.sql[1]
    assert result['indexes'][0] == {
        'index_ref': 'index_1',
        'schema': 'public',
        'table': 't',
        'name': 'i',
        'definition': 'CREATE INDEX',
    }


def test_postgres_describe_table_returns_columns_and_primary_key() -> None:
    recorder = Recorder(
        _rs(
            'name',
            'type',
            'nullable',
            'default',
            rows=[('id', 'integer', False, None), ('email', 'text', True, None)],
        ),
        _rs('column_name', rows=[('id',)]),
    )
    result = _pg(recorder).describe_table('users', 'sales')
    assert recorder.params == [('sales', 'users'), ('sales', 'users')]
    assert result['name'] == 'users'
    assert result['schema'] == 'sales'
    assert result['primary_key'] == ['id']
    assert [c['name'] for c in result['columns']] == ['id', 'email']


def test_postgres_describe_table_missing_table_raises_lookup_error() -> None:
    recorder = Recorder(_rs('name', 'type', 'nullable', 'default'))
    with pytest.raises(LookupError, match=r"'public'\.'ghost' does not exist"):
        _pg(recorder).describe_table('ghost')
    assert len(recorder.executed) == 1


def test_postgres_list_foreign_keys_and_extensions_return_plain_row_lists() -> None:
    recorder = Recorder(
        _rs(
            'name',
            'column',
            'foreign_schema',
            'foreign_table',
            'foreign_column',
            rows=[('fk_o_u', 'user_id', 'public', 'users', 'id')],
        ),
        _rs('name', 'version', rows=[('pg_trgm', '1.6')]),
    )
    tool = _pg(recorder)
    assert tool.list_foreign_keys('orders') == [
        {
            'name': 'fk_o_u',
            'column': 'user_id',
            'foreign_schema': 'public',
            'foreign_table': 'users',
            'foreign_column': 'id',
        }
    ]
    assert recorder.params[0] == ('public', 'orders')
    assert tool.list_extensions() == [{'name': 'pg_trgm', 'version': '1.6'}]
    assert recorder.params[1] is None


def test_postgres_get_table_size_binds_qualified_name_and_handles_missing() -> None:
    recorder = Recorder(
        _rs('total_bytes', 'table_bytes', rows=[(2048, 1024)]),
        _rs('total_bytes', 'table_bytes'),
    )
    tool = _pg(recorder)
    assert tool.get_table_size('orders', 'sales') == {
        'schema': 'sales',
        'name': 'orders',
        'total_bytes': 2048,
        'table_bytes': 1024,
    }
    assert recorder.params[0] == ('sales.orders', 'sales.orders')
    with pytest.raises(LookupError, match=r'public\.ghost'):
        tool.get_table_size('ghost')


def test_postgres_explain_query_prefix_and_flags() -> None:
    recorder = Recorder(_rs('QUERY PLAN', rows=[('x',)]), _rs('QUERY PLAN', rows=[('x',)]))
    tool = _pg(recorder)
    tool.explain_query('SELECT 1')
    tool.explain_query('SELECT 1', verbose=True)
    assert recorder.sql == [
        'EXPLAIN (FORMAT JSON) SELECT 1',
        'EXPLAIN (FORMAT JSON, VERBOSE) SELECT 1',
    ]


def test_postgres_explain_query_refuses_analyze_and_mutations() -> None:
    recorder = Recorder()
    tool = _pg(recorder)
    with pytest.raises(ValueError, match='EXPLAIN ANALYZE'):
        tool.explain_query('SELECT 1', analyze=True)
    with pytest.raises(ValueError):
        tool.explain_query('DELETE FROM t')
    with pytest.raises(ValueError, match='forbidden mutation keyword'):
        tool.explain_query('SELECT 1 FROM t WHERE analyze')
    assert recorder.connections == 0


def test_postgres_server_version_returns_first_row_or_nulls() -> None:
    recorder = Recorder(
        _rs('version', 'database', rows=[('PostgreSQL 16', 'app')]),
        _rs('version', 'database'),
    )
    tool = _pg(recorder)
    assert tool.server_version() == {'version': 'PostgreSQL 16', 'database': 'app'}
    assert tool.server_version() == {'version': None, 'database': None}


def test_postgres_sample_table_quotes_identifiers_and_limits() -> None:
    recorder = Recorder(_rs('id', rows=[(1,), (2,), (3,)]))
    result = _pg(recorder).sample_table('orders', schema='sales', limit=2)
    assert recorder.sql == ['SELECT * FROM "sales"."orders" LIMIT %s']
    assert recorder.params == [(2,)]
    assert recorder.fetch_sizes == [3]
    assert result['row_count'] == 2
    assert result['truncated'] is True


def test_postgres_count_rows_quotes_identifiers() -> None:
    recorder = Recorder(_rs('row_count', rows=[(42,)]), _rs('row_count'))
    tool = _pg(recorder)
    assert tool.count_rows('orders', 'sales') == {
        'schema': 'sales',
        'name': 'orders',
        'row_count': 42,
    }
    assert recorder.sql[0] == 'SELECT COUNT(*) AS row_count FROM "sales"."orders"'
    assert recorder.fetch_sizes[0] == 2
    assert tool.count_rows('orders')['row_count'] == 0


def _install_module(monkeypatch: pytest.MonkeyPatch, name: str, **attrs: Any) -> ModuleType:
    module = ModuleType(name)
    for key, value in attrs.items():
        setattr(module, key, value)
    monkeypatch.setitem(sys.modules, name, module)
    return module


def _block_module(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setitem(sys.modules, name, None)


def test_postgres_default_factory_prefers_psycopg_with_the_dsn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    sentinel = _FakeConnection(Recorder(_rs('x', rows=[(1,)])))

    def connect(dsn: str) -> Any:
        calls.append(dsn)
        return sentinel

    _install_module(monkeypatch, 'psycopg', connect=connect)
    tool = PostgresToolSet(dsn='postgresql://u@h/db')
    tool.run_query('select 1')
    assert calls == ['postgresql://u@h/db']


def test_postgres_default_factory_falls_back_to_psycopg2(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    _block_module(monkeypatch, 'psycopg')

    def connect(dsn: str) -> Any:
        calls.append(dsn)
        return _FakeConnection(Recorder(_rs('x', rows=[(1,)])))

    _install_module(monkeypatch, 'psycopg2', connect=connect)
    PostgresToolSet(dsn='postgresql://legacy').run_query('select 1')
    assert calls == ['postgresql://legacy']


def test_postgres_without_any_driver_raises_a_clear_runtime_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _block_module(monkeypatch, 'psycopg')
    _block_module(monkeypatch, 'psycopg2')
    with pytest.raises(RuntimeError, match="requires 'psycopg' or 'psycopg2'"):
        PostgresToolSet(dsn='postgresql://x').run_query('select 1')


# MARK: MySQL


def test_mysql_list_databases_summarizes() -> None:
    recorder = Recorder(_rs('Database', rows=[('app',), ('mysql',), ('sys',)]))
    result = _my(recorder).list_databases(max_results=2)
    assert recorder.sql == ['SHOW DATABASES']
    assert result == {
        'databases': [
            {'database_ref': 'database_1', 'Database': 'app'},
            {'database_ref': 'database_2', 'Database': 'mysql'},
        ],
        'returned': 2,
        'total': 3,
        'truncated': True,
    }
    with pytest.raises(ValueError, match='max_results'):
        _my(Recorder()).list_databases(max_results=0)


def test_mysql_list_tables_without_schema_uses_database_function() -> None:
    recorder = Recorder(_rs('name', 'type', rows=[('users', 'BASE TABLE')]))
    result = _my(recorder).list_tables()
    assert 'DATABASE()' in recorder.sql[0]
    assert recorder.params == [None]
    assert result['tables'] == [{'table_ref': 'table_1', 'name': 'users', 'type': 'BASE TABLE'}]


def test_mysql_list_tables_with_schema_binds_it_and_tags_rows() -> None:
    recorder = Recorder(_rs('name', 'type', rows=[('users', 'BASE TABLE')]))
    result = _my(recorder).list_tables('shop')
    assert 'table_schema = %s' in recorder.sql[0]
    assert recorder.params == [('shop',)]
    assert result['tables'][0]['schema'] == 'shop'


def test_mysql_describe_table_with_and_without_schema() -> None:
    columns = _rs(
        'name',
        'type',
        'nullable',
        'default',
        'key',
        rows=[('id', 'int', 0, None, 'PRI'), ('email', 'varchar', 1, None, '')],
    )
    recorder = Recorder(columns, columns)
    tool = _my(recorder)
    result = tool.describe_table('users')
    tool.describe_table('users', 'shop')
    assert recorder.params == [('users',), ('shop', 'users')]
    assert 'table_schema = DATABASE()' in recorder.sql[0]
    assert 'table_schema = %s AND table_name = %s' in recorder.sql[1]
    assert result['schema'] is None
    assert result['primary_key'] == ['id']
    assert len(result['columns']) == 2


def test_mysql_describe_table_missing_table_raises_lookup_error() -> None:
    recorder = Recorder(_rs('name', 'type', 'nullable', 'default', 'key'))
    with pytest.raises(LookupError, match='does not exist'):
        _my(recorder).describe_table('ghost', 'shop')


def test_mysql_list_indexes_quotes_and_strips_backticks() -> None:
    recorder = Recorder(
        _rs('Key_name', 'Column_name', rows=[('PRIMARY', 'id')]),
        _rs('Key_name'),
        _rs('Key_name'),
    )
    tool = _my(recorder)
    result = tool.list_indexes('users')
    tool.list_indexes('us`ers', 'sh`op')
    tool.list_indexes('x`; DROP TABLE y; --')
    assert recorder.sql[0] == 'SHOW INDEXES FROM `users`'
    assert recorder.sql[1] == 'SHOW INDEXES FROM `shop`.`users`'
    assert recorder.sql[2] == 'SHOW INDEXES FROM `x; DROP TABLE y; --`'
    assert result['indexes'] == [
        {'index_ref': 'index_1', 'Key_name': 'PRIMARY', 'Column_name': 'id'}
    ]
    with pytest.raises(ValueError, match='max_results'):
        tool.list_indexes('t', max_results=0)


def test_mysql_explain_query_wraps_validated_sql_and_refuses_analyze() -> None:
    recorder = Recorder(_rs('EXPLAIN', rows=[('{}',)]))
    tool = _my(recorder)
    assert tool.explain_query('SELECT 1')['rows'] == [{'EXPLAIN': '{}'}]
    assert recorder.sql == ['EXPLAIN FORMAT=JSON SELECT 1']
    with pytest.raises(ValueError, match='EXPLAIN ANALYZE'):
        tool.explain_query('SELECT 1', analyze=True)
    with pytest.raises(ValueError):
        tool.explain_query('DROP TABLE t')


def test_mysql_server_version_defaults_when_no_row() -> None:
    recorder = Recorder(
        _rs('version', 'database', rows=[('8.4', 'app')]),
        _rs('version', 'database'),
    )
    tool = _my(recorder)
    assert tool.server_version() == {'version': '8.4', 'database': 'app'}
    assert tool.server_version() == {'version': None, 'database': None}


def test_mysql_sample_table_backtick_quotes_and_limits() -> None:
    recorder = Recorder(_rs('id', rows=[(1,), (2,)]), _rs('id'))
    tool = _my(recorder)
    result = tool.sample_table('users', schema='shop', limit=3)
    tool.sample_table('users')
    assert recorder.sql == [
        'SELECT * FROM `shop`.`users` LIMIT %s',
        'SELECT * FROM `users` LIMIT %s',
    ]
    assert recorder.params[0] == (3,)
    assert result['rows'] == [{'id': 1}, {'id': 2}]


def test_mysql_count_rows_quotes_identifiers() -> None:
    recorder = Recorder(_rs('row_count', rows=[(9,)]), _rs('row_count'))
    tool = _my(recorder)
    assert tool.count_rows('users', 'shop') == {'schema': 'shop', 'name': 'users', 'row_count': 9}
    assert recorder.sql[0] == 'SELECT COUNT(*) AS row_count FROM `shop`.`users`'
    assert tool.count_rows('users') == {'schema': None, 'name': 'users', 'row_count': 0}
    assert recorder.sql[1] == 'SELECT COUNT(*) AS row_count FROM `users`'


def test_mysql_default_factory_uses_mysql_connector_with_uri(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, Any]] = []

    def connect(**kwargs: Any) -> Any:
        calls.append(kwargs)
        return _FakeConnection(Recorder(_rs('x', rows=[(1,)]), _rs('x', rows=[(1,)])))

    _install_module(monkeypatch, 'mysql.connector', connect=connect)
    MySQLToolSet(dsn='mysql://u@h/db', connect_kwargs={'ssl_disabled': True}).run_query('select 1')
    MySQLToolSet(connect_kwargs={'host': 'h', 'user': 'u'}).run_query('select 1')
    assert calls == [
        {'uri': 'mysql://u@h/db', 'ssl_disabled': True},
        {'host': 'h', 'user': 'u'},
    ]


def test_mysql_default_factory_falls_back_to_pymysql(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []
    _block_module(monkeypatch, 'mysql.connector')

    def connect(**kwargs: Any) -> Any:
        calls.append(kwargs)
        return _FakeConnection(Recorder(_rs('x', rows=[(1,)])))

    _install_module(monkeypatch, 'pymysql', connect=connect)
    MySQLToolSet(connect_kwargs={'host': 'h'}).run_query('select 1')
    assert calls == [{'host': 'h'}]


def test_mysql_without_any_driver_raises_a_clear_runtime_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _block_module(monkeypatch, 'mysql.connector')
    _block_module(monkeypatch, 'pymysql')
    with pytest.raises(RuntimeError, match='mysql-connector-python'):
        MySQLToolSet(connect_kwargs={'host': 'h'}).run_query('select 1')


# MARK: SQL Server


def test_sqlserver_list_databases_and_schemas() -> None:
    recorder = Recorder(
        _rs('name', rows=[('master',), ('app',)]),
        _rs('name', rows=[('dbo',)]),
    )
    tool = _ms(recorder)
    dbs = tool.list_databases(max_results=1)
    schemas = tool.list_schemas()
    assert recorder.sql[0] == 'SELECT name FROM sys.databases ORDER BY name'
    assert "NOT IN ('sys', 'INFORMATION_SCHEMA')" in recorder.sql[1]
    assert dbs['databases'] == [{'database_ref': 'database_1', 'name': 'master'}]
    assert dbs['truncated'] is True
    assert schemas['schemas'] == [{'schema_ref': 'schema_1', 'name': 'dbo'}]
    with pytest.raises(ValueError, match='max_results'):
        tool.list_databases(max_results=0)
    with pytest.raises(ValueError, match='max_results'):
        tool.list_schemas(max_results=0)
    with pytest.raises(ValueError, match='max_results'):
        tool.list_views(max_results=0)


def test_sqlserver_list_tables_and_views_bind_schema_with_qmark() -> None:
    recorder = Recorder(
        _rs('name', 'type', rows=[('orders', 'BASE TABLE')]),
        _rs('name', rows=[('v_orders',)]),
    )
    tool = _ms(recorder)
    tables = tool.list_tables()
    views = tool.list_views('sales')
    assert recorder.params == [('dbo',), ('sales',)]
    assert 'table_schema = ?' in recorder.sql[0]
    assert tables['tables'] == [
        {'table_ref': 'table_1', 'name': 'orders', 'type': 'BASE TABLE', 'schema': 'dbo'}
    ]
    assert views['views'] == [{'view_ref': 'view_1', 'name': 'v_orders', 'schema': 'sales'}]


def test_sqlserver_describe_table_returns_columns_and_primary_key() -> None:
    recorder = Recorder(
        _rs('name', 'type', 'nullable', 'default', rows=[('id', 'int', 0, None)]),
        _rs('name', rows=[('id',)]),
        _rs('name', 'type', 'nullable', 'default'),
    )
    tool = _ms(recorder)
    result = tool.describe_table('orders', 'sales')
    assert recorder.params == [('sales', 'orders'), ('sales', 'orders')]
    assert result == {
        'schema': 'sales',
        'name': 'orders',
        'columns': [{'name': 'id', 'type': 'int', 'nullable': 0, 'default': None}],
        'primary_key': ['id'],
    }
    with pytest.raises(LookupError, match=r"'dbo'\.'ghost' does not exist"):
        tool.describe_table('ghost')


def test_sqlserver_server_version_defaults_when_no_row() -> None:
    recorder = Recorder(_rs('version', 'database', rows=[('v', 'd')]), _rs('version', 'database'))
    tool = _ms(recorder)
    assert tool.server_version() == {'version': 'v', 'database': 'd'}
    assert tool.server_version() == {'version': None, 'database': None}


def test_sqlserver_sample_table_uses_top_with_bracket_quoting() -> None:
    recorder = Recorder(_rs('id', rows=[(1,), (2,), (3,)]))
    result = _ms(recorder).sample_table('orders', schema='sales', limit=2)
    assert recorder.sql == ['SELECT TOP 2 * FROM [sales].[orders]']
    assert recorder.fetch_sizes == [3]
    assert result['row_count'] == 2
    assert result['truncated'] is True


def test_sqlserver_count_rows_quotes_identifiers() -> None:
    recorder = Recorder(_rs('row_count', rows=[(5,)]), _rs('row_count'))
    tool = _ms(recorder)
    assert tool.count_rows('orders', 'sales') == {
        'schema': 'sales',
        'name': 'orders',
        'row_count': 5,
    }
    assert recorder.sql[0] == 'SELECT COUNT(*) AS row_count FROM [sales].[orders]'
    assert tool.count_rows('orders')['row_count'] == 0


def test_sqlserver_default_factory_prefers_pyodbc(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def connect(*args: Any, **kwargs: Any) -> Any:
        calls.append((args, kwargs))
        return _FakeConnection(Recorder(_rs('x', rows=[(1,)]), _rs('x', rows=[(1,)])))

    _install_module(monkeypatch, 'pyodbc', connect=connect)
    SQLServerToolSet(
        connection_string='DRIVER={x};SERVER=h', connect_kwargs={'timeout': 3}
    ).run_query('select 1')
    SQLServerToolSet(connect_kwargs={'server': 'h'}).run_query('select 1')
    assert calls == [(('DRIVER={x};SERVER=h',), {'timeout': 3}), ((), {'server': 'h'})]


def test_sqlserver_default_factory_falls_back_to_pymssql(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []
    _block_module(monkeypatch, 'pyodbc')

    def connect(**kwargs: Any) -> Any:
        calls.append(kwargs)
        return _FakeConnection(Recorder(_rs('x', rows=[(1,)])))

    _install_module(monkeypatch, 'pymssql', connect=connect)
    SQLServerToolSet(connect_kwargs={'server': 'h'}).run_query('select 1')
    assert calls == [{'server': 'h'}]


def test_sqlserver_without_any_driver_raises_a_clear_runtime_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _block_module(monkeypatch, 'pyodbc')
    _block_module(monkeypatch, 'pymssql')
    with pytest.raises(RuntimeError, match="requires 'pyodbc' or 'pymssql'"):
        SQLServerToolSet(connect_kwargs={'server': 'h'}).run_query('select 1')


# MARK: SQLite (real engine, file-backed under tmp_path)


@pytest.fixture
def sqlite_db(tmp_path: Path) -> Path:
    path = tmp_path / 'shop.db'
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT NOT NULL DEFAULT 'x');
        CREATE TABLE orders (
            id INTEGER PRIMARY KEY,
            user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
            total REAL
        );
        CREATE INDEX idx_orders_user ON orders(user_id);
        CREATE VIEW big_orders AS SELECT * FROM orders WHERE total > 100;
        INSERT INTO users (id, email) VALUES (1, 'a@example.test'), (2, 'b@example.test');
        INSERT INTO orders (id, user_id, total) VALUES (1, 1, 50), (2, 1, 150), (3, 2, 250);
        """
    )
    conn.commit()
    conn.close()
    return path


def test_sqlite_exposes_database_path(sqlite_db: Path) -> None:
    assert SQLiteToolSet(sqlite_db).database == str(sqlite_db)


def test_sqlite_list_tables_with_and_without_views(sqlite_db: Path) -> None:
    tool = SQLiteToolSet(sqlite_db)
    everything = tool.list_tables()
    tables_only = tool.list_tables(include_views=False)
    assert [(t['name'], t['type']) for t in everything['tables']] == [
        ('big_orders', 'view'),
        ('orders', 'table'),
        ('users', 'table'),
    ]
    assert everything['tables'][0]['table_ref'] == 'table_1'
    assert [t['name'] for t in tables_only['tables']] == ['orders', 'users']
    limited = tool.list_tables(max_results=1)
    assert limited['returned'] == 1
    assert limited['total'] == 3
    assert limited['truncated'] is True
    with pytest.raises(ValueError, match='max_results'):
        tool.list_tables(max_results=0)


def test_sqlite_describe_table_reports_columns_indexes_and_foreign_keys(sqlite_db: Path) -> None:
    result = SQLiteToolSet(sqlite_db).describe_table('orders')
    assert result['name'] == 'orders'
    assert [(c['name'], c['primary_key']) for c in result['columns']] == [
        ('id', True),
        ('user_id', False),
        ('total', False),
    ]
    assert [i['name'] for i in result['indexes']] == ['idx_orders_user']
    assert result['foreign_keys'][0]['table'] == 'users'
    assert result['foreign_keys'][0]['on_delete'] == 'CASCADE'
    users = SQLiteToolSet(sqlite_db).describe_table('users')
    assert users['columns'][1]['notnull'] is True
    assert users['columns'][1]['default'] == "'x'"


def test_sqlite_describe_table_rejects_bad_and_missing_names(sqlite_db: Path) -> None:
    tool = SQLiteToolSet(sqlite_db)
    with pytest.raises(ValueError, match='Invalid table name'):
        tool.describe_table('users); DROP TABLE users; --')
    with pytest.raises(LookupError, match='does not exist'):
        tool.describe_table('ghost')


def test_sqlite_run_query_binds_positional_and_named_params(sqlite_db: Path) -> None:
    tool = SQLiteToolSet(sqlite_db)
    positional = tool.run_query('SELECT id FROM orders WHERE total > ? ORDER BY id', [100])
    named = tool.run_query('SELECT id FROM orders WHERE user_id = :uid ORDER BY id', {'uid': 1})
    assert positional['rows'] == [{'id': 2}, {'id': 3}]
    assert positional['columns'] == ['id']
    assert named['rows'] == [{'id': 1}, {'id': 2}]
    assert named['truncated'] is False


def test_sqlite_run_query_treats_injection_payload_as_data(sqlite_db: Path) -> None:
    tool = SQLiteToolSet(sqlite_db)
    result = tool.run_query('SELECT email FROM users WHERE email = ?', ["' OR '1'='1"])
    assert result['rows'] == []
    assert tool.count_rows('users')['row_count'] == 2


def test_sqlite_run_query_limits_and_truncation(sqlite_db: Path) -> None:
    tool = SQLiteToolSet(sqlite_db, row_limit=2)
    default = tool.run_query('SELECT id FROM orders ORDER BY id')
    assert default['row_count'] == 2
    assert default['truncated'] is True
    clamped = tool.run_query('SELECT id FROM orders ORDER BY id', row_limit=50)
    assert clamped['row_count'] == 2
    exact = tool.run_query('SELECT id FROM orders ORDER BY id LIMIT 2')
    assert exact['truncated'] is False
    with pytest.raises(ValueError, match='row_limit must be at least 1'):
        tool.run_query('SELECT 1', row_limit=0)


def test_sqlite_run_query_default_limit_is_100(tmp_path: Path) -> None:
    path = tmp_path / 'many.db'
    conn = sqlite3.connect(path)
    conn.execute('CREATE TABLE n (v INTEGER)')
    conn.executemany('INSERT INTO n VALUES (?)', [(i,) for i in range(150)])
    conn.commit()
    conn.close()
    result = SQLiteToolSet(path).run_query('SELECT v FROM n ORDER BY v')
    assert result['row_count'] == 100
    assert result['truncated'] is True


@pytest.mark.parametrize(
    'sql',
    [
        'DELETE FROM users',
        "INSERT INTO users (email) VALUES ('x')",
        'DROP TABLE users',
        'SELECT 1; DROP TABLE users',
        "ATTACH DATABASE 'other.db' AS o",
        'PRAGMA writable_schema = 1',
        'SELECT * FROM users WHERE id = 1 OR attach = 1',
        '',
        'VACUUM',
    ],
)
def test_sqlite_run_query_rejects_anything_but_read_statements(sqlite_db: Path, sql: str) -> None:
    tool = SQLiteToolSet(sqlite_db)
    with pytest.raises(ValueError):
        tool.run_query(sql)
    assert tool.count_rows('users')['row_count'] == 2


def test_sqlite_forbidden_keyword_message_for_embedded_mutation(sqlite_db: Path) -> None:
    with pytest.raises(ValueError, match='forbidden mutation keyword'):
        SQLiteToolSet(sqlite_db).run_query('WITH x AS (SELECT 1) SELECT * FROM x WHERE drop = 1')


def test_sqlite_connections_are_query_only(sqlite_db: Path) -> None:
    tool = SQLiteToolSet(sqlite_db)
    conn = tool._connect()  # pyright: ignore[reportPrivateUsage]  # noqa: SLF001
    try:
        with pytest.raises(sqlite3.OperationalError, match='readonly'):
            conn.execute('CREATE TABLE sneaky (a)')
        with pytest.raises(sqlite3.OperationalError, match='readonly'):
            conn.execute('DELETE FROM users')
    finally:
        conn.close()


def test_sqlite_list_views_returns_ddl(sqlite_db: Path) -> None:
    tool = SQLiteToolSet(sqlite_db)
    result = tool.list_views()
    assert result['views'][0]['view_ref'] == 'view_1'
    assert result['views'][0]['name'] == 'big_orders'
    assert 'WHERE total > 100' in result['views'][0]['sql']
    assert result['total'] == 1
    with pytest.raises(ValueError, match='max_results'):
        tool.list_views(max_results=0)


def test_sqlite_list_indexes_all_and_per_table(sqlite_db: Path) -> None:
    tool = SQLiteToolSet(sqlite_db)
    everything = tool.list_indexes()
    assert everything['indexes'] == [
        {
            'index_ref': 'index_1',
            'name': 'idx_orders_user',
            'table': 'orders',
            'sql': 'CREATE INDEX idx_orders_user ON orders(user_id)',
        }
    ]
    assert tool.list_indexes('orders')['total'] == 1
    assert tool.list_indexes('users')['total'] == 0
    with pytest.raises(ValueError, match='Invalid table name'):
        tool.list_indexes("orders' OR '1'='1")
    with pytest.raises(ValueError, match='max_results'):
        tool.list_indexes(max_results=0)


def test_sqlite_list_foreign_keys(sqlite_db: Path) -> None:
    tool = SQLiteToolSet(sqlite_db)
    keys = tool.list_foreign_keys('orders')
    assert len(keys) == 1
    assert keys[0]['table'] == 'users'
    assert keys[0]['from'] == 'user_id'
    assert keys[0]['to'] == 'id'
    assert keys[0]['on_delete'] == 'CASCADE'
    assert tool.list_foreign_keys('users') == []
    with pytest.raises(ValueError, match='Invalid table name'):
        tool.list_foreign_keys('a b')


def test_sqlite_explain_query_plan_and_bytecode(sqlite_db: Path) -> None:
    tool = SQLiteToolSet(sqlite_db)
    plan = tool.explain_query('SELECT * FROM orders WHERE user_id = 1', plan=True)
    assert plan['plan'] is True
    assert 'detail' in plan['columns']
    assert any('idx_orders_user' in row['detail'] for row in plan['rows'])
    program = tool.explain_query('SELECT * FROM orders')
    assert program['plan'] is False
    assert 'opcode' in program['columns']
    with pytest.raises(ValueError):
        tool.explain_query('DELETE FROM orders')


def test_sqlite_schema_dump_lists_ddl_in_type_name_order(sqlite_db: Path) -> None:
    dump = SQLiteToolSet(sqlite_db).get_schema_dump()
    assert [(d['type'], d['name']) for d in dump] == [
        ('index', 'idx_orders_user'),
        ('table', 'orders'),
        ('table', 'users'),
        ('view', 'big_orders'),
    ]
    assert dump[0]['table'] == 'orders'
    assert dump[1]['sql'].startswith('CREATE TABLE orders')


def test_sqlite_sample_and_count(sqlite_db: Path) -> None:
    tool = SQLiteToolSet(sqlite_db)
    sample = tool.sample_table('orders', limit=2)
    assert sample['row_count'] == 2
    assert sample['columns'] == ['id', 'user_id', 'total']
    assert tool.count_rows('orders') == {'table': 'orders', 'row_count': 3}
    assert tool.sample_table('users')['row_count'] == 2


@pytest.mark.parametrize('hostile', _HOSTILE_NAMES)
def test_sqlite_sample_and_count_reject_hostile_names(sqlite_db: Path, hostile: str) -> None:
    tool = SQLiteToolSet(sqlite_db)
    with pytest.raises(ValueError, match='Invalid table name'):
        tool.sample_table(hostile)
    with pytest.raises(ValueError, match='Invalid table name'):
        tool.count_rows(hostile)


@pytest.mark.parametrize('limit', [0, 501])
def test_sqlite_sample_table_rejects_out_of_range_limit(sqlite_db: Path, limit: int) -> None:
    with pytest.raises(ValueError, match='limit must be between 1 and 500'):
        SQLiteToolSet(sqlite_db).sample_table('users', limit=limit)
