"""Characterization tests for ``maivn_tools.connectors._aws.sigv4``.

The expected signatures come from an independent, spec-derived reference
implemented below. The reference is itself checked against two values AWS
publishes: the documented ``iam`` signing-key example and the ``get-vanilla``
vector from the SigV4 test suite. The clock is frozen with ``monkeypatch``.
"""

# pyright: strict
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import types
from typing import Any

import pytest

import maivn_tools.connectors._aws.sigv4 as sigv4_module
from maivn_tools.connectors._aws import SigV4Auth
from maivn_tools.runtime import HttpClient
from maivn_tools.testing import MockTransport, json_response

ACCESS_KEY = 'AKIDEXAMPLE'
SECRET_KEY = 'wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY'
AMZ_DATE = '20150830T123600Z'
FROZEN = dt.datetime(2015, 8, 30, 12, 36, 0, tzinfo=dt.timezone.utc)
EMPTY_SHA256 = 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'
SCOPE = '20150830/us-east-1/service/aws4_request'


# MARK: Independent reference


def _hmac(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode('utf-8'), hashlib.sha256).digest()


def _reference_signing_key(secret: str, date: str, region: str, service: str) -> bytes:
    k_date = _hmac(('AWS4' + secret).encode('utf-8'), date)
    return _hmac(_hmac(_hmac(k_date, region), service), 'aws4_request')


def _reference_signature(
    canonical_request: str,
    *,
    amz_date: str = AMZ_DATE,
    region: str = 'us-east-1',
    service: str = 'service',
    secret: str = SECRET_KEY,
) -> str:
    scope = f'{amz_date[:8]}/{region}/{service}/aws4_request'
    string_to_sign = '\n'.join(
        [
            'AWS4-HMAC-SHA256',
            amz_date,
            scope,
            hashlib.sha256(canonical_request.encode('utf-8')).hexdigest(),
        ]
    )
    key = _reference_signing_key(secret, amz_date[:8], region, service)
    return hmac.new(key, string_to_sign.encode('utf-8'), hashlib.sha256).hexdigest()


def test_reference_reproduces_published_aws_values() -> None:
    signing_key = _reference_signing_key(SECRET_KEY, '20120215', 'us-east-1', 'iam')
    assert signing_key.hex() == ('f4780e2d9f65fa895f9c67b32ce1baf0b0d8a43505a000a1a9e090d414db404d')
    get_vanilla = '\n'.join(
        [
            'GET',
            '/',
            '',
            'host:example.amazonaws.com',
            f'x-amz-date:{AMZ_DATE}',
            '',
            'host;x-amz-date',
            EMPTY_SHA256,
        ]
    )
    assert hashlib.sha256(get_vanilla.encode()).hexdigest() == (
        'bb579772317eb040ac9ed261061d46c1f17a8133879d6129b6e1c25292927e63'
    )
    assert _reference_signature(get_vanilla) == (
        '5fa00fa31553b73ebf1942676e86291e8372ff2a2260956d9b8aae1d763fbf31'
    )


# MARK: Fixtures


class _FrozenDatetime(dt.datetime):
    @classmethod
    def now(cls, tz: dt.tzinfo | None = None) -> _FrozenDatetime:
        assert tz is dt.timezone.utc
        return cls.fromtimestamp(FROZEN.timestamp(), tz=tz)


@pytest.fixture(autouse=True)
def frozen_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = types.SimpleNamespace(datetime=_FrozenDatetime, timezone=dt.timezone)
    monkeypatch.setattr(sigv4_module, '_dt', fake)


def _auth(**overrides: Any) -> SigV4Auth:
    values: dict[str, Any] = {
        'access_key': ACCESS_KEY,
        'secret_key': SECRET_KEY,
        'region': 'us-east-1',
        'service': 'service',
    }
    values.update(overrides)
    return SigV4Auth(**values)


def _authorization(signed_headers: str, canonical_request: str, **kw: Any) -> str:
    scope = kw.pop('scope', SCOPE)
    return (
        f'AWS4-HMAC-SHA256 Credential={ACCESS_KEY}/{scope}, '
        f'SignedHeaders={signed_headers}, Signature={_reference_signature(canonical_request, **kw)}'
    )


# MARK: Vectors


