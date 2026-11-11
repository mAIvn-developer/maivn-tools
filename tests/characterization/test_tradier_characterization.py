# pyright: strict
"""Characterization tests for the Tradier connector (sandbox by default)."""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs

import pytest

from maivn_tools.connectors.tradier import TradierToolSet
from maivn_tools.testing import MockTransport, json_response


def _td(*bodies: Any, sandbox: bool | None = None) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    kwargs: dict[str, Any] = {} if sandbox is None else {'sandbox': sandbox}
    return TradierToolSet(access_token='td-secret', transport=transport, **kwargs), transport


def _vals(*values: Any) -> list[Any]:
    return list(values)


def test_sandbox_is_the_default_and_live_requires_opt_in() -> None:
    with pytest.raises(ValueError, match='access_token is required'):
        TradierToolSet(access_token='')
    sandbox, transport = _td({'profile': {}})
    sandbox.get_profile()
    assert transport.requests[0].url == 'https://sandbox.tradier.com/v1/user/profile'
    assert transport.requests[0].headers['Authorization'] == 'Bearer td-secret'
    assert sandbox.client is sandbox.client
    live, transport2 = _td({'profile': {}}, sandbox=False)
    live.get_profile()
    assert transport2.requests[0].url == 'https://api.tradier.com/v1/user/profile'


@pytest.mark.parametrize(('sandbox', 'mode'), [(True, 'sandbox'), (False, 'live')])
def test_listings_report_the_trading_mode(sandbox: bool, mode: str) -> None:
    tool, _ = _td({'positions': {'position': []}}, {'orders': 'null'}, sandbox=sandbox)
    assert tool.list_positions('ACC1')['mode'] == mode
    assert tool.list_orders('ACC1')['mode'] == mode


def test_list_positions_shapes_and_raw() -> None:
    position = {
        'id': 7,
        'symbol': 'AAPL',
        'quantity': 10,
        'cost_basis': 1500.5,
        'date_acquired': 'd',
    }
    tool, transport = _td(
        {'positions': {'position': [position, 'junk', {}]}},
        {'positions': {'position': position}},
        {'positions': [position]},
        {'positions': 'null'},
        {'positions': {'position': 'oops'}},
        {'raw': 1},
    )
    result = tool.list_positions('ACC1', include_ids=True)
    assert transport.requests[0].url == 'https://sandbox.tradier.com/v1/accounts/ACC1/positions'
    assert result['account_id'] == 'ACC1'
    assert result['count'] == 2
    assert result['positions'][0] == {
        'position_ref': 'position_1',
        'symbol': 'AAPL',
        'quantity': 10,
        'cost_basis': 1500.5,
        'date_acquired': 'd',
        'position_id': 7,
    }
    assert result['positions'][1] == {
        'position_ref': 'position_3',
        'symbol': '',
        'quantity': None,
        'cost_basis': None,
        'date_acquired': '',
        'position_id': '',
    }
    single = tool.list_positions('ACC1')
    assert single['count'] == 1
    assert 'position_id' not in single['positions'][0]
    assert tool.list_positions('ACC1')['count'] == 1
    assert tool.list_positions('ACC1')['count'] == 0
    assert tool.list_positions('ACC1')['count'] == 0
    assert tool.list_positions('ACC1', raw=True) == {'raw': 1}


def test_list_orders_shapes_params_and_raw() -> None:
    order = {
        'id': 99,
        'symbol': 'AAPL',
        'side': 'buy',
        'quantity': 5,
        'type': 'limit',
        'status': 'open',
        'price': 150.0,
        'stop': None,
        'duration': 'day',
        'create_date': 'd',
    }
    tool, transport = _td(
        {'orders': {'order': [order, 'junk', {}]}},
        {'orders': {'order': order}},
        {'orders': [order]},
        {'orders': 'null'},
        {'raw': 1},
    )
    result = tool.list_orders('ACC1', include_provider_tags=True, include_ids=True)
    request = transport.requests[0]
    assert request.url == 'https://sandbox.tradier.com/v1/accounts/ACC1/orders'
    assert request.params == {'includeTags': 'true'}
    assert result['orders'][0] == {
        'order_ref': 'order_1',
        'symbol': 'AAPL',
        'side': 'buy',
        'quantity': 5,
        'type': 'limit',
        'status': 'open',
        'price': 150.0,
        'stop': None,
        'duration': 'day',
        'create_date': 'd',
        'order_id': 99,
    }
    assert result['orders'][1]['symbol'] == ''
    assert result['orders'][1]['order_id'] is None
    assert result['count'] == 2
    single = tool.list_orders('ACC1')
    assert transport.requests[1].params == {'includeTags': 'false'}
    assert 'order_id' not in single['orders'][0]
    assert tool.list_orders('ACC1')['count'] == 1
    assert tool.list_orders('ACC1')['count'] == 0
    assert tool.list_orders('ACC1', raw=True) == {'raw': 1}


def test_simple_reads() -> None:
    tool, transport = _td(*[{}] * 6)
    tool.get_balances('ACC1')
    tool.get_order('ACC1', 99)
    tool.get_quotes(['AAPL', 'MSFT'])
    tool.get_quotes(['AAPL'], greeks=True)
    tool.get_option_chains(symbol='AAPL', expiration='2026-12-18')
    tool.get_option_chains(symbol='AAPL', expiration='2026-12-18', greeks=True)
    got = [
        (r.url.removeprefix('https://sandbox.tradier.com'), r.params) for r in transport.requests
    ]
    assert got == [
        ('/v1/accounts/ACC1/balances', {}),
        ('/v1/accounts/ACC1/orders/99', {}),
        ('/v1/markets/quotes', {'symbols': 'AAPL,MSFT', 'greeks': 'false'}),
        ('/v1/markets/quotes', {'symbols': 'AAPL', 'greeks': 'true'}),
        (
            '/v1/markets/options/chains',
            {'symbol': 'AAPL', 'expiration': '2026-12-18', 'greeks': 'false'},
        ),
        (
            '/v1/markets/options/chains',
            {'symbol': 'AAPL', 'expiration': '2026-12-18', 'greeks': 'true'},
        ),
    ]


