# pyright: strict
"""Characterization of the Amazon Seller tools: auth override, order summaries, granularity."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.auth.bearer import BearerTokenAuth
from maivn_tools.connectors.amazon_seller import AmazonSellerToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://sellingpartnerapi-na.amazon.com'


def _amz(**kwargs: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return AmazonSellerToolSet(access_token='amz-fake', transport=transport, **kwargs), transport


# MARK: - Construction


def test_constructor_auth_and_endpoint() -> None:
    with pytest.raises(ValueError, match='access_token is required'):
        AmazonSellerToolSet(access_token='')
    amz, transport = _amz()
    transport.enqueue(json_response({}))
    amz.get_report('r1')
    assert transport.requests[0].url == f'{BASE}/reports/2021-06-30/reports/r1'
    assert transport.requests[0].headers['x-amz-access-token'] == 'amz-fake'
    assert amz.client is amz.client
    eu, eu_transport = _amz(region_endpoint='https://eu.example.test/')
    eu_transport.enqueue(json_response({}))
    eu.get_report('r1')
    assert eu_transport.requests[0].url == 'https://eu.example.test/reports/2021-06-30/reports/r1'
    custom, custom_transport = _amz(auth=BearerTokenAuth('other-fake'))
    custom_transport.enqueue(json_response({}))
    custom.get_report('r1')
    headers = custom_transport.requests[0].headers
    assert headers['Authorization'] == 'Bearer other-fake'
    assert 'x-amz-access-token' not in headers


# MARK: - Orders


def test_order_listing_summaries() -> None:
    amz, transport = _amz()
    orders: list[Any] = [
        {
            'AmazonOrderId': '111-1',
            'SellerOrderId': 'S1',
            'PurchaseDate': '2026-05-01',
            'OrderStatus': 'Shipped',
            'FulfillmentChannel': 'AFN',
            'BuyerInfo': {'BuyerEmail': 'b@example.test'},
            'OrderTotal': {'Amount': '12.00', 'CurrencyCode': 'USD'},
            'NumberOfItemsShipped': 2,
            'NumberOfItemsUnshipped': 1,
        },
        'junk',
        {'AmazonOrderId': '111-3', 'BuyerInfo': 'bad', 'OrderTotal': None},
    ]
    body = {'payload': {'Orders': orders, 'NextToken': 'nt'}}
    for _ in range(3):
        transport.enqueue(json_response(body))
    transport.enqueue(json_response({'payload': None}))
    full = amz.list_orders(
        marketplace_ids=['ATVPDKIKX0DER', 'A2EUQ1WTGCTBG2'],
        created_after='2026-05-01T00:00:00Z',
        created_before='2026-05-31T00:00:00Z',
        order_statuses=['Shipped', 'Unshipped'],
        next_token='prev',
        max_results=5,
        include_ids=True,
    )
    plain = amz.list_orders(marketplace_ids=['M1'], created_after='2026-05-01T00:00:00Z')
    raw = amz.list_orders(
        marketplace_ids=['M1'], created_after='2026-05-01T00:00:00Z', include_raw=True
    )
    empty = amz.list_orders(marketplace_ids=['M1'], created_after='2026-05-01T00:00:00Z')
    first, second = transport.requests[:2]
    assert first.url == f'{BASE}/orders/v0/orders'
    assert first.params == {
        'MarketplaceIds': 'ATVPDKIKX0DER,A2EUQ1WTGCTBG2',
        'CreatedAfter': '2026-05-01T00:00:00Z',
        'MaxResultsPerPage': 5,
        'CreatedBefore': '2026-05-31T00:00:00Z',
        'OrderStatuses': 'Shipped,Unshipped',
        'NextToken': 'prev',
    }
    assert second.params == {
        'MarketplaceIds': 'M1',
        'CreatedAfter': '2026-05-01T00:00:00Z',
        'MaxResultsPerPage': 25,
    }
    assert raw == body
    assert full['orders'][0] == {
        'order_ref': 'order_1',
        'amazon_order_id': '111-1',
        'purchase_date': '2026-05-01',
        'order_status': 'Shipped',
        'fulfillment_channel': 'AFN',
        'buyer_email': 'b@example.test',
        'total_amount': '12.00',
        'total_currency': 'USD',
        'number_of_items_shipped': 2,
        'number_of_items_unshipped': 1,
        'amazon_order_id_raw': '111-1',
        'seller_order_id': 'S1',
    }
    bare = full['orders'][1]
    assert bare['order_ref'] == 'order_3'
    assert (bare['buyer_email'], bare['total_amount'], bare['number_of_items_shipped']) == (
        '',
        '',
        0,
    )
    assert (full['count'], full['next_token']) == (2, 'nt')
    assert 'seller_order_id' not in plain['orders'][0]
    assert empty == {'orders': [], 'count': 0, 'next_token': None}


def test_order_validation_and_lookups() -> None:
    amz, transport = _amz()
    with pytest.raises(ValueError, match='marketplace_ids and created_after must be non-empty'):
        amz.list_orders(marketplace_ids=[], created_after='2026-05-01')
    with pytest.raises(ValueError, match='marketplace_ids and created_after must be non-empty'):
        amz.list_orders(marketplace_ids=['M1'], created_after='')
    for call in (amz.get_order, amz.list_order_items):
        with pytest.raises(ValueError, match='order_id must be a non-empty string'):
            call('')
    assert transport.requests == []
    transport.enqueue(json_response({}))
    transport.enqueue(json_response({}))
    amz.get_order('111-1')
    amz.list_order_items('111-1')
    assert transport.requests[0].url == f'{BASE}/orders/v0/orders/111-1'
    assert transport.requests[1].url == f'{BASE}/orders/v0/orders/111-1/orderItems'


# MARK: - Inventory and catalog


def test_inventory_granularity_rules() -> None:
    amz, transport = _amz()
    for _ in range(3):
        transport.enqueue(json_response({}))
    amz.list_inventory_summaries(marketplace_ids=['M1'])
    amz.list_inventory_summaries(marketplace_ids=['M1', 'M2'], granularity_id='M2')
    amz.list_inventory_summaries(marketplace_ids=['M1', 'M2'], granularity_type='Region')
    single, explicit, region = transport.requests
    assert single.url == f'{BASE}/fba/inventory/v1/summaries'
    assert single.params == {
        'marketplaceIds': 'M1',
        'granularityType': 'Marketplace',
        'granularityId': 'M1',
    }
    assert explicit.params == {
        'marketplaceIds': 'M1,M2',
        'granularityType': 'Marketplace',
        'granularityId': 'M2',
    }
    assert region.params == {'marketplaceIds': 'M1,M2', 'granularityType': 'Region'}
    with pytest.raises(ValueError, match='marketplace_ids must be non-empty'):
        amz.list_inventory_summaries(marketplace_ids=[])
    with pytest.raises(ValueError, match='granularity_id is required when'):
        amz.list_inventory_summaries(marketplace_ids=['M1', 'M2'])
    assert len(transport.requests) == 3


def test_catalog_requests() -> None:
    amz, transport = _amz()
    for _ in range(4):
        transport.enqueue(json_response({}))
    amz.get_catalog_item('B000TEST', marketplace_ids=['M1'])
    amz.get_catalog_item(
        'B000TEST', marketplace_ids=['M1', 'M2'], included_data=['images', 'summaries']
    )
    amz.search_catalog_items(marketplace_ids=['M1'])
    amz.search_catalog_items(
        marketplace_ids=['M1'],
        keywords='mug',
        identifiers=['A1', 'A2'],
        identifiers_type='ASIN',
        page_size=5,
    )
    plain_item, full_item, plain_search, full_search = transport.requests
    assert plain_item.url == f'{BASE}/catalog/2022-04-01/items/B000TEST'
    assert plain_item.params == {'marketplaceIds': 'M1'}
    assert full_item.params == {'marketplaceIds': 'M1,M2', 'includedData': 'images,summaries'}
    assert plain_search.url == f'{BASE}/catalog/2022-04-01/items'
    assert plain_search.params == {'marketplaceIds': 'M1', 'pageSize': 10}
    assert full_search.params == {
        'marketplaceIds': 'M1',
        'pageSize': 5,
        'keywords': 'mug',
        'identifiers': 'A1,A2',
        'identifiersType': 'ASIN',
    }
    with pytest.raises(ValueError, match='asin and marketplace_ids must be non-empty'):
        amz.get_catalog_item('', marketplace_ids=['M1'])
    with pytest.raises(ValueError, match='asin and marketplace_ids must be non-empty'):
        amz.get_catalog_item('B000TEST', marketplace_ids=[])
    with pytest.raises(ValueError, match='marketplace_ids must be non-empty'):
        amz.search_catalog_items(marketplace_ids=[])


# MARK: - Reports


def test_report_requests() -> None:
    amz, transport = _amz()
    transport.enqueue(json_response({'reportId': 'r1'}))
    transport.enqueue(json_response({'reportId': 'r2'}))
    transport.enqueue(json_response({'reportId': 'r1'}))
    amz.create_report(report_type='GET_FLAT_FILE_ALL_ORDERS_DATA', marketplace_ids=['M1'])
    amz.create_report(
        report_type='GET_FLAT_FILE_ALL_ORDERS_DATA',
        marketplace_ids=['M1'],
        data_start_time='2026-05-01T00:00:00Z',
        data_end_time='2026-05-31T00:00:00Z',
    )
    amz.get_report('r1')
    plain, ranged, got = transport.requests
    assert (plain.method, plain.url) == ('POST', f'{BASE}/reports/2021-06-30/reports')
    assert plain.json_body == {
        'reportType': 'GET_FLAT_FILE_ALL_ORDERS_DATA',
        'marketplaceIds': ['M1'],
    }
    assert ranged.json_body['dataStartTime'] == '2026-05-01T00:00:00Z'
    assert ranged.json_body['dataEndTime'] == '2026-05-31T00:00:00Z'
    assert got.url == f'{BASE}/reports/2021-06-30/reports/r1'
    with pytest.raises(ValueError, match='report_type and marketplace_ids must be non-empty'):
        amz.create_report(report_type='', marketplace_ids=['M1'])
    with pytest.raises(ValueError, match='report_type and marketplace_ids must be non-empty'):
        amz.create_report(report_type='X', marketplace_ids=[])
    with pytest.raises(ValueError, match='report_id must be a non-empty string'):
        amz.get_report('')
