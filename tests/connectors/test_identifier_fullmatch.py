# pyright: strict
"""Identifier checks match the whole value: no trailing newline (U06-D9)."""

from __future__ import annotations

import pytest

from maivn_tools.connectors.bigquery import BigQueryToolSet
from maivn_tools.connectors.snowflake import SnowflakeToolSet
from maivn_tools.connectors.supabase import SupabaseToolSet
from maivn_tools.testing import MockTransport, json_response


def _transport() -> MockTransport:
    transport = MockTransport()
    transport.enqueue(json_response({}))
    return transport


@pytest.mark.parametrize('name', ['users\n', 'users\nx', 'users '])
def test_supabase_table_names_are_matched_whole(name: str) -> None:
    transport = _transport()
    supabase = SupabaseToolSet(
        project_url='https://abc.supabase.example.test', api_key='k', transport=transport
    )

    with pytest.raises(ValueError, match='table must match'):
        supabase.select(name)

    assert transport.requests == []


def test_snowflake_identifiers_are_matched_whole() -> None:
    transport = _transport()
    snowflake = SnowflakeToolSet(account='acme', token='t', transport=transport)

    with pytest.raises(ValueError, match='identifier must match'):
        snowflake.describe_table(name='ORDERS\n')

    assert transport.requests == []


def test_bigquery_ids_are_matched_whole() -> None:
    transport = _transport()
    bigquery = BigQueryToolSet(token='t', project_id='p', transport=transport)

    with pytest.raises(ValueError, match='must match'):
        bigquery.get_dataset('sales\n')

    assert transport.requests == []
