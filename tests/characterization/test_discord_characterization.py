# pyright: strict
"""Characterization tests for the Discord connector (request shapes, id resolution, summaries)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.discord import DiscordToolSet
from maivn_tools.testing import MockTransport, json_response, text_response

_BASE = 'https://discord.test/api'


def _discord(*bodies: Any, **kwargs: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    tool = DiscordToolSet(token='bot-secret', base_url=_BASE + '/', transport=transport, **kwargs)
    return tool, transport


def _vals(*values: Any) -> list[Any]:
    return list(values)


def test_constructor_validation_and_authorization_header() -> None:
    with pytest.raises(ValueError, match='token is required'):
        DiscordToolSet(token='')
    with pytest.raises(ValueError, match='token_type must be Bot or Bearer'):
        DiscordToolSet(token='t', token_type='Basic')
    tool, transport = _discord({'id': '1'})
    tool.get_current_user()
    request = transport.requests[0]
    assert request.url == f'{_BASE}/v10/users/@me'
    assert request.headers['Authorization'] == 'Bot bot-secret'
    assert tool.client is tool.client
    bearer, transport = _discord({'id': '1'}, token_type='Bearer', api_version='9')
    bearer.get_current_user()
    assert transport.requests[0].headers['Authorization'] == 'Bearer bot-secret'
    assert transport.requests[0].url == f'{_BASE}/v9/users/@me'


def test_default_base_url() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({}))
    DiscordToolSet(token='t', transport=transport).get_current_user()
    assert transport.requests[0].url == 'https://discord.com/api/v10/users/@me'


# (method, kwargs, http method, path, params, json body)
_CASES: list[tuple[str, dict[str, Any], str, str, dict[str, Any], Any]] = [
    ('get_guild', {'guild_id': 'g1'}, 'GET', '/v10/guilds/g1', {}, None),
    ('get_channel', {'channel_id': 'c1'}, 'GET', '/v10/channels/c1', {}, None),
    (
        'list_guild_members',
        {'guild_id': 'g1'},
        'GET',
        '/v10/guilds/g1/members',
        {'limit': 100},
        None,
    ),
    (
        'list_guild_members',
        {'guild_id': 'g1', 'limit': 5, 'after': 'u9'},
        'GET',
        '/v10/guilds/g1/members',
        {'limit': 5, 'after': 'u9'},
        None,
    ),
    (
        'create_dm',
        {'recipient_id': 'u1'},
        'POST',
        '/v10/users/@me/channels',
        {},
        {'recipient_id': 'u1'},
    ),
    (
        'get_message',
        {'channel_id': '123', 'message_id': {'message_id': '456'}},
        'GET',
        '/v10/channels/123/messages/456',
        {},
        None,
    ),
    (
        'create_message',
        {'channel_id': '123', 'content': 'hi'},
        'POST',
        '/v10/channels/123/messages',
        {},
        {'tts': False, 'content': 'hi'},
    ),
    (
        'create_message',
        {
            'channel_id': 123,
            'embeds': [{'title': 't'}],
            'components': [{'type': 1}],
            'message_reference': {'message_id': '9'},
            'tts': True,
        },
        'POST',
        '/v10/channels/123/messages',
        {},
        {
            'tts': True,
            'embeds': [{'title': 't'}],
            'components': [{'type': 1}],
            'message_reference': {'message_id': '9'},
        },
    ),
    (
        'edit_message',
        {'channel_id': '123', 'message_id': 456, 'content': 'edited'},
        'PATCH',
        '/v10/channels/123/messages/456',
        {},
        {'content': 'edited'},
    ),
    (
        'edit_message',
        {'channel_id': '123', 'message_id': '456', 'embeds': [{'title': 'x'}]},
        'PATCH',
        '/v10/channels/123/messages/456',
        {},
        {'embeds': [{'title': 'x'}]},
    ),
    (
        'list_messages',
        {'channel_id': '123'},
        'GET',
        '/v10/channels/123/messages',
        {'limit': 20},
        None,
    ),
    (
        'list_messages',
        {'channel_id': '123', 'limit': 5, 'before': 'b', 'after': 'a', 'around': 'r'},
        'GET',
        '/v10/channels/123/messages',
        {'limit': 5, 'before': 'b', 'after': 'a', 'around': 'r'},
        None,
    ),
]


@pytest.mark.parametrize(('method', 'kwargs', 'verb', 'path', 'params', 'body'), _CASES)
def test_request_shapes(  # noqa: PLR0913
    method: str, kwargs: dict[str, Any], verb: str, path: str, params: dict[str, Any], body: Any
) -> None:
    tool, transport = _discord({'ok': True})
    getattr(tool, method)(**kwargs)
    request = transport.requests[0]
    assert (request.method, request.url, request.params, request.json_body) == (
        verb,
        _BASE + path,
        params,
        body,
    )


def test_list_current_user_guilds_params_summary_and_raw() -> None:
    guild = {'id': '9', 'name': 'Home', 'owner': 1, 'permissions': '8'}
    tool, transport = _discord([guild, 'junk'], [guild], [guild], {'not': 'list'})
    result = tool.list_current_user_guilds(before='b', after='a', limit=3, include_ids=True)
    assert transport.requests[0].url == f'{_BASE}/v10/users/@me/guilds'
    assert transport.requests[0].params == {'limit': 3, 'before': 'b', 'after': 'a'}
    assert result == {
        'guilds': [
            {
                'guild_ref': 'guild_1',
                'name': 'Home',
                'owner': True,
                'permissions': '8',
                'guild_id': '9',
            }
        ]
    }
    assert result['guilds'][0]['owner'] is True
    plain = tool.list_current_user_guilds()
    assert transport.requests[1].params == {'limit': 25}
    assert 'guild_id' not in plain['guilds'][0]
    assert tool.list_current_user_guilds(include_metadata=False) == [guild]
    assert tool.list_current_user_guilds() == {'guilds': []}


def test_list_guild_channels_summary_raw_and_name_cache_feeds_resolution() -> None:
    channels = [
        {'id': '11', 'name': 'general', 'type': 0, 'topic': 't', 'position': 1},
        {'id': '12', 'name': '', 'type': 2},
        'junk',
    ]
    tool, transport = _discord(channels, channels, [{'x': 1}], {'oops': 1}, {}, {}, {})
    result = tool.list_guild_channels('g1', include_ids=True)
    assert transport.requests[0].url == f'{_BASE}/v10/guilds/g1/channels'
    assert result['channels'][0] == {
        'channel_ref': 'channel_1',
        'name': 'general',
        'type': 0,
        'topic': 't',
        'position': 1,
        'channel_id': '11',
    }
    assert 'channel_id' in result['channels'][1]
    assert 'channel_id' not in tool.list_guild_channels('g1')['channels'][0]
    assert tool.list_guild_channels('g1', include_metadata=False) == [{'x': 1}]
    assert tool.list_guild_channels('g1') == {'channels': []}
    tool.create_message(channel_id='general', content='by name')
    tool.create_message(channel_id='#general', content='by hash name')
    tool.create_message(channel_id={'name': 'general'}, content='by dict name')
    assert [r.url for r in transport.requests[-3:]] == [f'{_BASE}/v10/channels/11/messages'] * 3


def test_channel_resolution_shapes() -> None:
    tool, transport = _discord(*[{}] * 8)
    tool.get_message(channel_id='123', message_id='1')
    tool.get_message(channel_id=['456', 'ignored'], message_id='1')
    tool.get_message(channel_id={'channel_id': '789'}, message_id='1')
    tool.get_message(channel_id={'id': '790'}, message_id='1')
    tool.get_message(channel_id=791, message_id='1')
    tool.get_message(channel_id='unknown-name', message_id='1')
    tool.get_message(channel_id={'name': 'unknown-name'}, message_id='1')
    tool.get_message(channel_id=[{'id': '792'}], message_id='1')
    assert [r.url.split('/channels/')[1].split('/')[0] for r in transport.requests] == [
        '123',
        '456',
        '789',
        '790',
        '791',
        'unknown-name',
        'unknown-name',
        '792',
    ]


def test_channel_and_message_resolution_errors() -> None:
    tool, transport = _discord()
    for channel in _vals([], {}, {'foo': 'bar'}, '', 1.5, None):
        with pytest.raises(ValueError):
            tool.get_message(channel_id=channel, message_id='1')
    for message in _vals({}, {'x': 1}, '', 1.5, None):
        with pytest.raises(ValueError):
            tool.get_message(channel_id='1', message_id=message)
    assert transport.requests == []


def test_list_messages_summary_raw_and_ids() -> None:
    message = {
        'id': 'm1',
        'author': {'username': 'ada'},
        'content': 'hello',
        'timestamp': 't',
        'attachments': [{'id': 'a'}],
    }
    bare = {'id': 'm2', 'author': 'odd'}
    tool, _ = _discord([message, 'junk', bare], [message], [message], {'x': 1})
    result = tool.list_messages('123', include_ids=True)
    assert result['messages'][0] == {
        'message_ref': 'message_1',
        'author': 'ada',
        'content': 'hello',
        'timestamp': 't',
        'has_attachments': True,
        'message_id': 'm1',
        'channel_id': '123',
    }
    assert result['messages'][1]['author'] == ''
    assert result['messages'][1]['has_attachments'] is False
    assert 'message_id' not in tool.list_messages('123')['messages'][0]
    assert tool.list_messages('123', include_metadata=False) == [message]
    assert tool.list_messages('123') == {'messages': []}


def test_message_write_validation() -> None:
    tool, transport = _discord()
    with pytest.raises(ValueError, match='content or embeds is required'):
        tool.create_message(channel_id='1')
    with pytest.raises(ValueError, match='content or embeds is required'):
        tool.edit_message(channel_id='1', message_id='2')
    with pytest.raises(ValueError, match='content or embeds is required'):
        tool.execute_webhook(webhook_id='w', webhook_token='t')
    assert transport.requests == []


def test_delete_message_reaction_and_membership_tools() -> None:
    tool, transport = _discord({}, {}, {}, {}, {}, {})
    assert tool.delete_message(channel_id='1', message_id='2') == {
        'message_id': '2',
        'deleted': True,
        'status': 200,
    }
    assert tool.create_reaction(channel_id='1', message_id='2', emoji='\U0001f44d') == {
        'status': 200,
        'reacted': True,
    }
    assert tool.create_reaction(channel_id='1', message_id='2', emoji='party:123') == {
        'status': 200,
        'reacted': True,
    }
    tool.create_reaction(channel_id='1', message_id='2', emoji='a/b')
    assert tool.add_guild_member_role(guild_id='g', user_id='u', role_id='r') == {
        'status': 200,
        'granted': True,
    }
    assert tool.remove_guild_member(guild_id='g', user_id='u') == {
        'user_id': 'u',
        'removed': True,
        'status': 200,
    }
    got = [(r.method, r.url.removeprefix(_BASE)) for r in transport.requests]
    assert got == [
        ('DELETE', '/v10/channels/1/messages/2'),
        ('PUT', '/v10/channels/1/messages/2/reactions/%F0%9F%91%8D/@me'),
        ('PUT', '/v10/channels/1/messages/2/reactions/party%3A123/@me'),
        ('PUT', '/v10/channels/1/messages/2/reactions/a%2Fb/@me'),
        ('PUT', '/v10/guilds/g/members/u/roles/r'),
        ('DELETE', '/v10/guilds/g/members/u'),
    ]


def test_required_identifiers_are_validated() -> None:
    tool, transport = _discord()
    for call in (
        lambda: tool.get_guild(''),
        lambda: tool.list_guild_channels(''),
        lambda: tool.list_guild_members(''),
        lambda: tool.get_channel(''),
        lambda: tool.create_reaction(channel_id='1', message_id='2', emoji=''),
        lambda: tool.create_dm(''),
        lambda: tool.add_guild_member_role(guild_id='', user_id='u', role_id='r'),
        lambda: tool.add_guild_member_role(guild_id='g', user_id='', role_id='r'),
        lambda: tool.add_guild_member_role(guild_id='g', user_id='u', role_id=''),
        lambda: tool.remove_guild_member(guild_id='', user_id='u'),
        lambda: tool.remove_guild_member(guild_id='g', user_id=''),
        lambda: tool.execute_webhook(webhook_id='', webhook_token='t', content='x'),
        lambda: tool.execute_webhook(webhook_id='w', webhook_token='', content='x'),
    ):
        with pytest.raises(ValueError, match='required'):
            call()
    assert transport.requests == []


def test_execute_webhook_body_response_and_text_fallback() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({'id': 'm'}))
    transport.enqueue(text_response('', status=204))
    transport.enqueue(text_response('plain', status=200))
    tool = DiscordToolSet(token='bot-secret', base_url=_BASE, transport=transport)
    assert tool.execute_webhook(
        webhook_id='w1',
        webhook_token='tok',
        content='hi',
        embeds=[{'title': 't'}],
        username='Bot',
        avatar_url='https://img.example.test/a.png',
    ) == {'id': 'm'}
    assert tool.execute_webhook(webhook_id='w1', webhook_token='tok', embeds=[{'title': 't'}]) == {
        'status': 204
    }
    assert tool.execute_webhook(webhook_id='w1', webhook_token='tok', content='x') == {
        'status': 200
    }
    first = transport.requests[0]
    assert (first.method, first.url) == ('POST', f'{_BASE}/v10/webhooks/w1/tok')
    assert first.json_body == {
        'content': 'hi',
        'embeds': [{'title': 't'}],
        'username': 'Bot',
        'avatar_url': 'https://img.example.test/a.png',
    }
    assert transport.requests[1].json_body == {'embeds': [{'title': 't'}]}
