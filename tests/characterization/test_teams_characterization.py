# pyright: strict
"""Characterization of the Microsoft Teams tools: name caches, id resolution, summaries."""

from __future__ import annotations

from typing import Any, cast

import pytest

from maivn_tools.connectors.teams import MicrosoftTeamsToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://graph.microsoft.com/v1.0'


def _teams() -> tuple[MicrosoftTeamsToolSet, MockTransport]:
    transport = MockTransport()
    return MicrosoftTeamsToolSet(token='at-fake', transport=transport), transport


# MARK: - Joined teams and name caches


def test_client_uses_bearer_token() -> None:
    teams, transport = _teams()
    transport.enqueue(json_response({'value': []}))
    teams.list_joined_teams(include_metadata=False)
    assert transport.requests[0].url == f'{BASE}/me/joinedTeams'
    assert transport.requests[0].headers['Authorization'] == 'Bearer at-fake'
    assert teams.client is teams.client


def test_joined_teams_summary_and_name_cache() -> None:
    teams, transport = _teams()
    transport.enqueue(
        json_response(
            {
                'value': [
                    {'id': 't-1', 'displayName': 'Platform', 'description': 'Core team'},
                    'junk',
                    {'id': 't-3', 'displayName': ''},
                    {'displayName': 'No Id'},
                ]
            }
        )
    )
    transport.enqueue(json_response({'value': None}))
    transport.enqueue(json_response({}))
    transport.enqueue(json_response({}))
    transport.enqueue(json_response({}))
    result = teams.list_joined_teams(include_ids=True)
    assert result == {
        'teams': [
            {
                'team_ref': 'team_1',
                'display_name': 'Platform',
                'description': 'Core team',
                'team_id': 't-1',
            },
            {'team_ref': 'team_3', 'display_name': '', 'description': '', 'team_id': 't-3'},
            {'team_ref': 'team_4', 'display_name': 'No Id', 'description': '', 'team_id': ''},
        ]
    }
    assert teams.list_joined_teams() == {'teams': []}
    teams.get_team('Platform')
    teams.get_team({'display_name': 'Platform'})
    teams.get_team('Unknown Team')
    assert [r.url for r in transport.requests[2:]] == [
        f'{BASE}/teams/t-1',
        f'{BASE}/teams/t-1',
        f'{BASE}/teams/Unknown%20Team',
    ]


def test_team_reference_shapes() -> None:
    teams, transport = _teams()
    for _ in range(7):
        transport.enqueue(json_response({}))
    teams.get_team('plain-id')
    teams.get_team({'team_id': 'a', 'id': 'ignored'})
    teams.get_team({'id': 'b'})
    teams.get_team({'displayName': 'Uncached'})
    teams.get_team(['c'])
    teams.get_team([{'id': 'd'}])
    teams.get_team({'team_id': '', 'display_name': 'Fallback'})
    assert [r.url.removeprefix(f'{BASE}/teams/') for r in transport.requests] == [
        'plain-id',
        'a',
        'b',
        'Uncached',
        'c',
        'd',
        'Fallback',
    ]


@pytest.mark.parametrize(
    ('candidate', 'message'),
    [
        ([], 'team_id must be non-empty'),
        ('', 'team_id must be a non-empty string'),
        ({'other': 'x'}, 'team dict must contain team_id, id, or display_name'),
        (7, 'team_id must be a string, dict, or list'),
    ],
)
def test_team_reference_errors(candidate: Any, message: str) -> None:
    teams, transport = _teams()
    with pytest.raises(ValueError, match=message):
        teams.get_team(candidate)
    assert transport.requests == []


# MARK: - Channels


