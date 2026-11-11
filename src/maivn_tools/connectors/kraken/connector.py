"""Kraken Spot REST API connector.

Private endpoints require an API key and a signed, always-increasing
nonce. Given ``api_key`` and ``api_secret``, this connector signs them
itself (``API-Key`` and ``API-Sign`` headers); a caller can still pass
its own :class:`AuthStrategy`. Public market-data endpoints are not
signed.

Order tools place real orders against the authenticated Kraken
account and are marked destructive. Kraken has no separate sandbox
host — pass ``validate=True`` to :meth:`add_order` to dry-run an order
without submitting it.
"""
# pyright: strict

from __future__ import annotations

import base64
import hashlib
import hmac
import threading
import time
import urllib.parse
from typing import Any, cast

from maivn import toolify, toolset

from ...auth.base import AuthStrategy, NoAuth
from ...core.connections import ConnectionMetadata
from ...core.metadata import AuthMode, ProviderCapability, ProviderMetadata
from ...core.permissions import PermissionFlag, PermissionSet
from ...runtime.http import HttpClient, HttpTransport
from ...runtime._payloads import require, without_none


def _form_body(params: dict[str, Any]) -> bytes:
    """Form-encode private POST parameters into a request body.

    Kraken Spot REST requires private POST parameters (including ``nonce``)
    to be sent as an ``application/x-www-form-urlencoded`` request body, and
    the ``API-Sign`` signature is computed over ``nonce + urlencode(body)``.
    Sending them via ``params=`` would place them in the URL query string with
    an empty body, breaking both the body contract and the signing recipe.
    """
    return urllib.parse.urlencode(params, doseq=True).encode('utf-8')


class _KrakenSigner(AuthStrategy):
    """Sign private requests: ``API-Sign`` over the exact form body sent."""

    mode = AuthMode.API_KEY

    def __init__(self, api_key: str, api_secret: str) -> None:
        self._api_key = api_key
        self._secret = base64.b64decode(api_secret, validate=True)

    def apply(self, request: dict[str, Any]) -> dict[str, Any]:
        body = request.get('data')
        if not isinstance(body, bytes):
            return request
        nonce = dict(urllib.parse.parse_qsl(body.decode('utf-8'))).get('nonce')
        if nonce is None:
            return request
        path = urllib.parse.urlsplit(str(request.get('url', ''))).path
        # HMAC-SHA512(decoded secret, URI path + SHA256(nonce + POST body)).
        digest = hashlib.sha256(nonce.encode('utf-8') + body).digest()
        signature = hmac.new(self._secret, path.encode('utf-8') + digest, hashlib.sha512)
        headers = dict(request.get('headers') or {})
        headers['API-Key'] = self._api_key
        headers['API-Sign'] = base64.b64encode(signature.digest()).decode('ascii')
        request['headers'] = headers
        return request


def _select_id_from_value(
    value: Any,
    keys: tuple[str, ...],
) -> str | None:
    """Walk a dict/list/string structure and return the first matching ID."""
    if isinstance(value, str):
        text = value.strip()
        return text or None
    if isinstance(value, dict):
        mapping = cast('dict[str, object]', value)
        for key in keys:
            candidate = mapping.get(key)
            if isinstance(candidate, str):
                text = candidate.strip()
                if text:
                    return text
        for nested in mapping.values():
            if isinstance(nested, dict | list | tuple):
                resolved = _select_id_from_value(nested, keys)
                if resolved is not None:
                    return resolved
        return None
    if isinstance(value, list | tuple):
        sequence = cast('list[object] | tuple[object, ...]', value)
        for item in sequence:
            resolved = _select_id_from_value(item, keys)
            if resolved is not None:
                return resolved
    return None


