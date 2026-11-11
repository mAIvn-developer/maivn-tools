# pyright: strict
"""run_query's read-only gate cannot be bypassed (U06-D14)."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest

from maivn_tools.connectors.databases import (
    MySQLToolSet,
    PostgresToolSet,
    SQLiteToolSet,
    SQLServerToolSet,
)


class _Cursor:
    def __init__(self, connection: _Connection) -> None:
        self._connection = connection
        self.description: list[tuple[str, ...]] | None = [('x',)]

    def execute(self, query: str, params: Any = None) -> None:
        if query.upper().startswith('SET ') and self._connection.fail_session:
            message = 'session statement not supported'
            raise RuntimeError(message)
        self._connection.executed.append(query)

    def fetchmany(self, size: int) -> list[tuple[Any, ...]]:
        return [(1,)]

    def close(self) -> None:
        return None


class _Connection:
    def __init__(self, *, fail_session: bool = False) -> None:
        self.fail_session = fail_session
        self.executed: list[str] = []

    def cursor(self) -> _Cursor:
        return _Cursor(self)

    def close(self) -> None:
        return None


def _server(name: str, connection: _Connection) -> Any:
    def factory() -> _Connection:
        return connection

    toolsets: dict[str, Any] = {
        'postgres': PostgresToolSet,
        'mysql': MySQLToolSet,
        'sqlserver': SQLServerToolSet,
    }
    return toolsets[name](connection_factory=factory)


BYPASSES: dict[str, list[str]] = {
    'postgres': [
        'SELECT * INTO new_table FROM users',
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT lo_import('/etc/passwd')",
    ],
    'mysql': [
        "SELECT * FROM users INTO OUTFILE '/tmp/x'",
        "SELECT * FROM users INTO DUMPFILE '/tmp/x'",
        "SELECT LOAD_FILE('/etc/passwd')",
    ],
    'sqlserver': [
        'SELECT * INTO new_table FROM users',
        "SELECT * FROM OPENROWSET('SQLNCLI', 'Server=x', 'SELECT 1')",
        "SELECT * FROM OPENQUERY(remote, 'SELECT 1')",
    ],
}


@pytest.mark.parametrize(
    ('name', 'sql'), [(name, sql) for name, cases in BYPASSES.items() for sql in cases]
)
def test_file_and_table_writing_selects_are_refused_before_execution(name: str, sql: str) -> None:
    connection = _Connection()

    with pytest.raises(ValueError, match='forbidden'):
        _server(name, connection).run_query(sql)

    assert connection.executed == []


@pytest.mark.parametrize('name', ['postgres', 'mysql'])
def test_a_failed_read_only_session_statement_stops_the_query(name: str) -> None:
    connection = _Connection(fail_session=True)

    with pytest.raises(RuntimeError, match='read-only'):
        _server(name, connection).run_query('SELECT 1')

    assert connection.executed == []


def test_sqlite_refuses_into_and_extension_loading(tmp_path: Path) -> None:
    database = tmp_path / 'db.sqlite'
    sqlite3.connect(database).close()
    tool = SQLiteToolSet(database=database)

    for sql in ("SELECT load_extension('/tmp/evil')", 'SELECT 1 INTO x'):
        with pytest.raises(ValueError, match='forbidden'):
            tool.run_query(sql)


def test_plain_selects_still_run() -> None:
    connection = _Connection()

    assert _server('postgres', connection).run_query('SELECT 1')['rows'] == [{'x': 1}]
