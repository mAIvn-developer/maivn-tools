# pyright: strict
"""Characterization of the Microsoft Word (Graph) tools."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.ms_word import MicrosoftWordToolSet
from maivn_tools.runtime.http import HttpResponse
from maivn_tools.testing import MockTransport, json_response

GRAPH = 'https://graph.microsoft.com/v1.0'
DOCX = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'


def _bytes_response(body: bytes, status: int = 200) -> HttpResponse:
    return HttpResponse(status=status, headers={}, body=body, url='https://example.test/')


def _word(drive_id: str | None = None) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return MicrosoftWordToolSet(token='at-fake', drive_id=drive_id, transport=transport), transport


# MARK: - Word


def test_word_drive_roots_and_item_ids() -> None:
    word, transport = _word()
    shared, shared_transport = _word('b!drive1')
    for _ in range(4):
        transport.enqueue(json_response({'id': 'i'}))
    shared_transport.enqueue(json_response({'id': 'i'}))
    word.get_metadata('item-1')
    word.get_metadata({'item_id': 'item-2', 'id': 'ignored'})
    word.get_metadata({'file_id': 'item-3'})
    word.get_metadata({'id': 'item-4'})
    shared.get_metadata('item-5')
    assert [r.url.removeprefix(GRAPH) for r in transport.requests] == [
        '/me/drive/items/item-1',
        '/me/drive/items/item-2',
        '/me/drive/items/item-3',
        '/me/drive/items/item-4',
    ]
    assert shared_transport.requests[0].url == f'{GRAPH}/drives/b!drive1/items/item-5'
    assert transport.requests[0].headers['Authorization'] == 'Bearer at-fake'
    assert word.client is word.client
    with pytest.raises(ValueError, match='item_id must be a non-empty string'):
        word.get_metadata('')
    with pytest.raises(ValueError, match='no Word/Graph item id'):
        word.get_metadata({'name': 'x'})
    with pytest.raises(ValueError, match='item_id must be a string or an item dict'):
        word.get_metadata(5)


def test_word_download_convert_and_upload() -> None:
    word, transport = _word()
    transport.enqueue(_bytes_response(b'PK\x03\x04docx'))
    for _ in range(3):
        transport.enqueue(_bytes_response(b'converted'))
    transport.enqueue(json_response({'id': 'i'}))
    transport.enqueue(json_response({'id': 'new'}))
    downloaded = word.download_content('item-1')
    pdf = word.convert_to('item-1')
    html = word.convert_to('item-1', format='html')
    jpg = word.convert_to('item-1', format='jpg', width=100, height=200)
    word.replace_content('item-1', content_bytes=b'bytes')
    word.upload_new(path='Documents/new.docx', content_bytes=b'bytes')
    assert downloaded == {'item_id': 'item-1', 'status': 200, 'body': b'PK\x03\x04docx'}
    assert pdf['format'] == 'pdf'
    assert pdf['body'] == b'converted'
    assert html['format'] == 'html'
    requests = transport.requests
    assert requests[0].url == f'{GRAPH}/me/drive/items/item-1/content'
    assert requests[1].params == {'format': 'pdf'}
    assert requests[2].params == {'format': 'html'}
    assert requests[3].params == {'format': 'jpg', 'width': 100, 'height': 200}
    assert jpg['status'] == 200
    assert (requests[4].method, requests[4].data) == ('PUT', b'bytes')
    assert requests[4].headers['Content-Type'] == DOCX
    assert requests[5].url == f'{GRAPH}/me/drive/root:/Documents/new.docx:/content'
    assert requests[5].headers['Content-Type'] == DOCX
    with pytest.raises(ValueError, match='format must be pdf/html/jpg'):
        word.convert_to('item-1', format='docx')
    with pytest.raises(ValueError, match='width and height are required when format=jpg'):
        word.convert_to('item-1', format='jpg', width=100)
    with pytest.raises(ValueError, match='width and height are required when format=jpg'):
        word.convert_to('item-1', format='jpg', height=100)
    with pytest.raises(ValueError, match='content_bytes must be non-empty'):
        word.replace_content('item-1', content_bytes=b'')
    with pytest.raises(ValueError, match='path must be a non-empty string'):
        word.upload_new(path='', content_bytes=b'x')
    with pytest.raises(ValueError, match='content_bytes must be non-empty'):
        word.upload_new(path='a.docx', content_bytes=b'')
