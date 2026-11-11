# pyright: strict
"""Characterization tests for the Chargebee connector (U06 child B)."""

from __future__ import annotations

import base64
from typing import Any
from urllib.parse import parse_qsl

import pytest

from maivn_tools.connectors.chargebee import ChargebeeToolSet
from maivn_tools.testing import MockTransport, json_response
from maivn_tools.testing.transport import RecordedRequest

BASE = 'https://acme.chargebee.com/api/v2'


def _form(request: RecordedRequest) -> dict[str, str]:
    """Return a POST's form-encoded body (U06-D8: the fields left the URL)."""
    assert request.params == {}
    assert request.headers['Content-Type'] == 'application/x-www-form-urlencoded'
    return dict(parse_qsl((request.data or b'').decode(), keep_blank_values=True))


def _cb(*bodies: Any) -> tuple[ChargebeeToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return ChargebeeToolSet(site='acme', api_key='cb-fake', transport=transport), transport


def test_constructor_basic_auth_and_validation() -> None:
    cb, transport = _cb({'list': []})
    cb.list_plans()
    request = transport.requests[0]
    assert request.url == f'{BASE}/item_prices'
    expected = base64.b64encode(b'cb-fake:').decode()
    assert request.headers['Authorization'] == f'Basic {expected}'
    assert cb.client.auth is not None
    with pytest.raises(ValueError, match='site and api_key are required'):
        ChargebeeToolSet(site='', api_key='k')
    with pytest.raises(ValueError, match='site and api_key are required'):
        ChargebeeToolSet(site='s', api_key='')


# MARK: - Customers


def test_list_customers_summaries() -> None:
    cb, transport = _cb(
        {
            'list': [
                {
                    'customer': {
                        'id': 'cus_1',
                        'first_name': 'Ann',
                        'last_name': 'Lee',
                        'company': 'Acme',
                        'email': 'ann@example.test',
                        'phone': '+1',
                        'card_status': 'valid',
                        'auto_collection': 'on',
                        'preferred_currency_code': 'usd',
                    }
                },
                {'customer': 'junk'},
                'junk',
                {'customer': {'id': 'cus_4', 'company': 'OnlyCo'}},
            ],
            'next_offset': '["x"]',
        },
        {'list': []},
        ['not-a-dict'],
    )
    result = cb.list_customers(
        limit=5, offset='["o"]', first_name='Ann', email='ann@example.test', include_ids=True
    )
    request = transport.requests[0]
    assert request.url == f'{BASE}/customers'
    assert request.params == {
        'limit': 5,
        'offset': '["o"]',
        'first_name[is]': 'Ann',
        'email[is]': 'ann@example.test',
    }
    assert result['next_offset'] == '["x"]'
    assert result['customers'][0] == {
        'customer_ref': 'customer_1',
        'name': 'Ann Lee',
        'company': 'Acme',
        'email': 'ann@example.test',
        'phone': '+1',
        'status': 'valid',
        'auto_collection': 'on',
        'currency': 'USD',
        'customer_id': 'cus_1',
    }
    assert [c['customer_ref'] for c in result['customers']] == [
        'customer_1',
        'customer_3',
        'customer_4',
    ]
    assert result['customers'][1]['name'] == ''
    assert result['customers'][2]['name'] == 'OnlyCo'
    plain = cb.list_customers()
    assert transport.requests[1].params == {'limit': 10}
    assert plain == {'customers': [], 'next_offset': None}
    assert cb.list_customers() == {'customers': [], 'next_offset': None}
    for bad in (0, 101):
        with pytest.raises(ValueError, match='limit must be between 1 and 100'):
            cb.list_customers(limit=bad)


def test_customer_summaries_hide_ids_by_default() -> None:
    cb, _ = _cb({'list': [{'customer': {'id': 'cus_1'}}]})
    assert 'customer_id' not in cb.list_customers()['customers'][0]


def test_get_and_create_customer() -> None:
    cb, transport = _cb({'customer': {}}, {'customer': {}})
    cb.get_customer('cus_1')
    cb.create_customer({'first_name': 'Ann', 'email': 'ann@example.test'})
    get, create = transport.requests
    assert get.url == f'{BASE}/customers/cus_1'
    assert (create.method, create.url) == ('POST', f'{BASE}/customers')
    assert _form(create) == {'first_name': 'Ann', 'email': 'ann@example.test'}
    with pytest.raises(ValueError, match='customer_id must be a non-empty string'):
        cb.get_customer('')
    with pytest.raises(ValueError, match='params must be non-empty'):
        cb.create_customer({})


# MARK: - Subscriptions


def test_list_subscriptions_summaries() -> None:
    cb, transport = _cb(
        {
            'list': [
                {
                    'subscription': {
                        'id': 'sub_1',
                        'customer_id': 'cus_1',
                        'status': 'active',
                        'currency_code': 'usd',
                        'subscription_items': [
                            {'item_price_id': 'plan-monthly', 'quantity': 3},
                            {'item_price_id': 'addon', 'quantity': 1},
                            {'item_price_id': ''},
                            'junk',
                        ],
                        'due_invoices_count': 1,
                        'total_dues': 2500,
                        'current_term_start': 1,
                        'current_term_end': 2,
                        'cancelled_at': 9,
                    }
                },
                {'subscription': 'junk'},
                'junk',
                {
                    'subscription': {
                        'id': 'sub_4',
                        'subscription_items': 'bad',
                        'cancel_at_term_end': True,
                    }
                },
                {'subscription': {'id': 'sub_5'}},
            ],
            'next_offset': 'n',
        },
        {'list': []},
    )
    result = cb.list_subscriptions(limit=7, status='active', customer_id='cus_1', include_ids=True)
    request = transport.requests[0]
    assert request.url == f'{BASE}/subscriptions'
    assert request.params == {'limit': 7, 'status[is]': 'active', 'customer_id[is]': 'cus_1'}
    first, blank, fourth, fifth = result['subscriptions']
    assert blank['subscription_ref'] == 'subscription_3'
    assert blank['status'] == ''
    assert first == {
        'subscription_ref': 'subscription_1',
        'status': 'active',
        'currency': 'USD',
        'items': 'plan-monthly x3; addon',
        'due_invoices_count': 1,
        'total_dues': '25.00 USD',
        'current_term_start': 1,
        'current_term_end': 2,
        'cancel_at_term_end': True,
        'subscription_id': 'sub_1',
        'customer_id': 'cus_1',
    }
    assert fourth['subscription_ref'] == 'subscription_4'
    assert fourth['items'] == ''
    assert fourth['cancel_at_term_end'] is True
    assert fifth['cancel_at_term_end'] is False
    assert fifth['total_dues'] == ''
    assert result['next_offset'] == 'n'
    plain = cb.list_subscriptions()
    assert transport.requests[1].params == {'limit': 10}
    assert plain['subscriptions'] == []
    for bad in (0, 101):
        with pytest.raises(ValueError, match='limit must be between 1 and 100'):
            cb.list_subscriptions(limit=bad)


def test_subscription_summaries_hide_ids_by_default() -> None:
    cb, _ = _cb({'list': [{'subscription': {'id': 'sub_1'}}]})
    summary = cb.list_subscriptions()['subscriptions'][0]
    assert 'subscription_id' not in summary
    assert 'customer_id' not in summary


def test_create_and_cancel_subscription() -> None:
    cb, transport = _cb({'subscription': {}}, {'subscription': {}}, {'subscription': {}})
    cb.create_subscription_for_customer(
        'cus_1', params={'subscription_items[item_price_id][0]': 'plan-monthly'}
    )
    cb.cancel_subscription({'subscription_id': 'sub_1'}, end_of_term=True)
    cb.cancel_subscription('sub_2')
    create, cancel, cancel_now = transport.requests
    assert (create.method, create.url) == (
        'POST',
        f'{BASE}/customers/cus_1/subscription_for_items',
    )
    assert _form(create) == {'subscription_items[item_price_id][0]': 'plan-monthly'}
    assert (cancel.method, cancel.url, _form(cancel)) == (
        'POST',
        f'{BASE}/subscriptions/sub_1/cancel_for_items',
        {'end_of_term': 'true'},
    )
    assert _form(cancel_now) == {'end_of_term': 'false'}
    with pytest.raises(ValueError, match='customer_id and params must be non-empty'):
        cb.create_subscription_for_customer('', params={'a': 'b'})
    with pytest.raises(ValueError, match='customer_id and params must be non-empty'):
        cb.create_subscription_for_customer('cus_1', params={})


_ID_CASES: list[tuple[Any, str]] = [
    ('sub_1', 'sub_1'),
    ({'subscription_id': 'sub_2'}, 'sub_2'),
    ({'id': 'sub_3'}, 'sub_3'),
    ({'subscription_id': '', 'id': 'sub_4'}, 'sub_4'),
    ({'wrapper': {'id': 'sub_5'}}, 'sub_5'),
    ({'bad': {'x': 1}, 'good': [{'id': 'sub_6'}]}, 'sub_6'),
    ([{'x': 1}, 'sub_7'], 'sub_7'),
    (({'id': 'sub_8'},), 'sub_8'),
]


@pytest.mark.parametrize(('candidate', 'expected'), _ID_CASES)
def test_id_resolution(candidate: Any, expected: str) -> None:
    cb, transport = _cb({})
    cb.cancel_subscription(candidate)
    assert transport.requests[0].url == f'{BASE}/subscriptions/{expected}/cancel_for_items'


_BAD_IDS: list[Any] = ['', {}, {'id': 5}, {'a': 1}, [], ['', {}], 7, None]


@pytest.mark.parametrize('candidate', _BAD_IDS)
def test_id_resolution_failures_make_no_request(candidate: Any) -> None:
    cb, transport = _cb()
    with pytest.raises(ValueError, match='could not resolve a Chargebee ID'):
        cb.cancel_subscription(candidate)
    assert transport.requests == []


# MARK: - Invoices and plans


def test_list_invoices_summaries() -> None:
    cb, transport = _cb(
        {
            'list': [
                {
                    'invoice': {
                        'id': 'inv_1',
                        'customer_id': 'cus_1',
                        'status': 'paid',
                        'currency_code': 'eur',
                        'total': 1000,
                        'amount_due': 0,
                        'amount_paid': 1000,
                        'date': 1,
                        'due_date': 2,
                    }
                },
                {'invoice': 'junk'},
                'junk',
                {'invoice': {'id': 'inv_4'}},
            ],
            'next_offset': 'n',
        },
        {'list': []},
    )
    result = cb.list_invoices(limit=4, status='paid', customer_id='cus_1', include_ids=True)
    request = transport.requests[0]
    assert request.url == f'{BASE}/invoices'
    assert request.params == {'limit': 4, 'status[is]': 'paid', 'customer_id[is]': 'cus_1'}
    first, blank, fourth = result['invoices']
    assert blank['invoice_ref'] == 'invoice_3'
    assert blank['status'] == ''
    assert first == {
        'invoice_ref': 'invoice_1',
        'status': 'paid',
        'total': '10.00 EUR',
        'amount_due': '0.00 EUR',
        'amount_paid': '10.00 EUR',
        'currency': 'EUR',
        'date': 1,
        'due_date': 2,
        'invoice_id': 'inv_1',
        'customer_id': 'cus_1',
    }
    assert fourth['invoice_ref'] == 'invoice_4'
    assert fourth['total'] == ''
    assert result['next_offset'] == 'n'
    plain = cb.list_invoices()
    assert transport.requests[1].params == {'limit': 10}
    assert plain['invoices'] == []
    for bad in (0, 101):
        with pytest.raises(ValueError, match='limit must be between 1 and 100'):
            cb.list_invoices(limit=bad)


def test_invoice_summaries_hide_ids_by_default() -> None:
    cb, _ = _cb({'list': [{'invoice': {'id': 'inv_1'}}]})
    summary = cb.list_invoices()['invoices'][0]
    assert 'invoice_id' not in summary
    assert 'customer_id' not in summary


def test_amount_formatting_ignores_non_numeric_values() -> None:
    cb, _ = _cb(
        {
            'list': [
                {
                    'invoice': {
                        'currency_code': 'usd',
                        'total': 'abc',
                        'amount_due': [],
                        'amount_paid': '250',
                    }
                }
            ]
        }
    )
    invoice = cb.list_invoices()['invoices'][0]
    assert invoice['total'] == ''
    assert invoice['amount_due'] == ''
    assert invoice['amount_paid'] == '2.50 USD'


def test_list_plans() -> None:
    cb, transport = _cb({'list': []})
    cb.list_plans(limit=3)
    assert transport.requests[0].params == {'limit': 3}
    for bad in (0, 101):
        with pytest.raises(ValueError, match='limit must be between 1 and 100'):
            cb.list_plans(limit=bad)
