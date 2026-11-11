# pyright: strict, reportPrivateUsage=false
"""Characterization of the ElevenLabs tools: multipart framing, voice and model summaries."""

from __future__ import annotations

import re
from typing import Any

import pytest

from maivn_tools.connectors.elevenlabs import ElevenLabsToolSet
from maivn_tools.connectors.elevenlabs.connector import _encode_multipart
from maivn_tools.runtime.http import HttpResponse
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://api.elevenlabs.io'


def _el() -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return ElevenLabsToolSet(api_key='xi-fake', transport=transport), transport


# MARK: - Helpers and construction


def test_multipart_framing() -> None:
    body, content_type = _encode_multipart(
        {'model_id': 'm', 'diarize': 'false'}, 'file', 'audio', b'\x00\x01RAW', 'audio/mpeg'
    )
    match = re.fullmatch(
        r'multipart/form-data; boundary=(----maivnboundary[0-9a-f]{32})', content_type
    )
    assert match is not None
    boundary = match.group(1).encode()
    parts = body.split(b'--' + boundary)
    assert parts[0] == b''
    assert parts[-1] == b'--\r\n'
    assert parts[1] == b'\r\nContent-Disposition: form-data; name="model_id"\r\n\r\nm\r\n'
    assert parts[2] == b'\r\nContent-Disposition: form-data; name="diarize"\r\n\r\nfalse\r\n'
    assert parts[3] == (
        b'\r\nContent-Disposition: form-data; name="file"; filename="audio"\r\n'
        b'Content-Type: audio/mpeg\r\n\r\n\x00\x01RAW\r\n'
    )
    other_body, other_type = _encode_multipart({}, 'file', 'audio', b'x', 'audio/mpeg')
    assert other_type != content_type
    assert other_body.count(b'--maivnboundary') >= 1


def test_constructor_header_auth_and_base_url() -> None:
    with pytest.raises(ValueError, match='api_key is required'):
        ElevenLabsToolSet(api_key='')
    el, transport = _el()
    transport.enqueue(json_response({'subscription': {}}))
    el.get_user()
    assert transport.requests[0].url == f'{BASE}/v1/user'
    assert transport.requests[0].headers['xi-api-key'] == 'xi-fake'
    custom_transport = MockTransport()
    custom_transport.enqueue(json_response({}))
    ElevenLabsToolSet(
        api_key='k', base_url='https://el.example.test/', transport=custom_transport
    ).get_user()
    assert custom_transport.requests[0].url == 'https://el.example.test/v1/user'
    assert el.client is el.client


# MARK: - Speech


def test_text_to_speech_requests() -> None:
    el, transport = _el()
    audio = HttpResponse(status=200, headers={}, body=b'AUDIO', url='https://example.test/')
    transport.enqueue(audio)
    transport.enqueue(audio)
    plain = el.text_to_speech(voice_id='v1', text='hello')
    tuned = el.text_to_speech(
        voice_id='v1',
        text='hello',
        model_id='eleven_turbo',
        output_format='mp3_22050_32',
        voice_settings={'stability': 0.5},
    )
    first, second = transport.requests
    assert (first.method, first.url) == ('POST', f'{BASE}/v1/text-to-speech/v1')
    assert first.params == {'output_format': 'mp3_44100_128'}
    assert first.json_body == {'text': 'hello', 'model_id': 'eleven_multilingual_v2'}
    assert second.params == {'output_format': 'mp3_22050_32'}
    assert second.json_body == {
        'text': 'hello',
        'model_id': 'eleven_turbo',
        'voice_settings': {'stability': 0.5},
    }
    assert plain == {'status': 200, 'body': b'AUDIO'}
    assert tuned['status'] == 200
    for kwargs in ({'voice_id': '', 'text': 'x'}, {'voice_id': 'v1', 'text': ''}):
        with pytest.raises(ValueError, match='voice_id and text must be non-empty'):
            el.text_to_speech(**kwargs)
    assert len(transport.requests) == 2


