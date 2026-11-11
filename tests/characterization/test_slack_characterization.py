# pyright: strict
"""Characterization of the Slack tools: request shapes, channel and timestamp resolution."""

from __future__ import annotations

from typing import Any, cast

import pytest

from maivn_tools.connectors.slack import SlackApiError, SlackToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://slack.com/api'


def _slack() -> tuple[SlackToolSet, MockTransport]:
    transport = MockTransport()
    return SlackToolSet(token='xoxb-fake', transport=transport), transport


def _ok(**extra: Any) -> Any:
    return json_response({'ok': True, **extra})


# MARK: - Error handling


def test_failed_ok_flag_raises_with_slack_error_code() -> None:
    slack, transport = _slack()
    transport.enqueue(json_response({'ok': False, 'error': 'channel_not_found'}))
    with pytest.raises(SlackApiError, match='channel_not_found') as caught:
        slack.channel_info('C0123456789')
    assert '/conversations.info' in str(caught.value)
    assert 'xoxb-fake' not in str(caught.value)


def test_non_object_json_raises_unknown_error() -> None:
    slack, transport = _slack()
    transport.enqueue(json_response(['not', 'an', 'object']))
    with pytest.raises(SlackApiError, match='unknown_error'):
        slack.auth_test()


def test_every_call_sends_bearer_token() -> None:
    slack, transport = _slack()
    transport.enqueue(_ok(user='bot'))
    assert slack.auth_test()['user'] == 'bot'
    request = transport.requests[0]
    assert (request.method, request.url) == ('POST', f'{BASE}/auth.test')
    assert request.headers['Authorization'] == 'Bearer xoxb-fake'


# MARK: - Channel resolution


def test_channel_resolution_accepts_ids_names_dicts_and_lists() -> None:
    slack, transport = _slack()
    for _ in range(8):
        transport.enqueue(_ok(channel={}))
    slack.channel_info('C0123456789')
    slack.channel_info({'channel_id': 'C1111111111', 'id': 'ignored'})
    slack.channel_info({'id': 'C2222222222'})
    slack.channel_info({'channel': 'C3333333333'})
    slack.channel_info(['C4444444444'])
    slack.channel_info('general')
    slack.channel_info({'name': 'random'})
    slack.channel_info([{'name': 'ops'}])
    assert [r.params['channel'] for r in transport.requests] == [
        'C0123456789',
        'C1111111111',
        'C2222222222',
        'C3333333333',
        'C4444444444',
        'general',
        'random',
        'ops',
    ]


def test_channel_names_are_remembered_from_listings_and_creation() -> None:
    slack, transport = _slack()
    transport.enqueue(
        _ok(
            channels=[
                {'id': 'C0000000001', 'name': 'incidents'},
                'junk',
                {'id': 'C0000000002', 'name_normalized': 'ops'},
                {'id': 'C0000000003'},
                {'name': 'no-id'},
            ]
        )
    )
    transport.enqueue(_ok(channel={}))
    transport.enqueue(_ok(channel={}))
    transport.enqueue(_ok(channel={}))
    summaries = slack.list_channels()['channels']
    assert [c['channel_ref'] for c in summaries] == [
        'channel_1',
        'channel_3',
        'channel_4',
        'channel_5',
    ]
    slack.channel_info('#incidents')
    slack.channel_info({'name': 'ops'})
    slack.channel_info('no-id')
    assert [r.params['channel'] for r in transport.requests[1:]] == [
        'C0000000001',
        'C0000000002',
        'no-id',
    ]


def test_create_channel_remembers_the_new_name_when_slack_returns_an_id() -> None:
    slack, transport = _slack()
    transport.enqueue(_ok(channel={'id': 'C0000000009', 'name': 'launch'}))
    transport.enqueue(_ok(channel={'id': 'C0000000008'}))
    transport.enqueue(_ok(channel='unexpected'))
    transport.enqueue(_ok(channel={}))
    transport.enqueue(_ok(channel={}))
    slack.create_channel('launch')
    slack.create_channel('fallback-name', is_private=True)
    slack.create_channel('odd')
    slack.channel_info('launch')
    slack.channel_info('fallback-name')
    created, private, _, by_name, by_fallback = transport.requests
    assert created.json_body == {'name': 'launch', 'is_private': False}
    assert private.json_body == {'name': 'fallback-name', 'is_private': True}
    assert by_name.params['channel'] == 'C0000000009'
    assert by_fallback.params['channel'] == 'C0000000008'


