# pyright: strict
"""Characterization tests for the Telegram connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.telegram import TelegramToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://api.telegram.org/botTOKEN'


def _tg(*bodies: Any) -> tuple[TelegramToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return TelegramToolSet(bot_token='TOKEN', transport=transport), transport


def test_constructor_token_in_path_and_no_auth_header() -> None:
    tg, transport = _tg({'ok': True, 'result': {}})
    assert tg.get_me() == {'ok': True, 'result': {}}
    request = transport.requests[0]
    assert (request.method, request.url) == ('POST', f'{BASE}/getMe')
    assert request.json_body == {}
    assert 'Authorization' not in request.headers
    assert tg.client.auth is not None
    with pytest.raises(ValueError, match='bot_token is required'):
        TelegramToolSet(bot_token='')
    custom_transport = MockTransport()
    custom_transport.enqueue(json_response({}))
    TelegramToolSet(
        bot_token='T', base_url='https://tg.test/', transport=custom_transport
    ).get_webhook_info()
    assert custom_transport.requests[0].url == 'https://tg.test/botT/getWebhookInfo'


# MARK: - Updates


def test_get_updates_summaries() -> None:
    tg, transport = _tg(
        {
            'ok': True,
            'result': [
                {
                    'update_id': 1,
                    'message': {
                        'message_id': 10,
                        'text': 'hi',
                        'chat': {'id': -100, 'title': 'Team'},
                        'from': {'username': 'ann', 'first_name': 'Ann'},
                    },
                },
                'junk',
                {
                    'update_id': 3,
                    'edited_message': {
                        'message_id': 11,
                        'text': 'edit',
                        'chat': {'username': 'room'},
                    },
                },
                {'update_id': 4, 'channel_post': {'text': 'post', 'from': {'first_name': 'Bot'}}},
                {
                    'update_id': 5,
                    'callback_query': {'id': 'cb1', 'data': 'yes', 'from': {'username': 'bob'}},
                },
                {'update_id': 6, 'poll': {}},
            ],
        }
    )
    result = tg.get_updates(
        offset=7, limit=5, timeout=3, allowed_updates=['message'], include_ids=True
    )
    request = transport.requests[0]
    assert request.url == f'{BASE}/getUpdates'
    assert request.json_body == {
        'limit': 5,
        'timeout': 3,
        'offset': 7,
        'allowed_updates': ['message'],
    }
    assert result['ok'] is True
    message, edited, channel, callback, other = result['updates']
    assert message == {
        'update_ref': 'update_1',
        'type': 'message',
        'chat_title': 'Team',
        'sender': 'ann',
        'text': 'hi',
        'update_id': 1,
        'message_id': 10,
        'chat_id': -100,
    }
    assert edited['update_ref'] == 'update_3'
    assert edited['type'] == 'edited_message'
    assert edited['chat_title'] == 'room'
    assert edited['message_id'] == 11
    assert edited['chat_id'] is None
    assert channel['type'] == 'channel_post'
    assert channel['sender'] == 'Bot'
    assert callback['type'] == 'callback_query'
    assert callback['text'] == 'yes'
    assert callback['callback_query_id'] == 'cb1'
    assert other['type'] == 'other'
    assert other['text'] == ''


def test_get_updates_defaults_and_raw_mode() -> None:
    tg, transport = _tg(
        {'ok': False, 'result': [{'update_id': 1, 'message': {'text': 't'}}]},
        {'ok': True, 'result': 'bad'},
        {'ok': True, 'result': [], 'raw': 1},
    )
    summary = tg.get_updates()
    assert transport.requests[0].json_body == {'limit': 25, 'timeout': 0}
    assert summary['ok'] is False
    assert 'update_id' not in summary['updates'][0]
    assert tg.get_updates() == {'ok': True, 'updates': []}
    assert tg.get_updates(include_metadata=False) == {'ok': True, 'result': [], 'raw': 1}


# MARK: - Sending and editing


def test_send_message_options_and_id_resolution() -> None:
    tg, transport = _tg({'ok': True}, {'ok': True}, {'ok': True})
    tg.send_message(
        chat_id={'chat_id': 55},
        text='hello',
        parse_mode='HTML',
        reply_to_message_id={'message_id': 9},
        disable_notification=True,
        reply_markup={'inline_keyboard': []},
    )
    tg.send_message(chat_id='@channel', text='plain')
    tg.send_message(chat_id=77, text='n', reply_to_message_id='12')
    full, plain, numeric = transport.requests
    assert full.url == f'{BASE}/sendMessage'
    assert full.json_body == {
        'chat_id': 55,
        'text': 'hello',
        'disable_notification': True,
        'parse_mode': 'HTML',
        'reply_to_message_id': 9,
        'reply_markup': {'inline_keyboard': []},
    }
    assert plain.json_body == {
        'chat_id': '@channel',
        'text': 'plain',
        'disable_notification': False,
    }
    assert numeric.json_body['chat_id'] == 77
    assert numeric.json_body['reply_to_message_id'] == 12
    with pytest.raises(ValueError, match='text is required'):
        tg.send_message(chat_id=1, text='')


def test_edit_delete_photo_and_callbacks() -> None:
    tg, transport = _tg({}, {}, {}, {}, {}, {}, {})
    tg.edit_message_text(chat_id=1, message_id=2, text='new', parse_mode='Markdown')
    tg.edit_message_text(chat_id=1, message_id=2, text='new')
    tg.delete_message(chat_id={'id': 1}, message_id={'id': 2})
    tg.send_photo(
        chat_id=1, photo='https://img.example.test/a.png', caption='cap', parse_mode='HTML'
    )
    tg.send_photo(chat_id=1, photo='file_id_123')
    tg.answer_callback_query(callback_query_id='cb1', text='done', show_alert=True)
    tg.answer_callback_query(callback_query_id='cb2')
    edit, edit_bare, delete, photo, photo_bare, answer, answer_bare = transport.requests
    assert edit.url == f'{BASE}/editMessageText'
    assert edit.json_body == {
        'chat_id': 1,
        'message_id': 2,
        'text': 'new',
        'parse_mode': 'Markdown',
    }
    assert 'parse_mode' not in edit_bare.json_body
    assert delete.url == f'{BASE}/deleteMessage'
    assert delete.json_body == {'chat_id': 1, 'message_id': 2}
    assert photo.url == f'{BASE}/sendPhoto'
    assert photo.json_body == {
        'chat_id': 1,
        'photo': 'https://img.example.test/a.png',
        'caption': 'cap',
        'parse_mode': 'HTML',
    }
    assert photo_bare.json_body == {'chat_id': 1, 'photo': 'file_id_123'}
    assert answer.url == f'{BASE}/answerCallbackQuery'
    assert answer.json_body == {'callback_query_id': 'cb1', 'show_alert': True, 'text': 'done'}
    assert answer_bare.json_body == {'callback_query_id': 'cb2', 'show_alert': False}
    with pytest.raises(ValueError, match='text is required'):
        tg.edit_message_text(chat_id=1, message_id=2, text='')
    with pytest.raises(ValueError, match='photo is required'):
        tg.send_photo(chat_id=1, photo='')
    with pytest.raises(ValueError, match='callback_query_id is required'):
        tg.answer_callback_query(callback_query_id='')


# MARK: - Chats and webhooks


def test_chat_and_webhook_methods() -> None:
    tg, transport = _tg({}, {}, {}, {}, {}, {})
    tg.get_chat({'chat': {'id': 9}})
    tg.get_chat_member(chat_id=9, user_id=5)
    tg.set_webhook(
        url='https://hooks.example.test/tg',
        secret_token='s3cret',
        allowed_updates=['message'],
        drop_pending_updates=True,
    )
    tg.set_webhook(url='https://hooks.example.test/tg')
    tg.delete_webhook(drop_pending_updates=True)
    tg.get_webhook_info()
    chat, member, hook, hook_bare, delete, info = transport.requests
    assert chat.url == f'{BASE}/getChat'
    assert chat.json_body == {'chat_id': 9}
    assert member.url == f'{BASE}/getChatMember'
    assert member.json_body == {'chat_id': 9, 'user_id': 5}
    assert hook.url == f'{BASE}/setWebhook'
    assert hook.json_body == {
        'url': 'https://hooks.example.test/tg',
        'drop_pending_updates': True,
        'secret_token': 's3cret',
        'allowed_updates': ['message'],
    }
    assert hook_bare.json_body == {
        'url': 'https://hooks.example.test/tg',
        'drop_pending_updates': False,
    }
    assert delete.json_body == {'drop_pending_updates': True}
    assert info.url == f'{BASE}/getWebhookInfo'
    with pytest.raises(ValueError, match='user_id is required'):
        tg.get_chat_member(chat_id=9, user_id=0)
    with pytest.raises(ValueError, match='url is required'):
        tg.set_webhook(url='')


_CHAT_CASES: list[tuple[Any, str | int]] = [
    ('@name', '@name'),
    (12, 12),
    ({'chat_id': 'abc'}, 'abc'),
    ({'id': 13}, 13),
    ({'chat_id': '', 'id': 14}, 14),
    ({'chat': {'id': 15}}, 15),
    ({'chat': {'id': ''}, 'message': {'chat': {'id': 16}}}, 16),
    ({'message': {'chat': {'id': '17'}}}, '17'),
]


@pytest.mark.parametrize(('candidate', 'expected'), _CHAT_CASES)
def test_chat_id_resolution(candidate: Any, expected: str | int) -> None:
    tg, transport = _tg({})
    tg.get_chat(candidate)
    assert transport.requests[0].json_body == {'chat_id': expected}


_BAD_CHATS: list[tuple[Any, str]] = [
    ('', 'chat_id is required'),
    ({}, 'chat dict must contain chat_id, id, or chat.id'),
    ({'chat': {'id': ''}}, 'chat dict must contain chat_id, id, or chat.id'),
    ({'message': {'chat': {}}}, 'chat dict must contain chat_id, id, or chat.id'),
    ({'message': 'x'}, 'chat dict must contain chat_id, id, or chat.id'),
    (1.5, 'chat_id must be a string, int, or dict'),
    (None, 'chat_id must be a string, int, or dict'),
]


@pytest.mark.parametrize(('candidate', 'message'), _BAD_CHATS)
def test_chat_id_resolution_failures_make_no_request(candidate: Any, message: str) -> None:
    tg, transport = _tg()
    with pytest.raises(ValueError, match=message):
        tg.get_chat(candidate)
    assert transport.requests == []


_MESSAGE_CASES: list[tuple[Any, int]] = [
    (5, 5),
    ('6', 6),
    ({'message_id': 7}, 7),
    ({'id': 8}, 8),
    ({'message': {'message_id': 9}}, 9),
]


@pytest.mark.parametrize(('candidate', 'expected'), _MESSAGE_CASES)
def test_message_id_resolution(candidate: Any, expected: int) -> None:
    tg, transport = _tg({})
    tg.delete_message(chat_id=1, message_id=candidate)
    assert transport.requests[0].json_body == {'chat_id': 1, 'message_id': expected}


_BAD_MESSAGES: list[tuple[Any, str]] = [
    (0, 'message_id is required'),
    ('', 'message_id is required'),
    ({}, 'message dict must contain message_id'),
    ({'message_id': 0}, 'message dict must contain message_id'),
    ({'message': {'message_id': 0}}, 'message dict must contain message_id'),
    (1.5, 'message_id must be an int or message dict'),
    (None, 'message_id must be an int or message dict'),
]


@pytest.mark.parametrize(('candidate', 'message'), _BAD_MESSAGES)
def test_message_id_resolution_failures(candidate: Any, message: str) -> None:
    tg, transport = _tg()
    with pytest.raises(ValueError, match=message):
        tg.delete_message(chat_id=1, message_id=candidate)
    assert transport.requests == []