def test_channel_listing_summary_and_cache() -> None:
    teams, transport = _teams()
    transport.enqueue(
        json_response(
            {
                'value': [
                    {'id': 'c-1', 'displayName': 'General', 'membershipType': 'private'},
                    'junk',
                    {'id': 'c-3', 'displayName': 'Random', 'description': 'Chatter'},
                    {'displayName': 'No Id'},
                ]
            }
        )
    )
    transport.enqueue(json_response({'value': []}))
    transport.enqueue(json_response({}))
    transport.enqueue(json_response({'value': None}))
    result = teams.list_channels('t-1', include_ids=True)
    assert result['channels'][0] == {
        'channel_ref': 'channel_1',
        'display_name': 'General',
        'description': '',
        'membership_type': 'private',
        'channel_id': 'c-1',
        'team_id': 't-1',
    }
    assert result['channels'][1]['channel_ref'] == 'channel_3'
    assert result['channels'][1]['membership_type'] == 'standard'
    raw = teams.list_channels('t-1', include_metadata=False)
    assert raw == {'value': []}
    teams.get_channel('t-1', 'General')
    assert teams.list_channels('t-1') == {'channels': []}
    assert transport.requests[2].url == f'{BASE}/teams/t-1/channels/c-1'


def test_channel_reference_shapes_and_errors() -> None:
    teams, transport = _teams()
    for _ in range(7):
        transport.enqueue(json_response({}))
    teams.get_channel('t', 'plain')
    teams.get_channel('t', {'channel_id': 'a', 'id': 'ignored'})
    teams.get_channel('t', {'id': 'b'})
    teams.get_channel('t', {'displayName': 'Uncached'})
    teams.get_channel('t', ['c'])
    teams.get_channel('t', [{'id': 'd'}])
    teams.get_channel('t', {'channel_id': '', 'display_name': 'Fallback'})
    assert [r.url.removeprefix(f'{BASE}/teams/t/channels/') for r in transport.requests] == [
        'plain',
        'a',
        'b',
        'Uncached',
        'c',
        'd',
        'Fallback',
    ]
    with pytest.raises(ValueError, match='channel_id must be non-empty'):
        teams.get_channel('t', [])
    with pytest.raises(ValueError, match='channel dict must contain'):
        teams.get_channel('t', {'other': 1})
    with pytest.raises(ValueError, match='channel_id must be a non-empty string'):
        teams.get_channel('t', '')
    with pytest.raises(ValueError, match='channel_id must be a string, dict, or list'):
        teams.get_channel('t', 5)
    assert len(transport.requests) == 7


def test_create_and_delete_channel() -> None:
    teams, transport = _teams()
    transport.enqueue(json_response({'id': 'c-9', 'displayName': 'Launch'}))
    transport.enqueue(json_response({'displayName': 'No Id'}))
    transport.enqueue(json_response(['unexpected']))
    transport.enqueue(json_response({}))
    transport.enqueue(json_response({}, status=204))
    teams.create_channel(
        't', display_name='Launch', description='Go time', membership_type='shared'
    )
    teams.create_channel('t', display_name='Plain')
    teams.create_channel('t', display_name='Odd')
    teams.get_channel('t', 'Launch')
    deleted = teams.delete_channel('t', 'Launch')
    first, second = transport.requests[:2]
    assert first.json_body == {
        'displayName': 'Launch',
        'membershipType': 'shared',
        'description': 'Go time',
    }
    assert second.json_body == {'displayName': 'Plain', 'membershipType': 'standard'}
    assert transport.requests[3].url == f'{BASE}/teams/t/channels/c-9'
    assert transport.requests[4].method == 'DELETE'
    assert deleted == {'id': 'c-9', 'deleted': True}
    with pytest.raises(ValueError, match='display_name must be non-empty'):
        teams.create_channel('t', display_name='')
    with pytest.raises(ValueError, match='membership_type must be standard/private/shared'):
        teams.create_channel('t', display_name='x', membership_type='secret')


# MARK: - Channel messages


