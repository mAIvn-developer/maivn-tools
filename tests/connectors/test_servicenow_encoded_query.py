# pyright: strict
"""Values cannot widen a ServiceNow encoded query (U06-D33)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from maivn_tools.connectors.servicenow import ServiceNowToolSet
from maivn_tools.testing import MockTransport, json_response


def _now() -> tuple[ServiceNowToolSet, MockTransport]:
    transport = MockTransport()
    transport.enqueue(json_response({'result': []}))
    toolset = ServiceNowToolSet(
        instance_url='https://acme.service-now.example.test',
        username='u',
        password='p',
        transport=transport,
    )
    return toolset, transport


CALLS: list[tuple[str, Callable[[ServiceNowToolSet], Any]]] = [
    ('find_user email', lambda now: now.find_user(email='a@x.test^ORactive=true')),
    ('find_user user_name', lambda now: now.find_user(user_name='bob^NQactive=true')),
    (
        'attachment sys_id',
        lambda now: now.list_attachments(table='incident', sys_id='1^ORsys_id!=1'),
    ),
    ('order_by', lambda now: now.list_records('incident', order_by='number^ORactive=true')),
    ('table newline', lambda now: now.list_records('incident\n')),
    ('email newline', lambda now: now.find_user(email='a@x.test\nactive=true')),
]


@pytest.mark.parametrize(('label', 'call'), CALLS, ids=[label for label, _ in CALLS])
def test_operator_characters_are_refused_before_any_request(
    label: str, call: Callable[[ServiceNowToolSet], Any]
) -> None:
    now, transport = _now()

    with pytest.raises(ValueError):
        call(now)

    assert transport.requests == []


def test_plain_lookups_are_unchanged() -> None:
    now, transport = _now()

    now.find_user(email='a@x.test', user_name='bob')

    assert transport.requests[0].params['sysparm_query'] == 'email=a@x.test^user_name=bob'


def test_descending_order_by_is_still_accepted() -> None:
    now, transport = _now()

    now.list_records('incident', order_by='DESCnumber')

    assert transport.requests[0].params['sysparm_query'] == 'ORDERBYDESCnumber'
