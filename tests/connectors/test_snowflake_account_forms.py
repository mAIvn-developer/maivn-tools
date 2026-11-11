# pyright: strict
"""Snowflake accepts only the documented account identifier forms."""

from __future__ import annotations

import pytest

from maivn_tools.connectors.snowflake import SnowflakeToolSet
from maivn_tools.testing import MockTransport, json_response


@pytest.mark.parametrize(
    ('account', 'host'),
    [
        ('myorg-account1', 'myorg-account1'),
        ('myorg-my-account-2', 'myorg-my-account-2'),
        ('xy12345', 'xy12345'),
        ('xy12345.us-east-1', 'xy12345.us-east-1'),
        ('xy12345.us-east-2.aws', 'xy12345.us-east-2.aws'),
        ('xy12345.east-us-2.azure', 'xy12345.east-us-2.azure'),
        ('xy12345.us-central1.gcp', 'xy12345.us-central1.gcp'),
        ('XY12345.US-EAST-1', 'XY12345.US-EAST-1'),
    ],
)
def test_documented_account_forms_are_accepted(account: str, host: str) -> None:
    transport = MockTransport()
    transport.enqueue(json_response({}))
    connector = SnowflakeToolSet(account=account, token='t', transport=transport)

    connector.list_databases()

    assert transport.requests[0].url.startswith(f'https://{host}.snowflakecomputing.com/')


@pytest.mark.parametrize(
    'account',
    [
        'evil.example/x#',
        'xy12345.us-east-1.aws.privatelink',
        'xy12345.us-east-1.oracle',
        'acme.snowflakecomputing.com',
        'xy12345..aws',
        '.xy12345',
        'xy12345.',
        'xy12345.us east',
        'https://xy12345',
        'xy12345:443',
        'user@xy12345',
        'xy12345\nx',
        'org_name-account',
        '-xy12345',
        'xy12345-',
        'a-b.us-east-1',
        'a.b.c.d',
    ],
)
def test_other_account_values_are_refused(account: str) -> None:
    with pytest.raises(ValueError, match='account'):
        SnowflakeToolSet(account=account, token='t')


def test_account_must_be_a_string() -> None:
    with pytest.raises(ValueError, match='account'):
        SnowflakeToolSet(account=123, token='t')  # type: ignore[arg-type]
