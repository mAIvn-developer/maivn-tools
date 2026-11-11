# pyright: strict
"""Looker run_query validates result_format like run_look (U06-D11)."""

from __future__ import annotations

import pytest

from maivn_tools.connectors.looker import LookerToolSet
from maivn_tools.testing import MockTransport, json_response


def _looker() -> tuple[LookerToolSet, MockTransport]:
    transport = MockTransport()
    transport.enqueue(json_response([]))
    return (
        LookerToolSet(
            base_url='https://looker.example.test', access_token='t', transport=transport
        ),
        transport,
    )


@pytest.mark.parametrize('fmt', ['../../users', 'json?x=1', 'pdf'])
def test_an_unknown_result_format_is_refused_before_any_request(fmt: str) -> None:
    looker, transport = _looker()

    with pytest.raises(ValueError, match='invalid result_format'):
        looker.run_query(7, result_format=fmt)

    assert transport.requests == []


def test_a_known_result_format_runs() -> None:
    looker, transport = _looker()

    looker.run_query(7, result_format='csv')

    assert transport.requests[0].url.endswith('/api/4.0/queries/7/run/csv')
