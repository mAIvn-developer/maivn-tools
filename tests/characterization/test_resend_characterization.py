# pyright: strict
"""Characterization of the Resend tools: email bodies, domains, audiences, broadcasts."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.resend import ResendToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://api.resend.com'


def _rs() -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return ResendToolSet(api_key='re_fake', transport=transport), transport


# MARK: - Construction and email


def test_constructor_and_bearer_auth() -> None:
    with pytest.raises(ValueError, match='api_key is required'):
        ResendToolSet(api_key='')
    rs, transport = _rs()
    transport.enqueue(json_response({'data': []}))
    rs.list_api_keys()
    assert transport.requests[0].url == f'{BASE}/api-keys'
    assert transport.requests[0].headers['Authorization'] == 'Bearer re_fake'
    custom_transport = MockTransport()
    custom_transport.enqueue(json_response({}))
    ResendToolSet(
        api_key='k', base_url='https://resend.example.test/', transport=custom_transport
    ).list_api_keys()
    assert custom_transport.requests[0].url == 'https://resend.example.test/api-keys'
    assert rs.client is rs.client


def test_send_email_bodies_and_validation() -> None:
    rs, transport = _rs()
    transport.enqueue(json_response({'id': 'e1'}))
    transport.enqueue(json_response({'id': 'e2'}))
    transport.enqueue(json_response({'id': 'e3'}))
    rs.send_email(from_address='a@example.test', to='b@example.test', subject='Hi', text='Hello')
    rs.send_email(
        from_address='a@example.test',
        to=['b@example.test', 'c@example.test'],
        subject='Hi',
        html='<p>Hello</p>',
        cc=['d@example.test'],
        bcc=['e@example.test'],
        reply_to=['r@example.test'],
        attachments=[{'filename': 'a.txt', 'content': 'QQ=='}],
        tags=[{'name': 'k', 'value': 'v'}],
        scheduled_at='2026-05-01T00:00:00Z',
    )
    rs.send_batch(
        [{'from': 'a@example.test', 'to': ['b@example.test'], 'subject': 'x', 'text': 'y'}]
    )
    minimal, full, batch = transport.requests
    assert minimal.url == f'{BASE}/emails'
    assert minimal.json_body == {
        'from': 'a@example.test',
        'to': 'b@example.test',
        'subject': 'Hi',
        'text': 'Hello',
    }
    assert full.json_body == {
        'from': 'a@example.test',
        'to': ['b@example.test', 'c@example.test'],
        'subject': 'Hi',
        'html': '<p>Hello</p>',
        'cc': ['d@example.test'],
        'bcc': ['e@example.test'],
        'reply_to': ['r@example.test'],
        'attachments': [{'filename': 'a.txt', 'content': 'QQ=='}],
        'tags': [{'name': 'k', 'value': 'v'}],
        'scheduled_at': '2026-05-01T00:00:00Z',
    }
    assert batch.url == f'{BASE}/emails/batch'
    with pytest.raises(ValueError, match='from_address and subject must be non-empty'):
        rs.send_email(from_address='', to='b@example.test', subject='Hi', text='x')
    with pytest.raises(ValueError, match='at least one of html or text must be provided'):
        rs.send_email(from_address='a@example.test', to='b@example.test', subject='Hi')
    with pytest.raises(ValueError, match='emails must be non-empty'):
        rs.send_batch([])


def test_email_lookup_and_cancel() -> None:
    rs, transport = _rs()
    transport.enqueue(json_response({'id': 'e1'}))
    transport.enqueue(json_response({'object': 'email'}))
    rs.get_email('e1')
    rs.cancel_email('e1')
    assert transport.requests[0].url == f'{BASE}/emails/e1'
    assert (transport.requests[1].method, transport.requests[1].url) == (
        'POST',
        f'{BASE}/emails/e1/cancel',
    )
    with pytest.raises(ValueError, match='email_id must be a non-empty string'):
        rs.get_email('')
    with pytest.raises(ValueError, match='email_id must be a non-empty string'):
        rs.cancel_email('')


# MARK: - Domains and audiences


def test_domain_management() -> None:
    rs, transport = _rs()
    for _ in range(5):
        transport.enqueue(json_response({'id': 'd1'}))
    rs.list_domains()
    rs.create_domain(name='example.test')
    rs.create_domain(name='example.test', region='eu-west-1')
    rs.verify_domain('d1')
    rs.delete_domain('d1')
    listing, plain, regional, verify, delete = transport.requests
    assert listing.url == f'{BASE}/domains'
    assert plain.json_body == {'name': 'example.test'}
    assert regional.json_body == {'name': 'example.test', 'region': 'eu-west-1'}
    assert (verify.method, verify.url) == ('POST', f'{BASE}/domains/d1/verify')
    assert (delete.method, delete.url) == ('DELETE', f'{BASE}/domains/d1')
    with pytest.raises(ValueError, match='name must be a non-empty string'):
        rs.create_domain(name='')
    with pytest.raises(ValueError, match='domain_id must be a non-empty string'):
        rs.verify_domain('')
    with pytest.raises(ValueError, match='domain_id must be a non-empty string'):
        rs.delete_domain('')


def test_audiences_and_contacts() -> None:
    rs, transport = _rs()
    body = {
        'data': [
            {
                'id': 'c1',
                'email': 'ann@example.test',
                'first_name': 'Ann',
                'last_name': 'Lee',
                'unsubscribed': True,
            },
            'junk',
            {'email': 'only@example.test'},
        ]
    }
    transport.enqueue(json_response({'data': []}))
    transport.enqueue(json_response({'id': 'a1'}))
    transport.enqueue(json_response({'id': 'c1'}))
    transport.enqueue(json_response({'id': 'c2'}))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response({'deleted': True}))
    rs.list_audiences()
    rs.create_audience(name='Newsletter')
    rs.create_contact('a1', email='ann@example.test')
    rs.create_contact(
        'a1', email='bob@example.test', first_name='Bob', last_name='Ray', unsubscribed=False
    )
    result = rs.list_contacts('a1', include_ids=True)
    plain = rs.list_contacts('a1')
    raw = rs.list_contacts('a1', include_raw=True)
    rs.delete_contact('a1', 'c1')
    requests = transport.requests
    assert requests[0].url == f'{BASE}/audiences'
    assert requests[1].json_body == {'name': 'Newsletter'}
    assert requests[2].url == f'{BASE}/audiences/a1/contacts'
    assert requests[2].json_body == {'email': 'ann@example.test'}
    assert requests[3].json_body == {
        'email': 'bob@example.test',
        'first_name': 'Bob',
        'last_name': 'Ray',
        'unsubscribed': False,
    }
    assert raw == body
    assert result['contacts'][0] == {
        'contact_ref': 'contact_1',
        'name': 'Ann Lee',
        'email': 'ann@example.test',
        'unsubscribed': True,
        'created_at': '',
        'contact_id': 'c1',
    }
    assert result['contacts'][1]['contact_ref'] == 'contact_3'
    assert result['contacts'][1]['name'] == 'only@example.test'
    assert result['count'] == 2
    assert 'contact_id' not in plain['contacts'][0]
    assert (requests[7].method, requests[7].url) == ('DELETE', f'{BASE}/audiences/a1/contacts/c1')
    with pytest.raises(ValueError, match='name must be a non-empty string'):
        rs.create_audience(name='')
    with pytest.raises(ValueError, match='audience_id and email must be non-empty'):
        rs.create_contact('', email='x')
    with pytest.raises(ValueError, match='audience_id must be a non-empty string'):
        rs.list_contacts('')
    with pytest.raises(ValueError, match='audience_id and contact_id must be non-empty'):
        rs.delete_contact('a1', '')


# MARK: - Broadcasts


def test_broadcasts() -> None:
    rs, transport = _rs()
    for _ in range(4):
        transport.enqueue(json_response({'id': 'b1'}))
    rs.create_broadcast(
        audience_id='a1', from_address='a@example.test', subject='News', html='<p>x</p>'
    )
    rs.create_broadcast(
        audience_id='a1', from_address='a@example.test', subject='News', text='x', name='May'
    )
    rs.list_broadcasts()
    rs.send_broadcast('b1')
    html, text, listing, send = transport.requests
    assert html.url == f'{BASE}/broadcasts'
    assert html.json_body == {
        'segment_id': 'a1',
        'from': 'a@example.test',
        'subject': 'News',
        'html': '<p>x</p>',
    }
    assert text.json_body['name'] == 'May'
    assert text.json_body['text'] == 'x'
    assert listing.method == 'GET'
    assert (send.method, send.url) == ('POST', f'{BASE}/broadcasts/b1/send')
    with pytest.raises(
        ValueError, match='audience_id, from_address, and subject must be non-empty'
    ):
        rs.create_broadcast(audience_id='', from_address='a@example.test', subject='x', text='y')
    with pytest.raises(ValueError, match='html or text is required'):
        rs.create_broadcast(audience_id='a1', from_address='a@example.test', subject='x')
    with pytest.raises(ValueError, match='broadcast_id must be a non-empty string'):
        rs.send_broadcast('')
