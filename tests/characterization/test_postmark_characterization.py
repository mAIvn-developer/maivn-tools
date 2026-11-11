# pyright: strict
"""Characterization tests for the Postmark connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.postmark import PostmarkToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://api.postmarkapp.com'


def _pm(*bodies: Any, **kwargs: Any) -> tuple[PostmarkToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    options: dict[str, Any] = {'server_token': 'srv-fake'}
    options.update(kwargs)
    return PostmarkToolSet(transport=transport, **options), transport


# MARK: - Construction and auth


def test_server_token_uses_server_header() -> None:
    pm, transport = _pm({'Templates': []})
    pm.list_templates()
    headers = transport.requests[0].headers
    assert headers['X-Postmark-Server-Token'] == 'srv-fake'
    assert 'X-Postmark-Account-Token' not in headers
    assert 'Authorization' not in headers
    assert pm.client.auth.describe() == {'mode': 'api_key', 'header': 'X-Postmark-Server-Token'}


def test_account_token_uses_account_header_and_server_token_wins() -> None:
    pm, transport = _pm({'Templates': []}, server_token=None, account_token='acct-fake')
    pm.list_templates()
    assert transport.requests[0].headers['X-Postmark-Account-Token'] == 'acct-fake'
    assert 'X-Postmark-Server-Token' not in transport.requests[0].headers
    assert pm.client.auth.describe()['header'] == 'X-Postmark-Account-Token'
    both, both_transport = _pm({'Templates': []}, account_token='acct-fake')
    both.list_templates()
    assert both_transport.requests[0].headers['X-Postmark-Server-Token'] == 'srv-fake'
    assert 'X-Postmark-Account-Token' not in both_transport.requests[0].headers


def test_constructor_requires_a_token_and_honours_base_url() -> None:
    with pytest.raises(ValueError, match='provide server_token or account_token'):
        PostmarkToolSet()
    transport = MockTransport()
    transport.enqueue(json_response({'Templates': []}))
    PostmarkToolSet(
        server_token='t', base_url='https://postmark.test/', transport=transport
    ).list_templates()
    assert transport.requests[0].url == 'https://postmark.test/templates'


# MARK: - Templates


def test_list_templates_summaries_and_raw() -> None:
    pm, transport = _pm(
        {
            'TotalCount': 3,
            'Templates': [
                {
                    'TemplateId': 7,
                    'Name': 'Welcome',
                    'Alias': 'welcome',
                    'TemplateType': 'Standard',
                    'Active': False,
                },
                'junk',
                {'TemplateId': 9},
            ],
        },
        {'Templates': None},
        {'Templates': [], 'raw': True},
    )
    result = pm.list_templates(count=10, offset=5, template_type='Layout', include_ids=True)
    request = transport.requests[0]
    assert request.url == f'{BASE}/templates'
    assert request.params == {'count': 10, 'offset': 5, 'TemplateType': 'Layout'}
    assert result['total_count'] == 3
    assert result['count'] == 2
    assert result['templates'][0] == {
        'template_ref': 'template_1',
        'name': 'Welcome',
        'alias': 'welcome',
        'template_type': 'Standard',
        'active': False,
        'template_id': 7,
    }
    assert result['templates'][1]['template_ref'] == 'template_3'
    assert result['templates'][1]['active'] is True
    empty = pm.list_templates()
    assert transport.requests[1].params == {'count': 25, 'offset': 0}
    assert empty == {'templates': [], 'count': 0, 'total_count': None}
    assert pm.list_templates(include_raw=True) == {'Templates': [], 'raw': True}
    for bad in (0, 501):
        with pytest.raises(ValueError, match='count must be between 1 and 500'):
            pm.list_templates(count=bad)


def test_template_summaries_hide_ids_by_default() -> None:
    pm, _ = _pm({'Templates': [{'TemplateId': 7}]})
    assert 'template_id' not in pm.list_templates()['templates'][0]


# MARK: - Outbound messages


def test_list_outbound_messages_summaries_and_raw() -> None:
    pm, transport = _pm(
        {
            'TotalCount': 4,
            'Messages': [
                {
                    'MessageID': 'm1',
                    'From': 'a@example.test',
                    'Recipients': [
                        'b@example.test',
                        {'Email': 'c@example.test'},
                        {'email': 'd@example.test'},
                        {'Email': ''},
                        {'other': 'x'},
                        5,
                    ],
                    'Subject': 'Hi',
                    'Status': 'Sent',
                    'ReceivedAt': 't',
                },
                'junk',
                {'MessageID': 'm3', 'Recipients': 'not-a-list'},
            ],
        },
        {'Messages': None},
        {'Messages': [], 'raw': True},
    )
    result = pm.list_outbound_messages(
        count=10,
        offset=2,
        recipient='b@example.test',
        tag='welcome',
        status='sent',
        include_ids=True,
    )
    request = transport.requests[0]
    assert request.url == f'{BASE}/messages/outbound'
    assert request.params == {
        'count': 10,
        'offset': 2,
        'recipient': 'b@example.test',
        'tag': 'welcome',
        'status': 'sent',
    }
    assert result['total_count'] == 4
    assert result['count'] == 2
    assert result['messages'][0] == {
        'message_ref': 'message_1',
        'from_address': 'a@example.test',
        'to': ['b@example.test', 'c@example.test', 'd@example.test'],
        'subject': 'Hi',
        'status': 'Sent',
        'received_at': 't',
        'message_id': 'm1',
    }
    assert result['messages'][1]['message_ref'] == 'message_3'
    assert result['messages'][1]['to'] == []
    plain = pm.list_outbound_messages()
    assert transport.requests[1].params == {'count': 25, 'offset': 0}
    assert plain['messages'] == []
    assert pm.list_outbound_messages(include_raw=True) == {'Messages': [], 'raw': True}
    for bad in (0, 501):
        with pytest.raises(ValueError, match='count must be between 1 and 500'):
            pm.list_outbound_messages(count=bad)


def test_message_summaries_hide_ids_by_default() -> None:
    pm, _ = _pm({'Messages': [{'MessageID': 'm1'}]})
    assert 'message_id' not in pm.list_outbound_messages()['messages'][0]
