# pyright: strict
"""Characterization of the BigCommerce tools: v2/v3 store paths, id coercion, summaries."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.bigcommerce import BigCommerceToolSet
from maivn_tools.testing import MockTransport, json_response

V3 = 'https://api.bigcommerce.com/stores/abc123/v3'
V2 = 'https://api.bigcommerce.com/stores/abc123/v2'


def _bc() -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return (
        BigCommerceToolSet(store_hash='abc123', access_token='bc-fake', transport=transport),
        transport,
    )


# MARK: - Construction


def test_constructor_header_auth_and_base_url() -> None:
    with pytest.raises(ValueError, match='store_hash and access_token are required'):
        BigCommerceToolSet(store_hash='', access_token='t')
    with pytest.raises(ValueError, match='store_hash and access_token are required'):
        BigCommerceToolSet(store_hash='s', access_token='')
    bc, transport = _bc()
    transport.enqueue(json_response({'data': []}))
    bc.list_products()
    assert transport.requests[0].url == f'{V3}/catalog/products'
    assert transport.requests[0].headers['X-Auth-Token'] == 'bc-fake'
    custom_transport = MockTransport()
    custom_transport.enqueue(json_response({'data': []}))
    BigCommerceToolSet(
        store_hash='s1',
        access_token='t',
        base_url='https://bc.example.test/',
        transport=custom_transport,
    ).list_customers()
    assert custom_transport.requests[0].url == 'https://bc.example.test/stores/s1/v3/customers'
    assert bc.client is bc.client


# MARK: - Products


def test_product_listing() -> None:
    bc, transport = _bc()
    body = {
        'data': [
            {
                'id': 1,
                'name': 'Mug',
                'sku': 'MUG-1',
                'price': 9.5,
                'is_visible': True,
                'inventory_level': 4,
            },
            'junk',
            {},
        ],
        'meta': {'pagination': {'total': 3}},
    }
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    result = bc.list_products(limit=5, page=2, sku='MUG-1', keyword='mug', include_ids=True)
    plain = bc.list_products()
    raw = bc.list_products(include_raw=True)
    first, second, _ = transport.requests
    assert first.params == {'limit': 5, 'page': 2, 'sku': 'MUG-1', 'keyword': 'mug'}
    assert second.params == {'limit': 25, 'page': 1}
    assert raw == body
    assert result['products'][0] == {
        'product_ref': 'product_1',
        'name': 'Mug',
        'sku': 'MUG-1',
        'price': 9.5,
        'is_visible': True,
        'inventory_level': 4,
        'product_id': 1,
    }
    assert result['products'][1]['product_ref'] == 'product_3'
    assert result['count'] == 2
    assert result['meta'] == {'pagination': {'total': 3}}
    assert 'product_id' not in plain['products'][0]
    for bad in (0, 251):
        with pytest.raises(ValueError, match='limit must be between 1 and 250'):
            bc.list_products(limit=bad)


def test_product_mutations_and_id_shapes() -> None:
    bc, transport = _bc()
    for _ in range(7):
        transport.enqueue(json_response({'data': {}}))
    bc.create_product({'name': 'New', 'price': 5})
    bc.update_product(11, {'price': 6})
    bc.update_product('12', {'price': 6})
    bc.update_product({'product_id': 13, 'id': 99}, {'price': 6})
    bc.update_product({'id': 14}, {'price': 6})
    bc.update_product({'product_id': '', 'id': 15}, {'price': 6})
    deleted = bc.delete_product({'id': 16})
    created, *updates, delete = transport.requests
    assert (created.method, created.url, created.json_body) == (
        'POST',
        f'{V3}/catalog/products',
        {'name': 'New', 'price': 5},
    )
    assert [r.url.rsplit('/', 1)[1] for r in updates] == ['11', '12', '13', '14', '15']
    assert all(r.method == 'PUT' for r in updates)
    assert updates[0].json_body == {'price': 6}
    assert (delete.method, delete.url) == ('DELETE', f'{V3}/catalog/products/16')
    assert deleted == {'id': 16, 'deleted': True}
    with pytest.raises(ValueError, match='product must be non-empty'):
        bc.create_product({})
    with pytest.raises(ValueError, match='fields must be non-empty'):
        bc.update_product(11, {})
    for bad in (None, '', 0):
        with pytest.raises(ValueError, match=r'^product_id is required$'):
            bc.delete_product(bad)


def test_resource_id_failures_name_the_received_type() -> None:
    bc, transport = _bc()
    bad_ids: list[Any] = [{}, {'id': ''}, [], 1.5]
    for bad in bad_ids:
        with pytest.raises(ValueError, match='product_id is required'):
            bc.update_product(bad, {'price': 1})
    with pytest.raises(ValueError, match=r'cart_id is required \(got: list\)'):
        bc.get_cart([])
    assert transport.requests == []


# MARK: - Orders, customers, carts


def test_order_listing() -> None:
    bc, transport = _bc()
    orders = [
        {
            'id': 100,
            'billing_address': {
                'first_name': 'Ann',
                'last_name': 'Lee',
                'email': 'ann@example.test',
            },
            'total_inc_tax': '12.00',
            'currency_code': 'USD',
            'status': 'Shipped',
        },
        'junk',
        {'id': 101, 'billing_address': {'email': 'only@example.test'}},
        {'id': 102},
    ]
    transport.enqueue(json_response(orders))
    transport.enqueue(json_response(orders))
    transport.enqueue(json_response({'data': orders}))
    transport.enqueue(json_response(orders))
    transport.enqueue(json_response({'id': 100}))
    result = bc.list_orders(limit=5, page=2, status_id=10, include_ids=True)
    plain = bc.list_orders()
    wrapped = bc.list_orders()
    raw = bc.list_orders(include_raw=True)
    bc.get_order(100)
    first, second, _, _, got = transport.requests
    assert first.url == f'{V2}/orders'
    assert first.params == {'limit': 5, 'page': 2, 'status_id': 10}
    assert second.params == {'limit': 25, 'page': 1}
    assert raw == orders
    assert result['orders'][0] == {
        'order_ref': 'order_1',
        'order_number': 100,
        'customer_name': 'Ann Lee',
        'customer_email': 'ann@example.test',
        'total_inc_tax': '12.00',
        'currency_code': 'USD',
        'status': 'Shipped',
        'date_created': '',
        'order_id': 100,
    }
    assert result['orders'][1]['customer_name'] == 'only@example.test'
    assert result['orders'][2]['customer_name'] == ''
    assert result['orders'][1]['order_ref'] == 'order_3'
    assert 'order_id' not in plain['orders'][0]
    assert wrapped['count'] == 3
    assert got.url == f'{V2}/orders/100'
    for bad in (0, 251):
        with pytest.raises(ValueError, match='limit must be between 1 and 250'):
            bc.list_orders(limit=bad)


def test_customers_and_carts() -> None:
    bc, transport = _bc()
    body = {
        'data': [
            {
                'id': 5,
                'first_name': 'Ann',
                'last_name': 'Lee',
                'email': 'a@example.test',
                'company': 'Acme',
            },
            'junk',
            {'email': 'only@example.test'},
        ]
    }
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response({'data': []}))
    transport.enqueue(json_response({'data': {}}))
    transport.enqueue(json_response({'data': {}}))
    result = bc.list_customers(limit=5, page=2, include_ids=True)
    plain = bc.list_customers()
    raw = bc.list_customers(include_raw=True)
    bc.create_customers([{'email': 'new@example.test', 'first_name': 'New'}])
    bc.get_cart('cart-1')
    bc.get_cart({'cart_id': 'cart-2'})
    first, second, _, create, cart, cart_dict = transport.requests
    assert first.url == f'{V3}/customers'
    assert first.params == {'limit': 5, 'page': 2}
    assert second.params == {'limit': 25, 'page': 1}
    assert raw == body
    assert result['customers'][0] == {
        'customer_ref': 'customer_1',
        'name': 'Ann Lee',
        'email': 'a@example.test',
        'company': 'Acme',
        'customer_id': 5,
    }
    assert result['customers'][1]['name'] == 'only@example.test'
    assert result['customers'][1]['customer_ref'] == 'customer_3'
    assert 'customer_id' not in plain['customers'][0]
    assert create.json_body == [{'email': 'new@example.test', 'first_name': 'New'}]
    assert cart.url == f'{V3}/carts/cart-1'
    assert cart_dict.url == f'{V3}/carts/cart-2'
    for bad in (0, 251):
        with pytest.raises(ValueError, match='limit must be between 1 and 250'):
            bc.list_customers(limit=bad)
    with pytest.raises(ValueError, match='customers must be non-empty'):
        bc.create_customers([])
