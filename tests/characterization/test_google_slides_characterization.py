# pyright: strict
"""Characterization tests for the Google Slides connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.google_slides import GoogleSlidesToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://slides.googleapis.com/v1/presentations'


def _slides(*bodies: Any) -> tuple[GoogleSlidesToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return GoogleSlidesToolSet(token='slides-token', transport=transport), transport


def test_bearer_auth_and_custom_base_url() -> None:
    slides, transport = _slides({'presentationId': 'p1'})
    slides.get_presentation('p1')
    assert transport.requests[0].url == f'{BASE}/p1'
    assert transport.requests[0].headers['Authorization'] == 'Bearer slides-token'
    assert slides.client.auth is not None
    custom = MockTransport()
    custom.enqueue(json_response({}))
    GoogleSlidesToolSet(
        token='t', base_url='https://slides.test/', transport=custom
    ).get_presentation('p1')
    assert custom.requests[0].url == 'https://slides.test/v1/presentations/p1'


_IDS: list[tuple[Any, str]] = [
    ('p1', 'p1'),
    ({'presentation_id': 'a'}, 'a'),
    ({'presentationId': 'b'}, 'b'),
    ({'file_id': 'c'}, 'c'),
    ({'id': 'd'}, 'd'),
    ({'presentation_id': '', 'id': 'e'}, 'e'),
]


@pytest.mark.parametrize(('candidate', 'expected'), _IDS)
def test_presentation_id_resolution(candidate: Any, expected: str) -> None:
    slides, transport = _slides({})
    slides.get_presentation(candidate)
    assert transport.requests[0].url == f'{BASE}/{expected}'


_BAD_IDS: list[tuple[Any, str]] = [
    ('', 'presentation_id must be a non-empty string'),
    ({}, 'dict candidate has no presentation id'),
    ({'id': 5}, 'dict candidate has no presentation id'),
    ([], 'string or a presentation dict'),
    (None, 'string or a presentation dict'),
    (7, 'string or a presentation dict'),
]


@pytest.mark.parametrize(('candidate', 'message'), _BAD_IDS)
def test_presentation_id_failures_make_no_request(candidate: Any, message: str) -> None:
    slides, transport = _slides()
    with pytest.raises(ValueError, match=message):
        slides.get_presentation(candidate)
    assert transport.requests == []


# MARK: - Pages


def test_get_page_and_thumbnail() -> None:
    slides, transport = _slides({}, {}, {}, {})
    slides.get_page('p1', 'slide-1')
    slides.get_page_thumbnail('p1', 'slide-1', thumbnail_size='LARGE', mime_type='PNG')
    slides.get_page_thumbnail('p1', 'slide-1')
    slides.get_page_thumbnail('p1', 'slide-1', mime_type='PNG')
    page, thumb, thumb_bare, thumb_png = transport.requests
    assert page.url == f'{BASE}/p1/pages/slide-1'
    assert thumb.url == f'{BASE}/p1/pages/slide-1/thumbnail'
    assert thumb.params == {
        'thumbnailProperties.thumbnailSize': 'LARGE',
        'thumbnailProperties.mimeType': 'PNG',
    }
    assert thumb_bare.params == {}
    assert thumb_png.params == {'thumbnailProperties.mimeType': 'PNG'}
    with pytest.raises(ValueError, match='page_object_id must be non-empty'):
        slides.get_page('p1', '')
    with pytest.raises(ValueError, match='page_object_id must be non-empty'):
        slides.get_page_thumbnail('p1', '')
    with pytest.raises(ValueError, match="mime_type must be 'PNG'"):
        slides.get_page_thumbnail('p1', 'slide-1', mime_type='JPEG')


# MARK: - Presentations and edits


def test_create_presentation_and_batch_update() -> None:
    slides, transport = _slides({'presentationId': 'new'}, {'replies': []})
    slides.create_presentation('Quarterly review')
    requests: list[dict[str, Any]] = [{'deleteObject': {'objectId': 'x'}}]
    slides.batch_update({'id': 'p1'}, requests)
    create, batch = transport.requests
    assert (create.method, create.url, create.json_body) == (
        'POST',
        BASE,
        {'title': 'Quarterly review'},
    )
    assert (batch.method, batch.url, batch.json_body) == (
        'POST',
        f'{BASE}/p1:batchUpdate',
        {'requests': requests},
    )
    with pytest.raises(ValueError, match='title must be a non-empty string'):
        slides.create_presentation('')
    with pytest.raises(ValueError, match='requests must be non-empty'):
        slides.batch_update('p1', [])


def test_create_slide_options() -> None:
    slides, transport = _slides({}, {})
    slides.create_slide('p1', insertion_index=2, layout='TITLE_AND_BODY', object_id='slide-9')
    slides.create_slide('p1')
    full, bare = transport.requests
    assert full.url == f'{BASE}/p1:batchUpdate'
    assert full.json_body == {
        'requests': [
            {
                'createSlide': {
                    'insertionIndex': 2,
                    'slideLayoutReference': {'predefinedLayout': 'TITLE_AND_BODY'},
                    'objectId': 'slide-9',
                }
            }
        ]
    }
    assert bare.json_body == {'requests': [{'createSlide': {}}]}


def test_text_and_object_edits() -> None:
    slides, transport = _slides({}, {}, {}, {}, {})
    slides.insert_text('p1', object_id='box-1', text='Hello', insertion_index=3)
    slides.insert_text('p1', object_id='box-1', text='Hi')
    slides.replace_all_text('p1', find='{{name}}', replace='Ann', match_case=True)
    slides.replace_all_text('p1', find='{{name}}', replace='')
    slides.delete_object('p1', 'box-1')
    insert, insert_default, replace, replace_default, delete = transport.requests
    assert insert.json_body == {
        'requests': [{'insertText': {'objectId': 'box-1', 'text': 'Hello', 'insertionIndex': 3}}]
    }
    assert insert_default.json_body['requests'][0]['insertText']['insertionIndex'] == 0
    assert replace.json_body == {
        'requests': [
            {
                'replaceAllText': {
                    'containsText': {'text': '{{name}}', 'matchCase': True},
                    'replaceText': 'Ann',
                }
            }
        ]
    }
    assert replace_default.json_body['requests'][0]['replaceAllText'] == {
        'containsText': {'text': '{{name}}', 'matchCase': False},
        'replaceText': '',
    }
    assert delete.json_body == {'requests': [{'deleteObject': {'objectId': 'box-1'}}]}
    with pytest.raises(ValueError, match='object_id and text must be non-empty'):
        slides.insert_text('p1', object_id='', text='x')
    with pytest.raises(ValueError, match='object_id and text must be non-empty'):
        slides.insert_text('p1', object_id='o', text='')
    with pytest.raises(ValueError, match='find must be a non-empty string'):
        slides.replace_all_text('p1', find='', replace='x')
    with pytest.raises(ValueError, match='object_id must be a non-empty string'):
        slides.delete_object('p1', '')
