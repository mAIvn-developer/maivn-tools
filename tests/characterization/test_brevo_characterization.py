# pyright: strict
"""Characterization of the Brevo tools: header auth, listings, summaries, request bodies."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.brevo import BrevoToolSet
from maivn_tools.runtime.http import HttpResponse
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://api.brevo.com'


def _brevo() -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return BrevoToolSet(api_key='brevo-fake', transport=transport), transport


# MARK: - Construction and sending


def test_constructor_and_header_auth() -> None:
    with pytest.raises(ValueError, match='api_key is required'):
        BrevoToolSet(api_key='')
    brevo, transport = _brevo()
    transport.enqueue(json_response({'email': 'a@example.test'}))
    brevo.get_account()
    assert transport.requests[0].url == f'{BASE}/v3/account'
    assert transport.requests[0].headers['api-key'] == 'brevo-fake'
    custom_transport = MockTransport()
    custom_transport.enqueue(json_response({}))
    BrevoToolSet(
        api_key='k', base_url='https://brevo.example.test/', transport=custom_transport
    ).get_account()
    assert custom_transport.requests[0].url == 'https://brevo.example.test/v3/account'
    assert brevo.client is brevo.client


def test_transactional_email_bodies() -> None:
    brevo, transport = _brevo()
    transport.enqueue(json_response({'messageId': '1'}))
    transport.enqueue(json_response({'messageId': '2'}))
    brevo.send_transactional_email(
        sender={'email': 's@example.test'},
        to=[{'email': 'a@example.test'}],
        subject='Hi',
        html_content='<p>Hi</p>',
    )
    brevo.send_transactional_email(
        sender={'email': 's@example.test'},
        to=[{'email': 'a@example.test'}],
        subject='Hi',
        text_content='Hi',
        template_id=7,
        params={'name': 'Ann'},
        attachments=[{'name': 'a.txt', 'content': 'QQ=='}],
        reply_to={'email': 'r@example.test'},
        tags=['welcome'],
        scheduled_at='2026-05-01T00:00:00Z',
    )
    minimal, full = transport.requests
    assert minimal.url == f'{BASE}/v3/smtp/email'
    assert minimal.json_body == {
        'sender': {'email': 's@example.test'},
        'to': [{'email': 'a@example.test'}],
        'subject': 'Hi',
        'htmlContent': '<p>Hi</p>',
    }
    assert full.json_body == {
        'sender': {'email': 's@example.test'},
        'to': [{'email': 'a@example.test'}],
        'subject': 'Hi',
        'textContent': 'Hi',
        'templateId': 7,
        'params': {'name': 'Ann'},
        'attachment': [{'name': 'a.txt', 'content': 'QQ=='}],
        'replyTo': {'email': 'r@example.test'},
        'tags': ['welcome'],
        'scheduledAt': '2026-05-01T00:00:00Z',
    }
    with pytest.raises(ValueError, match='sender and to must be non-empty'):
        brevo.send_transactional_email(sender={}, to=[{'email': 'a@example.test'}])
    with pytest.raises(ValueError, match='sender and to must be non-empty'):
        brevo.send_transactional_email(sender={'email': 's@example.test'}, to=[])


# MARK: - Contacts


def test_contact_listing() -> None:
    brevo, transport = _brevo()
    body = {
        'contacts': [
            {
                'id': 5,
                'email': 'ann@example.test',
                'attributes': {'FIRSTNAME': 'Ann', 'LASTNAME': 'Lee'},
                'listIds': [1],
                'emailBlacklisted': True,
            },
            'junk',
            {'email': 'only@example.test', 'attributes': 'bad'},
        ],
        'count': 3,
    }
    for _ in range(3):
        transport.enqueue(json_response(body))
    result = brevo.list_contacts(limit=5, offset=10, sort='asc', include_ids=True)
    plain = brevo.list_contacts()
    raw = brevo.list_contacts(include_raw=True)
    first, second, _ = transport.requests
    assert first.url == f'{BASE}/v3/contacts'
    assert first.params == {'limit': 5, 'offset': 10, 'sort': 'asc'}
    assert second.params == {'limit': 25, 'offset': 0, 'sort': 'desc'}
    assert raw == body
    ann, only = result['contacts']
    assert ann == {
        'contact_ref': 'contact_1',
        'name': 'Ann Lee',
        'email': 'ann@example.test',
        'email_blacklisted': True,
        'sms_blacklisted': False,
        'list_ids': [1],
        'contact_id': 5,
    }
    assert only['contact_ref'] == 'contact_2'
    assert only['name'] == 'only@example.test'
    assert result['count'] == 2
    assert result['total'] == 3
    assert 'contact_id' not in plain['contacts'][0]
    for bad in (0, 1001):
        with pytest.raises(ValueError, match='limit must be between 1 and 1000'):
            brevo.list_contacts(limit=bad)


def test_contact_mutations() -> None:
    brevo, transport = _brevo()
    transport.enqueue(json_response({'id': 1}))
    transport.enqueue(json_response({'id': 2}))
    transport.enqueue(json_response({'id': 3}))
    transport.enqueue(HttpResponse(status=204, headers={}, body=b'', url='https://example.test/'))
    transport.enqueue(HttpResponse(status=204, headers={}, body=b'', url='https://example.test/'))
    brevo.get_contact('a@example.test')
    brevo.create_contact(email='a@example.test')
    brevo.create_contact(
        email='b@example.test', attributes={'FIRSTNAME': 'Bea'}, list_ids=[2], update_enabled=True
    )
    updated = brevo.update_contact('a@example.test', {'attributes': {'FIRSTNAME': 'A'}})
    deleted = brevo.delete_contact('a@example.test')
    got, minimal, full, update, delete = transport.requests
    assert got.url == f'{BASE}/v3/contacts/a%40example.test'
    assert minimal.json_body == {'email': 'a@example.test', 'updateEnabled': False}
    assert full.json_body == {
        'email': 'b@example.test',
        'updateEnabled': True,
        'attributes': {'FIRSTNAME': 'Bea'},
        'listIds': [2],
    }
    assert (update.method, update.json_body) == ('PUT', {'attributes': {'FIRSTNAME': 'A'}})
    assert updated == {'id': 'a@example.test', 'updated': True, 'status': 204}
    assert delete.method == 'DELETE'
    assert deleted == {'id': 'a@example.test', 'deleted': True}
    with pytest.raises(ValueError, match='email_or_id must be a non-empty string'):
        brevo.get_contact('')
    with pytest.raises(ValueError, match='email must be a non-empty string'):
        brevo.create_contact(email='')
    with pytest.raises(ValueError, match='email_or_id and fields must be non-empty'):
        brevo.update_contact('a@example.test', {})
    with pytest.raises(ValueError, match='email_or_id and fields must be non-empty'):
        brevo.update_contact('', {'a': 1})
    with pytest.raises(ValueError, match='email_or_id must be a non-empty string'):
        brevo.delete_contact('')


# MARK: - Lists and campaigns


def test_list_listing_and_creation() -> None:
    brevo, transport = _brevo()
    body = {
        'lists': [{'id': 3, 'name': 'VIPs', 'totalSubscribers': 9, 'folderId': 1}, 'junk', {}],
        'count': 2,
    }
    for _ in range(3):
        transport.enqueue(json_response(body))
    transport.enqueue(json_response({'id': 4}))
    result = brevo.list_lists(limit=5, offset=1, include_ids=True)
    plain = brevo.list_lists()
    raw = brevo.list_lists(include_raw=True, limit=50)
    brevo.create_list(name='New', folder_id=1)
    first, second, _, create = transport.requests
    assert first.url == f'{BASE}/v3/contacts/lists'
    assert first.params == {'limit': 5, 'offset': 1}
    assert second.params == {'limit': 10, 'offset': 0}
    assert raw == body
    assert result['lists'][0] == {
        'list_ref': 'list_1',
        'name': 'VIPs',
        'total_subscribers': 9,
        'total_blacklisted': 0,
        'folder_id': 1,
        'list_id': 3,
    }
    assert result['lists'][1]['list_ref'] == 'list_2'
    assert result['count'] == 2
    assert result['total'] == 2
    assert 'list_id' not in plain['lists'][0]
    assert create.json_body == {'name': 'New', 'folderId': 1}
    for bad in (0, 51):
        with pytest.raises(ValueError, match='limit must be between 1 and 50'):
            brevo.list_lists(limit=bad)
    with pytest.raises(ValueError, match='name must be a non-empty string'):
        brevo.create_list(name='', folder_id=1)


def test_campaign_listing() -> None:
    brevo, transport = _brevo()
    body = {
        'campaigns': [
            {'id': 8, 'name': 'Spring', 'subject': 'Hello', 'type': 'classic', 'status': 'sent'},
            'junk',
            {},
        ],
        'count': 2,
    }
    for _ in range(3):
        transport.enqueue(json_response(body))
    result = brevo.list_email_campaigns(
        type='classic', status='sent', limit=5, offset=2, include_ids=True
    )
    plain = brevo.list_email_campaigns()
    raw = brevo.list_email_campaigns(include_raw=True)
    first, second, _ = transport.requests
    assert first.url == f'{BASE}/v3/emailCampaigns'
    assert first.params == {'limit': 5, 'offset': 2, 'type': 'classic', 'status': 'sent'}
    assert second.params == {'limit': 25, 'offset': 0}
    assert raw == body
    assert result['campaigns'][0]['campaign_id'] == 8
    assert result['campaigns'][0]['subject'] == 'Hello'
    assert result['campaigns'][1]['campaign_ref'] == 'campaign_2'
    assert result['total'] == 2
    assert 'campaign_id' not in plain['campaigns'][0]
    for bad in (0, 1001):
        with pytest.raises(ValueError, match='limit must be between 1 and 1000'):
            brevo.list_email_campaigns(limit=bad)


# MARK: - SMS


def test_sms_requests_and_validation() -> None:
    brevo, transport = _brevo()
    transport.enqueue(json_response({'messageId': 1}))
    transport.enqueue(json_response({'messageId': 2}))
    brevo.send_sms(sender='Acme', recipient='+15550100', content='Hi')
    brevo.send_sms(sender='Acme', recipient='+15550100', content='Sale', type='marketing')
    plain, marketing = transport.requests
    assert plain.url == f'{BASE}/v3/transactionalSMS/sms'
    assert plain.json_body == {
        'sender': 'Acme',
        'recipient': '+15550100',
        'content': 'Hi',
        'type': 'transactional',
    }
    assert marketing.json_body['type'] == 'marketing'
    with pytest.raises(ValueError, match='sender, recipient, and content must be non-empty'):
        brevo.send_sms(sender='', recipient='+15550100', content='x')
    with pytest.raises(ValueError, match="type must be 'transactional' or 'marketing'"):
        brevo.send_sms(sender='Acme', recipient='+15550100', content='x', type='promo')
