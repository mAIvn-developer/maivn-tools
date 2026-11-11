# pyright: strict
"""Characterization tests for the AssemblyAI connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.assemblyai import AssemblyAIToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://api.assemblyai.com'
GATEWAY = 'https://llm-gateway.assemblyai.com/v1/chat/completions'


def _aai(*bodies: Any) -> tuple[AssemblyAIToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return AssemblyAIToolSet(api_key='aai-fake', transport=transport), transport


def test_constructor_raw_key_auth_and_validation() -> None:
    aai, transport = _aai({'transcripts': []})
    aai.list_transcripts()
    request = transport.requests[0]
    assert request.url == f'{BASE}/v2/transcript'
    assert request.headers['Authorization'] == 'aai-fake'
    assert aai.client.auth is not None
    with pytest.raises(ValueError, match='api_key is required'):
        AssemblyAIToolSet(api_key='')


# MARK: - Upload and submit


def test_upload_sends_raw_bytes() -> None:
    aai, transport = _aai({'upload_url': 'https://cdn.example.test/u'})
    assert aai.upload(audio_bytes=b'RIFF....WAVE') == {'upload_url': 'https://cdn.example.test/u'}
    request = transport.requests[0]
    assert (request.method, request.url, request.data) == (
        'POST',
        f'{BASE}/v2/upload',
        b'RIFF....WAVE',
    )
    assert request.headers['Content-Type'] == 'application/octet-stream'
    with pytest.raises(ValueError, match='audio_bytes must be non-empty'):
        aai.upload(audio_bytes=b'')


def test_submit_transcript_options() -> None:
    aai, transport = _aai({'id': 't1'}, {'id': 't2'})
    aai.submit_transcript(
        audio_url='https://cdn.example.test/a.mp3',
        speaker_labels=True,
        sentiment_analysis=True,
        entity_detection=True,
        summarization=True,
        iab_categories=True,
        language_code='es',
        webhook_url='https://hooks.example.test/aai',
    )
    aai.submit_transcript(audio_url='https://cdn.example.test/a.mp3')
    full, bare = transport.requests
    assert (full.method, full.url) == ('POST', f'{BASE}/v2/transcript')
    assert full.json_body == {
        'audio_url': 'https://cdn.example.test/a.mp3',
        'speaker_labels': True,
        'sentiment_analysis': True,
        'entity_detection': True,
        'summarization': True,
        'iab_categories': True,
        'language_code': 'es',
        'webhook_url': 'https://hooks.example.test/aai',
    }
    assert bare.json_body == {
        'audio_url': 'https://cdn.example.test/a.mp3',
        'speaker_labels': False,
        'sentiment_analysis': False,
        'entity_detection': False,
        'summarization': False,
        'iab_categories': False,
    }
    with pytest.raises(ValueError, match='audio_url must be a non-empty string'):
        aai.submit_transcript(audio_url='')


# MARK: - Transcripts


_IDS: list[tuple[Any, str]] = [
    ('t1', 't1'),
    ({'transcript_id': 't2'}, 't2'),
    ({'id': 't3'}, 't3'),
    ({'transcript_id': '', 'id': 't4'}, 't4'),
    ({'transcripts': [{'id': 't5'}, {'id': 'other'}]}, 't5'),
    ([{'x': 1}, 't6'], 't6'),
    (({'id': 't7'},), 't7'),
]


@pytest.mark.parametrize(('candidate', 'expected'), _IDS)
def test_transcript_id_resolution(candidate: Any, expected: str) -> None:
    aai, transport = _aai({}, {})
    aai.get_transcript(candidate)
    aai.delete_transcript(candidate)
    get, delete = transport.requests
    assert get.url == f'{BASE}/v2/transcript/{expected}'
    assert (delete.method, delete.url) == ('DELETE', f'{BASE}/v2/transcript/{expected}')


_BAD_IDS: list[tuple[Any, str]] = [
    ('', 'transcript_id must be a non-empty string'),
    ({}, 'could not resolve id from dict'),
    ({'id': 5}, 'could not resolve id from dict'),
    ({'transcripts': []}, 'could not resolve id from dict'),
    ([], 'identifier must be a non-empty string, dict, or list'),
    ([{}, 5], 'identifier must be a non-empty string, dict, or list'),
    (None, 'identifier must be a non-empty string, dict, or list'),
    (7, 'identifier must be a non-empty string, dict, or list'),
]


@pytest.mark.parametrize(('candidate', 'message'), _BAD_IDS)
def test_transcript_id_failures_make_no_request(candidate: Any, message: str) -> None:
    aai, transport = _aai()
    with pytest.raises(ValueError, match=message):
        aai.get_transcript(candidate)
    with pytest.raises(ValueError, match=message):
        aai.delete_transcript(candidate)
    assert transport.requests == []


def test_list_transcripts_summaries() -> None:
    aai, transport = _aai(
        {
            'transcripts': [
                {
                    'id': 't1',
                    'status': 'completed',
                    'audio_url': 'u',
                    'created': 'c',
                    'completed': 'd',
                },
                'junk',
                {'id': 't3'},
                {'id': 't4'},
            ],
            'page_details': {'limit': 2},
        },
        {'transcripts': 'bad'},
        'oops',
    )
    result = aai.list_transcripts(max_results=3, include_ids=True)
    assert transport.requests[0].params == {'limit': 3}
    assert result['page_details'] == {'limit': 2}
    assert result['transcripts'][0] == {
        'transcript_ref': 'transcript_1',
        'status': 'completed',
        'audio_url': 'u',
        'created': 'c',
        'completed': 'd',
        'transcript_id': 't1',
    }
    assert [t['transcript_ref'] for t in result['transcripts']] == [
        'transcript_1',
        'transcript_3',
    ]
    assert aai.list_transcripts() == {'transcripts': [], 'page_details': {}}
    assert transport.requests[1].params == {'limit': 10}
    assert aai.list_transcripts() == {'transcripts': [], 'page_details': {}}
    with pytest.raises(ValueError, match='max_results must be positive'):
        aai.list_transcripts(max_results=0)


def test_transcript_summaries_hide_ids_by_default() -> None:
    aai, _ = _aai({'transcripts': [{'id': 't1'}]})
    assert 'transcript_id' not in aai.list_transcripts()['transcripts'][0]


# MARK: - LLM gateway task


def test_lemur_task_builds_a_gateway_prompt_from_transcript_text() -> None:
    aai, transport = _aai(
        {'text': 'Hello from call one'},
        {'text': 'Second call'},
        {'id': 'req-1', 'choices': [{'message': {'content': 'Summary here'}}]},
    )
    result = aai.lemur_task(
        transcript_ids=['t1', {'id': 't2'}],
        prompt='Summarise',
        final_model='claude-haiku-4-5',
        max_output_size=500,
        temperature=0.2,
    )
    assert result == {'response': 'Summary here', 'request_id': 'req-1'}
    first, second, gateway = transport.requests
    assert first.url == f'{BASE}/v2/transcript/t1'
    assert second.url == f'{BASE}/v2/transcript/t2'
    assert (gateway.method, gateway.url) == ('POST', GATEWAY)
    assert gateway.headers['Authorization'] == 'aai-fake'
    assert gateway.json_body == {
        'model': 'claude-haiku-4-5',
        'messages': [
            {
                'role': 'user',
                'content': (
                    'Summarise\n\n---\n\n'
                    'Transcript t1:\nHello from call one\n\nTranscript t2:\nSecond call'
                ),
            }
        ],
        'max_tokens': 500,
        'temperature': 0.2,
    }


def test_lemur_task_defaults_and_odd_responses() -> None:
    aai, transport = _aai(
        {'text': 'x'},
        {'choices': []},
        {'text': 'y'},
        {'id': 'req-2', 'choices': ['junk']},
        {'text': 'z'},
        {'choices': [{'message': 'bad'}]},
        {'text': 'w'},
        {'choices': [{'message': {'content': None}}]},
        'not-a-dict',
        'oops',
    )
    assert aai.lemur_task(transcript_ids=['t1'], prompt='P') == {'response': '', 'request_id': ''}
    assert transport.requests[1].json_body['model'] == 'claude-sonnet-4-6'
    assert 'max_tokens' not in transport.requests[1].json_body
    assert 'temperature' not in transport.requests[1].json_body
    assert aai.lemur_task(transcript_ids=['t1'], prompt='P') == {
        'response': '',
        'request_id': 'req-2',
    }
    assert aai.lemur_task(transcript_ids=['t1'], prompt='P')['response'] == ''
    assert aai.lemur_task(transcript_ids=['t1'], prompt='P')['response'] == ''


def test_lemur_task_tolerates_non_dict_transcripts_and_responses() -> None:
    aai, transport = _aai([1, 2], 'oops')
    result = aai.lemur_task(transcript_ids=['t1'], prompt='P')
    assert result == {'response': '', 'request_id': ''}
    assert transport.requests[1].json_body['messages'][0]['content'].endswith('Transcript t1:\n')


def test_lemur_task_validation() -> None:
    aai, transport = _aai()
    with pytest.raises(ValueError, match='transcript_ids and prompt must be non-empty'):
        aai.lemur_task(transcript_ids=[], prompt='P')
    with pytest.raises(ValueError, match='transcript_ids and prompt must be non-empty'):
        aai.lemur_task(transcript_ids=['t1'], prompt='')
    with pytest.raises(ValueError, match='final_model must be a non-empty model id'):
        aai.lemur_task(transcript_ids=['t1'], prompt='P', final_model='')
    assert transport.requests == []
