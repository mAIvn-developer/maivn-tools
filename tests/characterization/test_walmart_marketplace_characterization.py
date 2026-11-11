# pyright: strict, reportPrivateUsage=false
"""Characterization of the Walmart Marketplace tools: headers, sku coercion, summaries."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.walmart_marketplace import WalmartMarketplaceToolSet
from maivn_tools.runtime._ids import coerce_sku as _coerce_sku
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://marketplace.walmartapis.com'


def _wm(**kwargs: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    toolset = WalmartMarketplaceToolSet(access_token='wm-fake', transport=transport, **kwargs)
    return toolset, transport


# MARK: - Helpers and construction


def test_sku_coercion() -> None:
    assert _coerce_sku('SKU-1') == 'SKU-1'
    assert _coerce_sku({'sku': 'A', 'product_sku': 'B'}) == 'A'
    assert _coerce_sku({'sku': '', 'product_sku': 'B'}) == 'B'
    bad_values: list[Any] = [{}, {'sku': 5}, '', None, 7, ['SKU']]
    for bad in bad_values:
        with pytest.raises(ValueError, match='sku is required'):
            _coerce_sku(bad)
    with pytest.raises(ValueError, match=r'sku is required \(got: int\)'):
        _coerce_sku(7)


def test_constructor_headers_and_base_url() -> None:
    with pytest.raises(ValueError, match='access_token is required'):
        WalmartMarketplaceToolSet(access_token='')
    wm, transport = _wm(consumer_id='cons-1', channel_type='chan-1')
    transport.enqueue(json_response({}))
    wm.list_feeds()
    headers = transport.requests[0].headers
    assert transport.requests[0].url == f'{BASE}/v3/feeds'
    assert headers['WM_SEC.ACCESS_TOKEN'] == 'wm-fake'
    assert headers['WM_CONSUMER.ID'] == 'cons-1'
    assert headers['WM_CONSUMER.CHANNEL.TYPE'] == 'chan-1'
    assert headers['WM_SVC.NAME'] == 'Walmart Marketplace'
    assert headers['Accept'] == 'application/json'
    assert 'WM_QOS.CORRELATION_ID' in headers
    plain, plain_transport = _wm(base_url='https://wm.example.test/')
    plain_transport.enqueue(json_response({}))
    plain.list_feeds()
    assert plain_transport.requests[0].url == 'https://wm.example.test/v3/feeds'
    assert 'WM_CONSUMER.ID' not in plain_transport.requests[0].headers
    assert 'WM_CONSUMER.CHANNEL.TYPE' not in plain_transport.requests[0].headers
    assert wm.client is wm.client


# MARK: - Items


def test_item_listing() -> None:
    wm, transport = _wm()
    body = {
        'ItemResponses': {
            'ItemResponse': [
                {
                    'sku': 'S1',
                    'productName': 'Mug',
                    'price': {'amount': 5},
                    'publishedStatus': 'PUBLISHED',
                    'lifecycleStatus': 'ACTIVE',
                    'wpid': 'W1',
                    'gtin': 'G1',
                },
                'junk',
                {},
            ],
            'totalItems': 3,
            'nextCursor': 'c2',
        }
    }
    for _ in range(3):
        transport.enqueue(json_response(body))
    transport.enqueue(json_response({'ItemResponses': {'ItemResponse': []}}))
    full = wm.list_items(limit=5, offset=10, next_cursor='c1', include_ids=True)
    plain = wm.list_items()
    raw = wm.list_items(include_raw=True)
    empty = wm.list_items()
    first, second = transport.requests[:2]
    assert first.url == f'{BASE}/v3/items'
    assert first.params == {'limit': 5, 'offset': 10, 'nextCursor': 'c1'}
    assert second.params == {'limit': 20, 'offset': 0}
    assert raw == body
    assert full['items'][0] == {
        'item_ref': 'item_1',
        'sku': 'S1',
        'product_name': 'Mug',
        'price': {'amount': 5},
        'publish_status': 'PUBLISHED',
        'lifecycle_status': 'ACTIVE',
        'wpid': 'W1',
        'gtin': 'G1',
    }
    assert full['items'][1]['item_ref'] == 'item_3'
    assert full['items'][1]['wpid'] == ''
    assert (full['count'], full['total_items'], full['next_cursor']) == (2, 3, 'c2')
    assert 'wpid' not in plain['items'][0]
    assert empty == {'items': [], 'count': 0, 'total_items': None, 'next_cursor': None}


def test_item_get_and_retire() -> None:
    wm, transport = _wm()
    for _ in range(3):
        transport.enqueue(json_response({'ok': True}))
    wm.get_item('S1')
    wm.retire_item('S2')
    wm.retire_item({'product_sku': 'S3'})
    got, retired, retired_dict = transport.requests
    assert got.url == f'{BASE}/v3/items/S1'
    assert (retired.method, retired.url) == ('DELETE', f'{BASE}/v3/items/S2')
    assert retired_dict.url == f'{BASE}/v3/items/S3'
    with pytest.raises(ValueError, match='sku must be a non-empty string'):
        wm.get_item('')
    with pytest.raises(ValueError, match='sku is required'):
        wm.retire_item({})
    assert len(transport.requests) == 3


# MARK: - Orders and inventory


def test_order_listing() -> None:
    wm, transport = _wm()
    orders: list[Any] = [
        {
            'purchaseOrderId': 'PO1',
            'customerOrderId': 'CO1',
            'orderDate': 1,
            'customerEmailId': 'c@example.test',
            'shippingInfo': {'postalAddress': {'name': 'Ann Lee'}},
        },
        'junk',
        {'purchaseOrderId': 'PO3', 'shippingInfo': 'bad'},
    ]
    body = {'list': {'elements': {'order': orders}, 'meta': {'nextCursor': 'n1'}}}
    for _ in range(3):
        transport.enqueue(json_response(body))
    transport.enqueue(json_response({'list': 'bad'}))
    full = wm.list_orders(
        created_start_date='2026-05-01',
        created_end_date='2026-05-31',
        status='Created',
        limit=5,
        include_ids=True,
    )
    plain = wm.list_orders(created_start_date='2026-05-01')
    raw = wm.list_orders(created_start_date='2026-05-01', include_raw=True)
    empty = wm.list_orders(created_start_date='2026-05-01')
    first, second = transport.requests[:2]
    assert first.url == f'{BASE}/v3/orders'
    assert first.params == {
        'createdStartDate': '2026-05-01',
        'limit': 5,
        'createdEndDate': '2026-05-31',
        'status': 'Created',
    }
    assert second.params == {'createdStartDate': '2026-05-01', 'limit': 20}
    assert raw == body
    assert full['orders'][0] == {
        'order_ref': 'order_1',
        'purchase_order_id': 'PO1',
        'customer_order_id': 'CO1',
        'order_date': 1,
        'customer_name': 'Ann Lee',
        'customer_email_id': 'c@example.test',
        'purchase_order_id_raw': 'PO1',
    }
    assert full['orders'][1]['order_ref'] == 'order_3'
    assert full['orders'][1]['customer_name'] == ''
    assert full['next_cursor'] == 'n1'
    assert 'purchase_order_id_raw' not in plain['orders'][0]
    assert empty == {'orders': [], 'count': 0, 'next_cursor': None}
    with pytest.raises(ValueError, match='created_start_date is required'):
        wm.list_orders(created_start_date='')


def test_order_and_inventory_requests() -> None:
    wm, transport = _wm()
    for _ in range(5):
        transport.enqueue(json_response({}))
    wm.get_order('PO1')
    wm.acknowledge_order('PO1')
    wm.get_inventory('S1')
    wm.set_inventory(sku='S1', quantity=7)
    wm.set_inventory(sku='S1', quantity=3, unit='PALLET')
    got, ack, inv, put_default, put_unit = transport.requests
    assert got.url == f'{BASE}/v3/orders/PO1'
    assert (ack.method, ack.url, ack.json_body) == ('POST', f'{BASE}/v3/orders/PO1/acknowledge', {})
    assert (inv.url, inv.params) == (f'{BASE}/v3/inventory', {'sku': 'S1'})
    assert (put_default.method, put_default.params) == ('PUT', {'sku': 'S1'})
    assert put_default.json_body == {'sku': 'S1', 'quantity': {'unit': 'EACH', 'amount': 7}}
    assert put_unit.json_body == {'sku': 'S1', 'quantity': {'unit': 'PALLET', 'amount': 3}}
    for call in (wm.get_order, wm.acknowledge_order):
        with pytest.raises(ValueError, match='purchase_order_id must be a non-empty string'):
            call('')
    with pytest.raises(ValueError, match='sku must be a non-empty string'):
        wm.get_inventory('')
    with pytest.raises(ValueError, match='sku must be a non-empty string'):
        wm.set_inventory(sku='', quantity=1)
    assert len(transport.requests) == 5


def test_feed_listing_params() -> None:
    wm, transport = _wm()
    transport.enqueue(json_response({}))
    transport.enqueue(json_response({}))
    wm.list_feeds()
    wm.list_feeds(feed_id='F1')
    plain, filtered = transport.requests
    assert plain.params == {}
    assert filtered.params == {'feedId': 'F1'}
