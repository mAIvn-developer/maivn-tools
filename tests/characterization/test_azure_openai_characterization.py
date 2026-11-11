# pyright: strict
"""Characterization tests for the Azure OpenAI connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.azure_openai import AzureOpenAIToolSet
from maivn_tools.testing import MockTransport, json_response

ENDPOINT = 'https://res.openai.azure.test'
VERSION = {'api-version': '2024-10-21'}


def _az(*bodies: Any, **kwargs: Any) -> tuple[AzureOpenAIToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return (
        AzureOpenAIToolSet(
            endpoint=f'{ENDPOINT}/', api_key='az-fake', transport=transport, **kwargs
        ),
        transport,
    )


def test_constructor_auth_and_validation() -> None:
    az, transport = _az({'data': []})
    az.list_models()
    request = transport.requests[0]
    assert request.url == f'{ENDPOINT}/openai/models'
    assert request.params == VERSION
    assert request.headers['api-key'] == 'az-fake'
    assert 'Authorization' not in request.headers
    assert az.client.auth is not None
    with pytest.raises(ValueError, match='endpoint and api_key are required'):
        AzureOpenAIToolSet(endpoint='', api_key='k')
    with pytest.raises(ValueError, match='endpoint and api_key are required'):
        AzureOpenAIToolSet(endpoint=ENDPOINT, api_key='')


def test_custom_api_version_is_sent_on_every_call() -> None:
    az, transport = _az({}, {}, api_version='2025-01-01')
    az.embeddings(deployment='emb', input='x')
    az.list_models()
    assert [r.params for r in transport.requests] == [
        {'api-version': '2025-01-01'},
        {'api-version': '2025-01-01'},
    ]


# MARK: - Deployments


def test_chat_completion_body() -> None:
    az, transport = _az({'choices': []}, {'choices': []})
    messages = [{'role': 'user', 'content': 'hi'}]
    az.chat_completion(
        deployment='gpt-4o',
        messages=messages,
        temperature=0.0,
        max_tokens=50,
        tools=[{'type': 'function'}],
        tool_choice='auto',
        response_format={'type': 'json_object'},
        seed=7,
    )
    az.chat_completion(deployment='gpt-4o', messages=messages)
    full, bare = transport.requests
    assert (full.method, full.url, full.params) == (
        'POST',
        f'{ENDPOINT}/openai/deployments/gpt-4o/chat/completions',
        VERSION,
    )
    assert full.json_body == {
        'messages': messages,
        'temperature': 0.0,
        'max_tokens': 50,
        'tools': [{'type': 'function'}],
        'tool_choice': 'auto',
        'response_format': {'type': 'json_object'},
        'seed': 7,
    }
    assert bare.json_body == {'messages': messages}
    with pytest.raises(ValueError, match='deployment and messages must be non-empty'):
        az.chat_completion(deployment='', messages=messages)
    with pytest.raises(ValueError, match='deployment and messages must be non-empty'):
        az.chat_completion(deployment='gpt-4o', messages=[])


def test_embeddings_and_images() -> None:
    az, transport = _az({'data': []}, {'data': []}, {'data': []}, {'data': []})
    az.embeddings(deployment='emb', input=['a', 'b'], dimensions=256)
    az.embeddings(deployment='emb', input='a')
    az.generate_image(
        deployment='dalle',
        prompt='a cat',
        n=2,
        size='1024x1024',
        quality='hd',
        style='vivid',
        response_format='b64_json',
    )
    az.generate_image(deployment='dalle', prompt='a cat')
    emb, emb_bare, image, image_bare = transport.requests
    assert emb.url == f'{ENDPOINT}/openai/deployments/emb/embeddings'
    assert emb.json_body == {'input': ['a', 'b'], 'dimensions': 256}
    assert emb_bare.json_body == {'input': 'a'}
    assert image.url == f'{ENDPOINT}/openai/deployments/dalle/images/generations'
    assert image.json_body == {
        'prompt': 'a cat',
        'n': 2,
        'size': '1024x1024',
        'quality': 'hd',
        'style': 'vivid',
        'response_format': 'b64_json',
    }
    assert image_bare.json_body == {'prompt': 'a cat'}
    for request in (emb, emb_bare, image, image_bare):
        assert request.params == VERSION
    with pytest.raises(ValueError, match='deployment must be a non-empty string'):
        az.embeddings(deployment='', input='x')
    with pytest.raises(ValueError, match='deployment and prompt must be non-empty'):
        az.generate_image(deployment='', prompt='x')
    with pytest.raises(ValueError, match='deployment and prompt must be non-empty'):
        az.generate_image(deployment='dalle', prompt='')


# MARK: - Models


def test_list_models_summaries() -> None:
    az, transport = _az(
        {
            'data': [
                {
                    'id': 'gpt-4o',
                    'capabilities': {'chat_completion': True},
                    'lifecycle_status': 'generally-available',
                },
                'junk',
                {'id': 'text-embedding'},
                {'id': 'extra'},
            ]
        },
        {'data': [{'id': 'a'}]},
        'oops',
    )
    result = az.list_models(max_results=3, include_ids=True)
    assert result['total'] == 4
    assert result['models'] == [
        {
            'model_ref': 'model_1',
            'model_name': 'gpt-4o',
            'capabilities': {'chat_completion': True},
            'lifecycle_status': 'generally-available',
            'id': 'gpt-4o',
        },
        {
            'model_ref': 'model_3',
            'model_name': 'text-embedding',
            'capabilities': {},
            'lifecycle_status': '',
            'id': 'text-embedding',
        },
    ]
    plain = az.list_models()
    assert 'id' not in plain['models'][0]
    assert az.list_models() == {'models': [], 'total': 0}
    assert len(transport.requests) == 3
    with pytest.raises(ValueError, match='max_results must be positive'):
        az.list_models(max_results=0)
