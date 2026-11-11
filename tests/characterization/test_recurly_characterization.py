# pyright: strict, reportPrivateUsage=false
"""Characterization of the Recurly tools: amounts, cursors, id coercion, listings."""

from __future__ import annotations

import base64
from typing import Any

import pytest

from maivn_tools.connectors.recurly import RecurlyToolSet
from maivn_tools.connectors.recurly.connector import _coerce_id, _extract_cursor
from maivn_tools.runtime._summaries import format_amount as _format_amount
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://v3.recurly.com'


def _rec() -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return RecurlyToolSet(api_key='rec-key-fake', transport=transport), transport


# MARK: - Helpers


def test_amount_formatting() -> None:
    assert _format_amount(None, 'usd') == ''
    assert _format_amount('abc', 'usd') == ''
    assert _format_amount(object(), 'usd') == ''
    assert _format_amount(12.5, 'usd') == '12.50 USD'
    assert _format_amount('3', None) == '3.00'
    assert _format_amount(0, 'eur') == '0.00 EUR'


def test_cursor_extraction() -> None:
    assert _extract_cursor(None) is None
    assert _extract_cursor('') is None
    assert _extract_cursor(5) is None
    assert _extract_cursor('/accounts?limit=20&cursor=abc123') == 'abc123'
    assert _extract_cursor('https://v3.recurly.com/accounts?limit=20') is None
    assert _extract_cursor('//example.test/accounts') is None
    assert _extract_cursor('opaque-token') == 'opaque-token'


def test_id_coercion_shapes() -> None:
    assert _coerce_id('abc') == 'abc'
    assert _coerce_id({'id': 'a', 'code': 'b'}, keys=('code', 'id')) == 'b'
    assert _coerce_id({'id': 'a'}) == 'a'
    assert _coerce_id({'wrapper': {'id': 'nested'}}) == 'nested'
    assert _coerce_id({'junk': 5, 'wrapper': [{'id': 'listed'}]}) == 'listed'
    assert _coerce_id([{'x': 1}, 'second']) == 'second'
    assert _coerce_id((' ',)) == ' '
    bad_ids: list[Any] = ['', {}, {'id': ''}, [], [{}], 5, None, {'a': {'b': 'x'}}]
    for bad in bad_ids:
        with pytest.raises(ValueError, match='could not resolve a Recurly ID'):
            _coerce_id(bad)


# MARK: - Construction


def test_constructor_auth_and_versioned_accept_header() -> None:
    with pytest.raises(ValueError, match='api_key is required'):
        RecurlyToolSet(api_key='')
    rec, transport = _rec()
    transport.enqueue(json_response({'id': 'a1'}))
    rec.get_account('a1')
    request = transport.requests[0]
    expected = base64.b64encode(b'rec-key-fake:').decode()
    assert request.headers['Authorization'] == f'Basic {expected}'
    assert request.headers['Accept'] == 'application/vnd.recurly.v2021-02-25'
    assert request.url == f'{BASE}/accounts/a1'
    pinned_transport = MockTransport()
    pinned_transport.enqueue(json_response({}))
    pinned = RecurlyToolSet(
        api_key='k',
        base_url='https://rec.example.test/',
        api_version='v2019-10-10',
        transport=pinned_transport,
    )
    pinned.get_account('a1')
    assert pinned_transport.requests[0].headers['Accept'] == 'application/vnd.recurly.v2019-10-10'
    assert pinned_transport.requests[0].url == 'https://rec.example.test/accounts/a1'
    assert rec.client is rec.client


# MARK: - Accounts


