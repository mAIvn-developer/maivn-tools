# pyright: strict
"""Characterization of the Google Chat tools: space cache, name resolution, request shapes."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.google_chat import GoogleChatToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://chat.googleapis.com'


def _chat() -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return GoogleChatToolSet(token='ya29.fake', transport=transport), transport


# MARK: - Spaces


def test_bearer_auth_and_custom_base_url() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({}))
    chat = GoogleChatToolSet(
        token='ya29.fake', base_url='https://chat.example.test/', transport=transport
    )
    chat.get_space('spaces/AAA')
    request = transport.requests[0]
    assert request.url == 'https://chat.example.test/v1/spaces/AAA'
    assert request.headers['Authorization'] == 'Bearer ya29.fake'
    assert chat.client is chat.client


def test_list_spaces_parameters_summary_and_cache() -> None:
    chat, transport = _chat()
    transport.enqueue(
        json_response(
            {
                'spaces': [
                    {'name': 'spaces/AAA', 'displayName': 'Incidents', 'spaceType': 'SPACE'},
                    'junk',
                    {
                        'name': 'spaces/BBB',
                        'displayName': 'DM',
                        'type': 'DM',
                        'singleUserBotDm': False,
                    },
                    {'name': 'spaces/CCC', 'displayName': 'Bot', 'singleUserBotDm': True},
                    {'displayName': 'No Name'},
                ],
                'nextPageToken': 'next',
            }
        )
    )
    transport.enqueue(json_response({'spaces': None}))
    transport.enqueue(json_response({'name': 'spaces/AAA'}))
    transport.enqueue(json_response({'spaces': []}))
    result = chat.list_spaces(
        page_size=5, page_token='tok', filter='spaceType = "SPACE"', include_ids=True
    )
    assert transport.requests[0].params == {
        'pageSize': 5,
        'pageToken': 'tok',
        'filter': 'spaceType = "SPACE"',
    }
    incidents, direct, bot, nameless = result['spaces']
    assert incidents == {
        'space_ref': 'space_1',
        'display_name': 'Incidents',
        'space_type': 'SPACE',
        'threaded': True,
        'space_name': 'spaces/AAA',
    }
    assert direct['space_type'] == 'DM'
    assert direct['threaded'] is False
    assert bot['threaded'] is False
    assert nameless['space_name'] == ''
    assert result['next_page_token'] == 'next'
    assert chat.list_spaces() == {'spaces': [], 'next_page_token': None}
    chat.get_space('Incidents')
    assert transport.requests[2].url == f'{BASE}/v1/spaces/AAA'
    assert chat.list_spaces(include_metadata=False) == {'spaces': []}
    assert transport.requests[3].params == {'pageSize': 25}
    for bad in (0, 1001):
        with pytest.raises(ValueError, match='page_size must be between 1 and 1000'):
            chat.list_spaces(page_size=bad)


def test_space_reference_shapes() -> None:
    chat, transport = _chat()
    transport.enqueue(json_response({'spaces': [{'name': 'spaces/CCC', 'displayName': 'Cached'}]}))
    for _ in range(8):
        transport.enqueue(json_response({}))
    chat.list_spaces()
    chat.get_space('spaces/AAA')
    chat.get_space({'space_name': 'spaces/BBB', 'name': 'ignored'})
    chat.get_space({'name': 'spaces/DDD'})
    chat.get_space({'display_name': 'Cached'})
    chat.get_space({'displayName': 'Cached'})
    chat.get_space(['spaces/EEE'])
    chat.get_space('Cached')
    chat.get_space('uncached-name')
    assert [r.url.removeprefix(f'{BASE}/v1/') for r in transport.requests[1:]] == [
        'spaces/AAA',
        'spaces/BBB',
        'spaces/DDD',
        'spaces/CCC',
        'spaces/CCC',
        'spaces/EEE',
        'spaces/CCC',
        'uncached-name',
    ]


_BAD_SPACES: list[Any] = [[], '', {'other': 1}, {'display_name': 'unknown'}, 5, None]


@pytest.mark.parametrize('candidate', _BAD_SPACES)
def test_space_reference_failures(candidate: Any) -> None:
    chat, transport = _chat()
    with pytest.raises(ValueError, match='space'):
        chat.get_space(candidate)
    assert transport.requests == []


def test_create_and_delete_space() -> None:
    chat, transport = _chat()
    transport.enqueue(json_response({'name': 'spaces/NEW'}))
    transport.enqueue(json_response({'unexpected': True}))
    transport.enqueue(json_response(['not', 'a', 'dict']))
    transport.enqueue(json_response({}))
    transport.enqueue(json_response({}))
    created = chat.create_space(display_name='Launch', external_user_allowed=True)
    chat.create_space(display_name='Plain', space_type='GROUP_CHAT')
    chat.create_space(display_name='Odd')
    deleted = chat.delete_space('Launch')
    chat.delete_space('Plain')
    assert created == {'name': 'spaces/NEW'}
    first = transport.requests[0]
    assert first.json_body == {
        'displayName': 'Launch',
        'spaceType': 'SPACE',
        'externalUserAllowed': True,
    }
    assert transport.requests[1].json_body['spaceType'] == 'GROUP_CHAT'
    assert (transport.requests[3].method, transport.requests[3].url) == (
        'DELETE',
        f'{BASE}/v1/spaces/NEW',
    )
    assert transport.requests[4].url == f'{BASE}/v1/Plain'
    assert deleted == {'name': 'spaces/NEW', 'deleted': True}
    with pytest.raises(ValueError, match='display_name must be a non-empty string'):
        chat.create_space(display_name='')
    with pytest.raises(ValueError, match='space_type must be SPACE/GROUP_CHAT/DIRECT_MESSAGE'):
        chat.create_space(display_name='x', space_type='ROOM')


def test_search_spaces_query_and_summary() -> None:
    chat, transport = _chat()
    transport.enqueue(
        json_response(
            {
                'spaces': [
                    {'name': 'spaces/AAA', 'displayName': 'Found', 'type': 'ROOM'},
                    'junk',
                    {'displayName': 'No Name'},
                ],
                'nextPageToken': 'n',
            }
        )
    )
    transport.enqueue(json_response({'spaces': []}))
    transport.enqueue(json_response({'spaces': [{'name': 'x'}]}))
    result = chat.search_spaces(space_type='GROUP_CHAT', customer='customers/abc', include_ids=True)
    chat.search_spaces('displayName:"ops"', page_size=3, page_token='tok')
    raw = chat.search_spaces(include_metadata=False)
    default, explicit, raw_request = transport.requests
    assert default.url == f'{BASE}/v1/spaces:search'
    assert default.params == {
        'useAdminAccess': True,
        'query': 'customer = "customers/abc" AND spaceType = "GROUP_CHAT"',
        'pageSize': 25,
    }
    assert explicit.params == {
        'useAdminAccess': True,
        'query': 'displayName:"ops"',
        'pageSize': 3,
        'pageToken': 'tok',
    }
    assert (
        raw_request.params['query'] == 'customer = "customers/my_customer" AND spaceType = "SPACE"'
    )
    assert raw == {'spaces': [{'name': 'x'}]}
    found, nameless = result['spaces']
    assert found == {
        'space_ref': 'space_1',
        'display_name': 'Found',
        'space_type': 'ROOM',
        'space_name': 'spaces/AAA',
    }
    assert nameless['space_ref'] == 'space_3'
    assert result['next_page_token'] == 'n'
    with pytest.raises(ValueError, match='query must be a non-empty string when provided'):
        chat.search_spaces('')


# MARK: - Messages


def test_message_listing_and_summary() -> None:
    chat, transport = _chat()
    transport.enqueue(
        json_response(
            {
                'messages': [
                    {
                        'name': 'spaces/AAA/messages/1',
                        'text': '  hello  ',
                        'sender': {'displayName': 'Ann'},
                        'createTime': '2026-05-01T00:00:00Z',
                    },
                    'junk',
                    {'text': 'x' * 250, 'sender': 'bad'},
                    {'text': None},
                ],
                'nextPageToken': 'n',
            }
        )
    )
    transport.enqueue(json_response({'messages': None}))
    transport.enqueue(json_response({'messages': []}))
    result = chat.list_messages(
        'spaces/AAA', page_size=10, page_token='tok', filter='createTime > "2026"', include_ids=True
    )
    chat.list_messages('spaces/AAA')
    raw = chat.list_messages('spaces/AAA', include_metadata=False)
    first, plain, _ = transport.requests
    assert first.url == f'{BASE}/v1/spaces/AAA/messages'
    assert first.params == {'pageSize': 10, 'pageToken': 'tok', 'filter': 'createTime > "2026"'}
    assert plain.params == {'pageSize': 20}
    assert raw == {'messages': []}
    hello, long_text, empty = result['messages']
    assert hello == {
        'message_ref': 'message_1',
        'sender': 'Ann',
        'text_preview': 'hello',
        'created_at': '2026-05-01T00:00:00Z',
        'message_name': 'spaces/AAA/messages/1',
    }
    assert long_text['text_preview'] == 'x' * 197 + '...'
    assert long_text['sender'] == ''
    assert empty['text_preview'] == ''
    assert result['next_page_token'] == 'n'


def test_send_update_delete_messages() -> None:
    chat, transport = _chat()
    for _ in range(6):
        transport.enqueue(json_response({'name': 'spaces/AAA/messages/1'}))
    chat.send_message('spaces/AAA', text='hi')
    chat.send_message(
        'spaces/AAA',
        cards=[{'cardId': 'c'}],
        thread_key='t1',
        message_id='client-1',
        message_reply_option='REPLY_MESSAGE_FALLBACK_TO_NEW_THREAD',
        request_id='req-1',
    )
    chat.update_message('spaces/AAA/messages/1', text='edited')
    chat.update_message(
        {'message_name': 'spaces/AAA/messages/1'}, cards=[{'x': 1}], update_mask='cardsV2'
    )
    deleted = chat.delete_message({'name': 'spaces/AAA/messages/1'})
    chat.get_message('spaces/AAA/messages/1')
    plain, rich, edit, edit_cards, delete, get = transport.requests
    assert plain.url == f'{BASE}/v1/spaces/AAA/messages'
    assert plain.params == {}
    assert plain.json_body == {'text': 'hi'}
    assert rich.params == {
        'messageId': 'client-1',
        'messageReplyOption': 'REPLY_MESSAGE_FALLBACK_TO_NEW_THREAD',
        'requestId': 'req-1',
    }
    assert rich.json_body == {'cardsV2': [{'cardId': 'c'}], 'thread': {'threadKey': 't1'}}
    assert (edit.method, edit.params, edit.json_body) == (
        'PATCH',
        {'updateMask': 'text'},
        {'text': 'edited'},
    )
    assert edit_cards.params == {'updateMask': 'cardsV2'}
    assert edit_cards.json_body == {'cardsV2': [{'x': 1}]}
    assert delete.method == 'DELETE'
    assert deleted == {'name': 'spaces/AAA/messages/1', 'deleted': True}
    assert get.url == f'{BASE}/v1/spaces/AAA/messages/1'
    with pytest.raises(ValueError, match='text or cards must be provided'):
        chat.send_message('spaces/AAA')


_BAD_MESSAGES: list[Any] = ['', {}, {'name': ''}, 5, None, ['x']]


@pytest.mark.parametrize('candidate', _BAD_MESSAGES)
def test_message_reference_failures(candidate: Any) -> None:
    chat, transport = _chat()
    with pytest.raises(ValueError, match='message'):
        chat.get_message(candidate)
    assert transport.requests == []


# MARK: - Members and reactions


def test_members_and_reactions() -> None:
    chat, transport = _chat()
    for _ in range(7):
        transport.enqueue(json_response({}))
    chat.list_members('spaces/AAA')
    chat.list_members('spaces/AAA', page_size=5, page_token='tok')
    chat.add_member('spaces/AAA', user_name='users/123')
    chat.add_member('spaces/AAA', user_name='users/456', role='ROLE_MANAGER')
    removed = chat.remove_member('spaces/AAA/members/123')
    chat.create_reaction('spaces/AAA/messages/1', emoji='\U0001f44d')
    deleted = chat.delete_reaction('spaces/AAA/messages/1/reactions/9')
    plain, paged, member, manager, remove, react, unreact = transport.requests
    assert plain.params == {'pageSize': 25}
    assert paged.params == {'pageSize': 5, 'pageToken': 'tok'}
    assert member.json_body == {
        'member': {'name': 'users/123', 'type': 'HUMAN'},
        'role': 'ROLE_MEMBER',
    }
    assert manager.json_body['role'] == 'ROLE_MANAGER'
    assert remove.url == f'{BASE}/v1/spaces/AAA/members/123'
    assert react.url == f'{BASE}/v1/spaces/AAA/messages/1/reactions'
    assert react.json_body == {'emoji': {'unicode': '\U0001f44d'}}
    assert unreact.method == 'DELETE'
    assert removed == {'name': 'spaces/AAA/members/123', 'removed': True}
    assert deleted == {'name': 'spaces/AAA/messages/1/reactions/9', 'removed': True}
    with pytest.raises(ValueError, match='user_name must be non-empty'):
        chat.add_member('spaces/AAA', user_name='')
    with pytest.raises(ValueError, match='name must be a non-empty string'):
        chat.remove_member('')
    with pytest.raises(ValueError, match='emoji must be non-empty'):
        chat.create_reaction('spaces/AAA/messages/1', emoji='')
    with pytest.raises(ValueError, match='name must be a non-empty string'):
        chat.delete_reaction('')
