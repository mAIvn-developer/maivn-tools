# pyright: strict
"""Characterization tests for the eBay connector."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.ebay import EbayToolSet
from maivn_tools.testing import MockTransport, json_response

_BASE = 'https://ebay.example.test'


def _eb(*bodies: Any, marketplace: str | None = None) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    kwargs: dict[str, Any] = {} if marketplace is None else {'marketplace_id': marketplace}
    return EbayToolSet(
        access_token='eb-secret', base_url=_BASE + '/', transport=transport, **kwargs
    ), transport


def test_constructor_and_headers() -> None:
    with pytest.raises(ValueError, match='access_token is required'):
        EbayToolSet(access_token='')
    tool, transport = _eb({'itemSummaries': []})
    tool.search_items()
    headers = transport.requests[0].headers
    assert headers['Authorization'] == 'Bearer eb-secret'
    assert headers['X-EBAY-C-MARKETPLACE-ID'] == 'EBAY_US'
    assert headers['Content-Language'] == 'en-US'
    assert tool.client is tool.client
    de, transport2 = _eb({}, marketplace='EBAY_DE')
    de.search_items()
    assert transport2.requests[0].headers['X-EBAY-C-MARKETPLACE-ID'] == 'EBAY_DE'
    default = MockTransport()
    default.enqueue(json_response({}))
    EbayToolSet(access_token='t', transport=default).search_items()
    assert default.requests[0].url == 'https://api.ebay.com/buy/browse/v1/item_summary/search'


def test_search_items_params_summary_and_raw() -> None:
    item = {
        'itemId': 'v1|123|0',
        'legacyItemId': '123',
        'title': 'Mug',
        'price': {'value': '9.99', 'currency': 'USD'},
        'condition': 'New',
        'buyingOptions': ['FIXED_PRICE'],
        'itemWebUrl': 'https://ebay.test/itm/123',
    }
    tool, transport = _eb(
        {'itemSummaries': [item, 'junk', {'price': 'odd'}], 'total': 42, 'next': 'n'},
        {'itemSummaries': [item]},
        {'raw': True},
        {'itemSummaries': None},
    )
    result = tool.search_items(
        q='mug',
        category_ids=['1', '2'],
        limit=5,
        offset=10,
        filter='price:[1..5]',
        sort='price',
        include_ids=True,
    )
    request = transport.requests[0]
    assert request.url == f'{_BASE}/buy/browse/v1/item_summary/search'
    assert request.params == {
        'limit': 5,
        'offset': 10,
        'q': 'mug',
        'category_ids': '1,2',
        'filter': 'price:[1..5]',
        'sort': 'price',
    }
    assert result['total'] == 42
    assert result['next'] == 'n'
    assert result['count'] == 2
    assert result['items'][0] == {
        'item_ref': 'item_1',
        'title': 'Mug',
        'price_value': '9.99',
        'price_currency': 'USD',
        'condition': 'New',
        'buying_options': ['FIXED_PRICE'],
        'item_web_url': 'https://ebay.test/itm/123',
        'item_id': 'v1|123|0',
        'legacy_item_id': '123',
    }
    assert result['items'][1]['price_value'] == ''
    plain = tool.search_items()
    assert transport.requests[1].params == {'limit': 10, 'offset': 0}
    assert 'item_id' not in plain['items'][0]
    assert tool.search_items(include_raw=True) == {'raw': True}
    assert tool.search_items() == {'items': [], 'count': 0, 'total': None, 'next': None}


def test_list_orders_params_summary_and_raw() -> None:
    order = {
        'orderId': '27-001',
        'legacyOrderId': '27001',
        'creationDate': 't',
        'orderFulfillmentStatus': 'NOT_STARTED',
        'orderPaymentStatus': 'PAID',
        'buyer': {'username': 'ada'},
        'pricingSummary': {'total': {'value': '19.98', 'currency': 'USD'}},
    }
    tool, transport = _eb(
        {
            'orders': [order, 'junk', {'buyer': 'odd', 'pricingSummary': 'odd'}],
            'total': 2,
            'next': 'n',
        },
        {'orders': [order]},
        {'raw': 1},
        {'orders': None},
    )
    result = tool.list_orders(
        limit=5, offset=10, filter='orderfulfillmentstatus:{NOT_STARTED}', include_ids=True
    )
    request = transport.requests[0]
    assert request.url == f'{_BASE}/sell/fulfillment/v1/order'
    assert request.params == {
        'limit': 5,
        'offset': 10,
        'filter': 'orderfulfillmentstatus:{NOT_STARTED}',
    }
    assert result['orders'][0] == {
        'order_ref': 'order_1',
        'creation_date': 't',
        'order_fulfillment_status': 'NOT_STARTED',
        'order_payment_status': 'PAID',
        'buyer_username': 'ada',
        'total_value': '19.98',
        'total_currency': 'USD',
        'order_id': '27-001',
        'legacy_order_id': '27001',
    }
    assert result['orders'][1]['buyer_username'] == ''
    assert result['orders'][1]['total_value'] == ''
    assert result['total'] == 2
    assert result['next'] == 'n'
    plain = tool.list_orders()
    assert transport.requests[1].params == {'limit': 25, 'offset': 0}
    assert 'order_id' not in plain['orders'][0]
    assert tool.list_orders(include_raw=True) == {'raw': 1}
    assert tool.list_orders() == {'orders': [], 'count': 0, 'total': None, 'next': None}


def test_inventory_and_publishing_requests() -> None:
    tool, transport = _eb(*[{'ok': True}] * 7)
    tool.get_item('v1|123|0')
    tool.list_inventory_items()
    tool.list_inventory_items(limit=5, offset=10)
    assert tool.upsert_inventory_item('SKU-1', {'availability': {}}) == {
        'sku': 'SKU-1',
        'status': 200,
    }
    tool.create_offer({'sku': 'SKU-1', 'marketplaceId': 'EBAY_US'})
    tool.publish_offer('offer-1')
    tool.get_order('27-001')
    got = [(r.method, r.url.removeprefix(_BASE), r.params, r.json_body) for r in transport.requests]
    assert got == [
        ('GET', '/buy/browse/v1/item/v1%7C123%7C0', {}, None),
        ('GET', '/sell/inventory/v1/inventory_item', {'limit': 25, 'offset': 0}, None),
        ('GET', '/sell/inventory/v1/inventory_item', {'limit': 5, 'offset': 10}, None),
        ('PUT', '/sell/inventory/v1/inventory_item/SKU-1', {}, {'availability': {}}),
        ('POST', '/sell/inventory/v1/offer', {}, {'sku': 'SKU-1', 'marketplaceId': 'EBAY_US'}),
        ('POST', '/sell/inventory/v1/offer/offer-1/publish', {}, {}),
        ('GET', '/sell/fulfillment/v1/order/27-001', {}, None),
    ]


def test_issue_refund_bodies_and_reasons() -> None:
    tool, transport = _eb(*[{'refundId': 'r'}] * 9)
    amount = {'value': '5.00', 'currency': 'USD'}
    tool.issue_refund('27-001', reason_for_refund='BUYER_CANCEL', order_level_refund_amount=amount)
    tool.issue_refund(
        '27-001',
        reason_for_refund='NOT_AS_DESCRIBED',
        refund_items=[{'lineItemId': '1', 'refundAmount': amount}],
        comment='sorry',
    )
    for reason in (
        'SELLER_CANCEL',
        'ITEM_NOT_RECEIVED',
        'BUYER_REMORSE',
        'GENERAL_ADJUSTMENT',
        'SHIPPING_DISCOUNT',
    ):
        tool.issue_refund('27-001', reason_for_refund=reason, order_level_refund_amount=amount)
    first, second = transport.requests[:2]
    assert (first.method, first.url) == (
        'POST',
        f'{_BASE}/sell/fulfillment/v1/order/27-001/issue_refund',
    )
    assert first.json_body == {'reasonForRefund': 'BUYER_CANCEL', 'orderLevelRefundAmount': amount}
    assert second.json_body == {
        'reasonForRefund': 'NOT_AS_DESCRIBED',
        'refundItems': [{'lineItemId': '1', 'refundAmount': amount}],
        'comment': 'sorry',
    }
    assert len(transport.requests) == 7


def test_issue_refund_validation() -> None:
    tool, transport = _eb()
    amount = {'value': '5.00', 'currency': 'USD'}
    with pytest.raises(ValueError, match='order_id and reason_for_refund must be non-empty'):
        tool.issue_refund('', reason_for_refund='BUYER_CANCEL', order_level_refund_amount=amount)
    with pytest.raises(ValueError, match='order_id and reason_for_refund must be non-empty'):
        tool.issue_refund('1', reason_for_refund='', order_level_refund_amount=amount)
    with pytest.raises(ValueError, match='reason_for_refund must be one of'):
        tool.issue_refund('1', reason_for_refund='BECAUSE', order_level_refund_amount=amount)
    with pytest.raises(ValueError, match='a refund amount is required'):
        tool.issue_refund('1', reason_for_refund='BUYER_CANCEL')
    with pytest.raises(ValueError, match='a refund amount is required'):
        tool.issue_refund(
            '1', reason_for_refund='BUYER_CANCEL', order_level_refund_amount={}, refund_items=[]
        )
    assert transport.requests == []


def test_required_identifier_validation() -> None:
    tool, transport = _eb()
    calls = [
        (lambda: tool.get_item(''), 'item_id must be a non-empty string'),
        (lambda: tool.upsert_inventory_item('', {}), 'sku must be a non-empty string'),
        (lambda: tool.create_offer({}), 'payload must be non-empty'),
        (lambda: tool.publish_offer(''), 'offer_id must be a non-empty string'),
        (lambda: tool.get_order(''), 'order_id must be a non-empty string'),
    ]
    for call, match in calls:
        with pytest.raises(ValueError, match=match):
            call()
    assert transport.requests == []