def test_clock_and_watchlists() -> None:
    tool, transport = _td({}, {})
    tool.get_clock()
    tool.list_watchlists()
    assert [r.url.rsplit('/v1', 1)[1] for r in transport.requests] == [
        '/markets/clock',
        '/watchlists',
    ]


def test_place_equity_order_form_body_and_preview() -> None:
    tool, transport = _td({'order': {'status': 'ok'}}, {'order': {'status': 'ok'}})
    tool.place_equity_order('ACC1', symbol='AAPL', side='buy', quantity=10)
    tool.place_equity_order(
        'ACC1',
        symbol='AAPL',
        side='sell_short',
        quantity=3,
        type='stop_limit',
        duration='gtc',
        price=150.5,
        stop=149.0,
        preview=True,
    )
    first, second = transport.requests
    assert (first.method, first.url) == (
        'POST',
        'https://sandbox.tradier.com/v1/accounts/ACC1/orders',
    )
    assert first.headers['Content-Type'] == 'application/x-www-form-urlencoded'
    assert first.data is not None
    form1 = {k: v[0] for k, v in parse_qs(first.data.decode()).items()}
    assert form1 == {
        'class': 'equity',
        'symbol': 'AAPL',
        'side': 'buy',
        'quantity': '10',
        'type': 'market',
        'duration': 'day',
        'preview': 'false',
    }
    assert second.data is not None
    form2 = {k: v[0] for k, v in parse_qs(second.data.decode()).items()}
    assert form2 == {
        'class': 'equity',
        'symbol': 'AAPL',
        'side': 'sell_short',
        'quantity': '3',
        'type': 'stop_limit',
        'duration': 'gtc',
        'preview': 'true',
        'price': '150.5',
        'stop': '149.0',
    }
    assert first.json_body is None


def test_sides_accepted() -> None:
    tool, transport = _td(*[{}] * 4)
    for side in ('buy', 'buy_to_cover', 'sell', 'sell_short'):
        tool.place_equity_order('ACC1', symbol='AAPL', side=side, quantity=1)
    assert len(transport.requests) == 4
    with pytest.raises(ValueError, match='invalid side'):
        tool.place_equity_order('ACC1', symbol='AAPL', side='short', quantity=1)
    assert len(transport.requests) == 4


def test_cancel_order_identifier_resolution() -> None:
    tool, transport = _td(*[{}] * 7)
    tool.cancel_order('ACC1', 'ord-1')
    tool.cancel_order('ACC1', 42)
    tool.cancel_order('ACC1', {'order_id': 43, 'id': 'ignored'})
    tool.cancel_order('ACC1', {'id': '44'})
    tool.cancel_order('ACC1', {'wrap': {'id': 45}})
    tool.cancel_order('ACC1', [{'x': 1}, 46])
    tool.cancel_order('ACC1', ' 47 ')
    assert [r.url.rsplit('/', 1)[1] for r in transport.requests] == [
        'ord-1',
        '42',
        '43',
        '44',
        '45',
        '46',
        '47',
    ]
    assert all(r.method == 'DELETE' for r in transport.requests)
    for bad in _vals(None, '', '  ', 0, {}, {'order_id': 0}, [], True, 1.5):  # noqa: FBT003
        with pytest.raises(ValueError, match='order must be an order id'):
            tool.cancel_order('ACC1', bad)
    assert len(transport.requests) == 7


def test_validation_errors() -> None:
    tool, transport = _td()
    calls = [
        (lambda: tool.get_balances(''), 'account_id must be a non-empty string'),
        (lambda: tool.list_positions(''), 'account_id must be a non-empty string'),
        (lambda: tool.list_orders(''), 'account_id must be a non-empty string'),
        (lambda: tool.get_order('', 1), 'account_id and order_id must be non-empty'),
        (lambda: tool.get_order('ACC1', ''), 'account_id and order_id must be non-empty'),
        (
            lambda: tool.place_equity_order('', symbol='A', side='buy', quantity=1),
            'account_id, symbol, and side',
        ),
        (
            lambda: tool.place_equity_order('ACC1', symbol='', side='buy', quantity=1),
            'account_id, symbol, and side',
        ),
        (
            lambda: tool.place_equity_order('ACC1', symbol='A', side='', quantity=1),
            'account_id, symbol, and side',
        ),
        (lambda: tool.cancel_order('', 1), 'account_id must be a non-empty string'),
        (lambda: tool.get_quotes([]), 'symbols must be non-empty'),
        (
            lambda: tool.get_option_chains(symbol='', expiration='e'),
            'symbol and expiration must be non-empty',
        ),
        (
            lambda: tool.get_option_chains(symbol='A', expiration=''),
            'symbol and expiration must be non-empty',
        ),
    ]
    for call, match in calls:
        with pytest.raises(ValueError, match=match):
            call()
    assert transport.requests == []


def test_cancel_order_skips_unresolvable_nested_values_before_a_match() -> None:
    tool, transport = _td({})
    tool.cancel_order('ACC1', {'first': {'nothing': 1}, 'second': {'id': 77}})
    assert transport.requests[0].url.endswith('/orders/77')


def test_list_orders_with_an_unexpected_order_node_yields_no_orders() -> None:
    tool, _ = _td({'orders': {'order': 'oops'}})
    assert tool.list_orders('ACC1')['count'] == 0
