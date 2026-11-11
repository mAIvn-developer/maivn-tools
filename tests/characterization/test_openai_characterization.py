# pyright: strict
"""Characterization tests for the OpenAI connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.openai import OpenAIToolSet
from maivn_tools.runtime.http import HttpResponse
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://api.openai.com'


def _openai(*bodies: Any, **kwargs: Any) -> tuple[OpenAIToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return OpenAIToolSet(api_key='sk-fake', transport=transport, **kwargs), transport


# MARK: - Construction


def test_headers_and_base_url() -> None:
    openai, transport = _openai({'data': []}, organization='org-1', project='proj-1')
    openai.get_model('gpt-x')
    request = transport.requests[0]
    assert request.url == f'{BASE}/v1/models/gpt-x'
    assert request.headers['Authorization'] == 'Bearer sk-fake'
    assert request.headers['OpenAI-Organization'] == 'org-1'
    assert request.headers['OpenAI-Project'] == 'proj-1'
    plain, plain_transport = _openai({}, base_url='https://proxy.test/')
    plain.get_model('m')
    assert 'OpenAI-Organization' not in plain_transport.requests[0].headers
    assert 'OpenAI-Project' not in plain_transport.requests[0].headers
    assert plain_transport.requests[0].url == 'https://proxy.test/v1/models/m'
    assert plain.client.auth is not None
    with pytest.raises(ValueError, match='api_key is required'):
        OpenAIToolSet(api_key='')


# MARK: - Chat and responses


def test_chat_completion_body_includes_only_supplied_options() -> None:
    openai, transport = _openai({'choices': []}, {'choices': []})
    messages = [{'role': 'user', 'content': 'hi'}]
    openai.chat_completion(model='gpt-x', messages=messages)
    openai.chat_completion(
        model='gpt-x',
        messages=messages,
        temperature=0.0,
        max_tokens=10,
        max_completion_tokens=20,
        top_p=0.5,
        tools=[{'type': 'function'}],
        tool_choice='auto',
        response_format={'type': 'json_object'},
        seed=0,
        user='u1',
        stop=['END'],
    )
    bare, full = transport.requests
    assert (bare.method, bare.url) == ('POST', f'{BASE}/v1/chat/completions')
    assert bare.json_body == {'model': 'gpt-x', 'messages': messages}
    assert full.json_body == {
        'model': 'gpt-x',
        'messages': messages,
        'temperature': 0.0,
        'max_tokens': 10,
        'max_completion_tokens': 20,
        'top_p': 0.5,
        'tools': [{'type': 'function'}],
        'tool_choice': 'auto',
        'response_format': {'type': 'json_object'},
        'seed': 0,
        'user': 'u1',
        'stop': ['END'],
    }


def test_chat_completion_validation() -> None:
    openai, transport = _openai()
    with pytest.raises(ValueError, match='model'):
        openai.chat_completion(model='', messages=[{'role': 'user'}])
    with pytest.raises(ValueError, match='messages'):
        openai.chat_completion(model='m', messages=[])
    assert transport.requests == []


def test_responses_create_get_and_delete() -> None:
    openai, transport = _openai(
        {'id': 'resp_1'}, {'id': 'resp_2'}, {'id': 'resp_1'}, {'deleted': True}
    )
    openai.responses_create(model='m', input='hello')
    openai.responses_create(
        model='m',
        input=[{'role': 'user', 'content': 'x'}],
        instructions='be brief',
        tools=[{'type': 'web_search'}],
        tool_choice='auto',
        text={'format': {'type': 'json_object'}},
        store=False,
        metadata={'k': 'v'},
    )
    openai.get_response('resp_1')
    assert openai.delete_response('resp_1') == {'deleted': True}
    bare, full, get, delete = transport.requests
    assert (bare.url, bare.json_body) == (f'{BASE}/v1/responses', {'model': 'm', 'input': 'hello'})
    assert full.json_body == {
        'model': 'm',
        'input': [{'role': 'user', 'content': 'x'}],
        'instructions': 'be brief',
        'tools': [{'type': 'web_search'}],
        'tool_choice': 'auto',
        'text': {'format': {'type': 'json_object'}},
        'store': False,
        'metadata': {'k': 'v'},
    }
    assert (get.method, get.url) == ('GET', f'{BASE}/v1/responses/resp_1')
    assert (delete.method, delete.url) == ('DELETE', f'{BASE}/v1/responses/resp_1')
    with pytest.raises(ValueError, match='model'):
        openai.responses_create(model='', input='x')
    with pytest.raises(ValueError, match='response_id'):
        openai.get_response('')
    with pytest.raises(ValueError, match='response_id'):
        openai.delete_response('')


# MARK: - Embeddings, models, images, audio


def test_create_embedding_options() -> None:
    openai, transport = _openai({'data': []}, {'data': []})
    openai.create_embedding(model='emb', input='text')
    openai.create_embedding(
        model='emb', input=['a', 'b'], encoding_format='base64', dimensions=256, user='u'
    )
    bare, full = transport.requests
    assert (bare.url, bare.json_body) == (
        f'{BASE}/v1/embeddings',
        {'model': 'emb', 'input': 'text'},
    )
    assert full.json_body == {
        'model': 'emb',
        'input': ['a', 'b'],
        'encoding_format': 'base64',
        'dimensions': 256,
        'user': 'u',
    }
    with pytest.raises(ValueError, match='model'):
        openai.create_embedding(model='', input='x')
    with pytest.raises(ValueError, match="'float' or 'base64'"):
        openai.create_embedding(model='emb', input='x', encoding_format='hex')


def test_list_models_summaries_limit_and_ids() -> None:
    openai, transport = _openai(
        {
            'data': [
                {'id': 'gpt-a', 'owned_by': 'openai', 'created': 1},
                'junk',
                {'id': 'gpt-c'},
                {'id': 'gpt-d'},
            ]
        },
        {'data': [{'id': 'm'}]},
        [],
        {'data': [{'id': 'm'}]},
    )
    result = openai.list_models(max_results=3, include_ids=True)
    assert transport.requests[0].url == f'{BASE}/v1/models'
    assert result['total'] == 4
    assert result['models'] == [
        {
            'model_ref': 'model_1',
            'model_name': 'gpt-a',
            'owned_by': 'openai',
            'created': 1,
            'id': 'gpt-a',
        },
        {
            'model_ref': 'model_3',
            'model_name': 'gpt-c',
            'owned_by': '',
            'created': None,
            'id': 'gpt-c',
        },
    ]
    assert 'id' not in openai.list_models()['models'][0]
    assert openai.list_models() == {'models': [], 'total': 0}
    with pytest.raises(ValueError, match='max_results'):
        openai.list_models(max_results=0)


def test_get_and_delete_model() -> None:
    openai, transport = _openai({'id': 'ft:x'}, {'deleted': True})
    openai.get_model('ft:x')
    assert openai.delete_fine_tuned_model('ft:x') == {'deleted': True}
    assert (transport.requests[1].method, transport.requests[1].url) == (
        'DELETE',
        f'{BASE}/v1/models/ft%3Ax',
    )
    with pytest.raises(ValueError, match='model'):
        openai.get_model('')
    with pytest.raises(ValueError, match='model'):
        openai.delete_fine_tuned_model('')


def test_generate_image_options() -> None:
    openai, transport = _openai({'data': []}, {'data': []})
    openai.generate_image(model='img', prompt='a cat')
    openai.generate_image(
        model='img',
        prompt='a cat',
        n=2,
        size='1024x1024',
        quality='high',
        response_format='b64_json',
        style='vivid',
        user='u',
    )
    bare, full = transport.requests
    assert (bare.url, bare.json_body) == (
        f'{BASE}/v1/images/generations',
        {'model': 'img', 'prompt': 'a cat'},
    )
    assert full.json_body == {
        'model': 'img',
        'prompt': 'a cat',
        'n': 2,
        'size': '1024x1024',
        'quality': 'high',
        'response_format': 'b64_json',
        'style': 'vivid',
        'user': 'u',
    }
    with pytest.raises(ValueError, match='model and prompt'):
        openai.generate_image(model='img', prompt='')
    with pytest.raises(ValueError, match='model and prompt'):
        openai.generate_image(model='', prompt='x')


def test_speech_returns_status_and_raw_bytes() -> None:
    transport = MockTransport()
    transport.enqueue(HttpResponse(status=200, headers={}, body=b'ID3audio', url='u'))
    transport.enqueue(HttpResponse(status=200, headers={}, body=b'x', url='u'))
    openai = OpenAIToolSet(api_key='sk-fake', transport=transport)
    assert openai.speech(model='tts', voice='alloy', input='hi') == {
        'status': 200,
        'body': b'ID3audio',
    }
    openai.speech(model='tts', voice='alloy', input='hi', response_format='wav', speed=1.5)
    bare, full = transport.requests
    assert bare.url == f'{BASE}/v1/audio/speech'
    assert bare.json_body == {'model': 'tts', 'voice': 'alloy', 'input': 'hi'}
    assert full.json_body['response_format'] == 'wav'
    assert full.json_body['speed'] == 1.5
    for kwargs in ({'model': ''}, {'voice': ''}, {'input': ''}):
        arguments: dict[str, Any] = {'model': 'm', 'voice': 'v', 'input': 'i'} | kwargs
        with pytest.raises(ValueError, match='model, voice, and input'):
            openai.speech(**arguments)


# MARK: - Files


def test_list_files_summaries_and_purpose_filter() -> None:
    openai, transport = _openai(
        {
            'data': [
                {
                    'id': 'file-1',
                    'filename': 'a.jsonl',
                    'purpose': 'batch',
                    'bytes': 10,
                    'created_at': 5,
                    'status': 'processed',
                },
                'junk',
                {'id': 'file-3'},
                {'id': 'file-4'},
            ]
        },
        {'data': [{'id': 'file-1'}]},
        [],
    )
    result = openai.list_files(purpose='batch', max_results=3, include_ids=True)
    assert transport.requests[0].url == f'{BASE}/v1/files'
    assert transport.requests[0].params == {'purpose': 'batch'}
    assert result['total'] == 4
    assert result['files'][0] == {
        'file_ref': 'file_1',
        'filename': 'a.jsonl',
        'purpose': 'batch',
        'bytes': 10,
        'created_at': 5,
        'status': 'processed',
        'file_id': 'file-1',
    }
    assert result['files'][1]['file_ref'] == 'file_3'
    plain = openai.list_files()
    assert transport.requests[1].params == {}
    assert 'file_id' not in plain['files'][0]
    assert openai.list_files() == {'files': [], 'total': 0}
    with pytest.raises(ValueError, match='max_results'):
        openai.list_files(max_results=0)


@pytest.mark.parametrize(
    ('candidate', 'expected'),
    [
        ('file-raw', 'file-raw'),
        ({'file_id': 'file-a'}, 'file-a'),
        ({'id': 'file-b'}, 'file-b'),
        ({'data': [{'id': 'file-first'}, {'id': 'file-second'}]}, 'file-first'),
        ({'data': ['file-str']}, 'file-str'),
        ([{'nope': 1}, 5, 'file-listed'], 'file-listed'),
        (('file-tuple',), 'file-tuple'),
    ],
)
def test_id_resolution_shapes(candidate: Any, expected: str) -> None:
    openai, transport = _openai({'id': expected}, {'deleted': True})
    openai.get_file(candidate)
    openai.delete_file(candidate)
    assert transport.requests[0].url == f'{BASE}/v1/files/{expected}'
    assert (transport.requests[1].method, transport.requests[1].url) == (
        'DELETE',
        f'{BASE}/v1/files/{expected}',
    )


_BAD_IDS: list[tuple[Any, str]] = [
    ({}, 'could not resolve id from dict'),
    ({'data': []}, 'could not resolve id from dict'),
    ({'id': ''}, 'could not resolve id from dict'),
    ([{}, 5], 'identifier must be'),
    ([], 'identifier must be'),
    (7, 'identifier must be'),
    (None, 'identifier must be'),
    ('', 'file_id must be a non-empty string'),
]


@pytest.mark.parametrize(('candidate', 'message'), _BAD_IDS)
def test_id_resolution_failures_make_no_request(candidate: Any, message: str) -> None:
    openai, transport = _openai()
    with pytest.raises(ValueError, match=message):
        openai.get_file(candidate)
    with pytest.raises(ValueError, match=message):
        openai.delete_file(candidate)
    assert transport.requests == []


# MARK: - Batches


def test_create_batch_and_validation() -> None:
    openai, transport = _openai({'id': 'batch_1'}, {'id': 'batch_2'})
    openai.create_batch(input_file_id={'file_id': 'file-1'}, endpoint='/v1/chat/completions')
    openai.create_batch(
        input_file_id='file-2',
        endpoint='/v1/embeddings',
        completion_window='12h',
        metadata={'k': 'v'},
    )
    bare, full = transport.requests
    assert (bare.url, bare.json_body) == (
        f'{BASE}/v1/batches',
        {
            'input_file_id': 'file-1',
            'endpoint': '/v1/chat/completions',
            'completion_window': '24h',
        },
    )
    assert full.json_body == {
        'input_file_id': 'file-2',
        'endpoint': '/v1/embeddings',
        'completion_window': '12h',
        'metadata': {'k': 'v'},
    }
    with pytest.raises(ValueError, match='input_file_id and endpoint'):
        openai.create_batch(input_file_id='', endpoint='/v1/x')
    with pytest.raises(ValueError, match='input_file_id and endpoint'):
        openai.create_batch(input_file_id='file-1', endpoint='')


def test_list_batches_summaries() -> None:
    openai, transport = _openai(
        {
            'data': [
                {
                    'id': 'batch_1',
                    'endpoint': '/v1/chat/completions',
                    'status': 'completed',
                    'request_counts': {'total': 2},
                    'created_at': 9,
                },
                'junk',
                {'id': 'batch_3'},
            ],
            'has_more': True,
        },
        {'data': [{'id': 'batch_1'}]},
        [],
    )
    result = openai.list_batches(after='batch_0', limit=5, include_ids=True)
    assert transport.requests[0].url == f'{BASE}/v1/batches'
    assert transport.requests[0].params == {'limit': 5, 'after': 'batch_0'}
    assert result['has_more'] is True
    assert result['batches'][0] == {
        'batch_ref': 'batch_1',
        'endpoint': '/v1/chat/completions',
        'status': 'completed',
        'request_counts': {'total': 2},
        'created_at': 9,
        'batch_id': 'batch_1',
    }
    assert result['batches'][1]['batch_ref'] == 'batch_3'
    assert result['batches'][1]['request_counts'] == {}
    plain = openai.list_batches()
    assert transport.requests[1].params == {'limit': 20}
    assert 'batch_id' not in plain['batches'][0]
    assert plain['has_more'] is False
    assert openai.list_batches() == {'batches': [], 'has_more': False}
    with pytest.raises(ValueError, match='limit'):
        openai.list_batches(limit=0)


def test_get_and_cancel_batch() -> None:
    openai, transport = _openai({'id': 'batch_1'}, {'id': 'batch_1'})
    openai.get_batch({'batch_id': 'batch_1'})
    openai.cancel_batch({'data': [{'id': 'batch_1'}]})
    assert (transport.requests[0].method, transport.requests[0].url) == (
        'GET',
        f'{BASE}/v1/batches/batch_1',
    )
    assert (transport.requests[1].method, transport.requests[1].url) == (
        'POST',
        f'{BASE}/v1/batches/batch_1/cancel',
    )
    with pytest.raises(ValueError, match='batch_id'):
        openai.get_batch('')
    with pytest.raises(ValueError, match='batch_id'):
        openai.cancel_batch('')


# MARK: - Moderation and fine-tuning


def test_moderate_defaults_and_overrides() -> None:
    openai, transport = _openai({'results': []}, {'results': []})
    openai.moderate(input='text')
    openai.moderate(input=['a', 'b'], model='omni-x')
    default, custom = transport.requests
    assert default.url == f'{BASE}/v1/moderations'
    assert default.json_body == {'input': 'text', 'model': 'omni-moderation-latest'}
    assert custom.json_body == {'input': ['a', 'b'], 'model': 'omni-x'}


def test_create_fine_tuning_job() -> None:
    openai, transport = _openai({'id': 'ftjob_1'}, {'id': 'ftjob_2'})
    openai.create_fine_tuning_job(training_file='file-1', model='base')
    openai.create_fine_tuning_job(
        training_file={'id': 'file-1'},
        model='base',
        validation_file={'file_id': 'file-2'},
        hyperparameters={'n_epochs': 2},
        suffix='mine',
    )
    bare, full = transport.requests
    assert (bare.url, bare.json_body) == (
        f'{BASE}/v1/fine_tuning/jobs',
        {'training_file': 'file-1', 'model': 'base'},
    )
    assert full.json_body == {
        'training_file': 'file-1',
        'model': 'base',
        'validation_file': 'file-2',
        'hyperparameters': {'n_epochs': 2},
        'suffix': 'mine',
    }
    with pytest.raises(ValueError, match='training_file and model'):
        openai.create_fine_tuning_job(training_file='', model='base')
    with pytest.raises(ValueError, match='training_file and model'):
        openai.create_fine_tuning_job(training_file='file-1', model='')


def test_list_and_cancel_fine_tuning_jobs() -> None:
    openai, transport = _openai(
        {
            'data': [
                {
                    'id': 'ftjob_1',
                    'model': 'base',
                    'fine_tuned_model': 'ft:base',
                    'status': 'succeeded',
                    'created_at': 3,
                },
                'junk',
                {'id': 'ftjob_3'},
            ],
            'has_more': True,
        },
        {'data': [{'id': 'ftjob_1'}]},
        [],
        {'id': 'ftjob_1'},
    )
    result = openai.list_fine_tuning_jobs(limit=4, include_ids=True)
    assert transport.requests[0].url == f'{BASE}/v1/fine_tuning/jobs'
    assert transport.requests[0].params == {'limit': 4}
    assert result['has_more'] is True
    assert result['jobs'][0] == {
        'job_ref': 'job_1',
        'model': 'base',
        'fine_tuned_model': 'ft:base',
        'status': 'succeeded',
        'created_at': 3,
        'job_id': 'ftjob_1',
    }
    assert result['jobs'][1]['job_ref'] == 'job_3'
    assert result['jobs'][1]['fine_tuned_model'] is None
    assert 'job_id' not in openai.list_fine_tuning_jobs()['jobs'][0]
    assert openai.list_fine_tuning_jobs() == {'jobs': [], 'has_more': False}
    openai.cancel_fine_tuning_job({'job_id': 'ftjob_1'})
    assert (transport.requests[3].method, transport.requests[3].url) == (
        'POST',
        f'{BASE}/v1/fine_tuning/jobs/ftjob_1/cancel',
    )
    with pytest.raises(ValueError, match='limit'):
        openai.list_fine_tuning_jobs(limit=0)
    with pytest.raises(ValueError, match='job_id'):
        openai.cancel_fine_tuning_job('')


# MARK: - Vector stores


def test_create_vector_store() -> None:
    openai, transport = _openai({'id': 'vs_1'}, {'id': 'vs_2'})
    openai.create_vector_store(name='docs')
    openai.create_vector_store(
        name='docs',
        file_ids=['file-1', {'id': 'file-2'}],
        metadata={'k': 'v'},
        expires_after={'anchor': 'last_active_at', 'days': 7},
    )
    bare, full = transport.requests
    assert (bare.url, bare.json_body) == (f'{BASE}/v1/vector_stores', {'name': 'docs'})
    assert full.json_body == {
        'name': 'docs',
        'file_ids': ['file-1', 'file-2'],
        'metadata': {'k': 'v'},
        'expires_after': {'anchor': 'last_active_at', 'days': 7},
    }
    with pytest.raises(ValueError, match='name'):
        openai.create_vector_store(name='')


def test_list_get_and_delete_vector_stores() -> None:
    openai, transport = _openai(
        {
            'data': [
                {
                    'id': 'vs_1',
                    'name': 'docs',
                    'file_counts': {'completed': 2},
                    'status': 'completed',
                    'created_at': 8,
                },
                'junk',
                {'id': 'vs_3'},
            ],
            'has_more': True,
        },
        {'data': [{'id': 'vs_1'}]},
        [],
        {'id': 'vs_1'},
        {'deleted': True},
    )
    result = openai.list_vector_stores(limit=4, include_ids=True)
    assert transport.requests[0].url == f'{BASE}/v1/vector_stores'
    assert transport.requests[0].params == {'limit': 4}
    assert result['has_more'] is True
    assert result['vector_stores'][0] == {
        'store_ref': 'store_1',
        'name': 'docs',
        'file_counts': {'completed': 2},
        'status': 'completed',
        'created_at': 8,
        'store_id': 'vs_1',
    }
    assert result['vector_stores'][1]['store_ref'] == 'store_3'
    assert result['vector_stores'][1]['file_counts'] == {}
    assert 'store_id' not in openai.list_vector_stores()['vector_stores'][0]
    assert openai.list_vector_stores() == {'vector_stores': [], 'has_more': False}
    openai.get_vector_store({'store_id': 'vs_1'})
    assert openai.delete_vector_store({'id': 'vs_1'}) == {'deleted': True}
    assert transport.requests[3].url == f'{BASE}/v1/vector_stores/vs_1'
    assert (transport.requests[4].method, transport.requests[4].url) == (
        'DELETE',
        f'{BASE}/v1/vector_stores/vs_1',
    )
    with pytest.raises(ValueError, match='limit'):
        openai.list_vector_stores(limit=0)
    with pytest.raises(ValueError, match='vector_store_id'):
        openai.get_vector_store('')
    with pytest.raises(ValueError, match='vector_store_id'):
        openai.delete_vector_store('')
