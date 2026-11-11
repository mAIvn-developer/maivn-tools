# pyright: strict
"""Characterization tests for the Cohere connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.cohere import CohereToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://api.cohere.com'


def _cohere(*bodies: Any) -> tuple[CohereToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return CohereToolSet(api_key='co-fake', transport=transport), transport


def test_constructor_auth_and_validation() -> None:
    cohere, transport = _cohere({'models': []})
    cohere.list_models()
    assert transport.requests[0].url == f'{BASE}/v1/models'
    assert transport.requests[0].headers['Authorization'] == 'Bearer co-fake'
    assert cohere.client.auth is not None
    with pytest.raises(ValueError, match='api_key is required'):
        CohereToolSet(api_key='')
    custom = MockTransport()
    custom.enqueue(json_response({'models': []}))
    CohereToolSet(api_key='k', base_url='https://co.test/', transport=custom).list_models()
    assert custom.requests[0].url == 'https://co.test/v1/models'


def test_chat_body() -> None:
    cohere, transport = _cohere({'message': {}}, {'message': {}})
    messages = [{'role': 'user', 'content': 'hi'}]
    cohere.chat(
        model='command-r',
        messages=messages,
        temperature=0.3,
        tools=[{'type': 'function'}],
        max_tokens=100,
        stream=False,
    )
    cohere.chat(model='command-r', messages=messages)
    full, bare = transport.requests
    assert (full.method, full.url) == ('POST', f'{BASE}/v2/chat')
    assert full.json_body == {
        'model': 'command-r',
        'messages': messages,
        'temperature': 0.3,
        'tools': [{'type': 'function'}],
        'max_tokens': 100,
        'stream': False,
    }
    assert bare.json_body == {'model': 'command-r', 'messages': messages}
    with pytest.raises(ValueError, match='model and messages must be non-empty'):
        cohere.chat(model='', messages=messages)
    with pytest.raises(ValueError, match='model and messages must be non-empty'):
        cohere.chat(model='command-r', messages=[])


def test_embed_and_rerank() -> None:
    cohere, transport = _cohere({}, {}, {}, {})
    cohere.embed(
        texts=['a', 'b'], model='embed-v4', input_type='classification', embedding_types=['float']
    )
    cohere.embed(texts=['a'], model='embed-v4')
    cohere.rerank(model='rerank-v3', query='q', documents=['d1', 'd2'], top_n=1)
    cohere.rerank(model='rerank-v3', query='q', documents=[{'text': 'd1'}])
    embed, embed_bare, rerank, rerank_bare = transport.requests
    assert embed.url == f'{BASE}/v2/embed'
    assert embed.json_body == {
        'texts': ['a', 'b'],
        'model': 'embed-v4',
        'input_type': 'classification',
        'embedding_types': ['float'],
    }
    assert embed_bare.json_body == {
        'texts': ['a'],
        'model': 'embed-v4',
        'input_type': 'search_document',
    }
    assert rerank.url == f'{BASE}/v2/rerank'
    assert rerank.json_body == {
        'model': 'rerank-v3',
        'query': 'q',
        'documents': ['d1', 'd2'],
        'top_n': 1,
    }
    assert rerank_bare.json_body == {
        'model': 'rerank-v3',
        'query': 'q',
        'documents': [{'text': 'd1'}],
    }
    with pytest.raises(ValueError, match='texts and model must be non-empty'):
        cohere.embed(texts=[], model='embed-v4')
    with pytest.raises(ValueError, match='texts and model must be non-empty'):
        cohere.embed(texts=['a'], model='')
    bad_calls: list[dict[str, Any]] = [
        {'model': '', 'query': 'q', 'documents': ['d']},
        {'model': 'm', 'query': '', 'documents': ['d']},
        {'model': 'm', 'query': 'q', 'documents': []},
    ]
    for kwargs in bad_calls:
        with pytest.raises(ValueError, match='model, query, and documents must be non-empty'):
            cohere.rerank(**kwargs)


def test_list_models_summaries() -> None:
    cohere, transport = _cohere(
        {
            'models': [
                {'name': 'command-r', 'endpoints': ['chat'], 'context_length': 128000},
                'junk',
                {'name': 'embed-v4'},
            ],
            'next_page_token': 'tok',
        },
        {'models': 'bad'},
    )
    result = cohere.list_models(max_results=5, include_ids=True)
    assert transport.requests[0].params == {'page_size': 5}
    assert result['next_page_token'] == 'tok'
    assert result['models'][0] == {
        'model_ref': 'model_1',
        'model_name': 'command-r',
        'endpoints': ['chat'],
        'context_length': 128000,
        'name': 'command-r',
    }
    assert result['models'][1]['model_ref'] == 'model_3'
    assert result['models'][1]['endpoints'] == []
    assert result['models'][1]['context_length'] is None
    plain = cohere.list_models()
    assert transport.requests[1].params == {'page_size': 20}
    assert plain == {'models': [], 'next_page_token': None}
    with pytest.raises(ValueError, match='max_results must be positive'):
        cohere.list_models(max_results=0)


def test_model_summaries_hide_raw_names_by_default() -> None:
    cohere, _ = _cohere({'models': [{'name': 'command-r'}]})
    assert 'name' not in cohere.list_models()['models'][0]
