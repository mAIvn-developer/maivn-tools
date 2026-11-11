# pyright: strict
"""Characterization of the Outlook Mail tools: query params, payloads, summaries, id resolution."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.microsoft_graph import OutlookMailToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://graph.microsoft.com/v1.0'


def _mail(user: str = 'me') -> tuple[OutlookMailToolSet, MockTransport]:
    transport = MockTransport()
    return OutlookMailToolSet(token='at-graph', user=user, transport=transport), transport


# MARK: - Folders


def test_list_folders_validates_top_and_skips_junk_entries() -> None:
    mail, transport = _mail()
    for top in (0, 1001):
        with pytest.raises(ValueError, match='top must be between 1 and 1000'):
            mail.list_folders(top=top)
    assert transport.requests == []
    transport.enqueue(
        json_response(
            {
                'value': [
                    {'id': 'f1', 'displayName': 'Inbox', 'totalItemCount': 3, 'unreadItemCount': 1},
                    'junk',
                    {'id': 'f3'},
                ]
            }
        )
    )
    result = mail.list_folders(include_ids=True)
    assert transport.requests[0].params == {'$top': 25}
    assert result['folders'][0] == {
        'folder_ref': 'folder_1',
        'display_name': 'Inbox',
        'total_item_count': 3,
        'unread_item_count': 1,
        'folder_id': 'f1',
        'parent_folder_id': '',
    }
    assert result['folders'][1]['folder_ref'] == 'folder_3'
    assert result['folders'][1]['display_name'] == ''


# MARK: - search_messages params


def test_search_messages_param_combinations() -> None:
    mail, transport = _mail()
    for _ in range(3):
        transport.enqueue(json_response({'value': []}))
    mail.search_messages(search='"exact phrase"', filter='isRead eq false', select='subject')
    mail.search_messages(select=None, order_by=None)
    mail.search_messages(filter="from/emailAddress/address eq 'a@example.test'", top=3)
    quoted, bare, filtered = transport.requests
    assert quoted.params['$search'] == '"exact phrase"'
    assert quoted.params['$filter'] == 'isRead eq false'
    assert quoted.params['$select'] == 'subject'
    assert '$orderby' not in quoted.params
    assert set(bare.params) == {'$top'}
    assert filtered.params['$top'] == 3
    assert filtered.params['$orderby'] == 'receivedDateTime desc'
    assert filtered.url == f'{BASE}/me/messages'


def test_search_messages_validates_top() -> None:
    mail, transport = _mail()
    for top in (0, 1001):
        with pytest.raises(ValueError, match='top must be between 1 and 1000'):
            mail.search_messages(top=top)
    assert transport.requests == []


# MARK: - Summaries


def test_message_summaries_cover_sender_recipient_variants_and_next_link() -> None:
    mail, transport = _mail()
    transport.enqueue(
        json_response(
            {
                'value': [
                    {
                        'id': 'm1',
                        'conversationId': 'conv-1',
                        'from': {'emailAddress': {'name': 'Alice', 'address': 'a@example.test'}},
                        'toRecipients': [
                            {'emailAddress': {'address': 'b@example.test'}},
                            {'emailAddress': {'address': 9}},
                            {'emailAddress': 'bad'},
                            'bad',
                        ],
                        'subject': 'Hi',
                        'isRead': True,
                    },
                    'junk',
                    {'id': 'm3', 'from': {'emailAddress': {'address': 'only@example.test'}}},
                    {'id': 'm4', 'from': {'emailAddress': {'name': 'Nameless'}}},
                    {'id': 'm5', 'from': 'bad', 'toRecipients': 'bad'},
                    {'id': 'm6', 'from': {'emailAddress': 'bad'}},
                ],
                '@odata.nextLink': f'{BASE}/me/messages?$skip=5',
            }
        )
    )
    result = mail.search_messages(include_ids=True)
    first, third, fourth, fifth, sixth = result['messages']
    assert first['sender'] == 'Alice <a@example.test>'
    assert first['to'] == ['b@example.test']
    assert first['message_id'] == 'm1'
    assert first['conversation_id'] == 'conv-1'
    assert first['is_read'] is True
    assert third['message_ref'] == 'message_3'
    assert third['sender'] == 'only@example.test'
    assert 'conversation_id' not in third
    assert fourth['sender'] == 'Nameless'
    assert fifth['sender'] == ''
    assert fifth['to'] == []
    assert sixth['sender'] == ''
    assert result['nextLink'] == f'{BASE}/me/messages?$skip=5'


def test_message_list_with_non_list_value_is_empty() -> None:
    mail, transport = _mail()
    transport.enqueue(json_response({'value': 'oops'}))
    assert mail.search_messages() == {'messages': []}


# MARK: - Message ids


def test_get_message_resolves_ids_from_dicts_and_lists() -> None:
    mail, transport = _mail()
    for _ in range(3):
        transport.enqueue(json_response({'id': 'x'}))
    mail.get_message('raw-id')
    mail.get_message({'message_id': 'from-dict', 'id': 'ignored'})
    mail.get_message(['', {}, {'id': 'from-list'}])
    assert [r.url for r in transport.requests] == [
        f'{BASE}/me/messages/raw-id',
        f'{BASE}/me/messages/from-dict',
        f'{BASE}/me/messages/from-list',
    ]


_BAD_MESSAGE_IDS: list[tuple[Any, str]] = [
    ('', 'message_id must be a non-empty string'),
    ({'id': ''}, "'message_id' or 'id'"),
    ([], 'no valid message id found in list'),
    ([{}, ''], 'no valid message id found in list'),
    (7, 'string, dict, or list with an id'),
]


@pytest.mark.parametrize(('candidate', 'message'), _BAD_MESSAGE_IDS)
def test_get_message_rejects_unusable_ids(candidate: Any, message: str) -> None:
    mail, transport = _mail()
    with pytest.raises(ValueError, match=message):
        mail.get_message(candidate)
    assert transport.requests == []


# MARK: - Sending and drafts


def test_send_email_variants() -> None:
    mail, transport = _mail()
    for _ in range(3):
        transport.enqueue(json_response({}, status=202))
    html = mail.send_email(
        ['a@example.test'],
        'Subject',
        body_html='<b>Hi</b>',
        cc=['c@example.test'],
        bcc=['d@example.test'],
        save_to_sent=False,
    )
    text = mail.send_email(['a@example.test'], 'Subject', 'plain')
    both = mail.send_email(['a@example.test'], 'Subject', 'plain', body_html='<i>x</i>')
    assert html == {'sent': True, 'status': 202}
    assert text == {'sent': True, 'status': 202}
    assert both['sent'] is True
    html_req, text_req, both_req = transport.requests
    assert html_req.url == f'{BASE}/me/sendMail'
    assert html_req.json_body == {
        'message': {
            'subject': 'Subject',
            'body': {'contentType': 'HTML', 'content': '<b>Hi</b>'},
            'toRecipients': [{'emailAddress': {'address': 'a@example.test'}}],
            'ccRecipients': [{'emailAddress': {'address': 'c@example.test'}}],
            'bccRecipients': [{'emailAddress': {'address': 'd@example.test'}}],
        },
        'saveToSentItems': False,
    }
    assert text_req.json_body['message']['body'] == {'contentType': 'Text', 'content': 'plain'}
    assert 'ccRecipients' not in text_req.json_body['message']
    assert 'bccRecipients' not in text_req.json_body['message']
    assert text_req.json_body['saveToSentItems'] is True
    assert both_req.json_body['message']['body']['contentType'] == 'HTML'


def test_send_email_validation() -> None:
    mail, transport = _mail()
    with pytest.raises(ValueError, match='to must contain at least one recipient'):
        mail.send_email([], 'S', 'b')
    with pytest.raises(ValueError, match='body_text or body_html must be supplied'):
        mail.send_email(['a@example.test'], 'S')
    assert transport.requests == []


def test_create_draft_variants_and_validation() -> None:
    mail, transport = _mail()
    transport.enqueue(json_response({'id': 'd1'}))
    transport.enqueue(json_response({'id': 'd2'}))
    full = mail.create_draft(
        ['a@example.test'],
        'S',
        body_html='<p>x</p>',
        cc=['c@example.test'],
        bcc=['d@example.test'],
    )
    mail.create_draft(['a@example.test'], 'S', 'plain')
    assert full == {'id': 'd1'}
    first, second = transport.requests
    assert first.url == f'{BASE}/me/messages'
    assert first.json_body == {
        'subject': 'S',
        'body': {'contentType': 'HTML', 'content': '<p>x</p>'},
        'toRecipients': [{'emailAddress': {'address': 'a@example.test'}}],
        'ccRecipients': [{'emailAddress': {'address': 'c@example.test'}}],
        'bccRecipients': [{'emailAddress': {'address': 'd@example.test'}}],
    }
    assert set(second.json_body) == {'subject', 'body', 'toRecipients'}
    with pytest.raises(ValueError, match='to must contain at least one recipient'):
        mail.create_draft([], 'S', 'b')
    with pytest.raises(ValueError, match='body_text or body_html must be supplied'):
        mail.create_draft(['a@example.test'], 'S')


# MARK: - Attachments


def test_attachment_validation_runs_before_any_request() -> None:
    mail, transport = _mail()
    with pytest.raises(ValueError, match='attachment_id must be non-empty'):
        mail.get_attachment('m', '')
    with pytest.raises(ValueError, match='name and content_base64 must be non-empty'):
        mail.add_attachment('m', name='', content_base64='AA==')
    with pytest.raises(ValueError, match='name and content_base64 must be non-empty'):
        mail.add_attachment('m', name='a.txt', content_base64='')
    assert transport.requests == []


# MARK: - Messages in a folder


def test_list_messages_in_folder_params() -> None:
    mail, transport = _mail()
    for _ in range(3):
        transport.enqueue(json_response({'value': []}))
    mail.list_messages_in_folder(
        {'folder_id': 'fld'},
        top=4,
        filter='isRead eq false',
        select='subject',
        order_by='subject',
    )
    mail.list_messages_in_folder('inbox', select=None, order_by=None)
    mail.list_messages_in_folder('drafts')
    full, bare, default = transport.requests
    assert full.url == f'{BASE}/me/mailFolders/fld/messages'
    assert full.params == {
        '$top': 4,
        '$filter': 'isRead eq false',
        '$select': 'subject',
        '$orderby': 'subject',
    }
    assert bare.url == f'{BASE}/me/mailFolders/inbox/messages'
    assert set(bare.params) == {'$top'}
    assert default.params['$orderby'] == 'receivedDateTime desc'
    assert 'subject' in default.params['$select']


def test_list_messages_in_folder_raw_payload_and_validation() -> None:
    mail, transport = _mail()
    raw = {'value': [{'id': 'm1'}]}
    transport.enqueue(json_response(raw))
    assert mail.list_messages_in_folder('inbox', include_metadata=False) == raw
    for top in (0, 1001):
        with pytest.raises(ValueError, match='top must be between 1 and 1000'):
            mail.list_messages_in_folder('inbox', top=top)
    with pytest.raises(ValueError, match='folder_id must be a non-empty string'):
        mail.list_messages_in_folder('')
    with pytest.raises(ValueError, match="'folder_id' or 'id'"):
        mail.list_messages_in_folder({'id': ''})
    with pytest.raises(ValueError, match='string or dict with an id'):
        mail.list_messages_in_folder(5)
    assert len(transport.requests) == 1


def test_other_user_prefix() -> None:
    mail, transport = _mail('bob@example.test')
    transport.enqueue(json_response({'value': []}))
    mail.search_messages()
    assert transport.requests[0].url == f'{BASE}/users/bob@example.test/messages'
