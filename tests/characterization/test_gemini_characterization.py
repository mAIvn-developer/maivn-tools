# pyright: strict
"""Characterization tests for the Gemini connector."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.gemini import GeminiToolSet
from maivn_tools.testing import MockTransport, json_response

_BASE = 'https://gemini.example.test'
_CONTENTS = [{'role': 'user', 'parts': [{'text': 'hi'}]}]


def _gm(*bodies: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return GeminiToolSet(api_key='gem-secret', base_url=_BASE + '/', transport=transport), transport


def test_constructor_and_key_travels_in_header_not_url() -> None:
    with pytest.raises(ValueError, match='api_key is required'):
        GeminiToolSet(api_key='')
    tool, transport = _gm({'models': []})
    tool.list_models()
    request = transport.requests[0]
    assert request.headers['x-goog-api-key'] == 'gem-secret'
    assert 'Authorization' not in request.headers
    assert 'gem-secret' not in request.url
    assert 'gem-secret' not in str(request.params)
    assert tool.client is tool.client
    default = MockTransport()
    default.enqueue(json_response({}))
    GeminiToolSet(api_key='k', transport=default).list_models()
    assert default.requests[0].url == 'https://generativelanguage.googleapis.com/v1beta/models'


def test_generate_content_bodies() -> None:
    tool, transport = _gm({'candidates': []}, {'candidates': []})
    assert tool.generate_content(model='models/gemini-2.5-flash', contents=_CONTENTS) == {
        'candidates': []
    }
    tool.generate_content(
        model='models/gemini-2.5-pro',
        contents=_CONTENTS,
        system_instruction={'parts': [{'text': 'be brief'}]},
        tools=[{'googleSearch': {}}],
        generation_config={'temperature': 0.2},
        safety_settings=[{'category': 'HARM_CATEGORY_HARASSMENT', 'threshold': 'BLOCK_NONE'}],
    )
    first, second = transport.requests
    assert (first.method, first.url) == (
        'POST',
        f'{_BASE}/v1beta/models/gemini-2.5-flash:generateContent',
    )
    assert first.json_body == {'contents': _CONTENTS}
    assert second.url == f'{_BASE}/v1beta/models/gemini-2.5-pro:generateContent'
    assert second.json_body == {
        'contents': _CONTENTS,
        'systemInstruction': {'parts': [{'text': 'be brief'}]},
        'tools': [{'googleSearch': {}}],
        'generationConfig': {'temperature': 0.2},
        'safetySettings': [{'category': 'HARM_CATEGORY_HARASSMENT', 'threshold': 'BLOCK_NONE'}],
    }


def test_count_tokens_and_embed_content_bodies() -> None:
    tool, transport = _gm({'totalTokens': 4}, {'embedding': {}}, {'embedding': {}})
    assert tool.count_tokens(model='models/gemini-2.5-flash', contents=_CONTENTS) == {
        'totalTokens': 4
    }
    tool.embed_content(model='models/text-embedding-004', content={'parts': [{'text': 'x'}]})
    tool.embed_content(
        model='models/text-embedding-004',
        content={'parts': [{'text': 'x'}]},
        task_type='RETRIEVAL_QUERY',
        embed_content_config={'outputDimensionality': 256},
    )
    count, embed1, embed2 = transport.requests
    assert count.url == f'{_BASE}/v1beta/models/gemini-2.5-flash:countTokens'
    assert count.json_body == {'contents': _CONTENTS}
    assert embed1.url == f'{_BASE}/v1beta/models/text-embedding-004:embedContent'
    assert embed1.json_body == {'content': {'parts': [{'text': 'x'}]}}
    assert embed2.json_body == {
        'content': {'parts': [{'text': 'x'}]},
        'embedContentConfig': {'outputDimensionality': 256},
        'taskType': 'RETRIEVAL_QUERY',
    }


def test_list_models_summary_and_odd_payloads() -> None:
    model = {
        'name': 'models/gemini-2.5-flash',
        'displayName': 'Gemini 2.5 Flash',
        'supportedGenerationMethods': ['generateContent'],
        'inputTokenLimit': 1048576,
        'outputTokenLimit': 65536,
    }
    tool, transport = _gm(
        {'models': [model, 'junk', {}], 'nextPageToken': 'n'},
        {'models': [model]},
        {'models': 'oops'},
        ['not', 'a', 'dict'],
    )
    result = tool.list_models(max_results=5, include_ids=True)
    assert transport.requests[0].params == {'pageSize': 5}
    assert result['nextPageToken'] == 'n'
    assert result['models'][0] == {
        'model_ref': 'model_1',
        'model_name': 'models/gemini-2.5-flash',
        'display_name': 'Gemini 2.5 Flash',
        'supported_methods': ['generateContent'],
        'input_token_limit': 1048576,
        'output_token_limit': 65536,
        'name': 'models/gemini-2.5-flash',
    }
    assert result['models'][1] == {
        'model_ref': 'model_3',
        'model_name': '',
        'display_name': '',
        'supported_methods': [],
        'input_token_limit': None,
        'output_token_limit': None,
        'name': '',
    }
    plain = tool.list_models()
    assert transport.requests[1].params == {'pageSize': 25}
    assert 'name' not in plain['models'][0]
    assert tool.list_models() == {'models': [], 'nextPageToken': None}
    assert tool.list_models() == {'models': [], 'nextPageToken': None}


def test_get_model_and_validation() -> None:
    tool, transport = _gm({'name': 'models/x'})
    tool.get_model('models/gemini-2.5-flash')
    assert transport.requests[0].url == f'{_BASE}/v1beta/models/gemini-2.5-flash'
    calls = [
        (lambda: tool.get_model(''), 'model_name must be a non-empty string'),
        (lambda: tool.list_models(max_results=0), 'max_results must be positive'),
        (
            lambda: tool.generate_content(model='', contents=_CONTENTS),
            'model and contents must be non-empty',
        ),
        (
            lambda: tool.generate_content(model='m', contents=[]),
            'model and contents must be non-empty',
        ),
        (
            lambda: tool.count_tokens(model='', contents=_CONTENTS),
            'model and contents must be non-empty',
        ),
        (lambda: tool.count_tokens(model='m', contents=[]), 'model and contents must be non-empty'),
        (
            lambda: tool.embed_content(model='', content={'a': 1}),
            'model and content must be non-empty',
        ),
        (lambda: tool.embed_content(model='m', content={}), 'model and content must be non-empty'),
    ]
    for call, match in calls:
        with pytest.raises(ValueError, match=match):
            call()
    assert len(transport.requests) == 1
