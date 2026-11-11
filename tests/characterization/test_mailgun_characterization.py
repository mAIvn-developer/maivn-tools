# pyright: strict
"""Characterization tests for the Mailgun connector."""

from __future__ import annotations

import base64
import json
from typing import Any

import pytest

from maivn_tools.connectors.mailgun import MailgunToolSet
from maivn_tools.testing import MockTransport, json_response

_BASE = 'https://mailgun.example.test'


def _mg(*bodies: Any, domain: str | None = 'mg.example.test') -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return MailgunToolSet(
        api_key='mg-secret', domain=domain, base_url=_BASE + '/', transport=transport
    ), transport


def test_constructor_and_basic_auth_user_api() -> None:
    with pytest.raises(ValueError, match='api_key is required'):
        MailgunToolSet(api_key='')
    tool, transport = _mg({'items': []})
    tool.list_domains()
    request = transport.requests[0]
    assert request.url == f'{_BASE}/v4/domains'
    assert (
        base64.b64decode(request.headers['Authorization'].removeprefix('Basic ')).decode()
        == 'api:mg-secret'
    )
    assert tool.client is tool.client
    default = MockTransport()
    default.enqueue(json_response({}))
    MailgunToolSet(api_key='k', transport=default).list_domains()
    assert default.requests[0].url == 'https://api.mailgun.net/v4/domains'


def test_send_email_params() -> None:
    tool, transport = _mg({'id': '<1@mg>'}, {'id': '<2@mg>'}, {'id': '<3@mg>'})
    assert tool.send_email(
        from_address='a@example.test', to='b@example.test', subject='Hi', text='plain'
    ) == {'id': '<1@mg>'}
    tool.send_email(
        from_address='a@example.test',
        to=['b@example.test', 'c@example.test'],
        subject='Hi',
        html='<b>x</b>',
        cc=['d@example.test'],
        bcc=['e@example.test'],
        domain='other.example.test',
        tag=['launch'],
        template='welcome',
        template_variables={'name': 'Ada'},
        delivery_time='Fri, 01 Jan 2027 09:00:00 +0000',
    )
    tool.send_email(
        from_address='a@example.test', to=['b@example.test'], subject='Hi', template='welcome'
    )
    first, second, third = transport.requests
    assert (first.method, first.url) == ('POST', f'{_BASE}/v3/mg.example.test/messages')
    assert first.params == {
        'from': 'a@example.test',
        'to': ['b@example.test'],
        'subject': 'Hi',
        'text': 'plain',
    }
    assert second.url == f'{_BASE}/v3/other.example.test/messages'
    assert {k: v for k, v in second.params.items() if k != 'h:X-Mailgun-Variables'} == {
        'from': 'a@example.test',
        'to': ['b@example.test', 'c@example.test'],
        'subject': 'Hi',
        'html': '<b>x</b>',
        'cc': ['d@example.test'],
        'bcc': ['e@example.test'],
        'o:tag': ['launch'],
        'template': 'welcome',
        'o:deliverytime': 'Fri, 01 Jan 2027 09:00:00 +0000',
    }
    assert json.loads(second.params['h:X-Mailgun-Variables']) == {'name': 'Ada'}
    assert 'h:X-Mailgun-Variables' not in third.params
    assert 'o:deliverytime' not in third.params


def test_send_email_validation() -> None:
    tool, transport = _mg()
    with pytest.raises(ValueError, match='from_address and subject must be non-empty'):
        tool.send_email(from_address='', to='b', subject='s', text='t')
    with pytest.raises(ValueError, match='from_address and subject must be non-empty'):
        tool.send_email(from_address='a', to='b', subject='', text='t')
    with pytest.raises(ValueError, match='provide text, html, or template'):
        tool.send_email(from_address='a', to='b', subject='s')
    assert transport.requests == []


def test_domain_is_required_from_constructor_or_call() -> None:
    tool, transport = _mg(domain=None)
    for call in (
        lambda: tool.send_email(from_address='a', to='b', subject='s', text='t'),
        tool.list_events,
        tool.list_bounces,
        lambda: tool.delete_bounce('a@example.test'),
    ):
        with pytest.raises(ValueError, match='domain must be provided'):
            call()
    assert transport.requests == []
    tool2, transport2 = _mg({}, domain=None)
    tool2.list_bounces(domain='explicit.example.test')
    assert transport2.requests[0].url == f'{_BASE}/v3/explicit.example.test/bounces'


def test_list_domains_params_summary_and_raw() -> None:
    domain = {
        'id': 'd1',
        'name': 'mg.example.test',
        'state': 'active',
        'type': 'custom',
        'created_at': 't',
    }
    tool, transport = _mg(
        {'items': [domain, 'junk', {}], 'total_count': 3},
        {'items': [domain]},
        {'raw': True},
        {'items': None},
    )
    result = tool.list_domains(limit=5, skip=10, include_ids=True)
    assert transport.requests[0].params == {'limit': 5, 'skip': 10}
    assert result['total_count'] == 3
    assert result['count'] == 2
    assert result['domains'][0] == {
        'domain_ref': 'domain_1',
        'name': 'mg.example.test',
        'state': 'active',
        'type': 'custom',
        'created_at': 't',
        'id': 'd1',
    }
    assert result['domains'][1]['name'] == ''
    plain = tool.list_domains()
    assert transport.requests[1].params == {'limit': 25, 'skip': 0}
    assert 'id' not in plain['domains'][0]
    assert tool.list_domains(include_raw=True) == {'raw': True}
    assert tool.list_domains() == {'domains': [], 'count': 0, 'total_count': None}


