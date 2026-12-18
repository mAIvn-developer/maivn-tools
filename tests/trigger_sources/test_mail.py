from __future__ import annotations

import base64
import hashlib
import hmac
import json
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from maivn_tools.trigger_sources import SourceError, mail
from maivn_tools.trigger_sources.mail import MailGateway, MailProof

from .support import BASE, setup_file

LOCAL = 'p-' + 'a' * 32
INBOX = LOCAL + '@inbound.example.org'
SENDER = 'alerts@example.org'
MESSAGE_ID = '<event-1@news.example.org>'
RAW = (
    f'Message-ID: {MESSAGE_ID}\r\nFrom: {SENDER}\r\nTo: {INBOX}\r\n'
    'Authentication-Results: untrusted.invalid; dmarc=pass\r\n'
    'Subject: private\r\n\r\nText of original message\r\n'
).encode()
PROOF = MailProof(
    verified_from=SENDER,
    envelope_recipient=INBOX,
    received_at=datetime(2026, 1, 1, tzinfo=UTC),
    spf='fail',
    spf_aligned=False,
    dkim='pass',
    dkim_aligned=True,
    dmarc='pass',
)


@pytest.fixture
def gateway(tmp_path: Path) -> MailGateway:
    path = setup_file(
        tmp_path, setup_kind='email_inbox', dropzone_local_part=LOCAL, email_address=INBOX
    )
    return MailGateway(
        path,
        project_id='A',
        connection_id='c1',
        base_url=BASE,
        inbox=INBOX,
        allowed_senders=frozenset({SENDER}),
    )


def transport(monkeypatch: pytest.MonkeyPatch) -> Mock:
    client = Mock()
    monkeypatch.setattr(mail.http.client, 'HTTPSConnection', Mock(return_value=client))
    return client


def test_email_gateway_preserves_exact_bytes_and_message_identity(
    monkeypatch: pytest.MonkeyPatch, gateway: MailGateway
) -> None:
    client = transport(monkeypatch)
    response = client.getresponse.return_value
    response.status = 202
    response.read.return_value = b'{"accepted":true,"duplicate":false,"suppressed":false}'
    first = gateway.forward(RAW, PROOF)
    assert first.accepted and not first.duplicate and not first.suppressed
    verb, path, body, headers = client.request.call_args.args
    assert (verb, path) == ('POST', '/v1/connections/c1/events')
    assert headers['X-Maivn-Email-Message-ID'] == MESSAGE_ID
    expected = hmac.new(b'never-log-this', body, hashlib.sha256).hexdigest()
    assert headers['X-Maivn-Email-Signature'] == 'sha256=' + expected
    envelope = json.loads(body)
    assert envelope['received_at'] == '2026-01-01T00:00:00Z'
    assert envelope['message_id'] == MESSAGE_ID and base64.b64decode(envelope['raw_message']) == RAW
    assert envelope['authentication'] == {
        'dmarc': 'pass',
        'spf': 'fail',
        'spf_aligned': False,
        'dkim': 'pass',
        'dkim_aligned': True,
    }
    response.status = 200
    response.read.return_value = b'{"accepted":true,"duplicate":true,"suppressed":false}'
    assert gateway.forward(RAW, PROOF).duplicate
    assert client.request.call_args_list[0] == client.request.call_args_list[1]
    response.status = 202
    response.read.return_value = b'{"accepted":true,"duplicate":false,"suppressed":true}'
    assert gateway.forward(RAW, PROOF).suppressed


@pytest.mark.parametrize(
    'extra',
    [
        'Auto-Submitted: auto-replied',
        'Precedence: Bulk',
        'List-ID: project',
        'Return-Path: <>',
        'X-mAIvn-Trigger-Origin: job',
        'Message-ID: <new@example.org>',
        'From: bad@example.org',
        'Cc: extra@example.org',
    ],
)
def test_automated_or_ambiguous_mail_is_stopped_before_forwarding(
    gateway: MailGateway, monkeypatch: pytest.MonkeyPatch, extra: str
) -> None:
    client = transport(monkeypatch)
    with pytest.raises(SourceError):
        gateway.forward(extra.encode() + b'\r\n' + RAW, PROOF)
    client.request.assert_not_called()