def test_get_vanilla_with_content_hash_header() -> None:
    request: dict[str, Any] = {'method': 'get', 'url': 'https://example.amazonaws.com'}
    result = _auth().apply(request)
    assert result is request
    canonical = '\n'.join(
        [
            'GET',
            '/',
            '',
            'host:example.amazonaws.com',
            f'x-amz-content-sha256:{EMPTY_SHA256}',
            f'x-amz-date:{AMZ_DATE}',
            '',
            'host;x-amz-content-sha256;x-amz-date',
            EMPTY_SHA256,
        ]
    )
    headers = result['headers']
    assert headers == {
        'host': 'example.amazonaws.com',
        'x-amz-date': AMZ_DATE,
        'x-amz-content-sha256': EMPTY_SHA256,
        'Authorization': _authorization('host;x-amz-content-sha256;x-amz-date', canonical),
    }
    # Golden value, so a change in the reference cannot hide a change in the module.
    assert headers['Authorization'].endswith(
        'Signature=726c5c4879a6b4ccbbd3b24edbd6b8826d34f87450fbbf4e85546fc7ba9c1642'
    )


def test_query_path_and_header_canonicalization() -> None:
    request: dict[str, Any] = {
        'method': 'POST',
        'url': 'https://example.amazonaws.com:8443/a path/ü~x.y-z_/',
        'headers': {'X-Custom': '  padded value  ', 'Content-Type': 'text/plain'},
        'params': {'b': 'x y', 'a': ['2', '1'], 'c': 'a/b~+', 'n': 7},
        'data': b'hello',
    }
    headers = _auth().apply(request)['headers']
    body_hash = hashlib.sha256(b'hello').hexdigest()
    canonical = '\n'.join(
        [
            'POST',
            '/a%20path/%C3%BC~x.y-z_/',
            'a=1&a=2&b=x%20y&c=a%2Fb~%2B&n=7',
            'content-type:text/plain\n'
            'host:example.amazonaws.com:8443\n'
            f'x-amz-content-sha256:{body_hash}\n'
            f'x-amz-date:{AMZ_DATE}\n'
            'x-custom:padded value\n',
            'content-type;host;x-amz-content-sha256;x-amz-date;x-custom',
            body_hash,
        ]
    )
    signed = 'content-type;host;x-amz-content-sha256;x-amz-date;x-custom'
    assert headers['Authorization'] == _authorization(signed, canonical)
    assert headers['X-Custom'] == '  padded value  '
    assert headers['x-amz-content-sha256'] == body_hash


def test_tuple_params_and_session_token_are_signed() -> None:
    request: dict[str, Any] = {
        'method': 'GET',
        'url': 'https://s3.us-west-2.amazonaws.com/bucket',
        'params': {'list-type': 2, 'prefix': ('p1', 'p0'), 'location': ''},
    }
    auth = _auth(region='us-west-2', service='s3', session_token='session-tok-123')
    headers = auth.apply(request)['headers']
    canonical = '\n'.join(
        [
            'GET',
            '/bucket',
            'list-type=2&location=&prefix=p0&prefix=p1',
            'host:s3.us-west-2.amazonaws.com\n'
            f'x-amz-content-sha256:{EMPTY_SHA256}\n'
            f'x-amz-date:{AMZ_DATE}\n'
            'x-amz-security-token:session-tok-123\n',
            'host;x-amz-content-sha256;x-amz-date;x-amz-security-token',
            EMPTY_SHA256,
        ]
    )
    assert headers['x-amz-security-token'] == 'session-tok-123'
    assert headers['Authorization'] == _authorization(
        'host;x-amz-content-sha256;x-amz-date;x-amz-security-token',
        canonical,
        scope='20150830/us-west-2/s3/aws4_request',
        region='us-west-2',
        service='s3',
    )


def test_empty_session_token_is_not_sent() -> None:
    headers = _auth(session_token='').apply({'url': 'https://h.example.test/'})['headers']
    assert 'x-amz-security-token' not in headers


def test_unsigned_payload_mode() -> None:
    request: dict[str, Any] = {
        'method': 'PUT',
        'url': 'https://s3.us-east-1.amazonaws.com/bucket/key',
        'data': b'large body',
    }
    headers = _auth(service='s3', sign_payload=False).apply(request)['headers']
    canonical = '\n'.join(
        [
            'PUT',
            '/bucket/key',
            '',
            'host:s3.us-east-1.amazonaws.com\n'
            'x-amz-content-sha256:UNSIGNED-PAYLOAD\n'
            f'x-amz-date:{AMZ_DATE}\n',
            'host;x-amz-content-sha256;x-amz-date',
            'UNSIGNED-PAYLOAD',
        ]
    )
    assert headers['x-amz-content-sha256'] == 'UNSIGNED-PAYLOAD'
    assert headers['Authorization'] == _authorization(
        'host;x-amz-content-sha256;x-amz-date',
        canonical,
        scope='20150830/us-east-1/s3/aws4_request',
        service='s3',
    )


# MARK: Payload hashing


