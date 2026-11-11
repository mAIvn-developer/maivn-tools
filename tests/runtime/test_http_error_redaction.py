# pyright: strict
"""Credentials never appear in errors raised by HttpClient (U06-D3, D15, D35)."""

from __future__ import annotations

import json
from urllib.parse import quote, urlencode

import pytest

from maivn_tools.auth.api_key import ApiKeyAuth
from maivn_tools.connectors.expensify import ExpensifyToolSet
from maivn_tools.connectors.telegram import TelegramToolSet
from maivn_tools.runtime.errors import ConnectorError, ProviderError, TransportError
from maivn_tools.runtime.http import HttpClient, HttpRequest, HttpResponse, HttpTransport
from maivn_tools.testing import MockTransport, json_response
from maivn_tools.testing.transport import MockResponse

SECRET = 'EAAB+sec/ret=Token123'


class _UrlFailingTransport(HttpTransport):
    """Fails the way UrllibTransport does: the message carries the full URL."""

    def send(self, request: HttpRequest) -> HttpResponse:
        query = '&'.join(f'{key}={value}' for key, value in request.params.items())
        message = f'Request to {request.url}?{query} failed: connection refused'
        raise TransportError(message)


def _everything(error: ConnectorError) -> str:
    return str(error) + json.dumps(error.detail, default=str)


def _assert_redacted(error: ConnectorError, *forms: str) -> None:
    text = _everything(error)
    for form in forms:
        assert form not in text
    assert '[REDACTED]' in text


def test_query_parameter_credential_is_redacted_from_provider_errors() -> None:
    transport = MockTransport()

    def echo_url(request: HttpRequest) -> HttpResponse:
        query = f'access_token={SECRET.replace("+", "%2B").replace("/", "%2F").replace("=", "%3D")}'
        return json_response({'error': 'bad'}, status=400, url=f'{request.url}?fields=id&{query}')

    transport.enqueue(MockResponse(response=echo_url))
    client = HttpClient(
        base_url='https://graph.example.test',
        auth=ApiKeyAuth(SECRET, query_param='access_token'),
        transport=transport,
    )

    with pytest.raises(ProviderError) as caught:
        client.get('/me', params={'fields': 'id'})

    _assert_redacted(caught.value, SECRET, 'EAAB%2Bsec%2Fret%3DToken123')
    assert 'fields=id' in caught.value.detail['url']


def test_query_parameter_credential_is_redacted_from_transport_errors() -> None:
    client = HttpClient(
        base_url='https://graph.example.test',
        auth=ApiKeyAuth(SECRET, query_param='access_token'),
        transport=_UrlFailingTransport(),
    )

    with pytest.raises(TransportError) as caught:
        client.get('/me')

    _assert_redacted(caught.value, SECRET)
    assert caught.value.__cause__ is None or SECRET not in str(caught.value.__cause__)


def test_credential_that_overrides_a_caller_parameter_is_redacted() -> None:
    client = HttpClient(
        base_url='https://graph.example.test',
        auth=ApiKeyAuth(SECRET, query_param='access_token'),
        transport=_UrlFailingTransport(),
    )

    with pytest.raises(TransportError) as caught:
        client.get('/me', params={'access_token': 'caller-value'})

    _assert_redacted(caught.value, SECRET)


class _EncodingTransport(HttpTransport):
    """Fails with the URL as urllib builds it: query values encoded with quote_plus."""

    def send(self, request: HttpRequest) -> HttpResponse:
        message = f'Request to {request.url}?{urlencode(request.params)} failed'
        raise TransportError(message)


def test_both_url_encodings_of_a_secret_are_redacted() -> None:
    secret = 'tok en/1'
    client = HttpClient(
        base_url='https://api.example.test',
        auth=ApiKeyAuth(secret, query_param='key'),
        transport=_EncodingTransport(),
        redact=(secret,),
    )

    with pytest.raises(TransportError) as caught:
        client.get(f'/items/{quote(secret, safe="")}')

    _assert_redacted(caught.value, secret, 'tok+en%2F1', 'tok%20en%2F1')