def test_channel_resolution_errors() -> None:
    slack, transport = _slack()
    with pytest.raises(ValueError, match='channel must be non-empty'):
        slack.channel_info([])
    with pytest.raises(ValueError, match='channel dict must contain'):
        slack.channel_info({'other': 'x'})
    with pytest.raises(ValueError, match='channel must be a non-empty string'):
        slack.channel_info('')
    with pytest.raises(ValueError, match='channel must be a string, dict, or list'):
        slack.channel_info(cast('Any', 42))
    assert transport.requests == []


# MARK: - Timestamp resolution


def test_timestamp_resolution_accepts_strings_numbers_and_message_dicts() -> None:
    slack, transport = _slack()
    for _ in range(6):
        transport.enqueue(_ok())
    channel = 'C0123456789'
    slack.add_reaction(channel, '1700000000.000100', 'eyes')
    slack.add_reaction(channel, {'ts': '1.1', 'timestamp': 'ignored'}, 'eyes')
    slack.add_reaction(channel, {'timestamp': '2.2'}, 'eyes')
    slack.add_reaction(channel, {'message_ts': '3.3'}, 'eyes')
    slack.add_reaction(channel, {'message': {'ts': '4.4'}}, 'eyes')
    slack.add_reaction(channel, cast('Any', 1700000000.5), 'eyes')
    assert [r.json_body['timestamp'] for r in transport.requests] == [
        '1700000000.000100',
        '1.1',
        '2.2',
        '3.3',
        '4.4',
        '1700000000.5',
    ]


@pytest.mark.parametrize(
    ('timestamp', 'message'),
    [
        ({'message': {'ts': ''}}, "ts dict must contain a 'ts' field"),
        ({'message': 'x'}, "ts dict must contain a 'ts' field"),
        ({}, "ts dict must contain a 'ts' field"),
        ('', 'ts must be a non-empty string'),
        (None, 'ts must be a string or message dict'),
    ],
)
def test_timestamp_resolution_errors(timestamp: Any, message: str) -> None:
    slack, transport = _slack()
    with pytest.raises(ValueError, match=message):
        slack.add_reaction('C0123456789', timestamp, 'eyes')
    assert transport.requests == []


# MARK: - Optional query parameters


def test_cursor_and_filters_are_sent_only_when_given() -> None:
    slack, transport = _slack()
    for _ in range(8):
        transport.enqueue(_ok())
    slack.list_users()
    slack.list_users(limit=5, cursor='dXNlcg==', include_locale=True)
    slack.channel_members('C0123456789')
    slack.channel_members('C0123456789', limit=7, cursor='abc')
    slack.thread_replies('C0123456789', '1.1')
    slack.thread_replies('C0123456789', '1.1', limit=9, cursor='xyz')
    slack.list_files()
    slack.list_files(channel='C0123456789', user='U0123456789', count=5, page=2)
    (
        plain_users,
        full_users,
        plain_members,
        full_members,
        plain_replies,
        full_replies,
        plain_files,
        full_files,
    ) = transport.requests
    assert plain_users.params == {'limit': 100, 'include_locale': 'false'}
    assert full_users.params == {'limit': 5, 'include_locale': 'true', 'cursor': 'dXNlcg=='}
    assert 'cursor' not in plain_members.params
    assert full_members.params == {'channel': 'C0123456789', 'limit': 7, 'cursor': 'abc'}
    assert 'cursor' not in plain_replies.params
    assert full_replies.params == {
        'channel': 'C0123456789',
        'ts': '1.1',
        'limit': 9,
        'cursor': 'xyz',
    }
    assert plain_files.params == {'count': 100, 'page': 1}
    assert full_files.params == {
        'count': 5,
        'page': 2,
        'channel': 'C0123456789',
        'user': 'U0123456789',
    }


