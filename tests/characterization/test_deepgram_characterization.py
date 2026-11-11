# pyright: strict
"""Characterization tests for the Deepgram connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.deepgram import DeepgramToolSet
from maivn_tools.runtime.http import HttpResponse
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://api.deepgram.com/v1'


def _dg(*bodies: Any) -> tuple[DeepgramToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(body if isinstance(body, HttpResponse) else json_response(body))
    return DeepgramToolSet(api_key='dg-fake', transport=transport), transport


def test_constructor_auth_and_validation() -> None:
    dg, transport = _dg({'projects': []})
    dg.list_projects()
    assert transport.requests[0].url == f'{BASE}/projects'
    assert transport.requests[0].headers['Authorization'] == 'Token dg-fake'
    assert dg.client.auth is not None
    with pytest.raises(ValueError, match='api_key is required'):
        DeepgramToolSet(api_key='')
    custom = MockTransport()
    custom.enqueue(json_response({'projects': []}))
    DeepgramToolSet(api_key='k', base_url='https://dg.test/', transport=custom).list_projects()
    assert custom.requests[0].url == 'https://dg.test/v1/projects'


def test_transcribe_url() -> None:
    dg, transport = _dg({'results': {}}, {'results': {}})
    dg.transcribe_url(
        audio_url='https://cdn.example.test/a.wav',
        model='nova-3',
        language='es',
        smart_format=False,
        diarize=True,
        punctuate=False,
    )
    dg.transcribe_url(audio_url='https://cdn.example.test/a.wav')
    full, bare = transport.requests
    assert (full.method, full.url) == ('POST', f'{BASE}/listen')
    assert full.params == {
        'model': 'nova-3',
        'smart_format': 'false',
        'diarize': 'true',
        'punctuate': 'false',
        'language': 'es',
    }
    assert full.json_body == {'url': 'https://cdn.example.test/a.wav'}
    assert bare.params == {
        'model': 'nova-2',
        'smart_format': 'true',
        'diarize': 'false',
        'punctuate': 'true',
    }
    with pytest.raises(ValueError, match='audio_url must be a non-empty string'):
        dg.transcribe_url(audio_url='')


def test_transcribe_bytes() -> None:
    dg, transport = _dg({'results': {}}, {'results': {}})
    dg.transcribe_bytes(
        audio_bytes=b'RIFF',
        mime_type='audio/wav',
        model='nova-3',
        language='fr',
        smart_format=False,
    )
    dg.transcribe_bytes(audio_bytes=b'ID3', mime_type='audio/mpeg')
    full, bare = transport.requests
    assert (full.method, full.url, full.data) == ('POST', f'{BASE}/listen', b'RIFF')
    assert full.headers['Content-Type'] == 'audio/wav'
    assert full.params == {'model': 'nova-3', 'smart_format': 'false', 'language': 'fr'}
    assert bare.params == {'model': 'nova-2', 'smart_format': 'true'}
    assert bare.headers['Content-Type'] == 'audio/mpeg'
    with pytest.raises(ValueError, match='audio_bytes and mime_type must be non-empty'):
        dg.transcribe_bytes(audio_bytes=b'', mime_type='audio/wav')
    with pytest.raises(ValueError, match='audio_bytes and mime_type must be non-empty'):
        dg.transcribe_bytes(audio_bytes=b'x', mime_type='')


def test_speak_returns_status_and_raw_audio() -> None:
    dg, transport = _dg(
        HttpResponse(status=200, headers={}, body=b'ID3audio', url='u'),
        HttpResponse(status=200, headers={}, body=b'wav', url='u'),
    )
    assert dg.speak(text='Hello') == {'status': 200, 'body': b'ID3audio'}
    dg.speak(text='Hello', model='aura-2-thalia-en', encoding='linear16')
    default, custom = transport.requests
    assert (default.method, default.url) == ('POST', f'{BASE}/speak')
    assert default.params == {'model': 'aura-asteria-en', 'encoding': 'mp3'}
    assert default.json_body == {'text': 'Hello'}
    assert custom.params == {'model': 'aura-2-thalia-en', 'encoding': 'linear16'}
    with pytest.raises(ValueError, match='text must be a non-empty string'):
        dg.speak(text='')


def test_list_projects_summaries() -> None:
    dg, transport = _dg(
        {
            'projects': [
                {'project_id': 'p1', 'name': 'Prod', 'company': 'Acme'},
                'junk',
                {'project_id': 'p3'},
                {'project_id': 'p4'},
            ]
        },
        {'projects': 'bad'},
        'oops',
    )
    result = dg.list_projects(max_results=3, include_ids=True)
    assert result['total'] == 4
    assert result['projects'] == [
        {'project_ref': 'project_1', 'name': 'Prod', 'company': 'Acme', 'project_id': 'p1'},
        {'project_ref': 'project_3', 'name': '', 'company': '', 'project_id': 'p3'},
    ]
    assert dg.list_projects() == {'projects': [], 'total': 0}
    assert dg.list_projects() == {'projects': [], 'total': 0}
    assert len(transport.requests) == 3
    with pytest.raises(ValueError, match='max_results must be positive'):
        dg.list_projects(max_results=0)


def test_project_summaries_hide_ids_by_default() -> None:
    dg, _ = _dg({'projects': [{'project_id': 'p1', 'name': 'Prod'}]})
    assert 'project_id' not in dg.list_projects()['projects'][0]
