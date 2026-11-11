# pyright: strict
"""Characterization of the Alpaca tools: paper/live routing, id selection, order requests."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.alpaca import AlpacaToolSet
from maivn_tools.connectors.alpaca.connector import (
    _AlpacaAuth,  # pyright: ignore[reportPrivateUsage]
)
from maivn_tools.runtime.http import HttpResponse
from maivn_tools.testing import MockTransport, json_response

PAPER = 'https://paper-api.alpaca.markets'
LIVE = 'https://api.alpaca.markets'
DATA = 'https://data.alpaca.markets'


def _alpaca(*, paper: bool = True) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return (
        AlpacaToolSet(
            api_key='key-fake', api_secret='secret-fake', paper=paper, transport=transport
        ),
        transport,
    )


def _empty(status: int = 204) -> HttpResponse:
    return HttpResponse(status=status, headers={}, body=b'', url='https://example.test/')


# MARK: - Auth and routing


def test_auth_adds_both_alpaca_headers_and_describes_without_secrets() -> None:
    auth = _AlpacaAuth('key-fake', 'secret-fake')
    request = auth.apply({'headers': {'X-Existing': '1'}})
    assert request['headers'] == {
        'X-Existing': '1',
        'APCA-API-KEY-ID': 'key-fake',
        'APCA-API-SECRET-KEY': 'secret-fake',
    }
    assert 'secret-fake' not in str(auth.describe())
    assert auth.describe()['headers'] == ['APCA-API-KEY-ID', 'APCA-API-SECRET-KEY']
    assert auth.apply({})['headers']['APCA-API-KEY-ID'] == 'key-fake'
    with pytest.raises(ValueError, match='api_key and api_secret must be non-empty'):
        _AlpacaAuth('', 'secret')
    with pytest.raises(ValueError, match='api_key and api_secret must be non-empty'):
        _AlpacaAuth('key', '')


def test_paper_is_the_default_and_live_routes_to_the_live_host() -> None:
    paper, paper_transport = _alpaca()
    live, live_transport = _alpaca(paper=False)
    paper_transport.enqueue(json_response({'cash': '1'}))
    live_transport.enqueue(json_response({'cash': '1'}))
    paper_transport.enqueue(json_response({}))
    paper.get_latest_quote('AAPL')
    paper.get_account()
    live.get_account()
    assert paper_transport.requests[0].url == f'{DATA}/v2/stocks/AAPL/quotes/latest'
    assert paper_transport.requests[1].url == f'{PAPER}/v2/account'
    assert live_transport.requests[0].url == f'{LIVE}/v2/account'
    assert paper_transport.requests[0].headers['APCA-API-KEY-ID'] == 'key-fake'
    assert paper.trading_client is not paper.data_client


def test_data_url_is_configurable() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({}))
    tools = AlpacaToolSet(
        api_key='k', api_secret='s', data_url='https://data.example.test/', transport=transport
    )
    tools.get_latest_trade('AAPL')
    assert transport.requests[0].url == 'https://data.example.test/v2/stocks/AAPL/trades/latest'


# MARK: - Positions, assets, orders


def test_list_positions_summary_raw_and_mode() -> None:
    alpaca, transport = _alpaca()
    positions = [
        {'symbol': 'AAPL', 'qty': '3', 'asset_id': 'a-1', 'unrealized_pl': '5.1'},
        'junk',
        {'symbol': 'MSFT'},
    ]
    transport.enqueue(json_response(positions))
    transport.enqueue(json_response(positions))
    transport.enqueue(json_response({'unexpected': True}))
    result = alpaca.list_positions(include_ids=True)
    raw = alpaca.list_positions(raw=True)
    odd = alpaca.list_positions()
    assert result['mode'] == 'paper'
    assert result['count'] == 2
    assert result['positions'][0]['position_ref'] == 'position_1'
    assert result['positions'][0]['asset_id'] == 'a-1'
    assert result['positions'][1]['position_ref'] == 'position_3'
    assert raw == {'positions': positions, 'mode': 'paper'}
    assert odd == {'positions': [], 'count': 0, 'mode': 'paper'}


def test_list_assets_limits_and_shapes() -> None:
    alpaca, transport = _alpaca()
    assets = [{'id': f'id-{i}', 'symbol': f'S{i}', 'tradable': True} for i in range(5)]
    transport.enqueue(json_response(assets))
    transport.enqueue(json_response(assets))
    transport.enqueue(json_response([*assets[:2], 'junk']))
    result = alpaca.list_assets(limit=3, asset_class='us_equity', exchange='NYSE', include_ids=True)
    raw = alpaca.list_assets(raw=True, status='inactive')
    junky = alpaca.list_assets()
    assert transport.requests[0].params == {
        'status': 'active',
        'asset_class': 'us_equity',
        'exchange': 'NYSE',
    }
    assert transport.requests[1].params == {'status': 'inactive'}
    assert [a['symbol'] for a in result['assets']] == ['S0', 'S1', 'S2']
    assert result['assets'][0]['asset_id'] == 'id-0'
    assert raw['assets'] == assets
    assert [a['asset_ref'] for a in junky['assets']] == ['asset_1', 'asset_2']
    assert 'asset_id' not in junky['assets'][0]
    with pytest.raises(ValueError, match='limit must be positive'):
        alpaca.list_assets(limit=0)


def test_list_orders_parameters_summary_and_validation() -> None:
    alpaca, transport = _alpaca()
    orders = [
        {'id': 'o-1', 'client_order_id': 'c-1', 'symbol': 'AAPL', 'status': 'new'},
        'junk',
        {'symbol': 'MSFT'},
    ]
    transport.enqueue(json_response(orders))
    transport.enqueue(json_response(orders))
    transport.enqueue(json_response([]))
    result = alpaca.list_orders(
        status='all',
        limit=500,
        after='2026-01-01',
        until='2026-02-01',
        direction='asc',
        symbols=['AAPL', 'MSFT'],
        include_ids=True,
    )
    raw = alpaca.list_orders(raw=True)
    alpaca.list_orders()
    first = transport.requests[0]
    assert first.url == f'{PAPER}/v2/orders'
    assert first.params == {
        'status': 'all',
        'limit': 500,
        'direction': 'asc',
        'after': '2026-01-01',
        'until': '2026-02-01',
        'symbols': 'AAPL,MSFT',
    }
    assert 'symbols' not in transport.requests[2].params
    assert result['status_filter'] == 'all'
    assert result['count'] == 2
    assert result['orders'][0]['order_id'] == 'o-1'
    assert result['orders'][0]['client_order_id'] == 'c-1'
    assert result['orders'][1]['order_ref'] == 'order_3'
    assert raw == {'orders': orders, 'mode': 'paper'}
    for bad in (0, 501):
        with pytest.raises(ValueError, match='limit must be between 1 and 500'):
            alpaca.list_orders(limit=bad)


def test_activities_validation_and_parameters() -> None:
    alpaca, transport = _alpaca()
    transport.enqueue(json_response([]))
    transport.enqueue(json_response([]))
    alpaca.list_activities()
    alpaca.list_activities(
        activity_types=['FILL', 'DIV'],
        date='2026-01-02',
        until='u',
        after='a',
        direction='asc',
        page_size=100,
    )
    plain, full = transport.requests
    assert plain.params == {'page_size': 25}
    assert full.params == {
        'page_size': 100,
        'activity_types': 'FILL,DIV',
        'date': '2026-01-02',
        'until': 'u',
        'after': 'a',
        'direction': 'asc',
    }
    for bad in (0, 101):
        with pytest.raises(ValueError, match='page_size must be between 1 and 100'):
            alpaca.list_activities(page_size=bad)


# MARK: - Order submission and cancellation


def test_submit_order_body_and_idempotency() -> None:
    alpaca, transport = _alpaca()
    transport.enqueue(json_response({'id': 'o-1'}))
    transport.enqueue(json_response({'id': 'o-2'}))
    alpaca.submit_order(symbol='AAPL', qty=1, side='buy')
    alpaca.submit_order(
        symbol='AAPL',
        notional=100,
        side='sell',
        type='limit',
        time_in_force='gtc',
        limit_price=150.5,
        stop_price=149.0,
        client_order_id='cli-1',
        extended_hours=True,
        idempotency_key='idem-1',
    )
    minimal, full = transport.requests
    assert minimal.url == f'{PAPER}/v2/orders'
    assert minimal.json_body == {
        'symbol': 'AAPL',
        'side': 'buy',
        'type': 'market',
        'time_in_force': 'day',
        'qty': 1,
    }
    assert 'Idempotency-Key' not in minimal.headers
    assert full.json_body == {
        'symbol': 'AAPL',
        'side': 'sell',
        'type': 'limit',
        'time_in_force': 'gtc',
        'notional': 100,
        'limit_price': 150.5,
        'stop_price': 149.0,
        'client_order_id': 'cli-1',
        'extended_hours': True,
    }
    assert full.headers['Idempotency-Key'] == 'idem-1'


def test_submit_order_validation_sends_nothing() -> None:
    alpaca, transport = _alpaca()
    with pytest.raises(ValueError, match='symbol and side must be non-empty'):
        alpaca.submit_order(symbol='', qty=1, side='buy')
    with pytest.raises(ValueError, match='symbol and side must be non-empty'):
        alpaca.submit_order(symbol='AAPL', qty=1, side='')
    with pytest.raises(ValueError, match="side must be 'buy' or 'sell'"):
        alpaca.submit_order(symbol='AAPL', qty=1, side='short')
    with pytest.raises(ValueError, match='provide qty or notional'):
        alpaca.submit_order(symbol='AAPL', side='buy')
    assert transport.requests == []


def test_cancel_and_close_resolve_ids_from_many_shapes() -> None:
    alpaca, transport = _alpaca()
    for _ in range(6):
        transport.enqueue(json_response({}, status=204))
    transport.enqueue(json_response({'symbol': 'AAPL'}))
    transport.enqueue(json_response({'symbol': 'MSFT'}))
    transport.enqueue(json_response({'symbol': 'TSLA'}))
    cancelled = alpaca.cancel_order('o-1')
    alpaca.cancel_order({'order_id': 'o-2', 'id': 'ignored'})
    alpaca.cancel_order({'client_order_id': 'cli-3'})
    alpaca.cancel_order({'legs': [{'id': 'leg-4'}]})
    alpaca.cancel_order([{'unrelated': 1}, {'id': 'o-5'}])
    alpaca.cancel_order(('o-6',))
    alpaca.close_position('AAPL')
    alpaca.close_position({'symbol': 'MSFT'}, qty=2)
    alpaca.close_position({'position': {'symbol': 'TSLA'}})
    urls = [r.url.removeprefix(PAPER) for r in transport.requests]
    assert urls == [
        '/v2/orders/o-1',
        '/v2/orders/o-2',
        '/v2/orders/cli-3',
        '/v2/orders/leg-4',
        '/v2/orders/o-5',
        '/v2/orders/o-6',
        '/v2/positions/AAPL',
        '/v2/positions/MSFT',
        '/v2/positions/TSLA',
    ]
    assert all(r.method == 'DELETE' for r in transport.requests)
    assert transport.requests[6].params == {}
    assert transport.requests[7].params == {'qty': 2}
    assert cancelled == {'id': 'o-1', 'cancelled': True, 'status': 204}


@pytest.mark.parametrize(
    'candidate', ['', {}, {'id': ''}, [], [{}], {'nested': {'other': 1}}, None, 5]
)
def test_cancel_and_close_refuse_unresolvable_references(candidate: Any) -> None:
    alpaca, transport = _alpaca()
    with pytest.raises(ValueError, match='order must be an order id'):
        alpaca.cancel_order(candidate)
    with pytest.raises(ValueError, match='position must be a symbol'):
        alpaca.close_position(candidate)
    assert transport.requests == []


def test_cancel_all_orders_with_and_without_a_body() -> None:
    alpaca, transport = _alpaca()
    transport.enqueue(json_response([{'id': 'o-1', 'status': 200}], status=207))
    transport.enqueue(_empty())
    with_body = alpaca.cancel_all_orders()
    without_body = alpaca.cancel_all_orders()
    assert with_body == {'cancelled': [{'id': 'o-1', 'status': 200}], 'status': 207}
    assert without_body == {'status': 204}
    assert transport.requests[0].url == f'{PAPER}/v2/orders'
    assert transport.requests[0].method == 'DELETE'


# MARK: - Market data


def test_quote_trade_and_bar_parameters() -> None:
    alpaca, transport = _alpaca()
    for _ in range(5):
        transport.enqueue(json_response({}))
    alpaca.get_latest_quote('AAPL')
    alpaca.get_latest_quote('AAPL', feed='sip')
    alpaca.get_latest_trade('AAPL')
    alpaca.get_latest_trade('AAPL', feed='iex')
    alpaca.get_bars(
        'AAPL', timeframe='1Day', start='2026-01-01', end='2026-02-01', limit=10_000, feed='iex'
    )
    quote, quote_feed, trade, trade_feed, bars = transport.requests
    assert quote.params == {}
    assert quote_feed.params == {'feed': 'sip'}
    assert trade.url == f'{DATA}/v2/stocks/AAPL/trades/latest'
    assert trade.params == {}
    assert trade_feed.params == {'feed': 'iex'}
    assert bars.params == {
        'timeframe': '1Day',
        'limit': 10_000,
        'feed': 'iex',
        'start': '2026-01-01',
        'end': '2026-02-01',
    }
    with pytest.raises(ValueError, match='symbol must be a non-empty string'):
        alpaca.get_latest_quote('')
    with pytest.raises(ValueError, match='symbol must be a non-empty string'):
        alpaca.get_latest_trade('')
    with pytest.raises(ValueError, match='symbol and timeframe must be non-empty'):
        alpaca.get_bars('', timeframe='1Day')
    with pytest.raises(ValueError, match='symbol and timeframe must be non-empty'):
        alpaca.get_bars('AAPL', timeframe='')
    for bad in (0, 10_001):
        with pytest.raises(ValueError, match='limit must be between 1 and 10000'):
            alpaca.get_bars('AAPL', timeframe='1Day', limit=bad)
