# pyright: strict
"""SigV4 signs what goes on the wire (U06-D27, D6)."""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import io
import urllib.request
from typing import Any

import pytest
from typing_extensions import Self

import maivn_tools.connectors._aws.sigv4 as sigv4_module
from maivn_tools.connectors._aws import SigV4Auth
from maivn_tools.runtime.http import HttpClient, UrllibTransport

ACCESS_KEY = 'AKIDEXAMPLE'
SECRET_KEY = 'wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY'


class _Response(io.BytesIO):
    def __init__(self, url: str) -> None:
        super().__init__(b'{}')
        self.headers = {'Content-Type': 'application/json'}
        self._url = url

    def getcode(self) -> int:
        return 200

    def geturl(self) -> str:
        return self._url

    def __enter__(self) -> Self:
        return self


class _CapturingOpener:
    def __init__(self) -> None:
        self.sent: list[urllib.request.Request] = []

    def open(self, request: urllib.request.Request, timeout: float) -> _Response:
        self.sent.append(request)
        return _Response(request.full_url)


def _client(service: str, opener: _CapturingOpener) -> HttpClient:
    transport = UrllibTransport()
    transport._opener = opener  # pyright: ignore[reportPrivateUsage, reportAttributeAccessIssue]  # noqa: SLF001
    auth = SigV4Auth(
        access_key=ACCESS_KEY, secret_key=SECRET_KEY, region='us-east-1', service=service
    )
    return HttpClient(
        base_url='https://logs.us-east-1.amazonaws.com', auth=auth, transport=transport
    )


def test_the_signed_payload_hash_is_the_hash_of_the_bytes_sent() -> None:
    opener = _CapturingOpener()
    body: dict[str, Any] = {'logGroupName': 'app', 'events': [{'message': 'a b', 'n': 1}]}

    _client('logs', opener).post('/', json=body)

    (sent,) = opener.sent
    data = sent.data
    assert isinstance(data, bytes)
    assert sent.get_header('X-amz-content-sha256') == hashlib.sha256(data).hexdigest()


# MARK: - U06-D6: S3 signs the path as sent (single-encoded); other services double-encode

S3_SECRET = 'wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY'
EMPTY_SHA256 = 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'


class _Frozen2013(dt.datetime):
    @classmethod
    def now(cls, tz: dt.tzinfo | None = None) -> _Frozen2013:
        return cls(2013, 5, 24, 0, 0, 0, tzinfo=tz)


def _s3_auth(monkeypatch: pytest.MonkeyPatch) -> SigV4Auth:
    monkeypatch.setattr(sigv4_module._dt, 'datetime', _Frozen2013)  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    return SigV4Auth(
        access_key='AKIAIOSFODNN7EXAMPLE', secret_key=S3_SECRET, region='us-east-1', service='s3'
    )


def _signature(headers: dict[str, Any]) -> str:
    return str(headers['Authorization']).rsplit('Signature=', 1)[1]


def test_s3_published_get_object_example(monkeypatch: pytest.MonkeyPatch) -> None:
    # AWS S3 docs, "Example: GET Object" (examplebucket/test.txt, Range: bytes=0-9).
    request: dict[str, Any] = {
        'method': 'GET',
        'url': 'https://examplebucket.s3.amazonaws.com/test.txt',
        'headers': {'Range': 'bytes=0-9'},
    }

    headers = _s3_auth(monkeypatch).apply(request)['headers']

    assert _signature(headers) == 'f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41'


def test_s3_signs_an_encoded_key_once(monkeypatch: pytest.MonkeyPatch) -> None:
    sent_path = '/my%20photo%2B1.jpg'
    request: dict[str, Any] = {
        'method': 'GET',
        'url': f'https://examplebucket.s3.amazonaws.com{sent_path}',
        'headers': {},
    }

    headers = _s3_auth(monkeypatch).apply(request)['headers']

    canonical = '\n'.join(
        [
            'GET',
            sent_path,
            '',
            'host:examplebucket.s3.amazonaws.com',
            f'x-amz-content-sha256:{EMPTY_SHA256}',
            'x-amz-date:20130524T000000Z',
            '',
            'host;x-amz-content-sha256;x-amz-date',
            EMPTY_SHA256,
        ]
    )
    string_to_sign = '\n'.join(
        [
            'AWS4-HMAC-SHA256',
            '20130524T000000Z',
            '20130524/us-east-1/s3/aws4_request',
            hashlib.sha256(canonical.encode()).hexdigest(),
        ]
    )

    def sign(key: bytes, message: str) -> bytes:
        return hmac.new(key, message.encode(), hashlib.sha256).digest()

    key = sign(
        sign(sign(sign(f'AWS4{S3_SECRET}'.encode(), '20130524'), 'us-east-1'), 's3'), 'aws4_request'
    )
    assert _signature(headers) == hmac.new(key, string_to_sign.encode(), hashlib.sha256).hexdigest()
