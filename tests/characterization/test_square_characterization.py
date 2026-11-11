# pyright: strict
"""Characterization tests for the Square connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.square import SquareToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://connect.squareup.com/v2'


def _sq(*bodies: Any) -> tuple[SquareToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return SquareToolSet(access_token='sq-fake', transport=transport), transport


def test_constructor_headers_and_validation() -> None:
    sq, transport = _sq({'locations': []})
    sq.list_locations()
    request = transport.requests[0]
    assert request.url == f'{BASE}/locations'
    assert request.headers['Authorization'] == 'Bearer sq-fake'
    assert request.headers['Square-Version'] == '2026-01-22'
    assert request.headers['Content-Type'] == 'application/json'
    assert sq.client.auth is not None
    with pytest.raises(ValueError, match='access_token is required'):
        SquareToolSet(access_token='')
    transport = MockTransport()
    transport.enqueue(json_response({}))
    SquareToolSet(
        access_token='t',
        square_version='2020-01-01',
        base_url='https://connect.squareupsandbox.com/',
        transport=transport,
    ).list_locations()
    assert transport.requests[0].url == 'https://connect.squareupsandbox.com/v2/locations'
    assert transport.requests[0].headers['Square-Version'] == '2020-01-01'


# MARK: - Customers


def test_list_customers_summaries() -> None:
    sq, transport = _sq(
        {
            'customers': [
                {
                    'id': 'C1',
                    'given_name': 'Ann',
                    'family_name': 'Lee',
                    'company_name': 'Acme',
                    'email_address': 'ann@example.test',
                    'phone_number': '+15550100',
                    'reference_id': 'ref',
                    'created_at': 'c',
                },
                'junk',
                {'id': 'C3', 'company_name': 'OnlyCo'},
            ],
            'cursor': 'next',
        },
        {'customers': []},
        ['not-a-dict'],
    )
    result = sq.list_customers(
        cursor='cur', limit=5, sort_field='CREATED_AT', sort_order='DESC', include_ids=True
    )
    request = transport.requests[0]
    assert request.url == f'{BASE}/customers'
    assert request.params == {
        'limit': 5,
        'cursor': 'cur',
        'sort_field': 'CREATED_AT',
        'sort_order': 'DESC',
    }
    assert result['cursor'] == 'next'
    assert result['customers'][0] == {
        'customer_ref': 'customer_1',
        'name': 'Ann Lee',
        'company': 'Acme',
        'email': 'ann@example.test',
        'phone': '+15550100',
        'reference_id': 'ref',
        'created_at': 'c',
        'customer_id': 'C1',
    }
    assert result['customers'][1]['customer_ref'] == 'customer_3'
    assert result['customers'][1]['name'] == 'OnlyCo'
    plain = sq.list_customers()
    assert transport.requests[1].params == {'limit': 25}
    assert plain == {'customers': [], 'cursor': None}
    assert sq.list_customers() == {'customers': [], 'cursor': None}
    for bad in (0, 101):
        with pytest.raises(ValueError, match='limit must be between 1 and 100'):
            sq.list_customers(limit=bad)


def test_customer_crud() -> None:
    sq, transport = _sq({}, {}, {}, {})
    sq.get_customer('C1')
    sq.create_customer({'given_name': 'Ann'})
    sq.update_customer({'customer_id': 'C1'}, {'given_name': 'Anna'})
    assert sq.delete_customer({'customer': {'id': 'C1'}}) == {}
    get, create, update, delete = transport.requests
    assert get.url == f'{BASE}/customers/C1'
    assert (create.method, create.url, create.json_body) == (
        'POST',
        f'{BASE}/customers',
        {'given_name': 'Ann'},
    )
    assert (update.method, update.url, update.json_body) == (
        'PUT',
        f'{BASE}/customers/C1',
        {'given_name': 'Anna'},
    )
    assert (delete.method, delete.url) == ('DELETE', f'{BASE}/customers/C1')
    with pytest.raises(ValueError, match='customer_id must be a non-empty string'):
        sq.get_customer('')
    with pytest.raises(ValueError, match='fields must be non-empty'):
        sq.create_customer({})
    with pytest.raises(ValueError, match='fields must be non-empty'):
        sq.update_customer('C1', {})


_ID_CASES: list[tuple[Any, str]] = [
    ('C1', 'C1'),
    ({'customer_id': 'C2'}, 'C2'),
    ({'id': 'C3'}, 'C3'),
    ({'customer_id': '', 'id': 'C4'}, 'C4'),
    ({'wrapper': {'id': 'C5'}}, 'C5'),
    ({'bad': {'x': 1}, 'good': {'id': 'C9'}}, 'C9'),
    ({'bad': 1, 'list': [{'id': 'C6'}]}, 'C6'),
    ([{'x': 1}, 'C7'], 'C7'),
    (({'id': 'C8'},), 'C8'),
]


@pytest.mark.parametrize(('candidate', 'expected'), _ID_CASES)
def test_id_resolution(candidate: Any, expected: str) -> None:
    sq, transport = _sq({})
    sq.delete_customer(candidate)
    assert transport.requests[0].url == f'{BASE}/customers/{expected}'


_BAD_IDS: list[Any] = ['', {}, {'id': 5}, {'a': 1}, [], ['', {}], 7, None]


@pytest.mark.parametrize('candidate', _BAD_IDS)
def test_id_resolution_failures_make_no_request(candidate: Any) -> None:
    sq, transport = _sq()
    with pytest.raises(ValueError, match='could not resolve a Square ID'):
        sq.delete_customer(candidate)
    assert transport.requests == []


# MARK: - Orders and payments


def test_orders() -> None:
    sq, transport = _sq({}, {}, {}, {})
    sq.search_orders({'location_ids': ['L1']})
    sq.get_order('O1')
    sq.create_order(location_id='L1', order={'line_items': []}, idempotency_key='idem-1')
    sq.create_order(location_id='L1', order={'reference_id': 'r'})
    search, get, create, bare = transport.requests
    assert (search.method, search.url, search.json_body) == (
        'POST',
        f'{BASE}/orders/search',
        {'location_ids': ['L1']},
    )
    assert get.url == f'{BASE}/orders/O1'
    assert (create.method, create.url) == ('POST', f'{BASE}/orders')
    assert create.json_body == {
        'order': {'line_items': [], 'location_id': 'L1'},
        'idempotency_key': 'idem-1',
    }
    assert bare.json_body == {'order': {'reference_id': 'r', 'location_id': 'L1'}}
    with pytest.raises(ValueError, match='query must be non-empty'):
        sq.search_orders({})
    with pytest.raises(ValueError, match='order_id must be a non-empty string'):
        sq.get_order('')
    with pytest.raises(ValueError, match='location_id and order must be non-empty'):
        sq.create_order(location_id='', order={'a': 1})
    with pytest.raises(ValueError, match='location_id and order must be non-empty'):
        sq.create_order(location_id='L1', order={})


def test_create_order_does_not_let_the_order_override_the_location() -> None:
    sq, transport = _sq({})
    sq.create_order(location_id='L1', order={'location_id': 'OTHER'})
    assert transport.requests[0].json_body['order']['location_id'] == 'L1'


def test_list_payments_summaries_and_money_formatting() -> None:
    sq, transport = _sq(
        {
            'payments': [
                {
                    'id': 'P1',
                    'order_id': 'O1',
                    'customer_id': 'C1',
                    'amount_money': {'amount': 1250, 'currency': 'USD'},
                    'tip_money': {'amount': 'bad', 'currency': 'USD'},
                    'status': 'COMPLETED',
                    'source_type': 'CARD',
                    'note': 'n',
                    'receipt_url': 'https://r.example.test',
                    'created_at': 'c',
                },
                'junk',
                {'id': 'P3', 'amount_money': {'currency': 'USD'}, 'tip_money': 'bad'},
                {'id': 'P4', 'amount_money': {'amount': 5}},
            ],
            'cursor': 'next',
        },
        {'payments': []},
        'oops',
    )
    result = sq.list_payments(
        begin_time='b', end_time='e', location_id='L1', cursor='cur', limit=5, include_ids=True
    )
    request = transport.requests[0]
    assert request.url == f'{BASE}/payments'
    assert request.params == {
        'limit': 5,
        'begin_time': 'b',
        'end_time': 'e',
        'location_id': 'L1',
        'cursor': 'cur',
    }
    assert result['cursor'] == 'next'
    first, second, third = result['payments']
    assert first == {
        'payment_ref': 'payment_1',
        'amount': '12.50 USD',
        'tip': '',
        'status': 'COMPLETED',
        'source_type': 'CARD',
        'note': 'n',
        'receipt_url': 'https://r.example.test',
        'created_at': 'c',
        'payment_id': 'P1',
        'order_id': 'O1',
        'customer_id': 'C1',
    }
    assert second['payment_ref'] == 'payment_3'
    assert second['amount'] == ''
    assert second['tip'] == ''
    assert third['amount'] == '0.05'
    plain = sq.list_payments()
    assert transport.requests[1].params == {'limit': 25}
    assert plain == {'payments': [], 'cursor': None}
    assert sq.list_payments() == {'payments': [], 'cursor': None}
    for bad in (0, 101):
        with pytest.raises(ValueError, match='limit must be between 1 and 100'):
            sq.list_payments(limit=bad)


def test_create_payment_and_refund() -> None:
    sq, transport = _sq({}, {}, {}, {})
    money = {'amount': 100, 'currency': 'USD'}
    sq.create_payment(
        source_id='cnon:card',
        amount_money=money,
        idempotency_key='k1',
        order_id='O1',
        customer_id='C1',
        autocomplete=False,
        note='n',
    )
    sq.create_payment(source_id='cnon:card', amount_money=money, idempotency_key='k2')
    sq.refund_payment(
        idempotency_key='k3', amount_money=money, payment_id={'payment_id': 'P1'}, reason='dup'
    )
    sq.refund_payment(idempotency_key='k4', amount_money=money, payment_id='P2')
    pay, pay_bare, refund, refund_bare = transport.requests
    assert (pay.method, pay.url) == ('POST', f'{BASE}/payments')
    assert pay.json_body == {
        'source_id': 'cnon:card',
        'amount_money': money,
        'idempotency_key': 'k1',
        'order_id': 'O1',
        'customer_id': 'C1',
        'autocomplete': False,
        'note': 'n',
    }
    assert pay_bare.json_body == {
        'source_id': 'cnon:card',
        'amount_money': money,
        'idempotency_key': 'k2',
    }
    assert (refund.method, refund.url) == ('POST', f'{BASE}/refunds')
    assert refund.json_body == {
        'idempotency_key': 'k3',
        'amount_money': money,
        'payment_id': 'P1',
        'reason': 'dup',
    }
    assert 'reason' not in refund_bare.json_body
    with pytest.raises(ValueError, match='source_id, amount_money, and idempotency_key'):
        sq.create_payment(source_id='', amount_money=money, idempotency_key='k')
    with pytest.raises(ValueError, match='source_id, amount_money, and idempotency_key'):
        sq.create_payment(source_id='s', amount_money={}, idempotency_key='k')
    with pytest.raises(ValueError, match='source_id, amount_money, and idempotency_key'):
        sq.create_payment(source_id='s', amount_money=money, idempotency_key='')
    with pytest.raises(ValueError, match='idempotency_key must be non-empty'):
        sq.refund_payment(idempotency_key='', amount_money=money, payment_id='P')
    with pytest.raises(ValueError, match='amount_money must be non-empty'):
        sq.refund_payment(idempotency_key='k', amount_money={}, payment_id='P')
    with pytest.raises(ValueError, match='could not resolve a Square ID'):
        sq.refund_payment(idempotency_key='k', amount_money=money, payment_id='')


# MARK: - Catalog and inventory


def test_catalog_and_inventory() -> None:
    sq, transport = _sq({}, {}, {}, {})
    sq.search_catalog({'object_types': ['ITEM']})
    sq.upsert_catalog_object({'idempotency_key': 'k', 'object': {}})
    sq.list_inventory_counts(location_ids=['L1'], catalog_object_ids=['X'], cursor='c')
    sq.list_inventory_counts()
    search, upsert, counts, counts_bare = transport.requests
    assert (search.url, search.json_body) == (
        f'{BASE}/catalog/search',
        {'object_types': ['ITEM']},
    )
    assert upsert.url == f'{BASE}/catalog/object'
    assert counts.url == f'{BASE}/inventory/counts/batch-retrieve'
    assert counts.json_body == {
        'location_ids': ['L1'],
        'catalog_object_ids': ['X'],
        'cursor': 'c',
    }
    assert counts_bare.json_body == {}
    with pytest.raises(ValueError, match='query must be non-empty'):
        sq.search_catalog({})
    with pytest.raises(ValueError, match='payload must be non-empty'):
        sq.upsert_catalog_object({})