def test_reminder_user_is_optional() -> None:
    slack, transport = _slack()
    transport.enqueue(_ok())
    transport.enqueue(_ok())
    slack.add_reminder('Ship it', 'in 5 minutes')
    slack.add_reminder('Ship it', 'tomorrow', user='U0123456789')
    plain, targeted = transport.requests
    assert plain.url == f'{BASE}/reminders.add'
    assert plain.json_body == {'text': 'Ship it', 'time': 'in 5 minutes'}
    assert targeted.json_body['user'] == 'U0123456789'


# MARK: - History and search summaries


def test_channel_history_raw_payload_and_summaries() -> None:
    slack, transport = _slack()
    raw = _ok(messages=[{'ts': '1.1', 'text': 'hi'}])
    transport.enqueue(raw)
    transport.enqueue(
        _ok(
            messages=[
                {'user': 'U1', 'text': 'hello', 'ts': '2.2', 'reply_count': 3},
                'junk',
                {'text': 'bare'},
            ],
            response_metadata={'next_cursor': 'next'},
        )
    )
    assert (
        slack.channel_history('C0123456789', include_metadata=False)['messages'][0]['text'] == 'hi'
    )
    result = slack.channel_history(
        'C0123456789', limit=2, cursor='c', oldest='1', latest='9', include_ids=True
    )
    assert transport.requests[1].params == {
        'channel': 'C0123456789',
        'limit': 2,
        'cursor': 'c',
        'oldest': '1',
        'latest': '9',
    }
    first, second = result['messages']
    assert first == {
        'message_ref': 'message_1',
        'user_id': 'U1',
        'text': 'hello',
        'ts': '2.2',
        'thread_ts': None,
        'reply_count': 3,
        'channel_id': 'C0123456789',
    }
    assert second['message_ref'] == 'message_3'
    assert result['next_cursor'] == 'next'


def test_search_messages_raw_payload_and_junk_matches() -> None:
    slack, transport = _slack()
    transport.enqueue(_ok(messages={'matches': [{'text': 'raw'}]}))
    transport.enqueue(
        _ok(
            messages={
                'matches': [
                    {
                        'username': 'alice',
                        'text': 'found it',
                        'ts': '1.1',
                        'permalink': 'https://example.slack.test/p1',
                        'channel': {'name': 'incidents', 'id': 'C0123456789'},
                    },
                    'junk',
                ]
            }
        )
    )
    raw = slack.search_messages('deploy', include_metadata=False)
    summarized = slack.search_messages('deploy', count=5, page=2, sort='score', sort_dir='asc')
    assert raw['messages']['matches'] == [{'text': 'raw'}]
    request = transport.requests[1]
    assert request.url == f'{BASE}/search.messages'
    assert request.params == {
        'query': 'deploy',
        'sort': 'score',
        'sort_dir': 'asc',
        'count': 5,
        'page': 2,
    }
    assert len(summarized['messages']) == 1
    assert summarized['messages'][0]['username'] == 'alice'
    assert summarized['messages'][0]['channel_name'] == 'incidents'


# MARK: - Argument validation


def test_blank_arguments_are_refused_before_any_request() -> None:
    slack, transport = _slack()
    channel = 'C0123456789'
    with pytest.raises(ValueError, match='user must be non-empty'):
        slack.kick_from_channel(channel, '')
    with pytest.raises(ValueError, match='users must contain at least one id'):
        slack.open_im([])
    with pytest.raises(ValueError, match='user must be non-empty'):
        slack.post_ephemeral(channel, '', 'hi')
    with pytest.raises(ValueError, match='text or blocks must be supplied'):
        slack.post_ephemeral(channel, 'U0123456789')
    with pytest.raises(ValueError, match='text must be non-empty'):
        slack.schedule_message(channel, 1_800_000_000, '')
    with pytest.raises(ValueError, match='post_at must be a positive Unix timestamp'):
        slack.schedule_message(channel, 0, 'later')
    with pytest.raises(ValueError, match='name must be non-empty'):
        slack.add_reaction(channel, '1.1', '')
    with pytest.raises(ValueError, match='name must be non-empty'):
        slack.remove_reaction(channel, '1.1', '')
    with pytest.raises(ValueError, match='thread_ts must be non-empty'):
        slack.thread_replies(channel, '')
    assert transport.requests == []


