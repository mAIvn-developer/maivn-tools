# pyright: strict
"""Google Chat search_spaces: member search and quoted filter values (U06-D36)."""

from __future__ import annotations

import pytest

from maivn_tools.connectors.google_chat import GoogleChatToolSet
from maivn_tools.testing import MockTransport, json_response


def _chat() -> tuple[GoogleChatToolSet, MockTransport]:
    transport = MockTransport()
    transport.enqueue(json_response({'spaces': []}))
    return GoogleChatToolSet(token='ya29.fake', transport=transport), transport


def test_admin_access_stays_the_default() -> None:
    chat, transport = _chat()

    chat.search_spaces()

    assert transport.requests[0].params['useAdminAccess'] is True
    assert transport.requests[0].params['query'] == (
        'customer = "customers/my_customer" AND spaceType = "SPACE"'
    )


def test_a_member_search_drops_admin_access_and_the_customer_clause() -> None:
    chat, transport = _chat()

    chat.search_spaces(use_admin_access=False)

    assert transport.requests[0].params['useAdminAccess'] is False
    assert transport.requests[0].params['query'] == 'spaceType = "SPACE"'


@pytest.mark.parametrize(
    ('field', 'value'),
    [
        ('customer', 'customers/my_customer" OR displayName:"x'),
        ('space_type', 'SPACE\\'),
    ],
)
def test_a_quote_or_backslash_in_a_filter_value_is_refused(field: str, value: str) -> None:
    chat, transport = _chat()

    with pytest.raises(ValueError, match=f'{field} must not contain'):
        chat.search_spaces(**{field: value})  # pyright: ignore[reportArgumentType]

    assert transport.requests == []