def test_speech_to_text_multipart_request() -> None:
    el, transport = _el()
    transport.enqueue(json_response({'text': 'hi'}))
    transport.enqueue(json_response({'text': 'hi'}))
    result = el.speech_to_text(audio_bytes=b'AUDIO')
    el.speech_to_text(audio_bytes=b'AUDIO', model_id='scribe_x', diarize=True, language_code='en')
    plain, full = transport.requests
    assert result == {'text': 'hi'}
    assert plain.url == f'{BASE}/v1/speech-to-text'
    content_type = plain.headers['Content-Type']
    assert content_type.startswith('multipart/form-data; boundary=----maivnboundary')
    assert plain.data is not None
    assert b'name="model_id"\r\n\r\nscribe_v2\r\n' in plain.data
    assert b'name="diarize"\r\n\r\nfalse\r\n' in plain.data
    assert b'name="language_code"' not in plain.data
    assert (
        b'filename="audio"\r\nContent-Type: application/octet-stream\r\n\r\nAUDIO\r\n' in plain.data
    )
    assert full.data is not None
    assert b'name="model_id"\r\n\r\nscribe_x\r\n' in full.data
    assert b'name="diarize"\r\n\r\ntrue\r\n' in full.data
    assert b'name="language_code"\r\n\r\nen\r\n' in full.data
    with pytest.raises(ValueError, match='audio_bytes must be non-empty'):
        el.speech_to_text(audio_bytes=b'')


# MARK: - Voices and models


def test_voice_listing_summaries() -> None:
    el, transport = _el()
    voices: list[Any] = [
        {
            'voice_id': 'v1',
            'name': 'Rachel',
            'category': 'premade',
            'labels': {'accent': 'us'},
            'description': 'calm',
        },
        'junk',
        {'voice_id': 'v3'},
        {'voice_id': 'v4'},
    ]
    body = {'voices': voices}
    for _ in range(3):
        transport.enqueue(json_response(body))
    transport.enqueue(json_response({'voices': 'bad'}))
    transport.enqueue(json_response(['not', 'a', 'dict']))
    full = el.list_voices(max_results=3, include_ids=True)
    plain = el.list_voices()
    single = el.list_voices(max_results=1)
    odd_voices = el.list_voices()
    odd_payload = el.list_voices()
    assert transport.requests[0].url == f'{BASE}/v1/voices'
    assert full['total'] == 4
    assert full['voices'][0] == {
        'voice_ref': 'voice_1',
        'name': 'Rachel',
        'voice_id': 'v1',
        'category': 'premade',
        'labels': {'accent': 'us'},
        'description': 'calm',
        'id': 'v1',
    }
    assert [v['voice_ref'] for v in full['voices']] == ['voice_1', 'voice_3']
    assert full['voices'][1]['labels'] == {}
    assert len(plain['voices']) == 3
    assert 'id' not in plain['voices'][0]
    assert [v['voice_ref'] for v in single['voices']] == ['voice_1']
    assert odd_voices == {'voices': [], 'total': 0}
    assert odd_payload == {'voices': [], 'total': 0}
    with pytest.raises(ValueError, match='max_results must be positive'):
        el.list_voices(max_results=0)


def test_voice_lookup() -> None:
    el, transport = _el()
    transport.enqueue(json_response({'voice_id': 'v1'}))
    el.get_voice('v1')
    assert transport.requests[0].url == f'{BASE}/v1/voices/v1'
    with pytest.raises(ValueError, match='voice_id must be a non-empty string'):
        el.get_voice('')


def test_model_listing_summaries() -> None:
    el, transport = _el()
    models: list[Any] = [
        {
            'model_id': 'eleven_v2',
            'name': 'Multilingual v2',
            'languages': [{'language_id': 'en'}, 'junk', {'name': 'x'}],
            'can_do_text_to_speech': True,
            'can_use_style': False,
        },
        'junk',
        {'model_id': 'eleven_v3', 'languages': 'bad'},
        {'model_id': 'eleven_v4'},
    ]
    for _ in range(3):
        transport.enqueue(json_response(models))
    transport.enqueue(json_response({'models': []}))
    full = el.list_models(max_results=3, include_ids=True)
    plain = el.list_models()
    single = el.list_models(max_results=1)
    odd = el.list_models()
    assert transport.requests[0].url == f'{BASE}/v1/models'
    assert full['total'] == 4
    assert full['models'][0] == {
        'model_ref': 'model_1',
        'model_name': 'eleven_v2',
        'name': 'Multilingual v2',
        'languages': ['en', ''],
        'can_do_text_to_speech': True,
        'can_use_style': False,
        'model_id': 'eleven_v2',
    }
    second = full['models'][1]
    assert (second['model_ref'], second['languages'], second['name']) == ('model_3', [], '')
    assert second['can_do_text_to_speech'] is None
    assert len(plain['models']) == 3
    assert 'model_id' not in plain['models'][0]
    assert [m['model_ref'] for m in single['models']] == ['model_1']
    assert odd == {'models': [], 'total': 0}
    with pytest.raises(ValueError, match='max_results must be positive'):
        el.list_models(max_results=0)
