# pyright: strict
"""A boolean is never accepted as a record id (U06-D11, D36)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from maivn_tools.connectors.dbt_cloud import DbtCloudToolSet
from maivn_tools.connectors.netsuite import NetSuiteToolSet
from maivn_tools.connectors.shopify import ShopifyToolSet
from maivn_tools.testing import MockTransport, json_response


def _transport() -> MockTransport:
    transport = MockTransport()
    transport.enqueue(json_response({}))
    return transport


CALLS: list[tuple[str, Callable[[MockTransport, object], Any]]] = [
    (
        'dbt project',
        lambda t, v: DbtCloudToolSet(account_id=1, api_token='t', transport=t).get_project(v),
    ),
    (
        'dbt project dict',
        lambda t, v: DbtCloudToolSet(account_id=1, api_token='t', transport=t).get_project(
            {'project_id': v}
        ),
    ),
    (
        'netsuite record',
        lambda t, v: NetSuiteToolSet(account_id='acme', transport=t).update_record(
            'customer', v, {'name': 'x'}
        ),
    ),
    (
        'shopify product',
        lambda t, v: ShopifyToolSet(shop='acme', access_token='t', transport=t).delete_product(v),
    ),
    (
        'shopify product dict',
        lambda t, v: ShopifyToolSet(shop='acme', access_token='t', transport=t).delete_product(
            {'id': v}
        ),
    ),
]


@pytest.mark.parametrize(('label', 'call'), CALLS, ids=[label for label, _ in CALLS])
def test_true_is_refused_before_any_request(
    label: str, call: Callable[[MockTransport, object], Any]
) -> None:
    transport = _transport()

    with pytest.raises(ValueError):
        call(transport, True)  # noqa: FBT003 - the boolean is the input under test

    assert transport.requests == []