def test_channel_messages_listing_and_summary() -> None:
    teams, transport = _teams()
    transport.enqueue(
        json_response(
            {
                'value': [
                    {
                        'id': 'm-1',
                        'body': {'content': '<p>Hello <b>team</b></p>'},
                        'from': {'user': {'displayName': 'Ann'}},
                        'createdDateTime': '2026-05-01T00:00:00Z',
                    },
                    'junk',
                    {'id': 'm-3', 'body': 'bad', 'from': {'application': {'displayName': 'Bot'}}},
                    {'id': 'm-4', 'body': {'content': 9}, 'from': {'user': 'bad'}},
                    {'id': 'm-5', 'body': {'content': 'x' * 250}, 'from': None},
                ],
                '@odata.nextLink': f'{BASE}/next',
            }
        )
    )
    transport.enqueue(json_response({'value': []}))
    transport.enqueue(json_response({'value': []}))
    result = teams.list_channel_messages('t', 'c', top=5, include_ids=True)
    teams.list_channel_messages('t', 'c', top=0)
    raw = teams.list_channel_messages('t', 'c', include_metadata=False)
    first, no_top, default = transport.requests
    assert first.params == {'$top': 5}
    assert no_top.params == {}
    assert default.params == {'$top': 25}
    assert raw == {'value': []}
    messages = result['messages']
    assert messages[0] == {
        'message_ref': 'message_1',
        'sender': 'Ann',
        'content_preview': 'Hello team',
        'created_at': '2026-05-01T00:00:00Z',
        'message_id': 'm-1',
    }
    assert messages[1]['message_ref'] == 'message_3'
    assert messages[1]['sender'] == ''
    assert messages[1]['content_preview'] == ''
    assert messages[2]['sender'] == ''
    assert messages[3]['content_preview'] == 'x' * 197 + '...'
    assert result['next_link'] == f'{BASE}/next'


def test_send_and_reply_to_channel_messages() -> None:
    teams, transport = _teams()
    for _ in range(6):
        transport.enqueue(json_response({'id': 'm'}))
    teams.send_channel_message('t', 'c', content='<b>hi</b>')
    teams.send_channel_message('t', 'c', content='plain', content_type='text', subject='Topic')
    teams.list_channel_replies('t', 'c', {'message_id': 'm-1'})
    teams.reply_to_channel_message('t', 'c', 'm-1', content='ok')
    teams.reply_to_channel_message('t', 'c', {'id': 'm-1'}, content='ok', content_type='text')
    plain, with_subject, replies, reply, reply_text = transport.requests[:5]
    assert plain.url == f'{BASE}/teams/t/channels/c/messages'
    assert plain.json_body == {'body': {'contentType': 'html', 'content': '<b>hi</b>'}}
    assert with_subject.json_body == {
        'body': {'contentType': 'text', 'content': 'plain'},
        'subject': 'Topic',
    }
    assert replies.url == f'{BASE}/teams/t/channels/c/messages/m-1/replies'
    assert reply.json_body == {'body': {'contentType': 'html', 'content': 'ok'}}
    assert reply_text.json_body['body']['contentType'] == 'text'


def test_message_validation_and_id_resolution_errors() -> None:
    teams, transport = _teams()
    with pytest.raises(ValueError, match='content must be non-empty'):
        teams.send_channel_message('t', 'c', content='')
    with pytest.raises(ValueError, match="content_type must be 'text' or 'html'"):
        teams.send_channel_message('t', 'c', content='x', content_type='markdown')
    with pytest.raises(ValueError, match='content must be non-empty'):
        teams.reply_to_channel_message('t', 'c', 'm', content='')
    with pytest.raises(ValueError, match='message dict must contain message_id or id'):
        teams.list_channel_replies('t', 'c', {'other': 1})
    with pytest.raises(ValueError, match='message_id must be a non-empty string'):
        teams.list_channel_replies('t', 'c', '')
    with pytest.raises(ValueError, match='message_id must be a string or dict'):
        teams.list_channel_replies('t', 'c', 5)
    assert transport.requests == []


# MARK: - Members


def test_member_management() -> None:
    teams, transport = _teams()
    for _ in range(4):
        transport.enqueue(json_response({}))
    teams.list_members('t')
    teams.add_member('t', user_id='u-1')
    teams.add_member('t', user_id='u-2', roles=['owner'])
    removed = teams.remove_member('t', 'mem-1')
    listing, plain, owner, delete = transport.requests
    assert listing.url == f'{BASE}/teams/t/members'
    assert plain.json_body == {
        '@odata.type': '#microsoft.graph.aadUserConversationMember',
        'user@odata.bind': f'{BASE}/users/u-1',
        'roles': [],
    }
    assert owner.json_body['roles'] == ['owner']
    assert (delete.method, delete.url) == ('DELETE', f'{BASE}/teams/t/members/mem-1')
    assert removed == {'id': 'mem-1', 'removed': True}
    with pytest.raises(ValueError, match='user_id must be non-empty'):
        teams.add_member('t', user_id='')
    with pytest.raises(ValueError, match='membership_id must be non-empty'):
        teams.remove_member('t', '')


