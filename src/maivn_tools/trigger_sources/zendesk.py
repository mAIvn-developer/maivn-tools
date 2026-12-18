"""A signed Zendesk ticket event receiver for an existing backend route."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import cast

from maivn.connection_events import TriggerPublisher

from ._state import SourceError

_EVENTS = ('zen:event-type:ticket.created', 'zen:event-type:ticket.status_changed')
_SIGNATURE = 'x-zendesk-webhook-signature'
_TIME = _SIGNATURE + '-timestamp'
_ID = re.compile(r'[1-9][0-9]{0,19}')


def _valid_signature(key: bytes, headers: Iterable[tuple[str, str]], body: bytes) -> bool:
    values: dict[str, str] = {}
    for name, value in headers:
        lower = name.lower()
        if lower not in (_SIGNATURE, _TIME):
            continue
        if lower in values or len(value) > 128 or not value.isascii():
            return False
        values[lower] = value
    timestamp = values.get(_TIME, '')
    try:
        when = datetime.fromisoformat(timestamp)
        if when.tzinfo is None or abs(datetime.now(UTC) - when) > timedelta(minutes=5):
            return False
    except (ValueError, OverflowError):
        return False
    expected = base64.b64encode(
        hmac.digest(key, timestamp.encode() + body, hashlib.sha256)
    ).decode()
    return hmac.compare_digest(expected, values.get(_SIGNATURE, ''))


def _object(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ValueError
    return cast('dict[str,object]', value)


@dataclass(frozen=True, kw_only=True)
class ZendeskTickets:
    """Bind one delivery key, tenant and excluded integration actor to one callback."""

    publisher: TriggerPublisher = field(repr=False)
    signing_secret: bytes = field(repr=False)
    account_id: str
    integration_actor_id: str

    def __post_init__(self) -> None:
        if (
            type(self.signing_secret) is not bytes
            or not self.signing_secret
            or not _ID.fullmatch(self.account_id)
            or not _ID.fullmatch(self.integration_actor_id)
        ):
            raise SourceError('Configure a signing secret, Zendesk account and integration actor.')

    def receive(self, headers: Iterable[tuple[str, str]], body: bytes) -> int:
        """Return an HTTP status for the raw POST. Enforce the size cap before buffering."""
        if len(body) > 256 * 1024:
            return 413
        if not _valid_signature(self.signing_secret, headers, body):
            return 403
        try:
            payload = _object(json.loads(body))
            detail = _object(payload.get('detail'))
        except (ValueError, RecursionError):
            return 400
        if str(payload.get('account_id')) != self.account_id:
            return 403
        identity = payload.get('id')
        ticket = detail.get('id')
        actor = detail.get('actor_id')
        status = detail.get('status')
        if (
            payload.get('type') not in _EVENTS
            or not isinstance(ticket, str)
            or not _ID.fullmatch(ticket)
            or payload.get('subject') != f'zen:ticket:{ticket}'
            or not isinstance(identity, str)
            or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', identity)
            or not isinstance(actor, str)
            or not _ID.fullmatch(actor)
            or not isinstance(status, str)
            or not re.fullmatch(r'[a-zA-Z_-]{1,64}', status)
        ):
            return 400
        if actor == self.integration_actor_id:
            return 204
        try:
            _ = self.publisher.ticket(f'zendesk:{self.account_id}', ticket, identity, status=status)
        except RuntimeError:
            # Zendesk retries a 409 without requiring a Retry-After header.
            return 409
        return 202
