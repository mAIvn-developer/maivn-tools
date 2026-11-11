# pyright: strict
"""Characterization tests for the Loops connector."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.loops import LoopsToolSet
from maivn_tools.testing import MockTransport, json_response

_BASE = 'https://loops.example.test/api/v1'


def _lp(*bodies: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return LoopsToolSet(
        api_key='loops-secret', base_url=_BASE + '/', transport=transport
    ), transport


def test_constructor_and_headers() -> None:
    with pytest.raises(ValueError, match='api_key is required'):
        LoopsToolSet(api_key='')
    tool, transport = _lp({'success': True})
    tool.api_key_info()
    request = transport.requests[0]
    assert request.url == f'{_BASE}/api-key'
    assert request.headers['Authorization'] == 'Bearer loops-secret'
    assert tool.client is tool.client
    default = MockTransport()
    default.enqueue(json_response({}))
    LoopsToolSet(api_key='k', transport=default).api_key_info()
    assert default.requests[0].url == 'https://app.loops.so/api/v1/api-key'


def test_send_transactional_bodies_and_validation() -> None:
    tool, transport = _lp({'success': True}, {'success': True})
    assert tool.send_transactional(transactional_id='tx1', email='a@example.test') == {
        'success': True
    }
    tool.send_transactional(
        transactional_id='tx1',
        email='a@example.test',
        data_variables={'name': 'Ada'},
        attachments=[{'filename': 'a.pdf', 'contentType': 'application/pdf', 'data': 'QQ=='}],
    )
    assert (transport.requests[0].method, transport.requests[0].url) == (
        'POST',
        f'{_BASE}/transactional',
    )
    assert transport.requests[0].json_body == {'transactionalId': 'tx1', 'email': 'a@example.test'}
    assert transport.requests[1].json_body == {
        'transactionalId': 'tx1',
        'email': 'a@example.test',
        'dataVariables': {'name': 'Ada'},
        'attachments': [{'filename': 'a.pdf', 'contentType': 'application/pdf', 'data': 'QQ=='}],
    }
    for kwargs in ({'transactional_id': '', 'email': 'a'}, {'transactional_id': 't', 'email': ''}):
        with pytest.raises(ValueError, match='transactional_id and email must be non-empty'):
            tool.send_transactional(**kwargs)
    assert len(transport.requests) == 2


def test_find_contact_by_email_or_user_id() -> None:
    tool, transport = _lp([], [])
    tool.find_contact(email='a@example.test')
    tool.find_contact(user_id='u1')
    assert transport.requests[0].url == f'{_BASE}/contacts/find'
    assert transport.requests[0].params == {'email': 'a@example.test'}
    assert transport.requests[1].params == {'userId': 'u1'}
    with pytest.raises(ValueError, match='provide email or user_id'):
        tool.find_contact()
    with pytest.raises(ValueError, match='provide only one of email or user_id'):
        tool.find_contact(email='a@example.test', user_id='u1')
    assert len(transport.requests) == 2


def test_create_contact_body_layout() -> None:
    tool, transport = _lp({'success': True}, {'success': True})
    tool.create_contact(email='a@example.test')
    tool.create_contact(
        email='a@example.test',
        first_name='Ada',
        last_name='Lovelace',
        user_group='vip',
        user_id='u1',
        attributes={'plan': 'pro'},
        mailing_lists={'list1': True},
    )
    assert transport.requests[0].url == f'{_BASE}/contacts/create'
    assert transport.requests[0].json_body == {'email': 'a@example.test'}
    assert transport.requests[1].json_body == {
        'email': 'a@example.test',
        'firstName': 'Ada',
        'lastName': 'Lovelace',
        'userGroup': 'vip',
        'userId': 'u1',
        'plan': 'pro',
        'mailingLists': {'list1': True},
    }
    with pytest.raises(ValueError, match='email must be a non-empty string'):
        tool.create_contact(email='')


def test_update_and_delete_contact() -> None:
    tool, transport = _lp({}, {}, {})
    tool.update_contact(email='a@example.test', fields={'firstName': 'Ada'})
    tool.delete_contact(email='a@example.test')
    tool.delete_contact(user_id='u1')
    got = [(r.method, r.url.removeprefix(_BASE), r.json_body) for r in transport.requests]
    assert got == [
        ('PUT', '/contacts/update', {'email': 'a@example.test', 'firstName': 'Ada'}),
        ('POST', '/contacts/delete', {'email': 'a@example.test'}),
        ('POST', '/contacts/delete', {'userId': 'u1'}),
    ]
    bad_updates: list[dict[str, Any]] = [
        {'email': '', 'fields': {'a': 1}},
        {'email': 'a', 'fields': {}},
    ]
    for kwargs in bad_updates:
        with pytest.raises(ValueError, match='email and fields must be non-empty'):
            tool.update_contact(**kwargs)
    with pytest.raises(ValueError, match='provide email or user_id'):
        tool.delete_contact()
    assert len(transport.requests) == 3


def test_list_mailing_lists_shapes() -> None:
    mlist = {'id': 'l1', 'name': 'News', 'description': 'd', 'isPublic': True}
    tool, transport = _lp(
        [mlist, 'junk', {}], {'lists': [mlist]}, {'lists': None}, {'raw': True}, [mlist]
    )
    result = tool.list_mailing_lists(include_ids=True)
    assert transport.requests[0].url == f'{_BASE}/lists'
    assert result['count'] == 2
    assert result['lists'][0] == {
        'list_ref': 'list_1',
        'name': 'News',
        'description': 'd',
        'is_public': True,
        'list_id': 'l1',
    }
    assert result['lists'][1] == {
        'list_ref': 'list_3',
        'name': '',
        'description': '',
        'is_public': None,
        'list_id': '',
    }
    assert 'list_id' not in tool.list_mailing_lists()['lists'][0]
    assert tool.list_mailing_lists() == {'lists': [], 'count': 0}
    assert tool.list_mailing_lists(include_raw=True) == {'raw': True}
    assert tool.list_mailing_lists(include_raw=True) == [mlist]


def test_send_event_bodies_and_validation() -> None:
    tool, transport = _lp({'success': True}, {'success': True})
    tool.send_event(event_name='signup', email='a@example.test')
    tool.send_event(
        event_name='signup',
        user_id='u1',
        event_properties={'plan': 'pro'},
        mailing_lists={'list1': False},
    )
    assert transport.requests[0].url == f'{_BASE}/events/send'
    assert transport.requests[0].json_body == {'eventName': 'signup', 'email': 'a@example.test'}
    assert transport.requests[1].json_body == {
        'eventName': 'signup',
        'userId': 'u1',
        'eventProperties': {'plan': 'pro'},
        'mailingLists': {'list1': False},
    }
    with pytest.raises(ValueError, match='event_name must be a non-empty string'):
        tool.send_event(event_name='', email='a@example.test')
    with pytest.raises(ValueError, match='provide email or user_id'):
        tool.send_event(event_name='signup')
    assert len(transport.requests) == 2
