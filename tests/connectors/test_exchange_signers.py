# pyright: strict
"""Binance and Kraken sign their own private requests (U06-D19).

The vectors are the providers' published signing examples: Binance's
"SIGNED Endpoint Examples" (HMAC SHA256) and Kraken's "Authentication"
API-Sign example.
"""

from __future__ import annotations

import inspect
import time
from urllib.parse import parse_qsl, urlencode

import pytest

from maivn_tools.connectors.binance import BinanceToolSet
from maivn_tools.connectors.kraken import KrakenToolSet
from maivn_tools.testing import MockTransport, json_response
from maivn_tools.testing.transport import RecordedRequest

BINANCE_KEY = 'vmPUZE6mv9SD5VNHk4HlWFsOr6aKE2zvsw0MuIgwCIPy6utIco14y7Ju91duEh8A'
BINANCE_SECRET = 'NhqPtmdSJYdKjVHjA7PZj4Mge3R5YNiP1e3UZjInClVN65XAbvqqM6A7H5fATj0j'
BINANCE_QUERY = (
    'symbol=LTCBTC&side=BUY&type=LIMIT&timeInForce=GTC&quantity=1&price=0.1'
    '&recvWindow=5000&timestamp=1499827319559'
)
BINANCE_SIGNATURE = 'c8db56825ae71d6d79447849e617115f4a920fa2acdcab2b053c4b2838bd6b71'

KRAKEN_SECRET = (
    'kQH5HW/8p1uGOVjbgWA7FunAmGO8lsSUXNsu3eow76sz84Q18fWxnyRzBHCd3pd5nE9qa99HAZtuZuj6F1huXg=='
)
KRAKEN_BODY = b'nonce=1616492376594&ordertype=limit&pair=XBTUSD&price=37500&type=buy&volume=1.25'
KRAKEN_SIGNATURE = (
    '4/dpxb3iT4tp/ZCVEwSnEsLxx0bqyhLpdfOpc6fn7OR8+UClSV5n9E6aSS8MPtnRfp32bAb0nmbRn6H8ndwLUQ=='
)

SIGNED_BINANCE_TOOLS = ('account', 'list_open_orders', 'new_order', 'cancel_order')


def _query(request: RecordedRequest) -> str:
    """Return the query string the real transport sends for ``request``."""
    return urlencode(request.params, doseq=True)


# MARK: - Binance


def _binance() -> tuple[BinanceToolSet, MockTransport]:
    transport = MockTransport()
    for _ in range(3):
        transport.enqueue(json_response({}))
    return (
        BinanceToolSet(api_key=BINANCE_KEY, api_secret=BINANCE_SECRET, transport=transport),
        transport,
    )


def test_binance_signs_the_published_example_query() -> None:
    binance, transport = _binance()

    binance.client.post('/api/v3/order', params=dict(parse_qsl(BINANCE_QUERY)))

    request = transport.requests[0]
    assert _query(request) == f'{BINANCE_QUERY}&signature={BINANCE_SIGNATURE}'
    assert request.headers['X-MBX-APIKEY'] == BINANCE_KEY


@pytest.mark.parametrize('tool', SIGNED_BINANCE_TOOLS)
def test_signed_binance_tools_no_longer_ask_for_a_timestamp_or_signature(tool: str) -> None:
    parameters = inspect.signature(getattr(BinanceToolSet, tool)).parameters

    assert 'timestamp' not in parameters
    assert 'signature' not in parameters


def test_a_signed_binance_tool_adds_the_time_and_a_signature_last(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(time, 'time', lambda: 1499827319.559)
    binance, transport = _binance()

    binance.account(recv_window=5000)

    query = parse_qsl(_query(transport.requests[0]))
    assert [key for key, _ in query] == ['recvWindow', 'timestamp', 'signature']
    assert dict(query)['timestamp'] == '1499827319559'


def test_public_binance_tools_are_not_signed() -> None:
    binance, transport = _binance()

    binance.server_time()

    assert _query(transport.requests[0]) == ''
    assert transport.requests[0].headers['X-MBX-APIKEY'] == BINANCE_KEY


# MARK: - Kraken


def _kraken() -> tuple[KrakenToolSet, MockTransport]:
    transport = MockTransport()
    for _ in range(3):
        transport.enqueue(json_response({'result': {}}))
    return (
        KrakenToolSet(api_key='kraken-key', api_secret=KRAKEN_SECRET, transport=transport),
        transport,
    )


def test_kraken_signs_the_published_example_body() -> None:
    kraken, transport = _kraken()

    kraken.client.post(
        '/0/private/AddOrder',
        data=KRAKEN_BODY,
        headers={'Content-Type': 'application/x-www-form-urlencoded'},
    )

    headers = transport.requests[0].headers
    assert headers['API-Key'] == 'kraken-key'
    assert headers['API-Sign'] == KRAKEN_SIGNATURE


def test_kraken_nonces_increase_even_within_one_millisecond(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(time, 'time', lambda: 1616492376.594)
    kraken, transport = _kraken()

    kraken.get_balance()
    kraken.list_ledgers()
    kraken.trade_history()

    nonces = [int(dict(parse_qsl((r.data or b'').decode()))['nonce']) for r in transport.requests]
    assert nonces == [1616492376594, 1616492376595, 1616492376596]


def test_public_kraken_tools_are_not_signed() -> None:
    kraken, transport = _kraken()

    kraken.server_time()

    assert 'API-Sign' not in transport.requests[0].headers


def test_kraken_needs_both_halves_of_a_key() -> None:
    with pytest.raises(ValueError, match='api_key and api_secret'):
        KrakenToolSet(api_key='kraken-key')


def test_a_kraken_body_without_a_nonce_is_not_signed() -> None:
    kraken, transport = _kraken()

    kraken.client.post('/0/private/Balance', data=b'asset=XBT')

    assert 'API-Sign' not in transport.requests[0].headers


def test_a_kraken_secret_that_is_not_base64_is_refused() -> None:
    with pytest.raises(ValueError):
        KrakenToolSet(api_key='kraken-key', api_secret='not base64!')