@pytest.mark.parametrize(
    'overrides',
    [
        {'verified_from': 'attacker@example.org'},
        {'envelope_recipient': LOCAL + '@wrong.example.org'},
        {'dmarc': 'fail'},
        {'dkim_aligned': False},
        {'dkim': 'fail', 'spf': 'pass', 'spf_aligned': False},
    ],
)
def test_forged_header_cannot_replace_gateway_verdict(
    gateway: MailGateway, monkeypatch: pytest.MonkeyPatch, overrides: dict[str, object]
) -> None:
    client = transport(monkeypatch)
    with pytest.raises(SourceError):
        gateway.forward(RAW, MailProof.model_validate({**PROOF.model_dump(), **overrides}))
    client.request.assert_not_called()


def test_no_truthy_authentication_or_unapproved_sender(
    monkeypatch: pytest.MonkeyPatch, gateway: MailGateway
) -> None:
    client = transport(monkeypatch)
    with pytest.raises(ValidationError):
        MailProof.model_validate({**PROOF.model_dump(), 'dkim_aligned': 'false'})
    with pytest.raises(SourceError):
        gateway.forward(
            RAW.replace(SENDER.encode(), b'intruder@example.org'),
            PROOF.model_copy(update={'verified_from': 'intruder@example.org'}),
        )
    with pytest.raises(SourceError):
        gateway.forward(RAW.replace(INBOX.encode(), b'wrong@example.org'), PROOF)
    with pytest.raises(SourceError):
        gateway.forward(RAW + b'x' * (192 * 1024), PROOF)
    client.request.assert_not_called()


@pytest.mark.parametrize(
    ('status', 'body'),
    [
        (409, b'{}'),
        (400, b'{}'),
        (404, b'{}'),
        (413, b'{}'),
        (429, b'{}'),
        (301, b'{}'),
        (202, b'{}'),
        (500, b'private'),
        (200, b'{"accepted":true,"duplicate":false,"suppressed":false}'),
        (202, b'{'),
    ],
)
def test_mail_needs_a_complete_receipt(
    monkeypatch: pytest.MonkeyPatch, gateway: MailGateway, status: int, body: bytes
) -> None:
    client = transport(monkeypatch)
    client.getresponse.return_value.status = status
    client.getresponse.return_value.read.return_value = body
    with pytest.raises(SourceError) as err:
        gateway.forward(RAW, PROOF)
    assert isinstance(err.value, mail.UnconfirmedMailError) == (status in {200, 202, 404, 429, 500})
    assert 'private' not in str(err.value)
    client.close.assert_called_once()


def test_timeout_can_retry_but_bad_sender_cannot(
    monkeypatch: pytest.MonkeyPatch, gateway: MailGateway
) -> None:
    client = transport(monkeypatch)
    client.request.side_effect = TimeoutError
    with pytest.raises(mail.UnconfirmedMailError):
        gateway.forward(RAW, PROOF)
    with pytest.raises(SourceError) as error:
        gateway.forward(RAW, PROOF.model_copy(update={'verified_from': 'other@example.org'}))
    assert not isinstance(error.value, mail.UnconfirmedMailError)
    client.request.assert_called_once()
    client.close.assert_called_once()


def test_message_id_trims_outer_whitespace_only(
    monkeypatch: pytest.MonkeyPatch, gateway: MailGateway
) -> None:
    client = transport(monkeypatch)
    response = client.getresponse.return_value
    response.status = 202
    response.read.return_value = b'{"accepted":true,"duplicate":false,"suppressed":false}'
    raw = RAW.replace(b'Message-ID: ', b'Message-ID:\r\n ').replace(b'>\r\nFrom:', b'> \t\r\nFrom:')
    assert gateway.forward(raw, PROOF).accepted
    _, _, body, headers = client.request.call_args.args
    assert headers['X-Maivn-Email-Message-ID'] == MESSAGE_ID
    assert base64.b64decode(json.loads(body)['raw_message']) == raw
    with pytest.raises(SourceError):
        gateway.forward(RAW.replace(b'event-1@', b'event -1@'), PROOF)
    client.request.assert_called_once()
