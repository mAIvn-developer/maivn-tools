from __future__ import annotations

import base64
import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock

import pytest
from maivn import ApprovalDecision, Client, ThreadAccepted
from maivn.connection_events import TriggerPublisher

from maivn_tools.trigger_sources import SourceError, connection_publisher
from maivn_tools.trigger_sources.approvals import ApprovalNotice, ApprovalRoute, PendingApproval
from maivn_tools.trigger_sources.zendesk import ZendeskTickets

from .support import BASE, setup_file

PENDING = PendingApproval(
    project_id='A', thread_id='case:42', interrupt_id='ask-1', reviewers=frozenset({'reviewer'})
)
KEY = b'synthetic-zendesk-test'
EVENT = {
    'account_id': 123,
    'id': 'evt-a',
    'type': 'zen:event-type:ticket.status_changed',
    'subject': 'zen:ticket:58',
    'detail': {'id': '58', 'status': 'OPEN', 'actor_id': '25', 'description': 'private'},
}


@pytest.fixture
def approval(tmp_path: Path) -> ApprovalRoute:
    return ApprovalRoute(setup_file(tmp_path), project_id='A', connection_id='c1', base_url=BASE)


@pytest.mark.parametrize(
    ('user', 'project'), [('unlisted', 'A'), ('reviewer', 'B'), ('*', 'A'), ('', 'A')]
)
def test_no_authority_from_unlisted_or_wrong_project(
    approval: ApprovalRoute, user: str, project: str
) -> None:
    client = Mock(spec=Client)
    with pytest.raises(SourceError):
        approval.decide(
            client, PENDING, active_project=project, authenticated_user=user, approved=True
        )
    client.submit_approval.assert_not_called()


def test_empty_policy_denies_and_stale_decision_cannot_notify(
    approval: ApprovalRoute, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = Mock(spec=Client)
    send = Mock()
    monkeypatch.setattr(TriggerPublisher, '_send', send)
    with pytest.raises(SourceError):
        approval.decide(
            client,
            PENDING.model_copy(update={'reviewers': frozenset[str]()}),
            active_project='A',
            authenticated_user='reviewer',
            approved=True,
        )
    client.submit_approval.assert_not_called()
    client.submit_approval.side_effect = RuntimeError('No pending checkpoint')
    with pytest.raises(RuntimeError, match='No pending'):
        approval.decide(
            client, PENDING, active_project='A', authenticated_user='reviewer', approved=True
        )
    send.assert_not_called()


@pytest.mark.parametrize('approved', [True, False])
def test_approval_not_repeated_after_delivery_failure(
    approval: ApprovalRoute, monkeypatch: pytest.MonkeyPatch, *, approved: bool
) -> None:
    client = Mock(spec=Client)
    client.submit_approval.return_value = ThreadAccepted(
        thread_id='case:42', session_id='s', stream_position=3
    )
    send = Mock(side_effect=[403, 202])
    monkeypatch.setattr(TriggerPublisher, '_send', send)
    notice = approval.decide(
        client, PENDING, active_project='A', authenticated_user='reviewer', approved=approved
    )
    send.assert_not_called()
    with pytest.raises(SourceError):
        approval.notify(notice.model_copy(update={'binding': 'other'}))
    with pytest.raises(RuntimeError):
        approval.notify(notice)
    saved = ApprovalNotice.model_validate_json(notice.model_dump_json())
    approval.notify(saved)
    client.submit_approval.assert_called_once_with(
        'case:42', 'ask-1', decision=ApprovalDecision(approved=approved, decided_by='reviewer')
    )
    assert send.call_args_list[0] == send.call_args_list[1]
    assert json.loads(send.call_args.args[0])['data'] == {
        'thread_id': 'case:42',
        'interrupt_id': 'ask-1',
        'approved': approved,
    }


@pytest.fixture
def desk(tmp_path: Path) -> ZendeskTickets:
    publisher = connection_publisher(
        setup_file(tmp_path), project_id='A', connection_id='c1', base_url=BASE
    )
    return ZendeskTickets(
        publisher=publisher, account_id='123', integration_actor_id='99', signing_secret=KEY
    )


def signed(body: bytes, offset: int = 0) -> list[tuple[str, str]]:
    stamp = (datetime.now(UTC) + timedelta(seconds=offset)).isoformat().replace('+00:00', 'Z')
    signature = base64.b64encode(
        hmac.new(KEY, stamp.encode() + body, hashlib.sha256).digest()
    ).decode()
    return [
        ('X-Zendesk-Webhook-Signature-Timestamp', stamp),
        ('X-Zendesk-Webhook-Signature', signature),
    ]


@pytest.mark.parametrize('event', ['created', 'status_changed'])
def test_verified_ticket_redelivery_without_customer_content(
    desk: ZendeskTickets, monkeypatch: pytest.MonkeyPatch, event: str
) -> None:
    body = json.dumps(dict(EVENT, type='zen:event-type:ticket.' + event)).encode()
    send = Mock(side_effect=[403, 202])
    monkeypatch.setattr(TriggerPublisher, '_send', send)
    assert desk.receive(signed(body), body) == 409
    assert desk.receive(signed(body), body) == 202
    assert send.call_args_list[0] == send.call_args_list[1]
    assert json.loads(send.call_args.args[0])['data'] == {
        'desk': 'zendesk:123',
        'ticket_id': '58',
        'revision': 'evt-a',
        'status': 'OPEN',
    }


def test_refuse_forged_ticket_and_ignore_own_actor(
    desk: ZendeskTickets, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = json.dumps(EVENT).encode()
    send = Mock()
    monkeypatch.setattr(TriggerPublisher, '_send', send)
    assert desk.receive(signed(body), body + b' ') == 403
    assert desk.receive(signed(body, -305), body) == 403
    assert desk.receive(signed(body, 305), body) == 403
    assert desk.receive(signed(body) * 2, body) == 403
    assert desk.receive([], b'x' * 262145) == 413
    for data, expected in [
        (dict(EVENT, account_id=456), 403),
        (dict(EVENT, subject='zen:ticket:59'), 400),
        (dict(EVENT, type='ticket.other'), 400),
        (dict(EVENT, detail={'id': '58', 'actor_id': '99', 'status': 'OPEN'}), 204),
    ]:
        payload = json.dumps(data).encode()
        assert desk.receive(signed(payload), payload) == expected
    send.assert_not_called()
