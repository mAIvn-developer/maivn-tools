# pyright: strict
"""Characterization tests for the WooCommerce connector."""

from __future__ import annotations

import base64
from typing import Any

import pytest

from maivn_tools.connectors.woocommerce import WooCommerceToolSet
from maivn_tools.testing import MockTransport, json_response

_SITE = 'https://shop.example.test'


def _woo(*bodies: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    tool = WooCommerceToolSet(
        site_url=_SITE + '/', consumer_key='ck_fake', consumer_secret='cs_fake', transport=transport
    )
    return tool, transport


def _vals(*values: Any) -> list[Any]:
    return list(values)


def test_constructor_and_basic_auth() -> None:
    bad_args: list[dict[str, Any]] = [
        {'site_url': '', 'consumer_key': 'k', 'consumer_secret': 's'},
        {'site_url': _SITE, 'consumer_key': '', 'consumer_secret': 's'},
        {'site_url': _SITE, 'consumer_key': 'k', 'consumer_secret': ''},
    ]
    for kwargs in bad_args:
        with pytest.raises(
            ValueError, match='site_url, consumer_key, and consumer_secret are required'
        ):
            WooCommerceToolSet(**kwargs)
    tool, transport = _woo([])
    tool.list_products()
    request = transport.requests[0]
    assert request.url == f'{_SITE}/wp-json/wc/v3/products'
    auth = request.headers['Authorization'].removeprefix('Basic ')
    assert base64.b64decode(auth).decode() == 'ck_fake:cs_fake'
    assert tool.client is tool.client


_PRODUCT = {
    'id': 7,
    'name': 'Mug',
    'sku': 'MUG-1',
    'price': '9.99',
    'status': 'publish',
    'stock_status': 'instock',
    'stock_quantity': 12,
}
_ORDER = {
    'id': 100,
    'number': '100-A',
    'billing': {'first_name': 'Ada', 'last_name': 'Lovelace', 'email': 'ada@example.test'},
    'total': '19.98',
    'currency': 'USD',
    'status': 'processing',
    'date_created': 't',
}
_CUSTOMER = {
    'id': 3,
    'first_name': 'Ada',
    'last_name': 'Lovelace',
    'email': 'ada@example.test',
    'username': 'ada',
    'role': 'customer',
}


def test_list_products_params_summary_and_shapes() -> None:
    tool, transport = _woo(
        [_PRODUCT, 'junk', {}],
        [_PRODUCT],
        {'products': [_PRODUCT]},
        {'products': None},
        {'raw': True},
    )
    result = tool.list_products(
        per_page=5, page=2, search='mug', status='publish', include_ids=True
    )
    request = transport.requests[0]
    assert request.params == {'per_page': 5, 'page': 2, 'search': 'mug', 'status': 'publish'}
    assert result['count'] == 2
    assert result['products'][0] == {
        'product_ref': 'product_1',
        'name': 'Mug',
        'sku': 'MUG-1',
        'price': '9.99',
        'status': 'publish',
        'stock_status': 'instock',
        'stock_quantity': 12,
        'product_id': 7,
    }
    assert result['products'][1]['name'] == ''
    plain = tool.list_products()
    assert transport.requests[1].params == {'per_page': 25, 'page': 1}
    assert 'product_id' not in plain['products'][0]
    assert tool.list_products()['count'] == 1
    assert tool.list_products()['count'] == 0
    assert tool.list_products(include_raw=True) == {'raw': True}


def test_list_orders_params_summary_and_shapes() -> None:
    no_billing = {'id': 101, 'billing': 'odd'}
    email_only = {'id': 102, 'billing': {'email': 'x@example.test'}}
    tool, transport = _woo(
        [_ORDER, 'junk', no_billing, email_only],
        {'orders': [_ORDER]},
        {'orders': None},
        {'raw': True},
    )
    result = tool.list_orders(per_page=5, page=2, status='processing', customer=3, include_ids=True)
    assert transport.requests[0].url == f'{_SITE}/wp-json/wc/v3/orders'
    assert transport.requests[0].params == {
        'per_page': 5,
        'page': 2,
        'status': 'processing',
        'customer': 3,
    }
    assert result['orders'][0] == {
        'order_ref': 'order_1',
        'order_number': '100-A',
        'customer_name': 'Ada Lovelace',
        'customer_email': 'ada@example.test',
        'total': '19.98',
        'currency': 'USD',
        'status': 'processing',
        'date_created': 't',
        'order_id': 100,
    }
    assert result['orders'][1]['order_number'] == 101
    assert result['orders'][1]['customer_name'] == ''
    assert result['orders'][2]['customer_name'] == 'x@example.test'
    assert result['orders'][2]['customer_email'] == 'x@example.test'
    assert tool.list_orders()['count'] == 1
    assert transport.requests[1].params == {'per_page': 25, 'page': 1}
    assert tool.list_orders()['count'] == 0
    assert tool.list_orders(include_raw=True) == {'raw': True}


def test_list_customers_params_summary_and_shapes() -> None:
    tool, transport = _woo(
        [_CUSTOMER, 'junk', {'id': 4, 'email': 'only@example.test'}],
        {'customers': [_CUSTOMER]},
        {'customers': None},
        {'raw': True},
    )
    result = tool.list_customers(per_page=5, page=2, search='ada', include_ids=True)
    assert transport.requests[0].url == f'{_SITE}/wp-json/wc/v3/customers'
    assert transport.requests[0].params == {'per_page': 5, 'page': 2, 'search': 'ada'}
    assert result['customers'][0] == {
        'customer_ref': 'customer_1',
        'name': 'Ada Lovelace',
        'email': 'ada@example.test',
        'username': 'ada',
        'role': 'customer',
        'customer_id': 3,
    }
    assert result['customers'][1]['name'] == 'only@example.test'
    assert tool.list_customers()['count'] == 1
    assert transport.requests[1].params == {'per_page': 25, 'page': 1}
    assert tool.list_customers()['count'] == 0
    assert tool.list_customers(include_raw=True) == {'raw': True}


@pytest.mark.parametrize('method', ['list_products', 'list_orders', 'list_customers'])
def test_per_page_boundaries(method: str) -> None:
    tool, transport = _woo([], [])
    for bad in (0, 101):
        with pytest.raises(ValueError, match='per_page must be between 1 and 100'):
            getattr(tool, method)(per_page=bad)
    assert transport.requests == []
    getattr(tool, method)(per_page=1)
    getattr(tool, method)(per_page=100)
    assert [r.params['per_page'] for r in transport.requests] == [1, 100]


def test_write_requests() -> None:
    tool, transport = _woo(*[{'id': 1}] * 9)
    tool.get_product(7)
    tool.get_product('8')
    tool.create_product({'name': 'Mug'})
    tool.update_product(7, {'price': '10'})
    tool.update_product({'product_id': 8, 'id': 99}, {'price': '11'})
    tool.update_product({'id': '9'}, {'price': '12'})
    tool.create_order({'line_items': []})
    tool.update_order({'order_id': 100}, {'status': 'completed'})
    tool.create_coupon({'code': 'SAVE10'})
    got = [(r.method, r.url.removeprefix(_SITE), r.json_body) for r in transport.requests]
    assert got == [
        ('GET', '/wp-json/wc/v3/products/7', None),
        ('GET', '/wp-json/wc/v3/products/8', None),
        ('POST', '/wp-json/wc/v3/products', {'name': 'Mug'}),
        ('PUT', '/wp-json/wc/v3/products/7', {'price': '10'}),
        ('PUT', '/wp-json/wc/v3/products/8', {'price': '11'}),
        ('PUT', '/wp-json/wc/v3/products/9', {'price': '12'}),
        ('POST', '/wp-json/wc/v3/orders', {'line_items': []}),
        ('PUT', '/wp-json/wc/v3/orders/100', {'status': 'completed'}),
        ('POST', '/wp-json/wc/v3/coupons', {'code': 'SAVE10'}),
    ]


def test_delete_product_force_flag_and_reports() -> None:
    tool, transport = _woo({}, {}, {})
    tool.delete_product(7)
    tool.delete_product({'product_id': 8}, force=True)
    tool.list_reports()
    assert [(r.method, r.url.removeprefix(_SITE), r.params) for r in transport.requests] == [
        ('DELETE', '/wp-json/wc/v3/products/7', {'force': 'false'}),
        ('DELETE', '/wp-json/wc/v3/products/8', {'force': 'true'}),
        ('GET', '/wp-json/wc/v3/reports', {}),
    ]


def test_validation_errors() -> None:
    tool, transport = _woo()
    calls = [
        (lambda: tool.get_product(0), 'product_id is required'),
        (lambda: tool.get_product(''), 'product_id is required'),
        (lambda: tool.create_product({}), 'product must be non-empty'),
        (lambda: tool.update_product(7, {}), 'fields must be non-empty'),
        (lambda: tool.create_order({}), 'order must be non-empty'),
        (lambda: tool.update_order(7, {}), 'fields must be non-empty'),
        (lambda: tool.create_coupon({}), 'coupon must be non-empty'),
    ]
    for call, match in calls:
        with pytest.raises(ValueError, match=match):
            call()
    for bad in _vals(None, '', 0, {}, {'id': 0}, {'x': 1}, [], 1.5):
        with pytest.raises(ValueError, match='is required'):
            tool.delete_product(bad)
        with pytest.raises(ValueError, match='product_id is required'):
            tool.update_product(bad, {'a': 1})
        with pytest.raises(ValueError, match='order_id is required'):
            tool.update_order(bad, {'a': 1})
    with pytest.raises(ValueError, match=r'product_id is required \(got: NoneType\)'):
        tool.update_product(None, {'a': 1})
    assert transport.requests == []