def test_open_im_and_ephemeral_and_scheduled_payloads() -> None:
    slack, transport = _slack()
    for _ in range(4):
        transport.enqueue(_ok())
    slack.open_im(['U1', 'U2'], return_im=False)
    slack.post_ephemeral('C0123456789', 'U1', blocks=[{'type': 'divider'}])
    slack.schedule_message('C0123456789', 1_800_000_000, 'Later')
    slack.remove_reaction('C0123456789', '1.1', 'eyes')
    opened, ephemeral, scheduled, removed = transport.requests
    assert opened.json_body == {'users': 'U1,U2', 'return_im': False}
    assert ephemeral.url == f'{BASE}/chat.postEphemeral'
    assert ephemeral.json_body == {
        'channel': 'C0123456789',
        'user': 'U1',
        'blocks': [{'type': 'divider'}],
    }
    assert scheduled.url == f'{BASE}/chat.scheduleMessage'
    assert scheduled.json_body == {
        'channel': 'C0123456789',
        'post_at': 1_800_000_000,
        'text': 'Later',
    }
    assert removed.url == f'{BASE}/reactions.remove'


# MARK: - Channel id length boundary and message mutation payloads


def test_only_ids_of_nine_or_more_characters_bypass_the_name_cache() -> None:
    slack, transport = _slack()
    transport.enqueue(_ok(channel={'id': 'C0000000099', 'name': 'C12345678'}))
    transport.enqueue(_ok(channel={'id': 'C0000000098', 'name': 'C1234567'}))
    transport.enqueue(_ok(channel={}))
    transport.enqueue(_ok(channel={}))
    slack.create_channel('C12345678')
    slack.create_channel('C1234567')
    slack.channel_info('C12345678')
    slack.channel_info('C1234567')
    assert transport.requests[2].params['channel'] == 'C12345678'
    assert transport.requests[3].params['channel'] == 'C0000000098'


def test_post_update_and_delete_payloads() -> None:
    slack, transport = _slack()
    for _ in range(5):
        transport.enqueue(_ok())
    slack.post_message('C0123456789', 'hello')
    slack.post_message('C0123456789', blocks=[{'type': 'divider'}], thread_ts='1.1')
    slack.update_message('C0123456789', {'ts': '2.2'}, 'edited')
    slack.update_message('C0123456789', '2.2', blocks=[{'type': 'divider'}])
    slack.delete_message('C0123456789', {'message': {'ts': '3.3'}})
    plain, threaded, edited, blocks_only, deleted = transport.requests
    assert plain.url == f'{BASE}/chat.postMessage'
    assert plain.json_body == {'channel': 'C0123456789', 'text': 'hello'}
    assert threaded.json_body == {
        'channel': 'C0123456789',
        'blocks': [{'type': 'divider'}],
        'thread_ts': '1.1',
    }
    assert edited.url == f'{BASE}/chat.update'
    assert edited.json_body == {'channel': 'C0123456789', 'ts': '2.2', 'text': 'edited'}
    assert blocks_only.json_body == {
        'channel': 'C0123456789',
        'ts': '2.2',
        'blocks': [{'type': 'divider'}],
    }
    assert deleted.url == f'{BASE}/chat.delete'
    assert deleted.json_body == {'channel': 'C0123456789', 'ts': '3.3'}
    with pytest.raises(ValueError, match='text or blocks must be supplied'):
        slack.post_message('C0123456789')
    with pytest.raises(ValueError, match='text or blocks must be supplied'):
        slack.update_message('C0123456789', '1.1')


def test_history_and_info_request_shapes() -> None:
    slack, transport = _slack()
    transport.enqueue(_ok(messages=[]))
    transport.enqueue(_ok(channel={}))
    transport.enqueue(_ok(channel={}))
    slack.channel_history('C0123456789')
    slack.channel_info('C0123456789')
    slack.channel_info('C0123456789', include_locale=True, include_num_members=True)
    history, plain_info, flagged_info = transport.requests
    assert (history.method, history.url) == ('GET', f'{BASE}/conversations.history')
    assert history.params == {'channel': 'C0123456789', 'limit': 20}
    assert plain_info.params == {
        'channel': 'C0123456789',
        'include_locale': 'false',
        'include_num_members': 'false',
    }
    assert flagged_info.params['include_locale'] == 'true'
    assert flagged_info.params['include_num_members'] == 'true'
