# pyright: strict
"""PagerDuty's Authorization header matches its documented format (U06-D31)."""

from __future__ import annotations

from maivn_tools.auth.api_key import ApiKeyAuth
from maivn_tools.connectors.pagerduty import PagerDutyToolSet
from maivn_tools.testing import MockTransport, json_response


def test_the_header_is_token_token_equals_key_without_a_space() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({'users': []}))

    PagerDutyToolSet(api_key='pd-key', transport=transport).list_users()

    assert transport.requests[0].headers['Authorization'] == 'Token token=pd-key'


def test_api_key_auth_keeps_its_space_by_default() -> None:
    request = ApiKeyAuth('k', header='Authorization', prefix='Token').apply({'headers': {}})

    assert request['headers']['Authorization'] == 'Token k'
