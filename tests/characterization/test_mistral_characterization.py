# pyright: strict
"""Characterization tests for the Mistral connector."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.mistral import MistralToolSet
from maivn_tools.testing import MockTransport, json_response

_BASE = 'https://mistral.example.test'
_MESSAGES = [{'role': 'user', 'content': 'hi'}]


def _ms(*bodies: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return MistralToolSet(
        api_key='mistral-secret', base_url=_BASE + '/', transport=transport
    ), transport


def test_constructor_and_headers() -> None:
    with pytest.raises(ValueError, match='api_key is required'):
        MistralToolSet(api_key='')
    tool, transport = _ms({'data': []})
    tool.list_models()
    request = transport.requests[0]
    assert request.url == f'{_BASE}/v1/models'
    assert request.headers['Authorization'] == 'Bearer mistral-secret'
    assert tool.client is tool.client
    default = MockTransport()
    default.enqueue(json_response({}))
    MistralToolSet(api_key='k', transport=default).list_models()
    assert default.requests[0].url == 'https://api.mistral.ai/v1/models'


def test_chat_completion_bodies() -> None:
    tool, transport = _ms({'choices': []}, {'choices': []})
    assert tool.chat_completion(model='mistral-large-latest', messages=_MESSAGES) == {'choices': []}
    tool.chat_completion(
        model='mistral-large-latest',
        messages=_MESSAGES,
        temperature=0.0,
        max_tokens=256,
        tools=[{'type': 'function', 'function': {'name': 'f'}}],
        tool_choice='auto',
        response_format={'type': 'json_object'},
        random_seed=0,
    )
    first, second = transport.requests
    assert (first.method, first.url) == ('POST', f'{_BASE}/v1/chat/completions')
    assert first.json_body == {'model': 'mistral-large-latest', 'messages': _MESSAGES}
    assert second.json_body == {
        'model': 'mistral-large-latest',
        'messages': _MESSAGES,
        'temperature': 0.0,
        'max_tokens': 256,
        'tools': [{'type': 'function', 'function': {'name': 'f'}}],
        'tool_choice': 'auto',
        'response_format': {'type': 'json_object'},
        'random_seed': 0,
    }


def test_embeddings_and_fim_bodies() -> None:
    tool, transport = _ms({'data': []}, {'data': []}, {'choices': []}, {'choices': []})
    tool.embeddings(model='mistral-embed', input='one text')
    tool.embeddings(model='mistral-embed', input=['a', 'b'])
    tool.fim_completion(model='codestral-latest', prompt='def f(', suffix='')
    tool.fim_completion(
        model='codestral-latest', prompt='def f(', suffix='return 1', max_tokens=64, temperature=0.2
    )
    got = [(r.url.removeprefix(_BASE), r.json_body) for r in transport.requests]
    assert got == [
        ('/v1/embeddings', {'model': 'mistral-embed', 'input': 'one text'}),
        ('/v1/embeddings', {'model': 'mistral-embed', 'input': ['a', 'b']}),
        ('/v1/fim/completions', {'model': 'codestral-latest', 'prompt': 'def f(', 'suffix': ''}),
        (
            '/v1/fim/completions',
            {
                'model': 'codestral-latest',
                'prompt': 'def f(',
                'suffix': 'return 1',
                'max_tokens': 64,
                'temperature': 0.2,
            },
        ),
    ]


def test_list_models_summary_cap_and_odd_payloads() -> None:
    model = {'id': 'mistral-large-latest', 'owned_by': 'mistralai', 'created': 1700000000}
    tool, _ = _ms(
        {'data': [model, 'junk', {}, model]},
        {'data': [model]},
        {'data': 'oops'},
        {},
    )
    result = tool.list_models(max_results=3, include_ids=True)
    assert result['total'] == 4
    assert [m['model_ref'] for m in result['models']] == ['model_1', 'model_3']
    assert result['models'][0] == {
        'model_ref': 'model_1',
        'model_name': 'mistral-large-latest',
        'owned_by': 'mistralai',
        'created': 1700000000,
        'id': 'mistral-large-latest',
    }
    assert result['models'][1] == {
        'model_ref': 'model_3',
        'model_name': '',
        'owned_by': '',
        'created': None,
        'id': '',
    }
    assert 'id' not in tool.list_models()['models'][0]
    assert tool.list_models() == {'models': [], 'total': 0}
    assert tool.list_models() == {'models': [], 'total': 0}


def test_validation_errors() -> None:
    tool, transport = _ms()
    calls = [
        (
            lambda: tool.chat_completion(model='', messages=_MESSAGES),
            'model and messages must be non-empty',
        ),
        (
            lambda: tool.chat_completion(model='m', messages=[]),
            'model and messages must be non-empty',
        ),
        (lambda: tool.embeddings(model='', input='x'), 'model must be a non-empty string'),
        (
            lambda: tool.fim_completion(model='', prompt='p', suffix=''),
            'model and prompt must be non-empty',
        ),
        (
            lambda: tool.fim_completion(model='m', prompt='', suffix=''),
            'model and prompt must be non-empty',
        ),
        (lambda: tool.list_models(max_results=0), 'max_results must be positive'),
    ]
    for call, match in calls:
        with pytest.raises(ValueError, match=match):
            call()
    assert transport.requests == []