def test_account_listing_and_summary() -> None:
    rec, transport = _rec()
    transport.enqueue(
        json_response(
            {
                'data': [
                    {
                        'id': 'a1',
                        'code': 'acme',
                        'first_name': 'Ann',
                        'last_name': 'Lee',
                        'company': 'Acme',
                        'email': 'ann@example.test',
                        'state': 'active',
                        'preferred_locale': 'en-us',
                    },
                    'junk',
                    {'company': 'Only Co', 'currency': 'usd'},
                ],
                'has_more': True,
                'next': '/accounts?cursor=nxt&limit=20',
            }
        )
    )
    transport.enqueue(json_response({}))
    result = rec.list_accounts(
        limit=5, sort='updated_at', order='asc', cursor='c0', include_ids=True
    )
    plain = rec.list_accounts()
    first, second = transport.requests
    assert first.url == f'{BASE}/accounts'
    assert first.params == {'limit': 5, 'sort': 'updated_at', 'order': 'asc', 'cursor': 'c0'}
    assert second.params == {'limit': 20, 'sort': 'created_at', 'order': 'desc'}
    assert result['accounts'][0]['name'] == 'Ann Lee'
    assert result['accounts'][0]['currency'] == 'EN-US'
    assert result['accounts'][0]['account_id'] == 'a1'
    assert result['accounts'][1]['account_ref'] == 'account_3'
    assert result['accounts'][1]['name'] == 'Only Co'
    assert result['accounts'][1]['currency'] == 'USD'
    assert result['has_more'] is True
    assert result['next_cursor'] == 'nxt'
    assert plain == {'accounts': [], 'has_more': False, 'next_cursor': None}
    for bad in (0, 201):
        with pytest.raises(ValueError, match='limit must be between 1 and 200'):
            rec.list_accounts(limit=bad)


def test_account_mutations() -> None:
    rec, transport = _rec()
    for _ in range(4):
        transport.enqueue(json_response({'id': 'a1'}))
    rec.create_account({'code': 'acme'})
    rec.update_account({'code': 'acme'}, {'company': 'New'})
    rec.update_account('a2', {'company': 'New'})
    rec.update_account({'account': {'id': 'a3'}}, {'company': 'New'})
    created, by_code, by_id, nested = transport.requests
    assert (created.method, created.url, created.json_body) == (
        'POST',
        f'{BASE}/accounts',
        {'code': 'acme'},
    )
    assert (by_code.method, by_code.url) == ('PUT', f'{BASE}/accounts/acme')
    assert by_id.url == f'{BASE}/accounts/a2'
    assert nested.url == f'{BASE}/accounts/a3'
    with pytest.raises(ValueError, match='payload must be non-empty'):
        rec.create_account({})
    with pytest.raises(ValueError, match='payload must be non-empty'):
        rec.update_account('a1', {})
    with pytest.raises(ValueError, match='account_id must be a non-empty string'):
        rec.get_account('')
    with pytest.raises(ValueError, match='could not resolve a Recurly ID'):
        rec.update_account('', {'a': 1})


# MARK: - Subscriptions


def test_subscription_listing_and_actions() -> None:
    rec, transport = _rec()
    transport.enqueue(
        json_response(
            {
                'data': [
                    {
                        'id': 's1',
                        'state': 'active',
                        'quantity': 2,
                        'currency': 'usd',
                        'unit_amount': 9.5,
                        'plan': {'code': 'pro', 'name': 'Pro'},
                        'account': {'id': 'a1', 'code': 'acme'},
                    },
                    'junk',
                    {'plan': 'bad', 'account': 'bad'},
                ],
                'has_more': True,
                'next': 'opaque',
            }
        )
    )
    for _ in range(4):
        transport.enqueue(json_response({'id': 's1'}))
    result = rec.list_subscriptions(limit=5, state='active', include_ids=True)
    rec.list_subscriptions()
    rec.create_subscription({'plan_code': 'pro'})
    rec.cancel_subscription({'subscription_id': 's1'})
    rec.reactivate_subscription('s1')
    listing, plain, create, cancel, reactivate = transport.requests
    assert listing.params == {'limit': 5, 'state': 'active'}
    assert plain.params == {'limit': 20}
    assert result['subscriptions'][0] == {
        'subscription_ref': 'subscription_1',
        'plan_code': 'pro',
        'plan_name': 'Pro',
        'state': 'active',
        'quantity': 2,
        'unit_amount': '9.50 USD',
        'currency': 'USD',
        'current_period_started_at': None,
        'current_period_ends_at': None,
        'account_code': 'acme',
        'subscription_id': 's1',
        'account_id': 'a1',
    }
    assert result['subscriptions'][1]['subscription_ref'] == 'subscription_3'
    assert result['subscriptions'][1]['plan_code'] == ''
    assert result['next_cursor'] == 'opaque'
    assert create.json_body == {'plan_code': 'pro'}
    assert (cancel.method, cancel.url) == ('PUT', f'{BASE}/subscriptions/s1/cancel')
    assert (reactivate.method, reactivate.url) == ('PUT', f'{BASE}/subscriptions/s1/reactivate')
    for bad in (0, 201):
        with pytest.raises(ValueError, match='limit must be between 1 and 200'):
            rec.list_subscriptions(limit=bad)
    with pytest.raises(ValueError, match='payload must be non-empty'):
        rec.create_subscription({})
    with pytest.raises(ValueError, match='could not resolve a Recurly ID'):
        rec.cancel_subscription({})
    with pytest.raises(ValueError, match='could not resolve a Recurly ID'):
        rec.reactivate_subscription(None)