@toolset(prefix='kraken')
class KrakenToolSet:
    """A connector for Kraken Spot REST.

    Args:
        api_key: Kraken API key (sent as ``API-Key`` on private calls).
        api_secret: Kraken private key (base64), used to sign private
            calls. Give both or neither.
        auth: Optional custom :class:`AuthStrategy`; takes precedence over
            ``api_key``/``api_secret``.

    Each instance sends its own always-increasing millisecond nonce, so one
    API key should be used by one instance at a time.
    """

    metadata = ProviderMetadata(
        name='kraken',
        display_name='Kraken',
        version='0.1.0',
        description='Balances, ledgers, trades, orders, and market data.',
        auth_modes=(AuthMode.CUSTOM,),
        capabilities=frozenset({ProviderCapability.READ, ProviderCapability.WRITE}),
        documentation_url='https://docs.kraken.com/api/docs',
        homepage_url='https://www.kraken.com/',
        tags=('trading', 'crypto'),
    )

    def __init__(
        self,
        *,
        api_key: str | None = None,
        api_secret: str | None = None,
        auth: AuthStrategy | None = None,
        base_url: str = 'https://api.kraken.com',
        transport: HttpTransport | None = None,
        connection: ConnectionMetadata | None = None,
    ) -> None:
        if bool(api_key) != bool(api_secret):
            raise ValueError('api_key and api_secret are both required to sign')
        self.connection = connection
        self._nonce_lock = threading.Lock()
        self._last_nonce = 0
        if auth is None:
            auth = _KrakenSigner(api_key, api_secret) if api_key and api_secret else NoAuth()
        self._client = HttpClient(
            base_url=base_url.rstrip('/'),
            auth=auth,
            transport=transport,
            default_headers={'Accept': 'application/json'},
        )

    @property
    def client(self) -> HttpClient:
        return self._client

    def _nonce(self) -> str:
        """Return a millisecond nonce above every earlier one (Kraken refuses a repeat)."""
        with self._nonce_lock:
            self._last_nonce = max(round(time.time() * 1000), self._last_nonce + 1)
            return str(self._last_nonce)

    # MARK: - Public

    @toolify(permissions=PermissionSet(PermissionFlag.READ))
    def server_time(self) -> dict[str, Any]:
        """Return Kraken server time (unix and RFC1123).

        Useful for clock-drift checks before signing nonced requests.
        """
        return self._client.get('/0/public/Time').json()

    @toolify(permissions=PermissionSet(PermissionFlag.READ))
    def system_status(self) -> dict[str, Any]:
        """Return Kraken system status (``online``/``maintenance``/etc).

        Check this if write tools start failing — Kraken sometimes goes
        into ``cancel_only`` or ``post_only`` modes during maintenance.
        """
        return self._client.get('/0/public/SystemStatus').json()

    @toolify(permissions=PermissionSet(PermissionFlag.READ))
    def get_assets(self) -> dict[str, Any]:
        """List every supported asset on Kraken.

        Returns ``{"result": {"<asset>": {...}}}`` — Kraken uses
        prefixed asset codes (e.g. ``"XXBT"`` for BTC, ``"ZUSD"`` for
        USD).
        """
        return self._client.get('/0/public/Assets').json()

    @toolify(permissions=PermissionSet(PermissionFlag.READ))
    def get_asset_pairs(self, *, pair: str | None = None) -> dict[str, Any]:
        """List asset pairs, optionally filtered to a single pair.

        Returns ``{"result": {"<pair>": {...}}}``. Pair codes are
        Kraken-prefixed (e.g. ``"XXBTZUSD"`` for BTC/USD) — use this
        tool to discover the right pair string.
        """
        params: dict[str, Any] = {}
        if pair is not None:
            params['pair'] = pair
        return self._client.get(
            '/0/public/AssetPairs',
            params=params or None,
        ).json()

    @toolify(permissions=PermissionSet(PermissionFlag.READ))
    def get_ticker(self, pair: str) -> dict[str, Any]:
        """Get latest ticker info for a Kraken pair (best bid/ask, last, vwap).

        ``pair`` is the Kraken pair code (e.g. ``"XXBTZUSD"`` or its
        ``"BTCUSD"`` alias).
        """
        if not pair:
            raise ValueError('pair must be a non-empty string')
        return self._client.get(
            '/0/public/Ticker',
            params={'pair': pair},
        ).json()

    @toolify(permissions=PermissionSet(PermissionFlag.READ))
    def get_ohlc(
        self,
        *,
        pair: str,
        interval: int = 1,
        since: int | None = None,
    ) -> dict[str, Any]:
        """Get OHLC candles for a Kraken pair.

        ``interval`` is in minutes — Kraken supports 1, 5, 15, 30, 60,
        240, 1440, 10080, 21600. ``since`` is a unix timestamp for
        incremental fetches.
        """
        if not pair:
            raise ValueError('pair must be a non-empty string')
        params: dict[str, Any] = {'pair': pair, 'interval': interval}
        if since is not None:
            params['since'] = since
        return self._client.get(
            '/0/public/OHLC',
            params=params,
        ).json()

    @toolify(permissions=PermissionSet(PermissionFlag.READ))
    def get_order_book(self, *, pair: str, count: int = 25) -> dict[str, Any]:
        """Get the order book for a Kraken pair.

        Returns ``{"result": {"<pair>": {"asks": [...], "bids": [...]}}}``.
        Default ``count`` is 25 levels per side (Kraken max 500).
        """
        if not pair:
            raise ValueError('pair must be a non-empty string')
        if count < 1 or count > 500:
            raise ValueError('count must be between 1 and 500')
        return self._client.get(
            '/0/public/Depth',
            params={'pair': pair, 'count': count},
        ).json()

    # MARK: - Private

    @toolify(permissions=PermissionSet(PermissionFlag.READ))
    def get_balance(self) -> dict[str, Any]:
        """Return account balances (one per asset).

        Returns ``{"result": {"<asset>": "<amount string>"}}``. Signed.
        """
        return self._client.post(
            '/0/private/Balance',
            data=_form_body({'nonce': self._nonce()}),
            headers={'Content-Type': 'application/x-www-form-urlencoded'},
        ).json()

    @toolify(permissions=PermissionSet(PermissionFlag.READ))
    def open_orders(
        self,
        *,
        include_ids: bool = False,
        raw: bool = False,
    ) -> dict[str, Any]:
        """List open orders on the account.

        Best first tool for Kraken order triage. Returns compact
        summaries with ``order_ref`` plus ``pair``, ``side`` (``type``
        from Kraken), ``ordertype``, ``status``, ``volume``,
        ``volume_executed``, ``price``, and ``opentm`` (unix open
        time).

        The Kraken ``txid`` (the handle :meth:`cancel_order` needs) is
        hidden by default — set ``include_ids=True`` to expose it.
        ``raw=True`` returns the unmodified Kraken response.
        """
        payload: dict[str, Any] = self._client.post(
            '/0/private/OpenOrders',
            data=_form_body({'nonce': self._nonce()}),
            headers={'Content-Type': 'application/x-www-form-urlencoded'},
        ).json()
        if raw:
            return payload
        result = payload.get('result')
        result_map = cast('dict[str, object]', result) if isinstance(result, dict) else None
        open_orders = result_map.get('open') if result_map is not None else None
        if not isinstance(open_orders, dict):
            return {'orders': [], 'count': 0}
        open_orders_map = cast('dict[str, object]', open_orders)
        summaries: list[dict[str, Any]] = []
        for index, (txid, order) in enumerate(open_orders_map.items(), start=1):
            if not isinstance(order, dict):
                continue
            order_map = cast('dict[str, object]', order)
            raw_descr = order_map.get('descr')
            descr = cast('dict[str, object]', raw_descr) if isinstance(raw_descr, dict) else {}
            summary: dict[str, Any] = {
                'order_ref': f'order_{index}',
                'pair': descr.get('pair', ''),
                'side': descr.get('type'),
                'ordertype': descr.get('ordertype'),
                'status': order_map.get('status'),
                'volume': order_map.get('vol'),
                'volume_executed': order_map.get('vol_exec'),
                'price': descr.get('price'),
                'opentm': order_map.get('opentm'),
            }
            if include_ids:
                summary['txid'] = txid
            summaries.append(summary)
        return {
            'orders': summaries,
            'count': len(summaries),
        }

    @toolify(permissions=PermissionSet(PermissionFlag.READ))
    def closed_orders(
        self,
        *,
        start: int | None = None,
        end: int | None = None,
        ofs: int | None = None,
    ) -> dict[str, Any]:
        """List closed orders within an optional time range.

        Returns Kraken's raw ``{"result": {"closed": {"<txid>": {...}},
        "count": N}}``. ``start``/``end`` are unix timestamps; ``ofs``
        is a pagination offset.
        """
        params: dict[str, Any] = {
            'nonce': self._nonce(),
            **without_none({'start': start, 'end': end, 'ofs': ofs}),
        }
        return self._client.post(
            '/0/private/ClosedOrders',
            data=_form_body(params),
            headers={'Content-Type': 'application/x-www-form-urlencoded'},
        ).json()

    @toolify(permissions=PermissionSet(PermissionFlag.WRITE), destructive=True)
    def add_order(
        self,
        *,
        pair: str,
        type: str,
        ordertype: str,
        volume: str,
        price: str | None = None,
        leverage: str | None = None,
        validate: bool = False,
    ) -> dict[str, Any]:
        """Place an order. Destructive — places real orders.

        Confirm with the user before calling. ``type`` is ``"buy"`` or
        ``"sell"``. ``ordertype`` is one of Kraken's order types
        (``"market"``, ``"limit"``, ``"stop-loss"``, etc.).
        ``validate=True`` runs a dry-run that does not submit the order
        (recommended for testing). Returns Kraken's ack with ``descr``
        and ``txid`` (when placed).
        """
        require(pair=pair, type=type, ordertype=ordertype, volume=volume)
        params: dict[str, Any] = {
            'nonce': self._nonce(),
            'pair': pair,
            'type': type,
            'ordertype': ordertype,
            'volume': volume,
            **without_none({'price': price, 'leverage': leverage}),
        }
        if validate:
            params['validate'] = 'true'
        return self._client.post(
            '/0/private/AddOrder',
            data=_form_body(params),
            headers={'Content-Type': 'application/x-www-form-urlencoded'},
        ).json()

    @toolify(permissions=PermissionSet(PermissionFlag.WRITE), destructive=True)
    def cancel_order(self, *, txid: Any) -> dict[str, Any]:
        """Cancel an order. Destructive.

        Accepts either a raw Kraken ``txid`` string or an order dict
        returned by :meth:`open_orders` (with ``include_ids=True``).
        Returns Kraken's ``{"result": {"count": N}}`` ack.
        """
        resolved = _select_id_from_value(txid, ('txid', 'order_id', 'id'))
        if not resolved:
            raise ValueError('txid must be a non-empty string or order dict with txid')
        return self._client.post(
            '/0/private/CancelOrder',
            data=_form_body({'nonce': self._nonce(), 'txid': resolved}),
            headers={'Content-Type': 'application/x-www-form-urlencoded'},
        ).json()

    @toolify(permissions=PermissionSet(PermissionFlag.READ))
    def list_ledgers(self) -> dict[str, Any]:
        """List ledger entries (deposits, withdrawals, fees, trades).

        Returns Kraken's raw ledgers payload.
        """
        return self._client.post(
            '/0/private/Ledgers',
            data=_form_body({'nonce': self._nonce()}),
            headers={'Content-Type': 'application/x-www-form-urlencoded'},
        ).json()

    @toolify(permissions=PermissionSet(PermissionFlag.READ))
    def trade_history(self) -> dict[str, Any]:
        """List trade history (filled orders) for the account.

        Returns Kraken's raw trades-history payload.
        """
        return self._client.post(
            '/0/private/TradesHistory',
            data=_form_body({'nonce': self._nonce()}),
            headers={'Content-Type': 'application/x-www-form-urlencoded'},
        ).json()
