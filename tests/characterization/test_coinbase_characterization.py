# pyright: strict
"""Characterization tests for the Coinbase Advanced Trade connector."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.auth.base import AuthStrategy
from maivn_tools.connectors.coinbase import CoinbaseToolSet
from maivn_tools.testing import MockTransport, json_response

_BASE = 'https://coinbase.example.test'


class _Signer(AuthStrategy):
    def apply(self, request: dict[str, Any]) -> dict[str, Any]:
        headers = dict(request.get('headers') or {})
        headers['CB-ACCESS-SIGN'] = f'signed:{request.get("method")}:{request.get("url")}'
        request['headers'] = headers
        return request


def _cb(*bodies: Any, auth: AuthStrategy | None = None) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return CoinbaseToolSet(auth=auth, base_url=_BASE + '/', transport=transport), transport


def _vals(*values: Any) -> list[Any]:
    return list(values)


def test_default_is_unauthenticated_and_injected_auth_is_applied() -> None:
    tool, transport = _cb({'portfolios': []})
    tool.list_portfolios()
    assert 'Authorization' not in transport.requests[0].headers
    assert 'CB-ACCESS-SIGN' not in transport.requests[0].headers
    assert tool.client is tool.client
    signed, transport2 = _cb({'portfolios': []}, auth=_Signer())
    signed.list_portfolios(portfolio_type='DEFAULT')
    request = transport2.requests[0]
    assert request.headers['CB-ACCESS-SIGN'] == f'signed:GET:{_BASE}/api/v3/brokerage/portfolios'
    assert request.params == {'portfolio_type': 'DEFAULT'}
    default = MockTransport()
    default.enqueue(json_response({}))
    CoinbaseToolSet(transport=default).list_portfolios()
    assert default.requests[0].url == 'https://api.coinbase.com/api/v3/brokerage/portfolios'


def test_list_portfolios_params() -> None:
    tool, transport = _cb({})
    tool.list_portfolios()
    assert transport.requests[0].params == {}


def test_list_accounts_params_summary_and_raw() -> None:
    account = {
        'uuid': 'u-1',
        'name': 'BTC Wallet',
        'currency': 'BTC',
        'available_balance': {'value': '1.5', 'currency': 'BTC'},
        'hold': {'value': '0', 'currency': 'BTC'},
        'type': 'ACCOUNT_TYPE_CRYPTO',
        'active': True,
        'default': True,
    }
    tool, transport = _cb(
        {'accounts': [account, 'junk', {}], 'cursor': 'cur', 'has_next': True},
        {'accounts': [account]},
        {'raw': True},
        {'accounts': 'oops'},
        [1, 2],
    )
    result = tool.list_accounts(limit=5, cursor='c', include_ids=True)
    request = transport.requests[0]
    assert request.url == f'{_BASE}/api/v3/brokerage/accounts'
    assert request.params == {'limit': 5, 'cursor': 'c'}
    assert result['cursor'] == 'cur'
    assert result['has_next'] is True
    assert result['count'] == 2
    assert result['accounts'][0] == {
        'account_ref': 'account_1',
        'name': 'BTC Wallet',
        'currency': 'BTC',
        'available_balance': {'value': '1.5', 'currency': 'BTC'},
        'hold': {'value': '0', 'currency': 'BTC'},
        'type': 'ACCOUNT_TYPE_CRYPTO',
        'active': True,
        'default': True,
        'account_uuid': 'u-1',
    }
    assert result['accounts'][1]['name'] == ''
    assert result['accounts'][1]['available_balance'] is None
    plain = tool.list_accounts()
    assert transport.requests[1].params == {'limit': 25}
    assert 'account_uuid' not in plain['accounts'][0]
    assert tool.list_accounts(raw=True) == {'raw': True}
    assert tool.list_accounts() == {'accounts': [], 'count': 0, 'cursor': None, 'has_next': None}
    assert tool.list_accounts() == {'accounts': [], 'count': 0, 'cursor': None, 'has_next': None}


def test_list_products_params_summary_and_raw() -> None:
    product = {
        'product_id': 'BTC-USD',
        'base_currency_id': 'BTC',
        'quote_currency_id': 'USD',
        'status': 'online',
        'price': '30000',
        'price_percentage_change_24h': '1.2',
        'volume_24h': '100',
        'trading_disabled': False,
    }
    tool, transport = _cb(
        {'products': [product, 'junk', {}], 'num_products': 2},
        {'raw': True},
        {'products': None},
        [],
    )
    result = tool.list_products(product_type='SPOT', limit=5)
    request = transport.requests[0]
    assert request.url == f'{_BASE}/api/v3/brokerage/products'
    assert request.params == {'limit': 5, 'product_type': 'SPOT'}
    assert result['num_products'] == 2
    assert result['count'] == 2
    assert result['products'][0] == {
        'product_ref': 'product_1',
        'product_id': 'BTC-USD',
        'base_currency': 'BTC',
        'quote_currency': 'USD',
        'status': 'online',
        'price': '30000',
        'price_percentage_change_24h': '1.2',
        'volume_24h': '100',
        'trading_disabled': False,
    }
    assert result['products'][1]['base_currency'] == ''
    assert tool.list_products(raw=True) == {'raw': True}
    assert transport.requests[1].params == {'limit': 25}
    assert tool.list_products() == {'products': [], 'count': 0, 'num_products': None}
    assert tool.list_products() == {'products': [], 'count': 0, 'num_products': None}


def test_list_orders_params_summary_and_raw() -> None:
    order = {
        'order_id': 'o-1',
        'client_order_id': 'mine',
        'product_id': 'BTC-USD',
        'side': 'BUY',
        'order_type': 'LIMIT',
        'status': 'OPEN',
        'filled_size': '0',
        'average_filled_price': '0',
        'time_in_force': 'GTC',
        'created_time': 't',
    }
    tool, transport = _cb(
        {'orders': [order, 'junk', {'order_id': 'o-2'}], 'cursor': 'cur', 'has_next': False},
        {'orders': [order]},
        {'raw': True},
        {'orders': 'oops'},
    )
    result = tool.list_orders(
        product_id='BTC-USD',
        order_status=['OPEN', 'PENDING'],
        cursor='c',
        limit=5,
        include_ids=True,
    )
    request = transport.requests[0]
    assert request.url == f'{_BASE}/api/v3/brokerage/orders/historical/batch'
    assert request.params == {
        'limit': 5,
        'product_id': 'BTC-USD',
        'order_status': 'OPEN,PENDING',
        'cursor': 'c',
    }
    assert result['cursor'] == 'cur'
    assert result['has_next'] is False
    assert result['orders'][0] == {
        'order_ref': 'order_1',
        'product_id': 'BTC-USD',
        'side': 'BUY',
        'order_type': 'LIMIT',
        'status': 'OPEN',
        'filled_size': '0',
        'average_filled_price': '0',
        'time_in_force': 'GTC',
        'created_time': 't',
        'order_id': 'o-1',
        'client_order_id': 'mine',
    }
    assert result['orders'][1]['order_id'] == 'o-2'
    assert 'client_order_id' not in result['orders'][1]
    plain = tool.list_orders()
    assert transport.requests[1].params == {'limit': 25}
    assert 'order_id' not in plain['orders'][0]
    assert tool.list_orders(raw=True) == {'raw': True}
    assert tool.list_orders() == {'orders': [], 'count': 0, 'cursor': None, 'has_next': None}


def test_simple_reads() -> None:
    tool, transport = _cb(*[{}] * 7)
    tool.get_account('u-1')
    tool.get_product('BTC-USD')
    tool.get_product_candles(product_id='BTC-USD', start='1', end='2', granularity='ONE_HOUR')
    tool.get_market_trades(product_id='BTC-USD')
    tool.get_market_trades(product_id='BTC-USD', limit=5)
    tool.list_fills()
    tool.list_fills(order_id='o-1', product_id='BTC-USD', cursor='c', limit=5)
    got = [(r.url.removeprefix(_BASE), r.params) for r in transport.requests]
    assert got == [
        ('/api/v3/brokerage/accounts/u-1', {}),
        ('/api/v3/brokerage/products/BTC-USD', {}),
        (
            '/api/v3/brokerage/products/BTC-USD/candles',
            {'start': '1', 'end': '2', 'granularity': 'ONE_HOUR'},
        ),
        ('/api/v3/brokerage/products/BTC-USD/ticker', {'limit': 25}),
        ('/api/v3/brokerage/products/BTC-USD/ticker', {'limit': 5}),
        ('/api/v3/brokerage/orders/historical/fills', {'limit': 25}),
        (
            '/api/v3/brokerage/orders/historical/fills',
            {'limit': 5, 'order_id': 'o-1', 'product_id': 'BTC-USD', 'cursor': 'c'},
        ),
    ]


def test_create_order_posts_the_payload_untouched() -> None:
    tool, transport = _cb({'success': True})
    payload = {
        'client_order_id': 'mine',
        'product_id': 'BTC-USD',
        'side': 'BUY',
        'order_configuration': {'market_market_ioc': {'quote_size': '10'}},
    }
    assert tool.create_order(payload) == {'success': True}
    request = transport.requests[0]
    assert (request.method, request.url, request.json_body) == (
        'POST',
        f'{_BASE}/api/v3/brokerage/orders',
        payload,
    )


def test_cancel_orders_collects_unique_ids() -> None:
    tool, transport = _cb(*[{}] * 5)
    tool.cancel_orders('o-1')
    tool.cancel_orders(['o-1', ' o-2 ', ''])
    tool.cancel_orders({'order_id': 'o-3', 'id': 'o-4'})
    tool.cancel_orders([{'order_id': 'o-5'}, {'wrap': {'id': 'o-6'}}, {'order_id': 'o-5'}])
    tool.cancel_orders({'orders': [{'id': 'o-7'}], 'noise': 5, 'order_id': 9})
    bodies = [r.json_body for r in transport.requests]
    assert bodies == [
        {'order_ids': ['o-1']},
        {'order_ids': ['o-1', 'o-2']},
        {'order_ids': ['o-3', 'o-4']},
        {'order_ids': ['o-5', 'o-6']},
        {'order_ids': ['o-7']},
    ]
    assert all(
        r.url == f'{_BASE}/api/v3/brokerage/orders/batch_cancel' and r.method == 'POST'
        for r in transport.requests
    )


def test_validation_errors_are_raised_before_any_request() -> None:
    tool, transport = _cb()
    limits: list[tuple[Any, int]] = [
        (tool.list_accounts, 250),
        (tool.list_products, 1000),
        (tool.list_orders, 1000),
        (tool.list_fills, 1000),
    ]
    for method, ceiling in limits:
        for bad in (0, ceiling + 1):
            with pytest.raises(ValueError, match=f'limit must be between 1 and {ceiling}'):
                method(limit=bad)
    with pytest.raises(ValueError, match='limit must be between 1 and 1000'):
        tool.get_market_trades(product_id='BTC-USD', limit=0)
    with pytest.raises(ValueError, match='limit must be between 1 and 1000'):
        tool.get_market_trades(product_id='BTC-USD', limit=1001)
    calls = [
        (lambda: tool.get_account(''), 'account_uuid must be a non-empty string'),
        (lambda: tool.get_product(''), 'product_id must be a non-empty string'),
        (
            lambda: tool.get_product_candles(product_id='', start='1', end='2', granularity='g'),
            'product_id',
        ),
        (lambda: tool.get_market_trades(product_id=''), 'product_id'),
        (lambda: tool.create_order({}), 'payload must be non-empty'),
    ]
    for call, match in calls:
        with pytest.raises(ValueError, match=match):
            call()
    for bad in _vals(None, '', '  ', [], {}, {'x': 1}, [None, '']):
        with pytest.raises(ValueError, match='orders must contain at least one order id'):
            tool.cancel_orders(bad)
    assert transport.requests == []


def test_limit_boundaries_are_inclusive() -> None:
    tool, transport = _cb(*[{}] * 4)
    tool.list_accounts(limit=1)
    tool.list_accounts(limit=250)
    tool.list_products(limit=1000)
    tool.list_orders(limit=1)
    assert [r.params['limit'] for r in transport.requests] == [1, 250, 1000, 1]
