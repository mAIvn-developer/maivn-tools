# pyright: strict
"""Tableau id resolution skips list elements it cannot resolve (U06-D36)."""

from __future__ import annotations

import pytest

from maivn_tools.connectors.tableau import TableauToolSet
from maivn_tools.testing import MockTransport, json_response


def _tableau() -> tuple[TableauToolSet, MockTransport]:
    transport = MockTransport()
    transport.enqueue(json_response({}))
    return (
        TableauToolSet(
            server_url='https://tableau.example.test',
            site_id='site-1',
            auth_token='tok-fake',
            transport=transport,
        ),
        transport,
    )


def test_a_later_resolvable_element_is_found_past_unresolvable_ones() -> None:
    tableau, transport = _tableau()

    tableau.delete_workbook([{'name': 'no id'}, '', {'id': 'wb-1'}])

    assert transport.requests[0].url.endswith('/workbooks/wb-1')


def test_a_list_with_nothing_resolvable_is_refused_before_any_request() -> None:
    tableau, transport = _tableau()

    with pytest.raises(ValueError, match='could not resolve workbook_id'):
        tableau.delete_workbook([{'name': 'no id'}, 7])

    assert transport.requests == []
