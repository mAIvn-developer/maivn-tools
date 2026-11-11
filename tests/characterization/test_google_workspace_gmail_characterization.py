# pyright: strict
"""Characterization tests for the Gmail connector (U06 child B)."""

from __future__ import annotations

import base64
from collections.abc import Callable
from email import message_from_bytes
from typing import Any

import pytest

from maivn_tools.connectors.google_workspace import GmailToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://gmail.googleapis.com/gmail/v1/users/me'


def _gmail(*bodies: Any) -> tuple[GmailToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return GmailToolSet(token='tok', transport=transport), transport


def _b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip('=')


def _decode_raw(raw: str) -> Any:
    return message_from_bytes(base64.urlsafe_b64decode(raw + '=' * (-len(raw) % 4)))


def _content(payload: Any) -> dict[str, Any]:
    connector, _ = _gmail({'id': 'm1', 'threadId': 't1', 'payload': payload})
    return connector.get_message_content('m1')


# MARK: - Message content


def test_content_prefers_plain_text_over_html_alternative_and_lists_attachments() -> None:
    payload = {
        'mimeType': 'multipart/mixed',
        'headers': [
            {'name': 'From', 'value': 'a@example.test'},
            {'name': 'To', 'value': 'b@example.test'},
            {'name': 'Subject', 'value': 'Hi'},
            {'name': 'Date', 'value': 'Mon'},
            {'name': 5, 'value': 'ignored'},
            'not-a-header',
        ],
        'parts': [
            {
                'mimeType': 'multipart/alternative',
                'parts': [
                    {'mimeType': 'text/html', 'body': {'data': _b64('<p>html body</p>')}},
                    {'mimeType': 'text/plain', 'body': {'data': _b64('plain body')}},
                ],
            },
            {'mimeType': 'application/pdf', 'filename': 'a.pdf', 'body': {'size': 12}},
            {'mimeType': 'image/png', 'body': {'size': -1}},
            'junk',
        ],
    }
    result = _content(payload)
    assert result['text'] == 'plain body'
    assert result['text_source'] == 'text/plain'
    assert result['sender'] == 'a@example.test'
    assert result['to'] == 'b@example.test'
    assert result['subject'] == 'Hi'
    assert result['received_at'] == 'Mon'
    assert result['message_id'] == 'm1'
    assert result['thread_id'] == 't1'
    assert result['attachments'] == [
        {'filename': 'a.pdf', 'mime_type': 'application/pdf', 'size': 12},
        {'filename': None, 'mime_type': 'image/png', 'size': None},
    ]
    assert result['content_omitted'] is False
    assert result['text_truncated'] is False


def test_content_html_only_is_converted_to_visible_text() -> None:
    html = '<div>Hello <b>there</b></div><script>evil()</script><style>x{}</style><p>Bye</p>'
    result = _content({'mimeType': 'text/html', 'body': {'data': _b64(html)}})
    assert result['text'] == 'Hello there\nBye'
    assert result['text_source'] == 'text/html'


def test_content_mixed_sources_and_truncation() -> None:
    payload = {
        'mimeType': 'multipart/mixed',
        'parts': [
            {'mimeType': 'text/plain', 'body': {'data': _b64('abcdef')}},
            {'mimeType': 'text/html', 'body': {'data': _b64('<p>ghij</p>')}},
        ],
    }
    connector, transport = _gmail({'payload': payload})
    result = connector.get_message_content('m9', max_chars=4)
    assert transport.requests[0].url == f'{BASE}/messages/m9'
    assert transport.requests[0].params == {'format': 'full'}
    assert result['text_source'] == 'mixed'
    assert result['text'] == 'abcd'
    assert result['text_truncated'] is True
    assert result['omitted_characters'] == len('abcdef\n\nghij') - 4
    # Missing id/threadId fall back to the requested id and None.
    assert result['message_id'] == 'm9'
    assert result['thread_id'] is None


def test_content_omitted_text_parts_are_referenced_by_attachment_id() -> None:
    payload = {
        'mimeType': 'multipart/mixed',
        'parts': [
            {'mimeType': 'text/plain', 'body': {'attachmentId': 'att1', 'size': 99}},
            {'mimeType': 'text/html', 'body': {'attachmentId': 'att2', 'size': -3}},
        ],
    }
    result = _content(payload)
    assert result['omitted_parts'] == [
        {'mime_type': 'text/plain', 'attachment_id': 'att1', 'size': 99},
        {'mime_type': 'text/html', 'attachment_id': 'att2', 'size': None},
    ]
    assert result['content_omitted'] is True
    assert result['text'] == ''
    assert result['text_source'] is None


@pytest.mark.parametrize(
    'part',
    [
        {'mimeType': 'text/plain'},
        {'mimeType': 'text/plain', 'body': 'not-a-dict'},
        {'mimeType': 'text/plain', 'body': {}},
        {'mimeType': 'text/html', 'body': {'data': None}},
    ],
)
def test_content_text_part_without_data_yields_no_text(part: dict[str, Any]) -> None:
    result = _content(part)
    assert result['text'] == ''
    assert result['text_source'] is None
    assert result['content_omitted'] is True


def test_content_decodes_declared_charset() -> None:
    data = base64.urlsafe_b64encode('caf\xe9'.encode('latin-1')).decode()
    part = {
        'mimeType': 'text/plain',
        'headers': [{'name': 'Content-Type', 'value': 'text/plain; charset=latin-1'}],
        'body': {'data': data},
    }
    assert _content(part)['text'] == 'caf\xe9'


@pytest.mark.parametrize(
    ('part', 'message'),
    [
        ({'mimeType': 'text/plain', 'body': {'data': 5}}, 'must be a base64url string'),
        ({'mimeType': 'text/plain', 'body': {'data': '!!!!'}}, 'not valid base64url'),
        (
            {
                'mimeType': 'text/plain',
                'headers': [{'name': 'Content-Type', 'value': 'text/plain; charset=nope-x'}],
                'body': {'data': _b64('x')},
            },
            "cannot be decoded with charset 'nope-x'",
        ),
        (
            {
                'mimeType': 'text/plain',
                'headers': [{'name': 'Content-Type', 'value': 'text/plain; charset=ascii'}],
                'body': {'data': base64.urlsafe_b64encode(b'\xff\xfe').decode()},
            },
            "cannot be decoded with charset 'ascii'",
        ),
    ],
)
def test_content_rejects_undecodable_bodies(part: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        _content(part)


def test_content_tolerates_non_list_headers_and_attachment_disposition() -> None:
    part = {
        'mimeType': 'text/plain',
        'headers': 'oops',
        'body': {'data': _b64('x')},
    }
    assert _content(part)['text'] == 'x'
    attachment = {
        'mimeType': 'text/plain',
        'headers': [{'name': 'Content-Disposition', 'value': 'Attachment; filename=x'}],
        'body': {'data': _b64('x'), 'size': 1},
    }
    result = _content(attachment)
    assert result['text'] == ''
    assert result['attachments'] == [{'filename': None, 'mime_type': 'text/plain', 'size': 1}]


def test_content_message_headers_tolerate_malformed_payload_headers() -> None:
    connector, _ = _gmail(
        {
            'payload': {
                'mimeType': 'text/plain',
                'headers': [1, {'name': 'From', 'value': 7}, {'name': 'To', 'value': 'x@y.z'}],
                'body': {'data': _b64('t')},
            }
        }
    )
    result = connector.get_message_content('m1')
    assert result['sender'] == ''
    assert result['to'] == 'x@y.z'

    connector, _ = _gmail({'payload': {'mimeType': 'text/plain', 'headers': {}}})
    assert connector.get_message_content('m1')['sender'] == ''


def test_content_validates_arguments_and_payload() -> None:
    connector, _ = _gmail({'id': 'm1'})
    with pytest.raises(ValueError, match='message_id'):
        connector.get_message_content('')
    for bad in (0, 100_001, True, '5'):
        with pytest.raises(ValueError, match='max_chars'):
            connector.get_message_content('m1', max_chars=bad)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match='payload must be an object'):
        connector.get_message_content('m1')


def test_content_accepts_max_char_bounds() -> None:
    payload = {'mimeType': 'text/plain', 'body': {'data': _b64('xy')}}
    connector, _ = _gmail({'payload': payload}, {'payload': payload})
    assert connector.get_message_content('m1', max_chars=1)['text'] == 'x'
    assert connector.get_message_content('m1', max_chars=100_000)['text'] == 'xy'


# MARK: - Search and reads


def test_search_messages_sends_page_token_and_skips_bad_items() -> None:
    connector, transport = _gmail(
        {'messages': [3, {'threadId': 'x'}, {'id': 'm2'}], 'nextPageToken': 'n2'},
        {
            'id': 'm2',
            'threadId': 't2',
            'snippet': 's',
            'labelIds': ['INBOX'],
            'payload': {'headers': [{'name': 'Subject', 'value': 'S'}]},
        },
    )
    result = connector.search_messages('x', page_token='p1', include_ids=True)
    assert transport.requests[0].params == {'maxResults': 10, 'q': 'x', 'pageToken': 'p1'}
    assert transport.requests[1].url == f'{BASE}/messages/m2'
    assert transport.requests[1].params == {'format': 'metadata'}
    assert result['returnedCount'] == 1
    assert result['nextPageToken'] == 'n2'
    assert result['messages'][0]['message_ref'] == 'message_3'
    assert result['messages'][0]['message_id'] == 'm2'
    assert result['messages'][0]['thread_id'] == 't2'
    assert result['messages'][0]['subject'] == 'S'
    assert result['messages'][0]['label_ids'] == ['INBOX']
    assert result['resultSizeEstimate'] == 1


def test_search_messages_caps_summary_mode_but_not_raw_mode() -> None:
    connector, transport = _gmail(
        {'messages': [], 'resultSizeEstimate': 42}, {'messages': []}, {'messages': []}
    )
    capped = connector.search_messages(max_results=50)
    assert transport.requests[0].params['maxResults'] == 10
    assert capped['requestedMaxResults'] == 50
    assert capped['summaryLimit'] == 10
    assert capped['resultSizeEstimate'] == 42
    exact = connector.search_messages(max_results=10)
    assert 'requestedMaxResults' not in exact
    connector.search_messages(max_results=50, include_metadata=False)
    assert transport.requests[2].params['maxResults'] == 50
    for bad in (0, 501):
        with pytest.raises(ValueError, match='between 1 and 500'):
            connector.search_messages(max_results=bad)


def test_search_messages_tolerates_non_dict_payload_shapes() -> None:
    connector, _ = _gmail(
        {'messages': 'nope'},
        {'messages': [{'id': 'm1'}]},
        {'id': 'm1', 'payload': 'bad'},
    )
    assert connector.search_messages()['messages'] == []
    summary = connector.search_messages()['messages'][0]
    assert summary['sender'] == ''
    assert 'message_id' not in summary


def test_get_message_and_thread_validate_format() -> None:
    connector, transport = _gmail({'id': 'm'}, {'id': 't'})
    assert connector.get_message('m', 'raw') == {'id': 'm'}
    assert transport.requests[0].params == {'format': 'raw'}
    assert connector.get_thread('t', 'minimal') == {'id': 't'}
    assert transport.requests[1].url == f'{BASE}/threads/t'
    with pytest.raises(ValueError, match='format'):
        connector.get_message('m', 'weird')
    with pytest.raises(ValueError, match='format'):
        connector.get_thread('t', 'raw')
    with pytest.raises(ValueError, match='message_id'):
        connector.get_message('')
    with pytest.raises(ValueError, match='thread_id'):
        connector.get_thread('')


def test_list_labels_and_profile() -> None:
    connector, transport = _gmail(
        {'labels': [{'id': 'INBOX'}]}, {'labels': 'bad'}, {'emailAddress': 'e'}
    )
    assert connector.list_labels() == [{'id': 'INBOX'}]
    assert transport.requests[0].url == f'{BASE}/labels'
    assert connector.list_labels() == []
    assert connector.get_profile() == {'emailAddress': 'e'}
    assert connector.client.auth is not None


# MARK: - Sending and drafts


def test_send_email_builds_headers_alternative_body_and_thread() -> None:
    connector, transport = _gmail({'id': 'sent'})
    result = connector.send_email(
        ['a@example.test', 'b@example.test'],
        'Subj',
        'text body',
        body_html='<p>html</p>',
        cc=['c@example.test'],
        bcc=['d@example.test'],
        sender='me@example.test',
        reply_to='r@example.test',
        thread_id='T9',
    )
    assert result == {'id': 'sent'}
    request = transport.requests[0]
    assert request.method == 'POST'
    assert request.url == f'{BASE}/messages/send'
    assert request.json_body['threadId'] == 'T9'
    mime = _decode_raw(request.json_body['raw'])
    assert mime['To'] == 'a@example.test, b@example.test'
    assert mime['Subject'] == 'Subj'
    assert mime['From'] == 'me@example.test'
    assert mime['Cc'] == 'c@example.test'
    assert mime['Bcc'] == 'd@example.test'
    assert mime['Reply-To'] == 'r@example.test'
    assert mime.get_content_type() == 'multipart/alternative'
    assert [p.get_content_type() for p in mime.get_payload()] == ['text/plain', 'text/html']


def test_send_email_minimal_has_no_optional_headers_or_thread() -> None:
    connector, transport = _gmail({'id': 'sent'})
    connector.send_email(['a@example.test'], 'S', body_html='<p>x</p>')
    body = transport.requests[0].json_body
    assert set(body) == {'raw'}
    mime = _decode_raw(body['raw'])
    for header in ('From', 'Cc', 'Bcc', 'Reply-To'):
        assert mime[header] is None


def test_send_email_text_only_is_single_part_plain_text() -> None:
    connector, transport = _gmail({'id': 'sent'})
    connector.send_email(['a@example.test'], 'S', 'only text')
    mime = _decode_raw(transport.requests[0].json_body['raw'])
    assert mime.get_content_type() == 'text/plain'
    assert mime.get_payload().strip() == 'only text'


def test_send_email_validates_arguments() -> None:
    connector, transport = _gmail()
    with pytest.raises(ValueError, match='recipient'):
        connector.send_email([], 's', 'b')
    with pytest.raises(ValueError, match='body_text or body_html'):
        connector.send_email(['a@example.test'], 's')
    assert transport.requests == []


def test_create_and_update_draft_build_mime_payloads() -> None:
    connector, transport = _gmail({'id': 'd1'}, {'id': 'd1'}, {'id': 'd2'})
    kwargs: dict[str, Any] = {
        'body_html': '<p>h</p>',
        'cc': ['c@example.test'],
        'bcc': ['b@example.test'],
        'sender': 'me@example.test',
        'reply_to': 'r@example.test',
        'thread_id': 'T1',
    }
    connector.create_draft(['a@example.test'], 'S', 'body', **kwargs)
    connector.update_draft('d1', ['a@example.test'], 'S2', 'body', **kwargs)
    connector.create_draft(['a@example.test'], 'S3', 'body')
    create, update, bare = transport.requests
    assert (create.method, create.url) == ('POST', f'{BASE}/drafts')
    assert (update.method, update.url) == ('PUT', f'{BASE}/drafts/d1')
    for request, subject in ((create, 'S'), (update, 'S2')):
        message = request.json_body['message']
        assert message['threadId'] == 'T1'
        mime = _decode_raw(message['raw'])
        assert mime['Subject'] == subject
        assert mime['From'] == 'me@example.test'
        assert mime['Cc'] == 'c@example.test'
        assert mime['Bcc'] == 'b@example.test'
        assert mime['Reply-To'] == 'r@example.test'
        assert mime.get_content_type() == 'multipart/alternative'
    assert set(bare.json_body['message']) == {'raw'}
    assert _decode_raw(bare.json_body['message']['raw']).get_content_type() == 'text/plain'


def test_draft_validation_errors() -> None:
    connector, _ = _gmail()
    with pytest.raises(ValueError, match='recipient'):
        connector.create_draft([], 's', 'b')
    with pytest.raises(ValueError, match='body_text or body_html'):
        connector.create_draft(['a@example.test'], 's')
    with pytest.raises(ValueError, match='draft_id'):
        connector.update_draft('', ['a@example.test'], 's', 'b')
    with pytest.raises(ValueError, match='recipient'):
        connector.update_draft('d', [], 's', 'b')
    with pytest.raises(ValueError, match='body_text or body_html'):
        connector.update_draft('d', ['a@example.test'], 's')
    with pytest.raises(ValueError, match='draft_id'):
        connector.send_draft('')
    with pytest.raises(ValueError, match='draft_id'):
        connector.delete_draft('')
    with pytest.raises(ValueError, match='draft_id'):
        connector.get_draft('')
    with pytest.raises(ValueError, match='format'):
        connector.get_draft('d', 'bogus')


def test_draft_read_send_and_delete_requests() -> None:
    connector, transport = _gmail({'drafts': []}, {'id': 'd1'}, {'id': 'sent'}, {})
    connector.list_drafts(max_results=5, page_token='pg', query='is:x')
    assert transport.requests[0].params == {'maxResults': 5, 'q': 'is:x', 'pageToken': 'pg'}
    connector.get_draft('d1', 'full')
    assert transport.requests[1].url == f'{BASE}/drafts/d1'
    assert transport.requests[1].params == {'format': 'full'}
    assert connector.send_draft('d1') == {'id': 'sent'}
    assert transport.requests[2].url == f'{BASE}/drafts/send'
    assert transport.requests[2].json_body == {'id': 'd1'}
    assert connector.delete_draft('d1') == {'id': 'd1', 'deleted': True}
    assert (transport.requests[3].method, transport.requests[3].url) == (
        'DELETE',
        f'{BASE}/drafts/d1',
    )


def test_list_drafts_validates_and_omits_empty_params() -> None:
    connector, transport = _gmail({'drafts': []})
    with pytest.raises(ValueError, match='max_results'):
        connector.list_drafts(max_results=0)
    with pytest.raises(ValueError, match='max_results'):
        connector.list_drafts(max_results=501)
    connector.list_drafts()
    assert transport.requests[0].params == {'maxResults': 25}


# MARK: - Labels, modify, trash


def test_modify_labels_and_thread_labels_only_send_supplied_sides() -> None:
    connector, transport = _gmail({}, {}, {}, {})
    connector.modify_labels('m1', add_label_ids=['A'])
    connector.modify_labels('m1', remove_label_ids=['B'])
    connector.modify_thread_labels('t1', add_label_ids=['A'])
    connector.modify_thread_labels('t1', remove_label_ids=['B'])
    assert [r.url for r in transport.requests] == [
        f'{BASE}/messages/m1/modify',
        f'{BASE}/messages/m1/modify',
        f'{BASE}/threads/t1/modify',
        f'{BASE}/threads/t1/modify',
    ]
    assert [r.json_body for r in transport.requests] == [
        {'addLabelIds': ['A']},
        {'removeLabelIds': ['B']},
        {'addLabelIds': ['A']},
        {'removeLabelIds': ['B']},
    ]


def test_modify_validation_errors() -> None:
    connector, transport = _gmail()
    with pytest.raises(ValueError, match='message_id'):
        connector.modify_labels('', add_label_ids=['A'])
    with pytest.raises(ValueError, match='at least one'):
        connector.modify_labels('m')
    with pytest.raises(ValueError, match='thread_id'):
        connector.modify_thread_labels('', add_label_ids=['A'])
    with pytest.raises(ValueError, match='at least one'):
        connector.modify_thread_labels('t')
    assert transport.requests == []


@pytest.mark.parametrize(
    ('method', 'suffix'),
    [
        ('trash_message', '/messages/X/trash'),
        ('untrash_message', '/messages/X/untrash'),
        ('trash_thread', '/threads/X/trash'),
        ('untrash_thread', '/threads/X/untrash'),
    ],
)
def test_trash_family_posts_to_action_path_and_rejects_empty_ids(method: str, suffix: str) -> None:
    connector, transport = _gmail({'id': 'X'})
    call: Callable[[str], Any] = getattr(connector, method)
    assert call('X') == {'id': 'X'}
    assert (transport.requests[0].method, transport.requests[0].url) == ('POST', BASE + suffix)
    with pytest.raises(ValueError, match='must be a non-empty string'):
        call('')


def test_label_crud() -> None:
    connector, transport = _gmail({'id': 'L'}, {'id': 'L'}, {'id': 'L'}, {})
    connector.get_label('L')
    connector.create_label('Work', label_list_visibility='labelHide')
    connector.update_label('L', {'name': 'New'})
    assert connector.delete_label('L') == {'id': 'L', 'deleted': True}
    get, create, patch, delete = transport.requests
    assert get.url == f'{BASE}/labels/L'
    assert create.json_body == {
        'name': 'Work',
        'labelListVisibility': 'labelHide',
        'messageListVisibility': 'show',
    }
    assert (patch.method, patch.url, patch.json_body) == (
        'PATCH',
        f'{BASE}/labels/L',
        {'name': 'New'},
    )
    assert (delete.method, delete.url) == ('DELETE', f'{BASE}/labels/L')
    for call in (
        lambda: connector.get_label(''),
        lambda: connector.create_label(''),
        lambda: connector.update_label('', {'a': 1}),
        lambda: connector.update_label('L', {}),
        lambda: connector.delete_label(''),
    ):
        with pytest.raises(ValueError, match='must'):
            call()


# MARK: - Attachments, batch, history, settings


def test_get_attachment_path_and_validation() -> None:
    connector, transport = _gmail({'size': 1, 'data': 'QQ'})
    assert connector.get_attachment('m1', 'a1')['data'] == 'QQ'
    assert transport.requests[0].url == f'{BASE}/messages/m1/attachments/a1'
    with pytest.raises(ValueError, match='non-empty'):
        connector.get_attachment('', 'a1')
    with pytest.raises(ValueError, match='non-empty'):
        connector.get_attachment('m1', '')


def test_batch_modify_and_delete() -> None:
    connector, transport = _gmail({}, {}, {}, {})
    assert connector.batch_modify_messages(['a', 'b'], add_label_ids=['X']) == {
        'count': 2,
        'ok': True,
    }
    connector.batch_modify_messages(['a'], remove_label_ids=['Y'])
    assert connector.batch_delete_messages(['a', 'b', 'c']) == {'count': 3, 'deleted': True}
    first, second, delete = transport.requests
    assert first.url == f'{BASE}/messages/batchModify'
    assert first.json_body == {'ids': ['a', 'b'], 'addLabelIds': ['X']}
    assert second.json_body == {'ids': ['a'], 'removeLabelIds': ['Y']}
    assert delete.url == f'{BASE}/messages/batchDelete'
    assert delete.json_body == {'ids': ['a', 'b', 'c']}


def test_batch_limits() -> None:
    connector, _ = _gmail({}, {})
    ids = [str(i) for i in range(1000)]
    connector.batch_modify_messages(ids, add_label_ids=['X'])
    connector.batch_delete_messages(ids)
    too_many = [*ids, 'extra']
    with pytest.raises(ValueError, match='1000 ids per batchModify'):
        connector.batch_modify_messages(too_many, add_label_ids=['X'])
    with pytest.raises(ValueError, match='1000 ids per batchDelete'):
        connector.batch_delete_messages(too_many)
    with pytest.raises(ValueError, match='message_ids'):
        connector.batch_modify_messages([], add_label_ids=['X'])
    with pytest.raises(ValueError, match='message_ids'):
        connector.batch_delete_messages([])
    with pytest.raises(ValueError, match='at least one'):
        connector.batch_modify_messages(['a'])


def test_list_history_params_and_validation() -> None:
    connector, transport = _gmail({'history': []}, {'history': []})
    connector.list_history(
        '100', label_id='INBOX', history_types=['messageAdded'], max_results=7, page_token='p'
    )
    connector.list_history('100')
    assert transport.requests[0].url == f'{BASE}/history'
    assert transport.requests[0].params == {
        'startHistoryId': '100',
        'maxResults': 7,
        'labelId': 'INBOX',
        'historyTypes': ['messageAdded'],
        'pageToken': 'p',
    }
    assert transport.requests[1].params == {'startHistoryId': '100', 'maxResults': 100}
    with pytest.raises(ValueError, match='start_history_id'):
        connector.list_history('')
    with pytest.raises(ValueError, match='max_results'):
        connector.list_history('1', max_results=501)


def test_list_threads_params_and_validation() -> None:
    connector, transport = _gmail({'threads': []}, {'threads': []})
    connector.list_threads('q', label_ids=['L'], max_results=3, page_token='p')
    connector.list_threads()
    assert transport.requests[0].params == {
        'maxResults': 3,
        'q': 'q',
        'labelIds': ['L'],
        'pageToken': 'p',
    }
    assert transport.requests[1].params == {'maxResults': 25}
    for bad in (0, 501):
        with pytest.raises(ValueError, match='max_results'):
            connector.list_threads(max_results=bad)


def test_filters_send_as_and_vacation() -> None:
    connector, transport = _gmail({'filter': []}, {'id': 'f'}, {}, {'sendAs': []}, {}, {})
    connector.list_filters()
    connector.create_filter({'from': 'a'}, {'addLabelIds': ['X']})
    assert connector.delete_filter('f1') == {'id': 'f1', 'deleted': True}
    connector.list_send_as()
    connector.get_vacation_settings()
    connector.update_vacation_settings({'enableAutoReply': True})
    urls = [(r.method, r.url) for r in transport.requests]
    assert urls == [
        ('GET', f'{BASE}/settings/filters'),
        ('POST', f'{BASE}/settings/filters'),
        ('DELETE', f'{BASE}/settings/filters/f1'),
        ('GET', f'{BASE}/settings/sendAs'),
        ('GET', f'{BASE}/settings/vacation'),
        ('PUT', f'{BASE}/settings/vacation'),
    ]
    assert transport.requests[1].json_body == {
        'criteria': {'from': 'a'},
        'action': {'addLabelIds': ['X']},
    }
    assert transport.requests[5].json_body == {'enableAutoReply': True}
    with pytest.raises(ValueError, match='criteria and action'):
        connector.create_filter({}, {'a': 1})
    with pytest.raises(ValueError, match='criteria and action'):
        connector.create_filter({'a': 1}, {})
    with pytest.raises(ValueError, match='filter_id'):
        connector.delete_filter('')
    with pytest.raises(ValueError, match='settings'):
        connector.update_vacation_settings({})


def test_custom_user_is_used_in_paths() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({'emailAddress': 'x'}))
    GmailToolSet(token='tok', user='u@example.test', transport=transport).get_profile()
    assert transport.requests[0].url.endswith('/users/u@example.test/profile')
