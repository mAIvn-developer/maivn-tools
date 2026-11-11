# pyright: strict
"""A non-numeric QuickBooks balance does not break listing (U06-D11)."""

from __future__ import annotations

import pytest

from maivn_tools.connectors.quickbooks import QuickBooksToolSet
from maivn_tools.testing import MockTransport, json_response


@pytest.mark.parametrize(('tool', 'entity'), [('list_invoices', 'Invoice'), ('list_bills', 'Bill')])
def test_a_non_numeric_balance_is_listed_as_open(tool: str, entity: str) -> None:
    transport = MockTransport()
    transport.enqueue(
        json_response({'QueryResponse': {entity: [{'Id': '1', 'Balance': 'n/a', 'TotalAmt': 5}]}})
    )
    quickbooks = QuickBooksToolSet(access_token='t', realm_id='r', transport=transport)

    result = getattr(quickbooks, tool)()

    (row,) = next(iter(result.values()))
    assert row['status'] == 'open'
    assert row['balance'] == ''