def test_string_data_is_hashed_as_utf8() -> None:
    headers = _auth().apply({'url': 'https://h.example.test/', 'data': 'héllo'})['headers']
    assert headers['x-amz-content-sha256'] == hashlib.sha256('héllo'.encode()).hexdigest()


@pytest.mark.parametrize(('body', 'wire'), [({}, b'{}'), ([], b'[]'), ('text', b'"text"')])
def test_json_body_is_hashed_when_no_data(body: object, wire: bytes) -> None:
    # Only bodies whose compact and default JSON encodings agree are pinned here.
    headers = _auth().apply({'url': 'https://h.example.test/', 'json': body})['headers']
    assert headers['x-amz-content-sha256'] == hashlib.sha256(wire).hexdigest()


def test_data_takes_precedence_over_json_and_empty_data_falls_back() -> None:
    both = _auth().apply({'url': 'https://h.example.test/', 'data': b'raw', 'json': {}})
    assert both['headers']['x-amz-content-sha256'] == hashlib.sha256(b'raw').hexdigest()
    empty = _auth().apply({'url': 'https://h.example.test/', 'data': b'', 'json': []})
    assert empty['headers']['x-amz-content-sha256'] == hashlib.sha256(b'[]').hexdigest()


def test_missing_method_and_url_default_to_get_root() -> None:
    headers = _auth().apply({})['headers']
    canonical = '\n'.join(
        [
            'GET',
            '/',
            '',
            f'host:\nx-amz-content-sha256:{EMPTY_SHA256}\nx-amz-date:{AMZ_DATE}\n',
            'host;x-amz-content-sha256;x-amz-date',
            EMPTY_SHA256,
        ]
    )
    assert headers['host'] == ''
    assert headers['Authorization'] == _authorization(
        'host;x-amz-content-sha256;x-amz-date', canonical
    )


def test_signature_depends_on_secret_region_and_date(monkeypatch: pytest.MonkeyPatch) -> None:
    def signature(auth: SigV4Auth) -> str:
        return auth.apply({'url': 'https://h.example.test/'})['headers']['Authorization']

    base = signature(_auth())
    assert signature(_auth(secret_key='other-secret')) != base
    assert signature(_auth(region='eu-west-1')) != base

    class _NextDay(dt.datetime):
        @classmethod
        def now(cls, tz: dt.tzinfo | None = None) -> _NextDay:
            return cls(2015, 8, 31, 0, 0, 1, tzinfo=tz)

    monkeypatch.setattr(
        sigv4_module, '_dt', types.SimpleNamespace(datetime=_NextDay, timezone=dt.timezone)
    )
    next_day = signature(_auth())
    assert 'Credential=AKIDEXAMPLE/20150831/us-east-1/service/aws4_request' in next_day


# MARK: Construction and secrecy


@pytest.mark.parametrize('missing', ['access_key', 'secret_key', 'region', 'service'])
def test_constructor_requires_every_field(missing: str) -> None:
    with pytest.raises(
        ValueError, match='access_key, secret_key, region, and service are required'
    ):
        _auth(**{missing: ''})


def test_describe_and_headers_never_expose_secret_key() -> None:
    auth = _auth(session_token='tok')
    assert auth.describe() == {
        'mode': 'api_key',
        'scheme': 'aws-sigv4',
        'region': 'us-east-1',
        'service': 'service',
    }
    applied = auth.apply({'url': 'https://h.example.test/'})
    assert SECRET_KEY not in repr(applied)
    assert SECRET_KEY not in repr(auth)


def test_client_signs_runtime_headers() -> None:
    transport = MockTransport([])
    transport.enqueue(json_response({'ok': True}))
    client = HttpClient(
        base_url='https://lambda.us-east-1.amazonaws.com',
        transport=transport,
        auth=_auth(service='lambda'),
    )
    client.get('/2015-03-31/functions', params={'MaxItems': 5}, correlation_id='req-1')
    sent = transport.requests[0]
    canonical = '\n'.join(
        [
            'GET',
            '/2015-03-31/functions',
            'MaxItems=5',
            'host:lambda.us-east-1.amazonaws.com\n'
            'user-agent:maivn-tools/0.1\n'
            f'x-amz-content-sha256:{EMPTY_SHA256}\n'
            f'x-amz-date:{AMZ_DATE}\n'
            'x-request-id:req-1\n',
            'host;user-agent;x-amz-content-sha256;x-amz-date;x-request-id',
            EMPTY_SHA256,
        ]
    )
    assert sent.headers['Authorization'] == _authorization(
        'host;user-agent;x-amz-content-sha256;x-amz-date;x-request-id',
        canonical,
        scope='20150830/us-east-1/lambda/aws4_request',
        service='lambda',
    )
    assert sent.params == {'MaxItems': 5}
