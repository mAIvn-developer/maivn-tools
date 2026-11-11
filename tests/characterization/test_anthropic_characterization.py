# pyright: strict
"""Characterization tests for the Anthropic connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.anthropic import AnthropicToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://api.anthropic.com/v1'


def _claude(*bodies: Any) -> tuple[AnthropicToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return AnthropicToolSet(api_key='sk-ant-fake', transport=transport), transport


def test_constructor_headers_and_validation() -> None:
    claude, transport = _claude({'data': []})
    claude.list_models()
    headers = transport.requests[0].headers
    assert transport.requests[0].url == f'{BASE}/models'
    assert headers['x-api-key'] == 'sk-ant-fake'
    assert headers['anthropic-version'] == '2023-06-01'
    assert 'Authorization' not in headers
    assert claude.client.auth is not None
    with pytest.raises(ValueError, match='api_key is required'):
        AnthropicToolSet(api_key='')
    custom = MockTransport()
    custom.enqueue(json_response({'data': []}))
    AnthropicToolSet(
        api_key='k',
        anthropic_version='2024-01-01',
        base_url='https://proxy.test/',
        transport=custom,
    ).list_models()
    assert custom.requests[0].url == 'https://proxy.test/v1/models'
    assert custom.requests[0].headers['anthropic-version'] == '2024-01-01'


# MARK: - Messages


def test_create_message_body() -> None:
    claude, transport = _claude({'content': []}, {'content': []})
    messages = [{'role': 'user', 'content': 'hi'}]
    claude.create_message(
        model='claude-x',
        messages=messages,
        max_tokens=100,
        system='be brief',
        temperature=0.0,
        tools=[{'name': 't'}],
        tool_choice={'type': 'auto'},
        stop_sequences=['END'],
        metadata={'user_id': 'u'},
        stream=False,
    )
    claude.create_message(model='claude-x', messages=messages, max_tokens=1)
    full, bare = transport.requests
    assert (full.method, full.url) == ('POST', f'{BASE}/messages')
    assert full.json_body == {
        'model': 'claude-x',
        'messages': messages,
        'max_tokens': 100,
        'system': 'be brief',
        'temperature': 0.0,
        'tools': [{'name': 't'}],
        'tool_choice': {'type': 'auto'},
        'stop_sequences': ['END'],
        'metadata': {'user_id': 'u'},
        'stream': False,
    }
    assert bare.json_body == {'model': 'claude-x', 'messages': messages, 'max_tokens': 1}
    bad_calls: list[dict[str, Any]] = [
        {'model': '', 'messages': messages, 'max_tokens': 1},
        {'model': 'm', 'messages': [], 'max_tokens': 1},
        {'model': 'm', 'messages': messages, 'max_tokens': 0},
    ]
    for kwargs in bad_calls:
        with pytest.raises(ValueError, match='model, messages, and max_tokens > 0 are required'):
            claude.create_message(**kwargs)


def test_count_tokens() -> None:
    claude, transport = _claude({'input_tokens': 5}, {'input_tokens': 5})
    messages = [{'role': 'user', 'content': 'hi'}]
    claude.count_tokens(model='claude-x', messages=messages, system='s', tools=[{'name': 't'}])
    claude.count_tokens(model='claude-x', messages=messages)
    full, bare = transport.requests
    assert (full.method, full.url) == ('POST', f'{BASE}/messages/count_tokens')
    assert full.json_body == {
        'model': 'claude-x',
        'messages': messages,
        'system': 's',
        'tools': [{'name': 't'}],
    }
    assert bare.json_body == {'model': 'claude-x', 'messages': messages}
    with pytest.raises(ValueError, match='model and messages must be non-empty'):
        claude.count_tokens(model='', messages=messages)
    with pytest.raises(ValueError, match='model and messages must be non-empty'):
        claude.count_tokens(model='m', messages=[])


# MARK: - Models


def test_list_models_summaries() -> None:
    claude, transport = _claude(
        {
            'data': [
                {'id': 'claude-a', 'display_name': 'Claude A', 'created_at': 't'},
                'junk',
                {'id': 'claude-c'},
            ],
            'has_more': True,
        },
        {'data': 'bad'},
    )
    result = claude.list_models(limit=5, include_ids=True)
    assert transport.requests[0].params == {'limit': 5}
    assert result['has_more'] is True
    assert result['models'][0] == {
        'model_ref': 'model_1',
        'model_name': 'claude-a',
        'display_name': 'Claude A',
        'created_at': 't',
        'id': 'claude-a',
    }
    assert result['models'][1]['model_ref'] == 'model_3'
    assert result['models'][1]['display_name'] == ''
    plain = claude.list_models()
    assert transport.requests[1].params == {'limit': 20}
    assert plain == {'models': [], 'has_more': False}
    with pytest.raises(ValueError, match='limit must be positive'):
        claude.list_models(limit=0)


def test_model_summaries_hide_raw_ids_by_default() -> None:
    claude, _ = _claude({'data': [{'id': 'claude-a'}]})
    assert 'id' not in claude.list_models()['models'][0]


def test_get_model() -> None:
    claude, transport = _claude({'id': 'claude-a'})
    claude.get_model('claude-a')
    assert transport.requests[0].url == f'{BASE}/models/claude-a'
    with pytest.raises(ValueError, match='model_id must be a non-empty string'):
        claude.get_model('')


# MARK: - Batches


def test_batch_requests() -> None:
    claude, transport = _claude({'id': 'msgbatch_1'}, {'id': 'msgbatch_1'}, {'id': 'msgbatch_1'})
    requests: list[dict[str, Any]] = [
        {'custom_id': 'a', 'params': {'model': 'm', 'max_tokens': 1, 'messages': []}}
    ]
    claude.create_message_batch(requests)
    claude.get_batch({'batch_id': 'msgbatch_1'})
    claude.cancel_batch({'data': [{'id': 'msgbatch_1'}]})
    create, get, cancel = transport.requests
    assert (create.method, create.url, create.json_body) == (
        'POST',
        f'{BASE}/messages/batches',
        {'requests': requests},
    )
    assert get.url == f'{BASE}/messages/batches/msgbatch_1'
    assert (cancel.method, cancel.url) == ('POST', f'{BASE}/messages/batches/msgbatch_1/cancel')
    with pytest.raises(ValueError, match='requests must be non-empty'):
        claude.create_message_batch([])


_IDS: list[tuple[Any, str]] = [
    ('b1', 'b1'),
    ({'batch_id': 'b2'}, 'b2'),
    ({'id': 'b3'}, 'b3'),
    ({'batch_id': '', 'id': 'b4'}, 'b4'),
    ({'data': [{'id': 'b5'}, {'id': 'other'}]}, 'b5'),
    ([{'x': 1}, 'b6'], 'b6'),
    (({'id': 'b7'},), 'b7'),
]


@pytest.mark.parametrize(('candidate', 'expected'), _IDS)
def test_batch_id_resolution(candidate: Any, expected: str) -> None:
    claude, transport = _claude({})
    claude.get_batch(candidate)
    assert transport.requests[0].url == f'{BASE}/messages/batches/{expected}'


_BAD_IDS: list[tuple[Any, str]] = [
    ('', 'batch_id must be a non-empty string'),
    ({}, 'could not resolve id from dict'),
    ({'id': 5}, 'could not resolve id from dict'),
    ({'data': []}, 'could not resolve id from dict'),
    ([], 'identifier must be a non-empty string, dict, or list'),
    ([{}, 5], 'identifier must be a non-empty string, dict, or list'),
    (None, 'identifier must be a non-empty string, dict, or list'),
    (7, 'identifier must be a non-empty string, dict, or list'),
]


@pytest.mark.parametrize(('candidate', 'message'), _BAD_IDS)
def test_batch_id_failures_make_no_request(candidate: Any, message: str) -> None:
    claude, transport = _claude()
    with pytest.raises(ValueError, match=message):
        claude.get_batch(candidate)
    with pytest.raises(ValueError, match=message):
        claude.cancel_batch(candidate)
    assert transport.requests == []