# MARK: - Invoices and transactions


def test_invoice_listing() -> None:
    rec, transport = _rec()
    transport.enqueue(
        json_response(
            {
                'data': [
                    {
                        'id': 'i1',
                        'number': 1001,
                        'state': 'paid',
                        'total': 20,
                        'balance': 0,
                        'currency': 'eur',
                        'account': {'id': 'a1', 'code': 'acme'},
                    },
                    'junk',
                    {'account': 'bad', 'total': 'oops'},
                ],
                'has_more': True,
            }
        )
    )
    transport.enqueue(json_response({'data': [{'id': 'i2'}]}))
    result = rec.list_invoices(limit=10, include_ids=True)
    plain = rec.list_invoices()
    assert transport.requests[0].params == {'limit': 10}
    assert transport.requests[1].params == {'limit': 20}
    assert result['invoices'][0] == {
        'invoice_ref': 'invoice_1',
        'number': 1001,
        'state': 'paid',
        'total': '20.00 EUR',
        'balance': '0.00 EUR',
        'currency': 'EUR',
        'created_at': None,
        'due_at': None,
        'account_code': 'acme',
        'invoice_id': 'i1',
        'account_id': 'a1',
    }
    assert result['invoices'][1]['invoice_ref'] == 'invoice_3'
    assert result['invoices'][1]['total'] == ''
    assert result['has_more'] is True
    assert 'invoice_id' not in plain['invoices'][0]
    for bad in (0, 201):
        with pytest.raises(ValueError, match='limit must be between 1 and 200'):
            rec.list_invoices(limit=bad)


def test_transaction_listing() -> None:
    rec, transport = _rec()
    transport.enqueue(
        json_response(
            {
                'data': [
                    {
                        'id': 't1',
                        'type': 'purchase',
                        'status': 'success',
                        'amount': 5,
                        'currency': 'usd',
                        'invoice': {'id': 'i1'},
                        'account': {'id': 'a1', 'code': 'acme'},
                    },
                    'junk',
                    {'invoice': 'bad', 'account': 'bad'},
                ]
            }
        )
    )
    transport.enqueue(json_response({'data': [{'id': 't2'}]}))
    result = rec.list_transactions(limit=10, include_ids=True)
    plain = rec.list_transactions()
    assert transport.requests[0].params == {'limit': 10}
    assert result['transactions'][0] == {
        'transaction_ref': 'transaction_1',
        'type': 'purchase',
        'status': 'success',
        'amount': '5.00 USD',
        'currency': 'USD',
        'collected_at': None,
        'account_code': 'acme',
        'transaction_id': 't1',
        'invoice_id': 'i1',
        'account_id': 'a1',
    }
    assert result['transactions'][1]['transaction_ref'] == 'transaction_3'
    assert result['transactions'][1]['invoice_id'] == ''
    assert result['has_more'] is False
    assert 'transaction_id' not in plain['transactions'][0]
    for bad in (0, 201):
        with pytest.raises(ValueError, match='limit must be between 1 and 200'):
            rec.list_transactions(limit=bad)


def test_account_ids_are_hidden_by_default() -> None:
    rec, transport = _rec()
    transport.enqueue(json_response({'data': [{'id': 'a1', 'code': 'acme'}]}))
    assert 'account_id' not in rec.list_accounts()['accounts'][0]