def test_declared_secret_in_the_path_is_redacted() -> None:
    transport = MockTransport()
    transport.enqueue(
        json_response(
            {'ok': False},
            status=401,
            url='https://api.telegram.org/bot123456:ABC-SECRET/getMe',
        )
    )
    telegram = TelegramToolSet(bot_token='123456:ABC-SECRET', transport=transport)

    with pytest.raises(ProviderError) as caught:
        telegram.get_me()

    _assert_redacted(caught.value, '123456:ABC-SECRET', '123456%3AABC-SECRET')
    assert transport.requests[0].url == 'https://api.telegram.org/bot123456:ABC-SECRET/getMe'


def test_expensify_partner_secret_is_redacted() -> None:
    transport = MockTransport()

    def echo(request: HttpRequest) -> HttpResponse:
        return json_response(
            {'responseCode': 401}, status=401, url=f'{request.url}?{urlencode(request.params)}'
        )

    transport.enqueue(MockResponse(response=echo))
    expensify = ExpensifyToolSet(
        partner_user_id='partner-id', partner_user_secret='s3cr3t+/=value', transport=transport
    )

    with pytest.raises(ProviderError) as caught:
        expensify.get_policy_list()

    _assert_redacted(caught.value, 's3cr3t+/=value', 's3cr3t%2B%2F%3Dvalue')


def test_errors_without_credentials_are_unchanged() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({'error': 'gone'}, status=404, url='https://x.test/a?q=1'))
    client = HttpClient(base_url='https://x.test', transport=transport)

    with pytest.raises(ProviderError) as caught:
        client.get('/a', params={'q': '1'})

    assert str(caught.value) == 'HTTP 404 for https://x.test/a?q=1: {"error": "gone"}'
    assert caught.value.detail['url'] == 'https://x.test/a?q=1'


class _RaisingTransport(HttpTransport):
    def __init__(self, error: Exception) -> None:
        self._error = error

    def send(self, request: HttpRequest) -> HttpResponse:
        raise self._error


@pytest.mark.parametrize(
    'leaked',
    [
        'tok%20en/1',  # quote() with its default safe='/'
        'tok+en%2f1',  # lower-case percent escapes
        'tok%20en%2F1',
        't%6Fk en/1',  # an unreserved character escaped anyway
    ],
)
def test_any_percent_encoding_of_a_secret_is_redacted(leaked: str) -> None:
    secret = 'tok en/1'
    client = HttpClient(
        base_url='https://api.example.test',
        transport=_RaisingTransport(TransportError(f'Request to /x?key={leaked} failed')),
        redact=(secret,),
    )

    with pytest.raises(TransportError) as caught:
        client.get('/x')

    assert leaked not in str(caught.value)
    assert '[REDACTED]' in str(caught.value)


def test_non_connector_errors_from_the_transport_are_redacted_too() -> None:
    # http.client.InvalidURL (a ValueError) quotes the whole URL, query included.
    client = HttpClient(
        base_url='https://api.example.test',
        auth=ApiKeyAuth(SECRET, query_param='access_token'),
        transport=_RaisingTransport(
            ValueError(f"URL can't contain control characters. '/x?access_token={SECRET} '")
        ),
    )

    with pytest.raises(ValueError, match='control characters') as caught:
        client.get('/x')

    assert SECRET not in str(caught.value)


def test_secrets_in_the_cause_chain_are_redacted() -> None:
    cause = OSError(f'connect failed for /x?access_token={SECRET}')
    error = TransportError('Request failed')
    error.__cause__ = cause
    client = HttpClient(
        base_url='https://api.example.test',
        auth=ApiKeyAuth(SECRET, query_param='access_token'),
        transport=_RaisingTransport(error),
    )

    with pytest.raises(TransportError) as caught:
        client.get('/x')

    assert SECRET not in str(caught.value.__cause__)
