# pyright: strict
"""Instagram comments with a null or missing author still summarize (U06-D36)."""

from __future__ import annotations

from maivn_tools.connectors.instagram import InstagramToolSet
from maivn_tools.testing import MockTransport, json_response


def test_a_null_from_gives_an_empty_author() -> None:
    transport = MockTransport()
    transport.enqueue(
        json_response(
            {
                'data': [
                    {'id': 'c1', 'text': 'hi', 'from': None},
                    {'id': 'c2', 'text': 'yo', 'from': 'not a dict'},
                    {'id': 'c3', 'text': 'ok', 'from': {'username': 'ada'}},
                ]
            }
        )
    )
    instagram = InstagramToolSet(access_token='ig-fake', transport=transport)

    result = instagram.list_comments('m1')

    assert [comment['author'] for comment in result['comments']] == ['', '', 'ada']
