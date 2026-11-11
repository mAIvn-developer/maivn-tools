# pyright: strict
"""Characterization tests for the Interactive Brokers connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.interactive_brokers import InteractiveBrokersToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://localhost:5000/v1/api'


def _ib(*bodies: Any) -> tuple[InteractiveBrokersToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return InteractiveBrokersToolSet(transport=transport), transport


def test_gateway_url_and_no_credentials_are_sent() -> None:
    ib, transport = _ib({'authenticated': True}, {})
    assert ib.authentication_status() == {'authenticated': True}
    ib.reauthenticate()
    status, reauth = transport.requests
    assert (status.method, status.url, status.json_body) == (
        'POST',
        f'{BASE}/iserver/auth/status',
        {},
    )
    assert (reauth.method, reauth.url) == ('POST', f'{BASE}/iserver/reauthenticate')
    assert 'Authorization' not in status.headers
    assert ib.client.auth is not None
    custom = MockTransport()
    custom.enqueue(json_response([]))
    InteractiveBrokersToolSet(base_url='https://gw.test:5001/', transport=custom).list_accounts()
    assert custom.requests[0].url == 'https://gw.test:5001/v1/api/portfolio/accounts'


# MARK: - Accounts and positions


def test_account_summary_and_validation() -> None:
    ib, transport = _ib({'netliquidation': {}})
    ib.get_account_summary('U1234567')
    assert transport.requests[0].url == f'{BASE}/portfolio/U1234567/summary'
    with pytest.raises(ValueError, match='account_id must be a non-empty string'):
        ib.get_account_summary('')


def test_list_positions_summaries() -> None:
    ib, transport = _ib(
        [
            {
                'conid': 265598,
                'contractDesc': 'AAPL',
                'ticker': 'AAPL.X',
                'position': 10,
                'mktValue': 1800.5,
                'mktPrice': 180.05,
                'avgCost': 150.0,
                'unrealizedPnl': 300.5,
                'assetClass': 'STK',
                'currency': 'USD',
                'listingExchange': 'NASDAQ',
            },
            'junk',
            {'ticker': 'MSFT'},
        ],
        {'not': 'a list'},
        [{'raw': True}],
    )
    result = ib.list_positions('U1', page_id=2, include_ids=True)
    assert transport.requests[0].url == f'{BASE}/portfolio/U1/positions/2'
    assert result['count'] == 2
    assert result['page_id'] == 2
    assert result['account_id'] == 'U1'
    assert result['positions'][0] == {
        'position_ref': 'position_1',
        'symbol': 'AAPL',
        'position': 10,
        'mkt_value': 1800.5,
        'mkt_price': 180.05,
        'avg_cost': 150.0,
        'unrealized_pnl': 300.5,
        'asset_class': 'STK',
        'currency': 'USD',
        'exchange': 'NASDAQ',
        'conid': 265598,
    }
    assert result['positions'][1]['position_ref'] == 'position_3'
    assert result['positions'][1]['symbol'] == 'MSFT'
    plain = ib.list_positions('U1')
    assert transport.requests[1].url == f'{BASE}/portfolio/U1/positions/0'
    assert plain['positions'] == []
    assert ib.list_positions('U1', raw=True) == [{'raw': True}]
    with pytest.raises(ValueError, match='account_id must be a non-empty string'):
        ib.list_positions('')


def test_position_summaries_hide_contract_ids_by_default() -> None:
    ib, _ = _ib([{'conid': 1, 'ticker': 'X'}])
    assert 'conid' not in ib.list_positions('U1')['positions'][0]


# MARK: - Market data


def test_search_snapshot_and_history() -> None:
    ib, transport = _ib({}, {}, {}, {}, {})
    ib.search_contract(symbol='AAPL', name=True, sec_type='STK')
    ib.search_contract(symbol='AAPL')
    ib.market_data_snapshot(conids=[265598, 8314], fields=['31', '84'])
    ib.market_data_snapshot(conids=[265598])
    ib.history(conid=265598, period='1w', bar='1h')
    search, search_bare, snapshot, snapshot_bare, history = transport.requests
    assert (search.method, search.url) == ('POST', f'{BASE}/iserver/secdef/search')
    assert search.json_body == {'symbol': 'AAPL', 'name': True, 'secType': 'STK'}
    assert search_bare.json_body == {'symbol': 'AAPL', 'name': False}
    assert snapshot.url == f'{BASE}/iserver/marketdata/snapshot'
    assert snapshot.params == {'conids': '265598,8314', 'fields': '31,84'}
    assert snapshot_bare.params == {'conids': '265598'}
    assert history.url == f'{BASE}/iserver/marketdata/history'
    assert history.params == {'conid': 265598, 'period': '1w', 'bar': '1h'}
    with pytest.raises(ValueError, match='symbol must be a non-empty string'):
        ib.search_contract(symbol='')
    with pytest.raises(ValueError, match='conids must be non-empty'):
        ib.market_data_snapshot(conids=[])


# MARK: - Orders


def test_preview_and_place_order() -> None:
    ib, transport = _ib({'amount': {}}, [{'order_id': '1'}])
    orders = [{'conid': 265598, 'side': 'BUY', 'orderType': 'MKT', 'quantity': 1}]
    ib.preview_order(account_id='U1', orders=orders)
    ib.place_order(account_id='U1', orders=orders)
    preview, place = transport.requests
    assert (preview.method, preview.url, preview.json_body) == (
        'POST',
        f'{BASE}/iserver/account/U1/orders/whatif',
        {'orders': orders},
    )
    assert (place.method, place.url, place.json_body) == (
        'POST',
        f'{BASE}/iserver/account/U1/orders',
        {'orders': orders},
    )
    for call in (ib.preview_order, ib.place_order):
        with pytest.raises(ValueError, match='account_id and orders must be non-empty'):
            call(account_id='', orders=orders)
        with pytest.raises(ValueError, match='account_id and orders must be non-empty'):
            call(account_id='U1', orders=[])
    assert len(transport.requests) == 2


_ORDER_IDS: list[tuple[Any, str]] = [
    ('abc', 'abc'),
    ('  def  ', 'def'),
    (12, '12'),
    ({'order_id': 1}, '1'),
    ({'orderId': 2}, '2'),
    ({'id': 3}, '3'),
    ({'order_id': 0, 'orderId': 4}, '4'),
    ({'nested': {'id': 5}}, '5'),
    ({'items': [{'x': 1}, {'orderId': 6}]}, '6'),
    ([{'x': 1}, 7], '7'),
    (({'id': '8'},), '8'),
]


@pytest.mark.parametrize(('order', 'expected'), _ORDER_IDS)
def test_cancel_order_id_resolution(order: Any, expected: str) -> None:
    ib, transport = _ib({'msg': 'cancelled'})
    assert ib.cancel_order(account_id='U1', order=order) == {'msg': 'cancelled'}
    request = transport.requests[0]
    assert (request.method, request.url) == (
        'DELETE',
        f'{BASE}/iserver/account/U1/order/{expected}',
    )


_BAD_ORDERS: list[Any] = [None, '', '   ', 0, True, {}, {'orderId': 0}, {'id': ''}, [], [None], 1.5]


@pytest.mark.parametrize('order', _BAD_ORDERS)
def test_cancel_order_requires_an_id(order: Any) -> None:
    ib, transport = _ib()
    with pytest.raises(ValueError, match='order must be an order id or order dict with an id'):
        ib.cancel_order(account_id='U1', order=order)
    assert transport.requests == []


def test_cancel_order_requires_an_account() -> None:
    ib, transport = _ib()
    with pytest.raises(ValueError, match='account_id must be a non-empty string'):
        ib.cancel_order(account_id='', order=5)
    assert transport.requests == []


def test_list_orders_summaries() -> None:
    ib, transport = _ib(
        {
            'orders': [
                {
                    'orderId': 99,
                    'ticker': 'AAPL',
                    'side': 'BUY',
                    'remainingQuantity': 5,
                    'totalSize': 10,
                    'status': 'Submitted',
                    'orderType': 'LMT',
                    'price': 150.0,
                    'avgPrice': 0,
                    'filledQuantity': 5,
                    'timeInForce': 'DAY',
                    'acct': 'U1',
                },
                'junk',
                {'orderId': 100, 'symbol': 'MSFT', 'totalSize': 3},
            ]
        },
        {'orders': 'bad'},
        [1, 2],
        {'orders': [], 'raw': True},
    )
    result = ib.list_orders(include_ids=True)
    assert transport.requests[0].url == f'{BASE}/iserver/account/orders'
    assert result['count'] == 2
    assert result['orders'][0] == {
        'order_ref': 'order_1',
        'symbol': 'AAPL',
        'side': 'BUY',
        'quantity': 5,
        'status': 'Submitted',
        'order_type': 'LMT',
        'limit_price': 150.0,
        'avg_price': 0,
        'filled_quantity': 5,
        'time_in_force': 'DAY',
        'account_id': 'U1',
        'order_id': 99,
    }
    assert result['orders'][1]['order_ref'] == 'order_3'
    assert result['orders'][1]['symbol'] == 'MSFT'
    assert result['orders'][1]['quantity'] == 3
    assert ib.list_orders() == {'orders': [], 'count': 0}
    assert ib.list_orders() == {'orders': [], 'count': 0}
    assert ib.list_orders(raw=True) == {'orders': [], 'raw': True}


def test_order_summaries_hide_order_ids_by_default() -> None:
    ib, _ = _ib({'orders': [{'orderId': 5, 'ticker': 'X'}]})
    assert 'order_id' not in ib.list_orders()['orders'][0]
