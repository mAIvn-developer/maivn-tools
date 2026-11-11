# pyright: strict
"""Characterization of the Microsoft PowerPoint (Graph) tools."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.ms_powerpoint import MicrosoftPowerPointToolSet
from maivn_tools.runtime.http import HttpResponse
from maivn_tools.testing import MockTransport, json_response

GRAPH = 'https://graph.microsoft.com/v1.0'
PPTX = 'application/vnd.openxmlformats-officedocument.presentationml.presentation'


def _bytes_response(body: bytes, status: int = 200) -> HttpResponse:
    return HttpResponse(status=status, headers={}, body=body, url='https://example.test/')


def _ppt(drive_id: str | None = None) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return MicrosoftPowerPointToolSet(
        token='at-fake', drive_id=drive_id, transport=transport
    ), transport


# MARK: - PowerPoint


def test_powerpoint_ids_and_roots() -> None:
    ppt, transport = _ppt()
    shared, shared_transport = _ppt('b!drive1')
    for _ in range(5):
        transport.enqueue(json_response({'id': 'i'}))
    shared_transport.enqueue(json_response({'value': []}))
    ppt.get_metadata('deck-1')
    ppt.get_metadata({'item_id': 'deck-2', 'presentation_id': 'ignored'})
    ppt.get_metadata({'file_id': 'deck-3'})
    ppt.get_metadata({'presentation_id': 'deck-4'})
    ppt.get_metadata({'id': 'deck-5'})
    shared.list_thumbnails('deck-6')
    assert [r.url.rsplit('/', 1)[1] for r in transport.requests] == [
        'deck-1',
        'deck-2',
        'deck-3',
        'deck-4',
        'deck-5',
    ]
    assert shared_transport.requests[0].url == f'{GRAPH}/drives/b!drive1/items/deck-6/thumbnails'
    assert ppt.client is ppt.client
    with pytest.raises(ValueError, match='item_id must be a non-empty string'):
        ppt.get_metadata('')
    with pytest.raises(ValueError, match='no PowerPoint/Graph item id'):
        ppt.get_metadata({})
    with pytest.raises(ValueError, match='item_id must be a string or an item dict'):
        ppt.get_metadata(None)


def test_powerpoint_download_convert_and_upload() -> None:
    ppt, transport = _ppt()
    transport.enqueue(_bytes_response(b'pptx'))
    transport.enqueue(_bytes_response(b'pdf'))
    transport.enqueue(_bytes_response(b'jpg'))
    transport.enqueue(json_response({'id': 'i'}))
    transport.enqueue(json_response({'id': 'new'}))
    assert ppt.download_content('deck-1') == {'item_id': 'deck-1', 'status': 200, 'body': b'pptx'}
    pdf = ppt.convert_to('deck-1')
    jpg = ppt.convert_to('deck-1', format='jpg', width=640, height=480)
    ppt.replace_content('deck-1', content_bytes=b'bytes')
    ppt.upload_new(path='Decks/new.pptx', content_bytes=b'bytes')
    requests = transport.requests
    assert pdf == {'item_id': 'deck-1', 'format': 'pdf', 'status': 200, 'body': b'pdf'}
    assert jpg['format'] == 'jpg'
    assert requests[1].params == {'format': 'pdf'}
    assert requests[2].params == {'format': 'jpg', 'width': 640, 'height': 480}
    assert requests[3].headers['Content-Type'] == PPTX
    assert (requests[3].method, requests[3].data) == ('PUT', b'bytes')
    assert requests[4].url == f'{GRAPH}/me/drive/root:/Decks/new.pptx:/content'
    with pytest.raises(ValueError, match="format must be 'pdf' or 'jpg'"):
        ppt.convert_to('deck-1', format='html')
    with pytest.raises(ValueError, match="width and height are required when format is 'jpg'"):
        ppt.convert_to('deck-1', format='jpg', width=1)
    with pytest.raises(ValueError, match="width and height are required when format is 'jpg'"):
        ppt.convert_to('deck-1', format='jpg', height=1)
    with pytest.raises(ValueError, match='content_bytes must be non-empty'):
        ppt.replace_content('deck-1', content_bytes=b'')
    with pytest.raises(ValueError, match='path must be a non-empty string'):
        ppt.upload_new(path='', content_bytes=b'x')
    with pytest.raises(ValueError, match='content_bytes must be non-empty'):
        ppt.upload_new(path='a.pptx', content_bytes=b'')
