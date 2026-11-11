# pyright: strict
"""Characterization of the Shopify tools: versioned paths, id coercion, summaries, fulfillment."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.shopify import ShopifyToolSet
from maivn_tools.testing import MockTransport, json_response

HOST = 'https://acme.myshopify.com'
ADMIN = f'{HOST}/admin/api/2026-01'


def _shop(api_version: str | None = None) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    kwargs: dict[str, Any] = {} if api_version is None else {'api_version': api_version}
    return (
        ShopifyToolSet(shop='acme', access_token='shpat_fake', transport=transport, **kwargs),
        transport,
    )


# MARK: - Construction


def test_constructor_auth_and_version() -> None:
    with pytest.raises(ValueError, match='shop and access_token are required'):
        ShopifyToolSet(shop='', access_token='t')
    with pytest.raises(ValueError, match='shop and access_token are required'):
        ShopifyToolSet(shop='acme', access_token='')
    shop, transport = _shop()
    pinned, pinned_transport = _shop(api_version='2025-07')
    transport.enqueue(json_response({'shop': {}}))
    pinned_transport.enqueue(json_response({'shop': {}}))
    shop.get_shop()
    pinned.get_shop()
    assert transport.requests[0].url == f'{ADMIN}/shop.json'
    assert transport.requests[0].headers['X-Shopify-Access-Token'] == 'shpat_fake'
    assert pinned_transport.requests[0].url == f'{HOST}/admin/api/2025-07/shop.json'
    assert shop.client is shop.client


# MARK: - Id coercion


def test_resource_id_shapes() -> None:
    shop, transport = _shop()
    for _ in range(7):
        transport.enqueue(json_response({}))
    shop.update_product(101, {'title': 'x'})
    shop.update_product('102', {'title': 'x'})
    shop.update_product({'product_id': 103, 'id': 1}, {'title': 'x'})
    shop.update_product({'id': 104}, {'title': 'x'})
    shop.update_product({'product': {'id': 105}}, {'title': 'x'})
    shop.update_product({'order': {'product_id': 106}}, {'title': 'x'})
    shop.update_product({'customer': {'customer': {'id': 107}}}, {'title': 'x'})
    assert [r.url.rsplit('/', 1)[1] for r in transport.requests] == [
        '101.json',
        '102.json',
        '103.json',
        '104.json',
        '105.json',
        '106.json',
        '107.json',
    ]
    assert transport.requests[0].json_body == {'product': {'id': 101, 'title': 'x'}}


_BAD_IDS: list[Any] = [{}, {'id': ''}, {'product': 'bad'}, [], 1.5, None]


@pytest.mark.parametrize('candidate', _BAD_IDS)
def test_resource_id_failures(candidate: Any) -> None:
    shop, transport = _shop()
    with pytest.raises(ValueError, match='product_id is required'):
        shop.update_product(candidate, {'title': 'x'})
    assert transport.requests == []


def test_error_message_names_the_received_type() -> None:
    shop, _ = _shop()
    with pytest.raises(ValueError, match=r'product_id is required \(got: dict\)'):
        shop.update_product({}, {'title': 'x'})


# MARK: - Products


def test_product_listing_summary_and_raw() -> None:
    shop, transport = _shop()
    body = {
        'products': [
            {
                'id': 1,
                'title': 'Mug',
                'status': 'active',
                'vendor': 'Acme',
                'total_inventory': 12,
                'variants': [{'sku': 'MUG-1', 'price': '9.99'}],
            },
            'junk',
            {'title': 'Odd', 'variants': ['bad']},
            {'title': 'None', 'variants': None, 'total_inventory': None},
        ]
    }
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    result = shop.list_products(limit=10, page_info='cursor', status='active', include_ids=True)
    plain = shop.list_products()
    raw = shop.list_products(include_raw=True, limit=250)
    first = transport.requests[0]
    assert first.url == f'{ADMIN}/products.json'
    assert first.params == {'limit': 10, 'page_info': 'cursor', 'status': 'active'}
    assert transport.requests[1].params == {'limit': 25}
    assert raw == body
    assert result['count'] == 3
    assert result['products'][0] == {
        'product_ref': 'product_1',
        'title': 'Mug',
        'status': 'active',
        'vendor': 'Acme',
        'product_type': '',
        'sku': 'MUG-1',
        'price': '9.99',
        'inventory_quantity': 12,
        'product_id': 1,
    }
    assert result['products'][1]['sku'] == ''
    assert result['products'][2]['inventory_quantity'] == 0
    assert 'product_id' not in plain['products'][0]
    for bad in (0, 251):
        with pytest.raises(ValueError, match='limit must be between 1 and 250'):
            shop.list_products(limit=bad)


def test_product_crud_requests() -> None:
    shop, transport = _shop()
    for _ in range(4):
        transport.enqueue(json_response({'product': {}}))
    shop.get_product(5)
    shop.create_product({'title': 'New'})
    deleted = shop.delete_product({'id': 6})
    shop.update_product(7, {'id': 99, 'title': 'override'})
    got, created, delete, updated = transport.requests
    assert got.url == f'{ADMIN}/products/5.json'
    assert (created.method, created.json_body) == ('POST', {'product': {'title': 'New'}})
    assert (delete.method, delete.url) == ('DELETE', f'{ADMIN}/products/6.json')
    assert deleted == {'id': 6, 'deleted': True}
    assert updated.method == 'PUT'
    with pytest.raises(ValueError, match='product_id is required'):
        shop.get_product('')
    with pytest.raises(ValueError, match='product must be non-empty'):
        shop.create_product({})
    with pytest.raises(ValueError, match='product must be non-empty'):
        shop.update_product(7, {})
    for bad in (None, '', 0):
        with pytest.raises(ValueError, match='product_id is required'):
            shop.delete_product(bad)


# MARK: - Orders and customers


def test_order_listing_summary_and_raw() -> None:
    shop, transport = _shop()
    body = {
        'orders': [
            {
                'id': 9,
                'name': '#1001',
                'customer': {'first_name': 'Ann', 'last_name': 'Lee', 'email': 'a@example.test'},
                'total_price': '10.00',
                'currency': 'USD',
                'financial_status': 'paid',
                'fulfillment_status': 'fulfilled',
            },
            'junk',
            {'order_number': 1002, 'customer': {'email': 'b@example.test'}},
            {'customer': 'bad', 'fulfillment_status': None},
        ]
    }
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    result = shop.list_orders(
        status='open',
        limit=5,
        financial_status='paid',
        fulfillment_status='shipped',
        page_info='c',
        include_ids=True,
    )
    plain = shop.list_orders()
    raw = shop.list_orders(include_raw=True)
    first = transport.requests[0]
    assert first.url == f'{ADMIN}/orders.json'
    assert first.params == {
        'status': 'open',
        'limit': 5,
        'financial_status': 'paid',
        'fulfillment_status': 'shipped',
        'page_info': 'c',
    }
    assert transport.requests[1].params == {'status': 'any', 'limit': 25}
    assert raw == body
    assert result['orders'][0]['order_number'] == '#1001'
    assert result['orders'][0]['customer_name'] == 'Ann Lee'
    assert result['orders'][0]['order_id'] == 9
    assert result['orders'][1]['order_number'] == '#1002'
    assert result['orders'][1]['customer_name'] == 'b@example.test'
    assert result['orders'][1]['fulfillment_status'] == 'unfulfilled'
    assert result['orders'][2]['customer_name'] == ''
    assert 'order_id' not in plain['orders'][0]
    for bad in (0, 251):
        with pytest.raises(ValueError, match='limit must be between 1 and 250'):
            shop.list_orders(limit=bad)


def test_order_requests() -> None:
    shop, transport = _shop()
    for _ in range(4):
        transport.enqueue(json_response({'order': {}}))
    shop.get_order(12)
    shop.create_order({'line_items': []})
    shop.cancel_order({'order_id': 13})
    shop.cancel_order('14', reason='customer', refund=True, restock=False)
    got, created, bare_cancel, cancel = transport.requests
    assert got.url == f'{ADMIN}/orders/12.json'
    assert created.json_body == {'order': {'line_items': []}}
    assert bare_cancel.url == f'{ADMIN}/orders/13/cancel.json'
    assert bare_cancel.json_body is None
    assert cancel.json_body == {'reason': 'customer', 'refund': True, 'restock': False}
    with pytest.raises(ValueError, match='order_id is required'):
        shop.get_order(0)
    with pytest.raises(ValueError, match='order must be non-empty'):
        shop.create_order({})
    for bad in (None, '', 0):
        with pytest.raises(ValueError, match='order_id is required'):
            shop.cancel_order(bad)


def test_customer_listing_search_and_creation() -> None:
    shop, transport = _shop()
    body = {
        'customers': [
            {'id': 3, 'first_name': 'Ann', 'last_name': 'Lee', 'email': 'a@example.test'},
            'junk',
            {'email': 'only@example.test'},
        ]
    }
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response({'customers': []}))
    transport.enqueue(json_response({'customer': {}}))
    result = shop.list_customers(limit=5, page_info='c', include_ids=True)
    plain = shop.list_customers()
    raw = shop.list_customers(include_raw=True)
    shop.search_customers('email:a@example.test', limit=3)
    shop.create_customer({'email': 'new@example.test'})
    first, second, _, search, create = transport.requests
    assert first.params == {'limit': 5, 'page_info': 'c'}
    assert second.params == {'limit': 25}
    assert raw == body
    assert result['customers'][0]['name'] == 'Ann Lee'
    assert result['customers'][0]['customer_id'] == 3
    assert result['customers'][1]['name'] == 'only@example.test'
    assert 'customer_id' not in plain['customers'][0]
    assert search.url == f'{ADMIN}/customers/search.json'
    assert search.params == {'query': 'email:a@example.test', 'limit': 3}
    assert create.json_body == {'customer': {'email': 'new@example.test'}}
    for bad in (0, 251):
        with pytest.raises(ValueError, match='limit must be between 1 and 250'):
            shop.list_customers(limit=bad)
    with pytest.raises(ValueError, match='query must be a non-empty string'):
        shop.search_customers('')
    with pytest.raises(ValueError, match='customer must be non-empty'):
        shop.create_customer({})


# MARK: - Inventory and fulfillment


def test_inventory_requests() -> None:
    shop, transport = _shop()
    for _ in range(3):
        transport.enqueue(json_response({'inventory_levels': []}))
    shop.list_inventory_levels()
    shop.list_inventory_levels(location_ids=[1, 2], inventory_item_ids=[10, 20], limit=5)
    shop.set_inventory_level(inventory_item_id=10, location_id=1, available=7)
    plain, scoped, setter = transport.requests
    assert plain.url == f'{ADMIN}/inventory_levels.json'
    assert plain.params == {'limit': 50}
    assert scoped.params == {'limit': 5, 'location_ids': '1,2', 'inventory_item_ids': '10,20'}
    assert setter.url == f'{ADMIN}/inventory_levels/set.json'
    assert setter.json_body == {'inventory_item_id': 10, 'location_id': 1, 'available': 7}


def test_fulfillment_with_explicit_and_discovered_orders() -> None:
    shop, transport = _shop()
    transport.enqueue(json_response({'fulfillment': {}}))
    transport.enqueue(
        json_response({'fulfillment_orders': [{'id': 31}, 'junk', {'status': 'no-id'}, {'id': 32}]})
    )
    transport.enqueue(json_response({'fulfillment': {}}))
    shop.create_fulfillment(
        order_id=5,
        line_items_by_fulfillment_order=[{'fulfillment_order_id': 30}],
        tracking_info={'number': 'TRK1'},
        notify_customer=False,
    )
    shop.create_fulfillment(order_id=6)
    explicit, discover, discovered = transport.requests
    assert explicit.url == f'{ADMIN}/fulfillments.json'
    assert explicit.json_body == {
        'fulfillment': {
            'line_items_by_fulfillment_order': [{'fulfillment_order_id': 30}],
            'tracking_info': {'number': 'TRK1'},
            'notify_customer': False,
        }
    }
    assert discover.url == f'{ADMIN}/orders/6/fulfillment_orders.json'
    assert discovered.json_body == {
        'fulfillment': {
            'line_items_by_fulfillment_order': [
                {'fulfillment_order_id': 31},
                {'fulfillment_order_id': 32},
            ]
        }
    }


def test_fulfillment_requires_open_fulfillment_orders() -> None:
    shop, transport = _shop()
    transport.enqueue(json_response({'fulfillment_orders': [{'status': 'no-id'}]}))
    transport.enqueue(json_response({}))
    with pytest.raises(ValueError, match='order 6 has no open fulfillment orders'):
        shop.create_fulfillment(order_id=6)
    with pytest.raises(ValueError, match='order 7 has no open fulfillment orders'):
        shop.create_fulfillment(order_id=7)
    with pytest.raises(ValueError, match='order_id is required'):
        shop.create_fulfillment(order_id='')
    assert len(transport.requests) == 2