def test_list_mailing_lists_params_summary_and_raw() -> None:
    mlist = {
        'address': 'news@mg.example.test',
        'name': 'News',
        'members_count': 5,
        'description': 'd',
    }
    tool, transport = _mg({'items': [mlist, 'junk', {}]}, {'items': [mlist]}, {'raw': 1}, {})
    result = tool.list_mailing_lists(limit=5, include_ids=True)
    assert transport.requests[0].url == f'{_BASE}/v3/lists/pages'
    assert transport.requests[0].params == {'limit': 5}
    assert result['count'] == 2
    assert result['lists'][0] == {
        'list_ref': 'list_1',
        'address': 'news@mg.example.test',
        'name': 'News',
        'members_count': 5,
        'description': 'd',
        'address_raw': 'news@mg.example.test',
    }
    assert result['lists'][1]['members_count'] == 0
    assert 'address_raw' not in tool.list_mailing_lists()['lists'][0]
    assert tool.list_mailing_lists(include_raw=True) == {'raw': 1}
    assert tool.list_mailing_lists() == {'lists': [], 'count': 0}


def test_limit_boundaries() -> None:
    tool, transport = _mg({'items': []}, {'items': []}, {'items': []}, {'items': []})
    for bad in (0, 1001):
        with pytest.raises(ValueError, match='limit must be between 1 and 1000'):
            tool.list_domains(limit=bad)
        with pytest.raises(ValueError, match='limit must be between 1 and 1000'):
            tool.list_mailing_lists(limit=bad)
    assert transport.requests == []
    tool.list_domains(limit=1)
    tool.list_domains(limit=1000)
    tool.list_mailing_lists(limit=1)
    tool.list_mailing_lists(limit=1000)
    assert [r.params['limit'] for r in transport.requests] == [1, 1000, 1, 1000]


def test_domain_event_bounce_and_list_requests() -> None:
    tool, transport = _mg(*[{'ok': True}] * 9)
    tool.create_domain(name='new.example.test')
    tool.create_domain(name='new.example.test', spam_action='block', wildcard=True)
    tool.delete_domain('old.example.test')
    tool.list_events()
    tool.list_events(domain='other.example.test', event='delivered', begin='b', end='e', limit=5)
    tool.list_bounces(limit=7)
    tool.delete_bounce('a@example.test')
    tool.create_mailing_list(address='news@mg.example.test')
    tool.create_mailing_list(
        address='news@mg.example.test', name='News', description='d', access_level='members'
    )
    base = _BASE
    got = [(r.method, r.url.removeprefix(base), r.params) for r in transport.requests]
    assert got == [
        (
            'POST',
            '/v4/domains',
            {'name': 'new.example.test', 'spam_action': 'disabled', 'wildcard': 'false'},
        ),
        (
            'POST',
            '/v4/domains',
            {'name': 'new.example.test', 'spam_action': 'block', 'wildcard': 'true'},
        ),
        ('DELETE', '/v4/domains/old.example.test', {}),
        ('GET', '/v3/mg.example.test/events', {'limit': 100}),
        (
            'GET',
            '/v3/other.example.test/events',
            {'limit': 5, 'event': 'delivered', 'begin': 'b', 'end': 'e'},
        ),
        ('GET', '/v3/mg.example.test/bounces', {'limit': 7}),
        ('DELETE', '/v3/mg.example.test/bounces/a%40example.test', {}),
        ('POST', '/v3/lists', {'address': 'news@mg.example.test', 'access_level': 'readonly'}),
        (
            'POST',
            '/v3/lists',
            {
                'address': 'news@mg.example.test',
                'access_level': 'members',
                'name': 'News',
                'description': 'd',
            },
        ),
    ]


def test_add_list_member_params_and_validation() -> None:
    tool, transport = _mg({}, {})
    tool.add_list_member('news@mg.example.test', address='a@example.test')
    tool.add_list_member(
        'news@mg.example.test', address='a@example.test', name='Ada', subscribed=False, upsert=False
    )
    assert transport.requests[0].url == f'{_BASE}/v3/lists/news%40mg.example.test/members'
    assert transport.requests[0].params == {
        'address': 'a@example.test',
        'subscribed': 'true',
        'upsert': 'true',
    }
    assert transport.requests[1].params == {
        'address': 'a@example.test',
        'subscribed': 'false',
        'upsert': 'false',
        'name': 'Ada',
    }
    calls = [
        (
            lambda: tool.add_list_member('', address='a'),
            'list_address and address must be non-empty',
        ),
        (
            lambda: tool.add_list_member('l', address=''),
            'list_address and address must be non-empty',
        ),
        (lambda: tool.create_domain(name=''), 'name must be a non-empty string'),
        (lambda: tool.delete_domain(''), 'domain_name must be a non-empty string'),
        (lambda: tool.delete_bounce(''), 'address must be a non-empty string'),
        (lambda: tool.create_mailing_list(address=''), 'address must be a non-empty string'),
    ]
    for call, match in calls:
        with pytest.raises(ValueError, match=match):
            call()
    assert len(transport.requests) == 2
