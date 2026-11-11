# pyright: strict
"""Characterization tests for the Schwab connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.schwab import SchwabToolSet
from maivn_tools.runtime.http import HttpResponse
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://api.schwabapi.com'


def _sw(*bodies: Any) -> tuple[SchwabToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(body if isinstance(body, HttpResponse) else json_response(body))
    return SchwabToolSet(access_token='sw-fake', transport=transport), transport


def test_constructor_auth_and_validation() -> None:
    sw, transport = _sw([])
    sw.list_accounts()
    assert transport.requests[0].url == f'{BASE}/trader/v1/accounts'
    assert transport.requests[0].headers['Authorization'] == 'Bearer sw-fake'
    assert sw.client.auth is not None
    with pytest.raises(ValueError, match='access_token is required'):
        SchwabToolSet(access_token='')


# MARK: - Accounts


def test_list_accounts_summaries() -> None:
    sw, transport = _sw(
        [
            {
                'securitiesAccount': {
                    'accountNumber': '1234',
                    'type': 'MARGIN',
                    'roundTrips': 0,
                    'isDayTrader': False,
                    'currentBalances': {'cashBalance': 10.5},
                    'hashValue': 'HASH1',
                }
            },
            'junk',
            {'accountNumber': '5678', 'accountHash': 'HASH2'},
        ],
        [],
        {'not': 'a list'},
        [{'raw': 1}],
    )
    result = sw.list_accounts(fields=['positions'], include_ids=True)
    assert transport.requests[0].params == {'fields': 'positions'}
    assert result['count'] == 2
    assert result['accounts'][0] == {
        'account_ref': 'account_1',
        'account_number': '1234',
        'type': 'MARGIN',
        'round_trips': 0,
        'is_day_trader': False,
        'balances': {'cashBalance': 10.5},
        'account_hash': 'HASH1',
    }
    assert result['accounts'][1]['account_ref'] == 'account_3'
    assert result['accounts'][1]['account_number'] == '5678'
    assert result['accounts'][1]['account_hash'] == 'HASH2'
    plain = sw.list_accounts()
    assert transport.requests[1].params == {}
    assert plain == {'accounts': [], 'count': 0}
    assert sw.list_accounts() == {'accounts': [], 'count': 0}
    assert sw.list_accounts(raw=True) == [{'raw': 1}]


def test_account_summaries_hide_the_hash_by_default() -> None:
    sw, _ = _sw([{'securitiesAccount': {'accountNumber': '1', 'hashValue': 'SECRET'}}])
    assert 'account_hash' not in sw.list_accounts()['accounts'][0]


def test_get_account() -> None:
    sw, transport = _sw({}, {})
    sw.get_account('HASH1', fields=['positions', 'orders'])
    sw.get_account('HASH1')
    assert transport.requests[0].url == f'{BASE}/trader/v1/accounts/HASH1'
    assert transport.requests[0].params == {'fields': 'positions,orders'}
    assert transport.requests[1].params == {}
    with pytest.raises(ValueError, match='account_hash must be a non-empty string'):
        sw.get_account('')


# MARK: - Orders


def test_list_orders_summaries() -> None:
    sw, transport = _sw(
        [
            {
                'orderId': 99,
                'quantity': 5,
                'filledQuantity': 5,
                'orderType': 'LIMIT',
                'status': 'FILLED',
                'price': 10.0,
                'duration': 'DAY',
                'enteredTime': 't',
                'orderLegCollection': [
                    {'instruction': 'BUY', 'instrument': {'symbol': 'ABC'}},
                    {'instruction': 'SELL', 'instrument': {'symbol': 'XYZ'}},
                ],
            },
            'junk',
            {'orderId': 100, 'orderLegCollection': ['junk']},
            {'orderLegCollection': [{'instruction': 'SELL', 'instrument': 'bad'}]},
            {'orderLegCollection': 'bad'},
        ],
        [{'orderId': 1}],
        {'not': 'a list'},
        [{'raw': 1}],
    )
    result = sw.list_orders(
        'HASH1',
        from_entered_time='2026-01-01T00:00:00Z',
        to_entered_time='2026-02-01T00:00:00Z',
        status='FILLED',
        max_results=3000,
        include_ids=True,
    )
    request = transport.requests[0]
    assert request.url == f'{BASE}/trader/v1/accounts/HASH1/orders'
    assert request.params == {
        'fromEnteredTime': '2026-01-01T00:00:00Z',
        'toEnteredTime': '2026-02-01T00:00:00Z',
        'maxResults': 3000,
        'status': 'FILLED',
    }
    assert result['count'] == 4
    assert result['account_hash_used'] is True
    assert result['orders'][0] == {
        'order_ref': 'order_1',
        'symbol': 'ABC',
        'side': 'BUY',
        'quantity': 5,
        'filled_quantity': 5,
        'order_type': 'LIMIT',
        'status': 'FILLED',
        'price': 10.0,
        'duration': 'DAY',
        'entered_time': 't',
        'order_id': 99,
    }
    assert result['orders'][1]['order_ref'] == 'order_3'
    assert result['orders'][1]['symbol'] == ''
    assert result['orders'][1]['side'] is None
    assert result['orders'][2]['symbol'] == ''
    assert result['orders'][2]['side'] == 'SELL'
    assert result['orders'][3]['symbol'] == ''
    args: dict[str, Any] = {
        'from_entered_time': 'a',
        'to_entered_time': 'b',
    }
    plain = sw.list_orders('HASH1', **args)
    assert transport.requests[1].params == {
        'fromEnteredTime': 'a',
        'toEnteredTime': 'b',
        'maxResults': 25,
    }
    assert 'order_id' not in plain['orders'][0]
    assert sw.list_orders('HASH1', **args)['count'] == 0
    assert sw.list_orders('HASH1', raw=True, **args) == [{'raw': 1}]


def test_list_orders_validation() -> None:
    sw, transport = _sw()
    ok: dict[str, Any] = {'from_entered_time': 'a', 'to_entered_time': 'b'}
    with pytest.raises(ValueError, match=r'account_hash \+ from/to times must be non-empty'):
        sw.list_orders('', **ok)
    with pytest.raises(ValueError, match=r'account_hash \+ from/to times must be non-empty'):
        sw.list_orders('H', from_entered_time='', to_entered_time='b')
    with pytest.raises(ValueError, match=r'account_hash \+ from/to times must be non-empty'):
        sw.list_orders('H', from_entered_time='a', to_entered_time='')
    for bad in (0, 3001):
        with pytest.raises(ValueError, match='max_results must be between 1 and 3000'):
            sw.list_orders('H', max_results=bad, **ok)
    assert transport.requests == []


def test_place_and_cancel_order() -> None:
    sw, transport = _sw(
        HttpResponse(
            status=201,
            headers={'Location': f'{BASE}/trader/v1/accounts/H/orders/555'},
            body=b'',
            url='u',
        ),
        HttpResponse(status=200, headers={}, body=b'', url='u'),
        HttpResponse(status=200, headers={}, body=b'', url='u'),
        HttpResponse(status=200, headers={}, body=b'', url='u'),
    )
    order = {'orderType': 'MARKET', 'session': 'NORMAL', 'duration': 'DAY'}
    placed = sw.place_order('H', order)
    assert placed['status'] == 201
    assert placed['headers']['Location'].endswith('/orders/555')
    place = transport.requests[0]
    assert (place.method, place.url, place.json_body) == (
        'POST',
        f'{BASE}/trader/v1/accounts/H/orders',
        order,
    )
    assert sw.cancel_order('H', {'orderId': 555}) == {'id': '555', 'cancelled': True, 'status': 200}
    assert sw.cancel_order('H', 556)['id'] == '556'
    assert sw.cancel_order('H', {'wrapper': [{'id': ' 557 '}]}) == {
        'id': '557',
        'cancelled': True,
        'status': 200,
    }
    for request, order_id in zip(transport.requests[1:], ('555', '556', '557'), strict=True):
        assert (request.method, request.url) == (
            'DELETE',
            f'{BASE}/trader/v1/accounts/H/orders/{order_id}',
        )
    with pytest.raises(ValueError, match='account_hash and payload must be non-empty'):
        sw.place_order('', order)
    with pytest.raises(ValueError, match='account_hash and payload must be non-empty'):
        sw.place_order('H', {})


_BAD_ORDERS: list[Any] = [None, '', '   ', 0, True, {}, {'orderId': 0}, {'id': ''}, [], [None], 1.5]


@pytest.mark.parametrize('order', _BAD_ORDERS)
def test_cancel_order_requires_an_id(order: Any) -> None:
    sw, transport = _sw()
    with pytest.raises(ValueError, match='order must be an order id or order dict with an id'):
        sw.cancel_order('H', order)
    assert transport.requests == []


def test_cancel_order_requires_account_hash() -> None:
    sw, transport = _sw()
    with pytest.raises(ValueError, match='account_hash must be a non-empty string'):
        sw.cancel_order('', 5)
    assert transport.requests == []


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
def test_order_id_resolution(order: Any, expected: str) -> None:
    sw, transport = _sw(HttpResponse(status=200, headers={}, body=b'', url='u'))
    assert sw.cancel_order('H', order)['id'] == expected
    assert transport.requests[0].url.endswith(f'/orders/{expected}')


# MARK: - Market data


def test_market_data_endpoints() -> None:
    sw, transport = _sw({}, {}, {}, {}, {}, {}, {}, {})
    sw.get_quotes(['AAA', 'BBB'], fields=['quote', 'fundamental'])
    sw.get_quotes(['AAA'])
    sw.get_option_chains(symbol='AAA', contract_type='PUT', strike_count=5, include_quotes=False)
    sw.get_option_chains(symbol='AAA')
    sw.get_price_history(
        symbol='AAA',
        period_type='day',
        period=5,
        frequency_type='minute',
        frequency=15,
        start_date=1,
        end_date=2,
    )
    sw.get_price_history(symbol='AAA')
    sw.market_hours(['equity', 'option'], date='2026-03-01')
    sw.market_hours(['equity'])
    quotes, quotes_bare, chains, chains_bare, history, history_bare, hours, hours_bare = (
        transport.requests
    )
    assert quotes.url == f'{BASE}/marketdata/v1/quotes'
    assert quotes.params == {'symbols': 'AAA,BBB', 'fields': 'quote,fundamental'}
    assert quotes_bare.params == {'symbols': 'AAA'}
    assert chains.url == f'{BASE}/marketdata/v1/chains'
    assert chains.params == {
        'symbol': 'AAA',
        'contractType': 'PUT',
        'includeQuotes': 'false',
        'strikeCount': 5,
    }
    assert chains_bare.params == {
        'symbol': 'AAA',
        'contractType': 'ALL',
        'includeQuotes': 'true',
    }
    assert history.url == f'{BASE}/marketdata/v1/pricehistory'
    assert history.params == {
        'symbol': 'AAA',
        'periodType': 'day',
        'period': 5,
        'frequencyType': 'minute',
        'frequency': 15,
        'startDate': 1,
        'endDate': 2,
    }
    assert history_bare.params == {'symbol': 'AAA'}
    assert hours.url == f'{BASE}/marketdata/v1/markets'
    assert hours.params == {'markets': 'equity,option', 'date': '2026-03-01'}
    assert hours_bare.params == {'markets': 'equity'}


def test_market_data_validation() -> None:
    sw, transport = _sw()
    with pytest.raises(ValueError, match='symbols must be non-empty'):
        sw.get_quotes([])
    with pytest.raises(ValueError, match='symbol must be a non-empty string'):
        sw.get_option_chains(symbol='')
    with pytest.raises(ValueError, match='contract_type must be CALL/PUT/ALL'):
        sw.get_option_chains(symbol='AAA', contract_type='STRADDLE')
    with pytest.raises(ValueError, match='symbol must be a non-empty string'):
        sw.get_price_history(symbol='')
    with pytest.raises(ValueError, match='markets must be non-empty'):
        sw.market_hours([])
    assert transport.requests == []
