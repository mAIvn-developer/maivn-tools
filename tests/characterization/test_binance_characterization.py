# pyright: strict
"""Characterization tests for the Binance connector.

Signed endpoints get the current millisecond timestamp from the connector
(U06-D19); with only an API key no signature is added (the signer is pinned
in tests/connectors/test_exchange_signers.py). These tests pin that the key
travels only in the API-key header, and the order-identifier resolution used
for cancellation.
"""

from __future__ import annotations

import time
from typing import Any

import pytest

from maivn_tools.auth.base import AuthStrategy
from maivn_tools.connectors.binance import BinanceToolSet
from maivn_tools.testing import MockTransport, json_response

_BASE = 'https://binance.example.test'
NOW = 1700000000000


@pytest.fixture(autouse=True)
def frozen_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(time, 'time', lambda: NOW / 1000)


def _bn(*bodies: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return BinanceToolSet(api_key='bn-secret', base_url=_BASE + '/', transport=transport), transport


def _vals(*values: Any) -> list[Any]:
    return list(values)


def test_constructor_and_key_header() -> None:
    with pytest.raises(ValueError, match='api_key is required'):
        BinanceToolSet(api_key='')
    tool, transport = _bn({'serverTime': 1})
    tool.server_time()
    request = transport.requests[0]
    assert request.url == f'{_BASE}/api/v3/time'
    assert request.headers['X-MBX-APIKEY'] == 'bn-secret'
    assert 'Authorization' not in request.headers
    assert 'bn-secret' not in str(request.params)
    assert tool.client is tool.client
    default = MockTransport()
    default.enqueue(json_response({}))
    BinanceToolSet(api_key='k', transport=default).server_time()
    assert default.requests[0].url == 'https://api.binance.com/api/v3/time'


def test_custom_auth_strategy_replaces_the_key_header() -> None:
    class _Signer(AuthStrategy):
        def apply(self, request: dict[str, Any]) -> dict[str, Any]:
            headers = dict(request.get('headers') or {})
            headers['X-Custom'] = 'signed'
            request['headers'] = headers
            return request

    transport = MockTransport()
    transport.enqueue(json_response({}))
    BinanceToolSet(api_key='bn-secret', auth=_Signer(), transport=transport).server_time()
    headers = transport.requests[0].headers
    assert headers['X-Custom'] == 'signed'
    assert 'X-MBX-APIKEY' not in headers


# (method, kwargs, path, params)
_PUBLIC: list[tuple[str, dict[str, Any], str, dict[str, Any]]] = [
    ('exchange_info', {}, '/api/v3/exchangeInfo', {}),
    ('exchange_info', {'symbol': 'BTCUSDT'}, '/api/v3/exchangeInfo', {'symbol': 'BTCUSDT'}),
    ('ticker_price', {}, '/api/v3/ticker/price', {}),
    ('ticker_price', {'symbol': 'BTCUSDT'}, '/api/v3/ticker/price', {'symbol': 'BTCUSDT'}),
    ('ticker_24h', {}, '/api/v3/ticker/24hr', {}),
    ('ticker_24h', {'symbol': 'ETHUSDT'}, '/api/v3/ticker/24hr', {'symbol': 'ETHUSDT'}),
    (
        'get_klines',
        {'symbol': 'BTCUSDT', 'interval': '1h'},
        '/api/v3/klines',
        {'symbol': 'BTCUSDT', 'interval': '1h', 'limit': 100},
    ),
    (
        'get_klines',
        {'symbol': 'BTCUSDT', 'interval': '1h', 'start_time': 1, 'end_time': 2, 'limit': 5},
        '/api/v3/klines',
        {'symbol': 'BTCUSDT', 'interval': '1h', 'limit': 5, 'startTime': 1, 'endTime': 2},
    ),
    ('order_book', {'symbol': 'BTCUSDT'}, '/api/v3/depth', {'symbol': 'BTCUSDT', 'limit': 25}),
    (
        'order_book',
        {'symbol': 'BTCUSDT', 'limit': 500},
        '/api/v3/depth',
        {'symbol': 'BTCUSDT', 'limit': 500},
    ),
    ('recent_trades', {'symbol': 'BTCUSDT'}, '/api/v3/trades', {'symbol': 'BTCUSDT', 'limit': 25}),
    (
        'account',
        {},
        '/api/v3/account',
        {'timestamp': NOW},
    ),
    (
        'account',
        {'recv_window': 5000},
        '/api/v3/account',
        {'recvWindow': 5000, 'timestamp': NOW},
    ),
]


@pytest.mark.parametrize(('method', 'kwargs', 'path', 'params'), _PUBLIC)
def test_read_request_shapes(
    method: str, kwargs: dict[str, Any], path: str, params: dict[str, Any]
) -> None:
    tool, transport = _bn({'ok': True})
    assert getattr(tool, method)(**kwargs) == {'ok': True}
    request = transport.requests[0]
    assert (request.method, request.url, request.params) == ('GET', _BASE + path, params)


def test_limit_validation() -> None:
    tool, transport = _bn({}, {}, {}, {})
    for bad in (0, 1001):
        with pytest.raises(ValueError, match='limit must be between 1 and 1000'):
            tool.get_klines(symbol='BTCUSDT', interval='1h', limit=bad)
        with pytest.raises(ValueError, match='limit must be between 1 and 1000'):
            tool.recent_trades(symbol='BTCUSDT', limit=bad)
    assert transport.requests == []
    tool.get_klines(symbol='BTCUSDT', interval='1h', limit=1)
    tool.get_klines(symbol='BTCUSDT', interval='1h', limit=1000)
    tool.recent_trades(symbol='BTCUSDT', limit=1)
    tool.recent_trades(symbol='BTCUSDT', limit=1000)
    assert [r.params['limit'] for r in transport.requests] == [1, 1000, 1, 1000]


def test_required_symbols_and_intervals() -> None:
    tool, transport = _bn()
    calls = [
        (
            lambda: tool.get_klines(symbol='', interval='1h'),
            'symbol and interval must be non-empty',
        ),
        (
            lambda: tool.get_klines(symbol='BTCUSDT', interval=''),
            'symbol and interval must be non-empty',
        ),
        (lambda: tool.order_book(symbol=''), 'symbol must be a non-empty string'),
        (lambda: tool.recent_trades(symbol=''), 'symbol must be a non-empty string'),
        (
            lambda: tool.cancel_order(symbol='', order_id=1),
            'symbol must be a non-empty string',
        ),
        (
            lambda: tool.new_order(symbol='', side='BUY', type='MARKET'),
            'are required',
        ),
        (
            lambda: tool.new_order(symbol='X', side='', type='MARKET'),
            'are required',
        ),
        (
            lambda: tool.new_order(symbol='X', side='BUY', type=''),
            'are required',
        ),
        (
            lambda: tool.new_order(symbol='X', side='HOLD', type='MARKET'),
            'side must be BUY or SELL',
        ),
    ]
    for call, match in calls:
        with pytest.raises(ValueError, match=match):
            call()
    assert transport.requests == []


def test_list_open_orders_summary_params_and_raw() -> None:
    order = {
        'symbol': 'BTCUSDT',
        'orderId': 123,
        'clientOrderId': 'abc',
        'side': 'BUY',
        'type': 'LIMIT',
        'status': 'NEW',
        'origQty': '0.1',
        'executedQty': '0',
        'price': '30000',
        'stopPrice': '0',
        'timeInForce': 'GTC',
        'time': 1700000000000,
    }
    tool, transport = _bn([order, 'junk', {}], [order], [{'raw': 1}], {'code': -1}, {'code': -2})
    result = tool.list_open_orders(symbol='BTCUSDT', recv_window=3000, include_ids=True)
    request = transport.requests[0]
    assert request.url == f'{_BASE}/api/v3/openOrders'
    assert request.params == {
        'timestamp': NOW,
        'symbol': 'BTCUSDT',
        'recvWindow': 3000,
    }
    assert result['count'] == 2
    assert result['orders'][0] == {
        'order_ref': 'order_1',
        'symbol': 'BTCUSDT',
        'side': 'BUY',
        'type': 'LIMIT',
        'status': 'NEW',
        'orig_qty': '0.1',
        'executed_qty': '0',
        'price': '30000',
        'stop_price': '0',
        'time_in_force': 'GTC',
        'time': 1700000000000,
        'order_id': 123,
        'client_order_id': 'abc',
    }
    assert result['orders'][1]['symbol'] == ''
    assert result['orders'][1]['order_id'] is None
    assert result['orders'][1]['client_order_id'] == ''
    plain = tool.list_open_orders()
    assert transport.requests[1].params == {'timestamp': NOW}
    assert 'order_id' not in plain['orders'][0]
    assert tool.list_open_orders(raw=True) == [{'raw': 1}]
    assert tool.list_open_orders() == {'orders': [], 'count': 0}
    assert tool.list_open_orders(raw=True) == {'code': -2}


def test_new_order_endpoints_and_params() -> None:
    tool, transport = _bn({}, {}, {})
    tool.new_order(
        symbol='BTCUSDT',
        side='BUY',
        type='MARKET',
        quote_order_qty='50',
    )
    tool.new_order(
        symbol='BTCUSDT',
        side='SELL',
        type='LIMIT',
        quantity='0.1',
        price='31000',
        time_in_force='GTC',
        recv_window=4000,
        test=True,
    )
    tool.new_order(symbol='BTCUSDT', side='SELL', type='MARKET', quantity='1')
    first, second, third = transport.requests
    assert (first.method, first.url) == ('POST', f'{_BASE}/api/v3/order')
    assert first.params == {
        'symbol': 'BTCUSDT',
        'side': 'BUY',
        'type': 'MARKET',
        'timestamp': NOW,
        'quoteOrderQty': '50',
    }
    assert second.url == f'{_BASE}/api/v3/order/test'
    assert second.params == {
        'symbol': 'BTCUSDT',
        'side': 'SELL',
        'type': 'LIMIT',
        'timestamp': NOW,
        'quantity': '0.1',
        'price': '31000',
        'timeInForce': 'GTC',
        'recvWindow': 4000,
    }
    assert third.url == f'{_BASE}/api/v3/order'
    assert first.json_body is None


def test_cancel_order_identifier_resolution() -> None:
    tool, transport = _bn(*[{}] * 10)
    tool.cancel_order(symbol='BTCUSDT', order_id=5)
    tool.cancel_order(symbol='BTCUSDT', orig_client_order_id='mine', recv_window=100)
    tool.cancel_order(symbol='BTCUSDT', order={'orderId': 77})
    tool.cancel_order(symbol='BTCUSDT', order={'order_id': '78'})
    tool.cancel_order(symbol='BTCUSDT', order='client-id-9')
    tool.cancel_order(symbol='BTCUSDT', order={'clientOrderId': 'cid-1'})
    tool.cancel_order(symbol='BTCUSDT', order=[{'x': 1}, {'wrap': {'orderId': 79}}])
    tool.cancel_order(symbol='BTCUSDT', order=80)
    tool.cancel_order(symbol='BTCUSDT', order={'orderId': 90, 'order_id': '91'})
    tool.cancel_order(symbol='BTCUSDT', order=' 81 ')
    sent = [
        {k: v for k, v in r.params.items() if k in ('orderId', 'origClientOrderId', 'recvWindow')}
        for r in transport.requests
    ]
    assert sent == [
        {'orderId': 5},
        {'origClientOrderId': 'mine', 'recvWindow': 100},
        {'orderId': 77},
        {'orderId': 78},
        {'origClientOrderId': 'client-id-9'},
        {'origClientOrderId': 'cid-1'},
        {'orderId': 79},
        {'orderId': 80},
        {'orderId': 91},
        {'orderId': 81},
    ]
    assert all(
        r.method == 'DELETE' and r.url == f'{_BASE}/api/v3/order' for r in transport.requests
    )
    assert transport.requests[0].params['symbol'] == 'BTCUSDT'
    assert 'signature' not in transport.requests[0].params


def test_explicit_identifiers_win_over_the_order_object() -> None:
    tool, transport = _bn({}, {})
    tool.cancel_order(symbol='X', order={'orderId': 1}, order_id=2)
    tool.cancel_order(symbol='X', order={'orderId': 1}, orig_client_order_id='c')
    assert transport.requests[0].params['orderId'] == 2
    assert 'origClientOrderId' not in transport.requests[0].params
    assert transport.requests[1].params['origClientOrderId'] == 'c'
    assert 'orderId' not in transport.requests[1].params


def test_cancel_requires_some_identifier() -> None:
    tool, transport = _bn()
    for order in _vals(None, '', '   ', 0, {}, {'x': 1}, [], True, {'orderId': 0}):  # noqa: FBT003
        with pytest.raises(ValueError, match='provide order, order_id, or orig_client_order_id'):
            tool.cancel_order(symbol='X', order=order)
    assert transport.requests == []


def test_cancel_order_skips_unresolvable_nested_values_before_a_match() -> None:
    tool, transport = _bn({})
    tool.cancel_order(
        symbol='X',
        order={'first': {'nothing': 1}, 'second': {'orderId': 55}},
    )
    assert transport.requests[0].params['orderId'] == 55
