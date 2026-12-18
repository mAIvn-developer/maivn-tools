"""Forward mail only from a trusted gateway with independent authentication results."""

from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import json
import re
from datetime import UTC, datetime
from email import policy
from email.parser import BytesHeaderParser
from email.utils import getaddresses
from pathlib import Path
from typing import Literal

from maivn._internal.connection_events import receiver_address
from pydantic import BaseModel, ConfigDict, ValidationError

from ._state import SourceError, read_setup

_MAILBOX = re.compile(r"[a-z0-9_+%.'-]+@[a-z0-9.-]+\.[a-z0-9-]+")
_ID = re.compile(r'<[!-;=?-~]{1,198}>')
_RESULT = Literal['pass', 'fail', 'none', 'softfail', 'neutral', 'temperror', 'permerror']


class UnconfirmedMailError(SourceError):
    """Keep the original delivery for a bounded retry after checking the route."""


class MailProof(BaseModel):
    """Trusted gateway verdicts for the exact bytes and SMTP delivery being processed."""

    model_config = ConfigDict(strict=True, extra='forbid', frozen=True)
    verified_from: str
    envelope_recipient: str
    received_at: datetime
    dmarc: _RESULT
    spf: _RESULT
    spf_aligned: bool
    dkim: _RESULT
    dkim_aligned: bool


class MailReceipt(BaseModel):
    """An immutable receipt can be a suppression or a duplicate."""

    model_config = ConfigDict(strict=True, extra='forbid', frozen=True)
    accepted: bool
    duplicate: bool
    suppressed: bool


def _validate(raw: bytes, proof: MailProof, inbox: str, senders: frozenset[str]) -> str:
    if not raw or len(raw) > 192 * 1024 or proof.received_at.utcoffset() is None:
        raise SourceError(
            'Expected bounded original MIME bytes and the original aware receipt time.'
        )
    if (
        proof.envelope_recipient.lower() != inbox
        or proof.dmarc != 'pass'
        or not (
            (proof.spf == 'pass' and proof.spf_aligned)
            or (proof.dkim == 'pass' and proof.dkim_aligned)
        )
    ):
        raise SourceError('Recipient or gateway authentication did not match.')
    try:
        msg = BytesHeaderParser(policy=policy.default).parsebytes(raw)
        ids = msg.get_all('Message-ID', [])
        from_headers = msg.get_all('From', [])
        recipients = getaddresses(msg.get_all('To', []) + msg.get_all('Cc', []))
        senders_in_message = getaddresses(from_headers)
        invalid = bool(
            msg.defects
            or any(
                getattr(value, 'defects', ())
                for value in (*ids, *from_headers, *msg.get_all('To', []), *msg.get_all('Cc', []))
            )
        )
    except (ValueError, IndexError, RecursionError, UnicodeError):
        raise SourceError('Malformed email headers.') from None
    identity = str(ids[0]).strip(' \t') if len(ids) == 1 else ''
    if (
        invalid
        or not _ID.fullmatch(identity)
        or len(from_headers) != 1
        or len(senders_in_message) != 1
        or len(recipients) != 1
        or recipients[0][1].lower() != inbox
    ):
        raise SourceError('Expected one Message-ID, From address and visible inbox recipient.')
    sender = senders_in_message[0][1].lower()
    if (
        sender != proof.verified_from.lower()
        or sender not in senders
        or sender.partition('@')[0] == inbox.partition('@')[0]
    ):
        raise SourceError('Sender is not authorized for this inbox.')
    if (
        any(str(v).strip().lower() != 'no' for v in msg.get_all('Auto-Submitted', []))
        or any(
            str(v).strip().lower() in ('bulk', 'list', 'junk')
            for v in msg.get_all('Precedence', [])
        )
        or 'List-ID' in msg
        or 'X-mAIvn-Trigger-Origin' in msg
        or any(str(v).strip() == '<>' for v in msg.get_all('Return-Path', []))
    ):
        raise SourceError('Automatic reply, bulk mail, bounce or loop suppressed.')
    return identity


class MailGateway:
    """One private connection and a closed list of literal sender addresses."""

    def __init__(
        self,
        setup: Path,
        *,
        project_id: str,
        connection_id: str,
        base_url: str,
        inbox: str,
        allowed_senders: frozenset[str],
    ) -> None:
        receipt = read_setup(
            setup.expanduser().absolute(), project_id, connection_id, base_url, 'email_inbox'
        )
        if (
            not _MAILBOX.fullmatch(inbox)
            or not re.fullmatch(r'p-[0-9a-f]{32}', inbox.partition('@')[0])
            or receipt.get('email_address') != inbox
            or receipt.get('dropzone_local_part') != inbox.partition('@')[0]
            or not allowed_senders
            or any(not _MAILBOX.fullmatch(s) for s in allowed_senders)
        ):
            raise SourceError(
                'Bind the complete saved mailbox and explicit lowercase sender addresses.'
            )
        self._inbox = inbox
        self._senders = frozenset(allowed_senders)
        self._key = receipt['one_time_secret'].encode()
        self._address = receiver_address(receipt['callback_url'], connection_id)

    def forward(self, raw: bytes, proof: MailProof) -> MailReceipt:
        """Submit once. Retain the original delivery on an uncertain response."""
        identity = _validate(raw, proof, self._inbox, self._senders)
        body = json.dumps(
            {
                'schema_version': '1',
                'message_id': identity,
                'received_at': proof.received_at.astimezone(UTC).isoformat().replace('+00:00', 'Z'),
                'authentication': proof.model_dump(
                    exclude={'verified_from', 'envelope_recipient', 'received_at'}
                ),
                'raw_message': base64.b64encode(raw).decode(),
            },
            separators=(',', ':'),
            sort_keys=True,
        ).encode()
        if len(body) > 262144:
            raise SourceError('Encoded email exceeds the receiver limit. Hold it for review.')
        headers = {
            'Content-Type': 'application/json',
            'X-Maivn-Email-Message-ID': identity,
            'X-Maivn-Email-Signature': 'sha256='
            + hmac.new(self._key, body, hashlib.sha256).hexdigest(),
        }
        scheme, host, port, path = self._address
        connection = (
            http.client.HTTPSConnection if scheme == 'https' else http.client.HTTPConnection
        )
        client = connection(host, port, timeout=10)
        try:
            client.request('POST', path, body, headers)
            response = client.getresponse()
            status = response.status
            content = response.read(4097)
        except (OSError, http.client.HTTPException):
            raise UnconfirmedMailError(
                'Email receipt unconfirmed. Retain the original delivery.'
            ) from None
        finally:
            client.close()
        if status == 409:
            raise SourceError('Message-ID conflict. Quarantine the delivery for review.')
        if status not in (200, 202, 404, 408, 425, 429) and status < 500:
            raise SourceError(f'Email callback refused (HTTP {status}). Check the route.')
        if status not in (200, 202) or len(content) > 4096:
            raise UnconfirmedMailError(
                f'Email receipt unconfirmed (HTTP {status}). Retain the delivery.'
            )
        try:
            result = MailReceipt.model_validate_json(content)
        except ValidationError:
            raise UnconfirmedMailError(
                'Invalid email receipt. Retain the original delivery.'
            ) from None
        if not result.accepted or result.duplicate != (status == 200):
            raise UnconfirmedMailError('Inconsistent email receipt. Retain the original delivery.')
        return result
