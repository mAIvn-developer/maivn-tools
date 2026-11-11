# pyright: strict
"""Characterization tests for the Kraken connector.

The connector sends form-encoded bodies for the private endpoints, each with
an always-increasing millisecond nonce (U06-D19; the built-in signer is
pinned in tests/connectors/test_exchange_signers.py). These tests pin the
bodies, the content type, and that an injected strategy sees every request.
"""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import parse_qs

import pytest

from maivn_tools.auth.base import AuthStrategy
from maivn_tools.connectors.kraken import KrakenToolSet
from maivn_tools.testing import MockTransport, RecordedRequest, json_response

_BASE = 'https://kraken.example.test'
NOW = 1700000000000


@pytest.fixture(autouse=True)
def frozen_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(time, 'time', lambda: NOW / 1000)


class _Signer(AuthStrategy):
    def apply(self, request: dict[str, Any]) -> dict[str, Any]:
        headers = dict(request.get('headers') or {})
        headers['API-Sign'] = f'sig:{request.get("method")}:{(request.get("data") or b"").decode()}'
        request['headers'] = headers
        return request


def _kr(*bodies: Any, auth: AuthStrategy | None = None) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return KrakenToolSet(auth=auth, base_url=_BASE + '/', transport=transport), transport


def _vals(*values: Any) -> list[Any]:
    return list(values)


def _form(request: RecordedRequest) -> dict[str, str]:
    assert request.data is not None
    assert request.headers['Content-Type'] == 'application/x-www-form-urlencoded'
    return {k: v[0] for k, v in parse_qs(request.data.decode()).items()}


def test_unauthenticated_by_default_and_injected_auth_sees_the_body() -> None:
    tool, transport = _kr({'result': {}})
    tool.get_balance()
    assert 'API-Sign' not in transport.requests[0].headers
    assert tool.client is tool.client
    signed, transport2 = _kr({'result': {}}, auth=_Signer())
    signed.get_balance()
    assert transport2.requests[0].headers['API-Sign'] == f'sig:POST:nonce={NOW}'
    default = MockTransport()
    default.enqueue(json_response({}))
    KrakenToolSet(transport=default).server_time()
    assert default.requests[0].url == 'https://api.kraken.com/0/public/Time'


def test_public_requests() -> None:
    tool, transport = _kr(*[{}] * 9)
    tool.server_time()
    tool.system_status()
    tool.get_assets()
    tool.get_asset_pairs()
    tool.get_asset_pairs(pair='XBTUSD')
    tool.get_ticker('XBTUSD')
    tool.get_ohlc(pair='XBTUSD')
    tool.get_ohlc(pair='XBTUSD', interval=60, since=1700000000)
    tool.get_order_book(pair='XBTUSD')
    got = [(r.method, r.url.removeprefix(_BASE), r.params) for r in transport.requests]
    assert got == [
        ('GET', '/0/public/Time', {}),
        ('GET', '/0/public/SystemStatus', {}),
        ('GET', '/0/public/Assets', {}),
        ('GET', '/0/public/AssetPairs', {}),
        ('GET', '/0/public/AssetPairs', {'pair': 'XBTUSD'}),
        ('GET', '/0/public/Ticker', {'pair': 'XBTUSD'}),
        ('GET', '/0/public/OHLC', {'pair': 'XBTUSD', 'interval': 1}),
        ('GET', '/0/public/OHLC', {'pair': 'XBTUSD', 'interval': 60, 'since': 1700000000}),
        ('GET', '/0/public/Depth', {'pair': 'XBTUSD', 'count': 25}),
    ]


def test_order_book_count_boundaries_and_required_pairs() -> None:
    tool, transport = _kr({}, {})
    for bad in (0, 501):
        with pytest.raises(ValueError, match='count must be between 1 and 500'):
            tool.get_order_book(pair='XBTUSD', count=bad)
    tool.get_order_book(pair='XBTUSD', count=1)
    tool.get_order_book(pair='XBTUSD', count=500)
    assert [r.params['count'] for r in transport.requests] == [1, 500]
    for call in (
        lambda: tool.get_ticker(''),
        lambda: tool.get_ohlc(pair=''),
        lambda: tool.get_order_book(pair=''),
    ):
        with pytest.raises(ValueError, match='pair must be a non-empty string'):
            call()
    assert len(transport.requests) == 2


def test_private_reads_are_form_posts() -> None:
    tool, transport = _kr(*[{'result': {}}] * 5)
    tool.get_balance()
    tool.list_ledgers()
    tool.trade_history()
    tool.closed_orders()
    tool.closed_orders(start=1, end=2, ofs=3)
    got = [(r.method, r.url.removeprefix(_BASE), _form(r)) for r in transport.requests]
    assert got == [
        ('POST', '/0/private/Balance', {'nonce': str(NOW)}),
        ('POST', '/0/private/Ledgers', {'nonce': str(NOW + 1)}),
        ('POST', '/0/private/TradesHistory', {'nonce': str(NOW + 2)}),
        ('POST', '/0/private/ClosedOrders', {'nonce': str(NOW + 3)}),
        (
            'POST',
            '/0/private/ClosedOrders',
            {'nonce': str(NOW + 4), 'start': '1', 'end': '2', 'ofs': '3'},
        ),
    ]
    assert all(r.json_body is None for r in transport.requests)


