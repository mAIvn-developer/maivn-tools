# pyright: strict
"""Characterization tests for the Stability AI connector (multipart request bodies)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

import maivn_tools.connectors.stability.connector as stability_module
from maivn_tools.connectors.stability import StabilityToolSet
from maivn_tools.runtime.http import HttpResponse
from maivn_tools.testing import MockTransport, json_response

_BASE = 'https://stability.example.test'
_BOUNDARY = '----maivnboundaryfeedface'


@pytest.fixture(autouse=True)
def frozen_boundary(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        stability_module, 'uuid', SimpleNamespace(uuid4=lambda: SimpleNamespace(hex='feedface'))
    )


def _st(*bodies: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return StabilityToolSet(
        api_key='stab-secret', base_url=_BASE + '/', transport=transport
    ), transport


def _image_response(data: bytes, status: int = 200) -> HttpResponse:
    return HttpResponse(status=status, headers={'Content-Type': 'image/png'}, body=data, url=_BASE)


def test_constructor_and_account_reads() -> None:
    with pytest.raises(ValueError, match='api_key is required'):
        StabilityToolSet(api_key='')
    tool, transport = _st({'id': 'acc'}, {'credits': 12.5})
    assert tool.get_account() == {'id': 'acc'}
    assert tool.get_balance() == {'credits': 12.5}
    assert [r.url for r in transport.requests] == [
        f'{_BASE}/v1/user/account',
        f'{_BASE}/v1/user/balance',
    ]
    assert transport.requests[0].headers['Authorization'] == 'Bearer stab-secret'
    assert tool.client is tool.client
    default = MockTransport()
    default.enqueue(json_response({}))
    StabilityToolSet(api_key='k', transport=default).get_account()
    assert default.requests[0].url == 'https://api.stability.ai/v1/user/account'


def test_generate_image_multipart_body_is_exact() -> None:
    transport = MockTransport()
    transport.enqueue(_image_response(b'\x89PNG-bytes'))
    tool = StabilityToolSet(api_key='k', base_url=_BASE, transport=transport)
    result = tool.generate_image(prompt='a red fox')
    assert result == {'status': 200, 'body': b'\x89PNG-bytes'}
    request = transport.requests[0]
    assert (request.method, request.url) == ('POST', f'{_BASE}/v2beta/stable-image/generate/core')
    assert request.headers['Content-Type'] == f'multipart/form-data; boundary={_BOUNDARY}'
    assert request.headers['Accept'] == 'image/*'
    assert (
        request.data
        == (
            f'--{_BOUNDARY}\r\n'
            'Content-Disposition: form-data; name="prompt"\r\n'
            '\r\n'
            'a red fox\r\n'
            f'--{_BOUNDARY}\r\n'
            'Content-Disposition: form-data; name="output_format"\r\n'
            '\r\n'
            'png\r\n'
            f'--{_BOUNDARY}--\r\n'
        ).encode()
    )
    assert request.json_body is None


def test_generate_image_optional_fields_and_models() -> None:
    transport = MockTransport()
    for _ in range(3):
        transport.enqueue(_image_response(b'x'))
    tool = StabilityToolSet(api_key='k', base_url=_BASE, transport=transport)
    tool.generate_image(
        prompt='fox',
        model='ultra',
        aspect_ratio='16:9',
        negative_prompt='blurry',
        seed=42,
        output_format='webp',
    )
    tool.generate_image(prompt='fox', model='sd3')
    tool.generate_image(prompt='fox', seed=0)
    first = transport.requests[0].data or b''
    assert transport.requests[0].url == f'{_BASE}/v2beta/stable-image/generate/ultra'
    assert transport.requests[1].url == f'{_BASE}/v2beta/stable-image/generate/sd3'
    for name, value in (
        ('prompt', 'fox'),
        ('output_format', 'webp'),
        ('aspect_ratio', '16:9'),
        ('negative_prompt', 'blurry'),
        ('seed', '42'),
    ):
        assert f'name="{name}"\r\n\r\n{value}\r\n'.encode() in first
    assert b'name="seed"\r\n\r\n0\r\n' in (transport.requests[2].data or b'')
    assert b'aspect_ratio' not in (transport.requests[1].data or b'')


def test_generate_image_validation() -> None:
    tool, transport = _st()
    with pytest.raises(ValueError, match='prompt must be a non-empty string'):
        tool.generate_image(prompt='')
    with pytest.raises(ValueError, match='model must be core/ultra/sd3'):
        tool.generate_image(prompt='fox', model='xl')
    assert transport.requests == []


def test_upscale_and_inpaint_attach_files() -> None:
    transport = MockTransport()
    for _ in range(4):
        transport.enqueue(_image_response(b'out', status=202))
    tool = StabilityToolSet(api_key='k', base_url=_BASE, transport=transport)
    assert tool.upscale(image_bytes=b'IMG') == {'status': 202, 'body': b'out'}
    tool.upscale(image_bytes=b'IMG', prompt='sharper', output_format='jpeg')
    tool.edit_inpaint(image_bytes=b'IMG', prompt='add hat')
    tool.edit_inpaint(
        image_bytes=b'IMG', mask_bytes=b'MASK', prompt='add hat', output_format='webp'
    )
    up1, up2, in1, in2 = (r.data or b'' for r in transport.requests)
    assert transport.requests[0].url == f'{_BASE}/v2beta/stable-image/upscale/conservative'
    assert transport.requests[2].url == f'{_BASE}/v2beta/stable-image/edit/inpaint'
    file_part = (
        f'--{_BOUNDARY}\r\n'
        'Content-Disposition: form-data; name="image"; filename="image"\r\n'
        'Content-Type: application/octet-stream\r\n'
        '\r\n'
    ).encode()
    assert file_part + b'IMG\r\n' in up1
    assert b'name="prompt"' not in up1
    assert b'name="prompt"\r\n\r\nsharper\r\n' in up2
    assert b'name="output_format"\r\n\r\njpeg\r\n' in up2
    assert b'name="mask"' not in in1
    assert b'name="prompt"\r\n\r\nadd hat\r\n' in in1
    assert b'name="mask"; filename="mask"' in in2
    assert b'MASK\r\n' in in2
    assert in2.endswith(f'--{_BOUNDARY}--\r\n'.encode())
    assert all(
        r.headers['Content-Type'].startswith('multipart/form-data; boundary=')
        for r in transport.requests
    )


def test_file_validation() -> None:
    tool, transport = _st()
    with pytest.raises(ValueError, match='image_bytes must be non-empty'):
        tool.upscale(image_bytes=b'')
    with pytest.raises(ValueError, match='image_bytes and prompt must be non-empty'):
        tool.edit_inpaint(image_bytes=b'', prompt='x')
    with pytest.raises(ValueError, match='image_bytes and prompt must be non-empty'):
        tool.edit_inpaint(image_bytes=b'IMG', prompt='')
    assert transport.requests == []


def test_boundary_is_unique_per_request_without_the_fixture(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.undo()
    transport = MockTransport()
    transport.enqueue(_image_response(b'a'))
    transport.enqueue(_image_response(b'b'))
    tool = StabilityToolSet(api_key='k', base_url=_BASE, transport=transport)
    tool.generate_image(prompt='fox')
    tool.generate_image(prompt='fox')
    boundaries = [r.headers['Content-Type'].split('boundary=')[1] for r in transport.requests]
    assert boundaries[0] != boundaries[1]
    assert all(b.startswith('----maivnboundary') for b in boundaries)
