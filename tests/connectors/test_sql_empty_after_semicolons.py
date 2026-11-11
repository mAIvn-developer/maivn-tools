# pyright: strict
"""SQL that is only semicolons is a ValueError everywhere (U06-D21)."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from maivn_tools.connectors._sql import validate_read_only_sql
from maivn_tools.connectors.databases import mysql, postgres, sqlite, sqlserver
from maivn_tools.connectors.snowflake import connector as snowflake

VALIDATORS: list[tuple[str, Callable[[str], None]]] = [
    ('shared', validate_read_only_sql),
    ('postgres', postgres._validate_read_only_sql),  # pyright: ignore[reportPrivateUsage]  # noqa: SLF001
    ('mysql', mysql._validate_read_only_sql),  # pyright: ignore[reportPrivateUsage]  # noqa: SLF001
    ('sqlite', sqlite._validate_read_only_sql),  # pyright: ignore[reportPrivateUsage]  # noqa: SLF001
    ('sqlserver', sqlserver._validate_read_only_sql),  # pyright: ignore[reportPrivateUsage]  # noqa: SLF001
    ('snowflake', snowflake._validate_read_only_sql),  # pyright: ignore[reportPrivateUsage]  # noqa: SLF001
]


@pytest.mark.parametrize(('name', 'validate'), VALIDATORS, ids=[name for name, _ in VALIDATORS])
@pytest.mark.parametrize('sql', [';', ' ;; ', ';\n'])
def test_only_semicolons_is_a_value_error(
    name: str, validate: Callable[[str], None], sql: str
) -> None:
    with pytest.raises(ValueError, match='non-empty'):
        validate(sql)