def test_open_orders_summary_raw_and_odd_payloads() -> None:
    order = {
        'status': 'open',
        'vol': '1.0',
        'vol_exec': '0.5',
        'opentm': 1700000000.5,
        'descr': {'pair': 'XBTUSD', 'type': 'buy', 'ordertype': 'limit', 'price': '30000'},
    }
    tool, transport = _kr(
        {'result': {'open': {'OABC-1': order, 'OABC-2': 'junk', 'OABC-3': {}}}},
        {'result': {'open': {'OABC-1': order}}},
        {'raw': True},
        {'result': {'open': 'oops'}},
        {'result': 'oops'},
        {'result': {}},
    )
    result = tool.open_orders(include_ids=True)
    assert (transport.requests[0].method, transport.requests[0].url) == (
        'POST',
        f'{_BASE}/0/private/OpenOrders',
    )
    assert _form(transport.requests[0]) == {'nonce': str(NOW)}
    assert result['count'] == 2
    assert result['orders'][0] == {
        'order_ref': 'order_1',
        'pair': 'XBTUSD',
        'side': 'buy',
        'ordertype': 'limit',
        'status': 'open',
        'volume': '1.0',
        'volume_executed': '0.5',
        'price': '30000',
        'opentm': 1700000000.5,
        'txid': 'OABC-1',
    }
    assert result['orders'][1]['order_ref'] == 'order_3'
    assert result['orders'][1]['pair'] == ''
    assert result['orders'][1]['txid'] == 'OABC-3'
    plain = tool.open_orders()
    assert 'txid' not in plain['orders'][0]
    assert tool.open_orders(raw=True) == {'raw': True}
    for _ in range(3):
        assert tool.open_orders() == {'orders': [], 'count': 0}


def test_add_order_bodies() -> None:
    tool, transport = _kr({'result': {}}, {'result': {}})
    tool.add_order(pair='XBTUSD', type='buy', ordertype='market', volume='0.01')
    tool.add_order(
        pair='XBTUSD',
        type='sell',
        ordertype='limit',
        volume='0.02',
        price='31000',
        leverage='2:1',
        validate=True,
    )
    first, second = transport.requests
    assert first.url == f'{_BASE}/0/private/AddOrder'
    assert _form(first) == {
        'nonce': str(NOW),
        'pair': 'XBTUSD',
        'type': 'buy',
        'ordertype': 'market',
        'volume': '0.01',
    }
    assert _form(second) == {
        'nonce': str(NOW + 1),
        'pair': 'XBTUSD',
        'type': 'sell',
        'ordertype': 'limit',
        'volume': '0.02',
        'price': '31000',
        'leverage': '2:1',
        'validate': 'true',
    }


def test_add_order_required_fields() -> None:
    tool, transport = _kr()
    for kwargs in (
        {'pair': '', 'type': 'buy', 'ordertype': 'market', 'volume': '1'},
        {'pair': 'X', 'type': '', 'ordertype': 'market', 'volume': '1'},
        {'pair': 'X', 'type': 'buy', 'ordertype': '', 'volume': '1'},
        {'pair': 'X', 'type': 'buy', 'ordertype': 'market', 'volume': ''},
    ):
        with pytest.raises(ValueError, match='pair, type, ordertype, and volume are required'):
            tool.add_order(**kwargs)
    assert transport.requests == []


def test_cancel_order_txid_resolution() -> None:
    tool, transport = _kr(*[{'result': {}}] * 6)
    tool.cancel_order(txid='OABC-1')
    tool.cancel_order(txid='  OABC-2  ')
    tool.cancel_order(txid={'txid': 'OABC-3', 'id': 'ignored'})
    tool.cancel_order(txid={'order_id': 'OABC-4'})
    tool.cancel_order(txid={'wrap': {'id': 'OABC-5'}})
    tool.cancel_order(txid=[{'x': 1}, 'OABC-6'])
    assert [_form(r)['txid'] for r in transport.requests] == [f'OABC-{i}' for i in range(1, 7)]
    assert all(r.url == f'{_BASE}/0/private/CancelOrder' for r in transport.requests)
    for bad in _vals(None, '', '  ', {}, {'txid': ''}, [], 5, [None, {}]):
        with pytest.raises(ValueError, match='txid must be a non-empty string'):
            tool.cancel_order(txid=bad)
    assert len(transport.requests) == 6


def test_cancel_order_skips_unresolvable_nested_values_before_a_match() -> None:
    tool, transport = _kr({'result': {}})
    tool.cancel_order(txid={'first': {'nothing': 1}, 'second': {'id': 'OXYZ-9'}})
    assert _form(transport.requests[0])['txid'] == 'OXYZ-9'
