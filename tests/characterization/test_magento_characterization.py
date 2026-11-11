# pyright: strict
"""Characterization tests for the Magento connector."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.magento import MagentoToolSet
from maivn_tools.testing import MockTransport, json_response

_BASE = 'https://magento.example.test'


def _mg(*bodies: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return MagentoToolSet(
        base_url=_BASE + '/', access_token='mg-secret', transport=transport
    ), transport


def _vals(*values: Any) -> list[Any]:
    return list(values)


def test_constructor_and_headers() -> None:
    with pytest.raises(ValueError, match='base_url and access_token are required'):
        MagentoToolSet(base_url='', access_token='t')
    with pytest.raises(ValueError, match='base_url and access_token are required'):
        MagentoToolSet(base_url=_BASE, access_token='')
    tool, transport = _mg({'items': []})
    tool.list_products()
    request = transport.requests[0]
    assert request.url == f'{_BASE}/rest/V1/products'
    assert request.headers['Authorization'] == 'Bearer mg-secret'
    assert tool.client is tool.client


def test_list_products_search_criteria_and_summary() -> None:
    product = {
        'id': 5,
        'name': 'Mug',
        'sku': 'MUG-1',
        'price': 9.99,
        'status': 1,
        'type_id': 'simple',
    }
    tool, transport = _mg(
        {'items': [product, 'junk', {}], 'total_count': 3},
        {'items': [product]},
        {'raw': True},
        {'items': None},
    )
    result = tool.list_products(
        page_size=5,
        current_page=2,
        filters=[
            {'field': 'name', 'value': '%mug%', 'conditionType': 'like'},
            {'field': 'status', 'value': '1', 'condition_type': 'eq'},
        ],
        include_ids=True,
    )
    assert transport.requests[0].params == {
        'searchCriteria[pageSize]': 5,
        'searchCriteria[currentPage]': 2,
        'searchCriteria[filter_groups][0][filters][0][field]': 'name',
        'searchCriteria[filter_groups][0][filters][0][value]': '%mug%',
        'searchCriteria[filter_groups][0][filters][0][condition_type]': 'like',
        'searchCriteria[filter_groups][0][filters][1][field]': 'status',
        'searchCriteria[filter_groups][0][filters][1][value]': '1',
        'searchCriteria[filter_groups][0][filters][1][condition_type]': 'eq',
    }
    assert result['total_count'] == 3
    assert result['count'] == 2
    assert result['products'][0] == {
        'product_ref': 'product_1',
        'name': 'Mug',
        'sku': 'MUG-1',
        'price': 9.99,
        'status': 1,
        'type_id': 'simple',
        'product_id': 5,
    }
    assert result['products'][1]['name'] == ''
    plain = tool.list_products(filters=[])
    assert transport.requests[1].params == {
        'searchCriteria[pageSize]': 20,
        'searchCriteria[currentPage]': 1,
    }
    assert 'product_id' not in plain['products'][0]
    assert tool.list_products(include_raw=True) == {'raw': True}
    assert tool.list_products() == {'products': [], 'count': 0, 'total_count': None}


def test_list_orders_and_customers() -> None:
    order = {
        'entity_id': 11,
        'increment_id': '000000011',
        'customer_firstname': 'Ada',
        'customer_lastname': 'Lovelace',
        'customer_email': 'ada@example.test',
        'grand_total': 19.98,
        'order_currency_code': 'USD',
        'status': 'processing',
        'created_at': 't',
    }
    email_only = {'entity_id': 12, 'customer_email': 'x@example.test'}
    customer = {
        'id': 3,
        'firstname': 'Ada',
        'lastname': 'Lovelace',
        'email': 'ada@example.test',
        'group_id': 1,
    }
    tool, transport = _mg(
        {'items': [order, 'junk', email_only], 'total_count': 2},
        {'items': [order]},
        {'raw': 1},
        {},
        {'items': [customer, 'junk', {'email': 'only@example.test'}], 'total_count': 2},
        {'items': [customer]},
        {'raw': 2},
        {},
    )
    orders = tool.list_orders(page_size=5, current_page=2, include_ids=True)
    assert transport.requests[0].url == f'{_BASE}/rest/V1/orders'
    assert transport.requests[0].params == {
        'searchCriteria[pageSize]': 5,
        'searchCriteria[currentPage]': 2,
    }
    assert orders['orders'][0] == {
        'order_ref': 'order_1',
        'order_number': '000000011',
        'customer_name': 'Ada Lovelace',
        'customer_email': 'ada@example.test',
        'grand_total': 19.98,
        'currency': 'USD',
        'status': 'processing',
        'created_at': 't',
        'order_id': 11,
    }
    assert orders['orders'][1]['order_number'] == 12
    assert orders['orders'][1]['customer_name'] == 'x@example.test'
    assert orders['total_count'] == 2
    assert 'order_id' not in tool.list_orders()['orders'][0]
    assert tool.list_orders(include_raw=True) == {'raw': 1}
    assert tool.list_orders() == {'orders': [], 'count': 0, 'total_count': None}
    customers = tool.list_customers(include_ids=True)
    assert transport.requests[4].url == f'{_BASE}/rest/V1/customers/search'
    assert customers['customers'][0] == {
        'customer_ref': 'customer_1',
        'name': 'Ada Lovelace',
        'email': 'ada@example.test',
        'group_id': 1,
        'customer_id': 3,
    }
    assert customers['customers'][1]['name'] == 'only@example.test'
    assert 'customer_id' not in tool.list_customers()['customers'][0]
    assert tool.list_customers(include_raw=True) == {'raw': 2}
    assert tool.list_customers() == {'customers': [], 'count': 0, 'total_count': None}


def test_product_crud_quotes_skus() -> None:
    tool, transport = _mg(*[{'sku': 'x'}] * 6)
    tool.get_product('A/B 1')
    tool.upsert_product({'sku': 'A/B 1', 'price': 5})
    tool.delete_product('A/B 1')
    tool.delete_product({'sku': 'S1', 'product_sku': 'ignored'})
    tool.delete_product({'product_sku': 'S2'})
    tool.get_order(11)
    got = [(r.method, r.url.removeprefix(_BASE), r.json_body) for r in transport.requests]
    assert got == [
        ('GET', '/rest/V1/products/A%2FB%201', None),
        ('PUT', '/rest/V1/products/A%2FB%201', {'product': {'sku': 'A/B 1', 'price': 5}}),
        ('DELETE', '/rest/V1/products/A%2FB%201', None),
        ('DELETE', '/rest/V1/products/S1', None),
        ('DELETE', '/rest/V1/products/S2', None),
        ('GET', '/rest/V1/orders/11', None),
    ]


def test_hostile_sku_cannot_escape_the_path() -> None:
    tool, transport = _mg({})
    tool.get_product('x/../../customers/search?q=1')
    path = transport.requests[0].url.removeprefix(f'{_BASE}/rest/V1/products/')
    assert '/' not in path
    assert '?' not in path


def test_set_stock_item_resolves_item_id() -> None:
    tool, transport = _mg({'item_id': 77}, {'ok': True}, {'ok': True}, {})
    tool.set_stock_item(sku='A/B', qty=5)
    tool.set_stock_item(sku='A/B', qty=0, is_in_stock=False, item_id=9)
    lookup, put1, put2 = transport.requests[:3]
    assert (lookup.method, lookup.url.removeprefix(_BASE)) == ('GET', '/rest/V1/stockItems/A%2FB')
    assert (put1.method, put1.url.removeprefix(_BASE)) == (
        'PUT',
        '/rest/V1/products/A%2FB/stockItems/77',
    )
    assert put1.json_body == {'stockItem': {'qty': 5, 'is_in_stock': True}}
    assert put2.url.removeprefix(_BASE) == '/rest/V1/products/A%2FB/stockItems/9'
    assert put2.json_body == {'stockItem': {'qty': 0, 'is_in_stock': False}}
    with pytest.raises(ValueError, match="could not resolve stock item_id for sku 'A/B'"):
        tool.set_stock_item(sku='A/B', qty=1)
    assert len(transport.requests) == 4


def test_validation_errors() -> None:
    tool, transport = _mg()
    calls = [
        (lambda: tool.get_product(''), 'sku must be a non-empty string'),
        (lambda: tool.upsert_product({}), 'product must be non-empty'),
        (lambda: tool.upsert_product({'price': 1}), r'product\.sku is required'),
        (lambda: tool.set_stock_item(sku='', qty=1), 'sku must be a non-empty string'),
    ]
    for call, match in calls:
        with pytest.raises(ValueError, match=match):
            call()
    for bad in _vals('', None, 5, {}, {'sku': ''}, {'x': 1}, []):
        with pytest.raises(ValueError, match='sku is required'):
            tool.delete_product(bad)
    with pytest.raises(ValueError, match=r'sku is required \(got: NoneType\)'):
        tool.delete_product(None)
    assert transport.requests == []