# MARK: - Chats


def test_chat_listing_and_summary() -> None:
    teams, transport = _teams()
    transport.enqueue(
        json_response(
            {
                'value': [
                    {
                        'id': 'ch-1',
                        'topic': 'Standup',
                        'chatType': 'group',
                        'lastUpdatedDateTime': '2026-05-01',
                    },
                    'junk',
                    {'id': 'ch-3'},
                ],
                '@odata.nextLink': f'{BASE}/more',
            }
        )
    )
    transport.enqueue(json_response({'value': []}))
    transport.enqueue(json_response({'value': []}))
    result = teams.list_chats(top=3, include_ids=True)
    teams.list_chats(top=0)
    raw = teams.list_chats(include_metadata=False)
    first, no_top, default = transport.requests
    assert first.url == f'{BASE}/me/chats'
    assert first.params == {'$top': 3}
    assert no_top.params == {}
    assert default.params == {'$top': 25}
    assert raw == {'value': []}
    assert result['chats'][0] == {
        'chat_ref': 'chat_1',
        'topic': 'Standup',
        'chat_type': 'group',
        'last_updated': '2026-05-01',
        'chat_id': 'ch-1',
    }
    assert result['chats'][1]['chat_ref'] == 'chat_3'
    assert result['next_link'] == f'{BASE}/more'


def test_chat_messages_and_sending() -> None:
    teams, transport = _teams()
    transport.enqueue(json_response({'id': 'ch-1'}))
    transport.enqueue(
        json_response(
            {
                'value': [
                    {
                        'id': 'm-1',
                        'body': {'content': '<i>hi</i>'},
                        'from': {'user': {'displayName': 'Ann'}},
                    },
                    'junk',
                ]
            }
        )
    )
    transport.enqueue(json_response({'value': []}))
    transport.enqueue(json_response({'value': []}))
    transport.enqueue(json_response({'id': 'sent'}))
    teams.get_chat({'chat_id': 'ch-1', 'id': 'ignored'})
    result = teams.list_chat_messages({'id': 'ch-1'}, top=2, include_ids=True)
    teams.list_chat_messages('ch-1', top=0)
    raw = teams.list_chat_messages('ch-1', include_metadata=False)
    teams.send_chat_message('ch-1', content='hello', content_type='text')
    get, listing, no_top, default, sent = transport.requests
    assert get.url == f'{BASE}/chats/ch-1'
    assert listing.url == f'{BASE}/chats/ch-1/messages'
    assert listing.params == {'$top': 2}
    assert no_top.params == {}
    assert default.params == {'$top': 25}
    assert raw == {'value': []}
    assert result == {
        'messages': [
            {
                'message_ref': 'message_1',
                'sender': 'Ann',
                'content_preview': 'hi',
                'created_at': '',
                'message_id': 'm-1',
            }
        ]
    }
    assert sent.json_body == {'body': {'contentType': 'text', 'content': 'hello'}}
    with pytest.raises(ValueError, match='content must be non-empty'):
        teams.send_chat_message('ch-1', content='')


def test_chat_reference_errors() -> None:
    teams, transport = _teams()
    with pytest.raises(ValueError, match='chat dict must contain chat_id or id'):
        teams.get_chat({'other': 1})
    with pytest.raises(ValueError, match='chat_id must be a non-empty string'):
        teams.get_chat('')
    with pytest.raises(ValueError, match='chat_id must be a string or dict'):
        teams.get_chat(cast('Any', 5))
    assert transport.requests == []


def test_channel_dict_with_a_cached_display_name_resolves_to_the_channel_id() -> None:
    teams, transport = _teams()
    transport.enqueue(json_response({'value': [{'id': 'c-1', 'displayName': 'General'}]}))
    transport.enqueue(json_response({}))
    transport.enqueue(json_response({}))
    teams.list_channels('t-1')
    teams.get_channel('t-1', {'display_name': 'General'})
    teams.get_channel('t-1', {'displayName': 'Other'})
    assert transport.requests[1].url == f'{BASE}/teams/t-1/channels/c-1'
    assert transport.requests[2].url == f'{BASE}/teams/t-1/channels/Other'
