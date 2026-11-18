"""Characterization tests for ``maivn_tools.runtime.http``.

The HTTP runtime forwards connector credentials, so these tests pin the
security-relevant behavior (scheme guard, same-origin redirects, secret-free
errors) alongside URL building, retries, Retry-After handling and rate-limit
waits. No test opens a socket: the urllib opener is replaced per test.
"""

# pyright: strict
from __future__ import annotations

import io
import urllib.error
import urllib.request
from email.message import Message
from typing import Any
from urllib.response import addinfourl

import pytest
from typing_extensions import Self

from maivn_tools.auth import ApiKeyAuth, BearerTokenAuth, NoAuth
from maivn_tools.runtime import (
    AuthError,
    ConnectorError,
    HttpClient,
    HttpRequest,
    HttpResponse,
    NotFoundError,
    ProviderError,
    RateLimitError,
    RateLimitPolicy,
    RetryableError,
    RetryPolicy,
    TokenBucket,
    TransportError,
    ValidationError,
)
from maivn_tools.runtime import TimeoutError as RuntimeTimeoutError
from maivn_tools.runtime.http import DEFAULT_TIMEOUT_SECONDS, DEFAULT_USER_AGENT, UrllibTransport
from maivn_tools.testing import MockResponse, MockTransport, json_response, text_response

BASE = 'https://api.example.test'
TOKEN = 'tok-characterization-7f3a'


# MARK: Helpers


class _FakeResponse:
    """Minimal stand-in for the object ``OpenerDirector.open`` returns."""

    def __init__(self, status: int, headers: dict[str, str], body: bytes, url: str) -> None:
        self._status = status
        self._headers = Message()
        for key, value in headers.items():
            self._headers[key] = value
        self._body = body
        self._url = url

    @property
    def headers(self) -> Message:
        return self._headers

    def getcode(self) -> int:
        return self._status

    def read(self) -> bytes:
        return self._body

    def geturl(self) -> str:
        return self._url

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None


class _Opened:
    """Records what the opener received and answers with a scripted outcome."""

    def __init__(self, outcome: _FakeResponse | BaseException) -> None:
        self.outcome = outcome
        self.requests: list[urllib.request.Request] = []
        self.timeouts: list[float] = []

    def open(self, request: urllib.request.Request, timeout: float) -> Any:
        self.requests.append(request)
        self.timeouts.append(timeout)
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome


def _install(monkeypatch: pytest.MonkeyPatch, outcome: _FakeResponse | BaseException) -> _Opened:
    opened = _Opened(outcome)

    def fake_open(_opener: object, request: urllib.request.Request, *, timeout: float) -> Any:
        return opened.open(request, timeout)

    monkeypatch.setattr(urllib.request.OpenerDirector, 'open', fake_open)
    return opened


def _ok(url: str = f'{BASE}/v1/items') -> _FakeResponse:
    return _FakeResponse(200, {'Content-Type': 'application/json'}, b'{"ok": true}', url)


def _no_sleep(_seconds: float) -> None:
    return None


def _client(transport: MockTransport, **kwargs: Any) -> HttpClient:
    kwargs.setdefault('sleep', _no_sleep)
    return HttpClient(base_url=BASE, transport=transport, **kwargs)


def _no_retry() -> RetryPolicy:
    return RetryPolicy(max_attempts=1, jitter=False)


# MARK: HttpRequest / HttpResponse


def test_request_to_dict_copies_mutable_mappings() -> None:
    request = HttpRequest('GET', f'{BASE}/x', headers={'A': '1'}, params={'p': 2}, timeout=4.0)
    snapshot = request.to_dict()
    assert snapshot == {
        'method': 'GET',
        'url': f'{BASE}/x',
        'headers': {'A': '1'},
        'params': {'p': 2},
        'json': None,
        'data': None,
        'timeout': 4.0,
    }
    snapshot['headers']['A'] = 'changed'
    snapshot['params']['p'] = 3
    assert request.headers == {'A': '1'}
    assert request.params == {'p': 2}


def test_response_json_text_and_header_lookup() -> None:
    response = HttpResponse(200, {'X-Trace': 'abc'}, b'{"a": 1}', f'{BASE}/x')
    assert response.json() == {'a': 1}
    assert response.header('x-trace') == 'abc'
    assert response.header('X-TRACE') == 'abc'
    assert response.header('missing') is None


def test_response_json_rejects_empty_body() -> None:
    response = HttpResponse(204, {}, b'', f'{BASE}/x')
    with pytest.raises(ValueError, match='empty'):
        response.json()


def test_response_text_replaces_undecodable_bytes() -> None:
    response = HttpResponse(200, {}, b'ok\xff', f'{BASE}/x')
    assert response.text() == 'ok�'
    assert response.text(encoding='latin-1') == 'ok\xff'


# MARK: UrllibTransport scheme guard


@pytest.mark.parametrize(
    'url',
    ['FILE:///etc/passwd', 'gopher://api.example.test/', '/etc/passwd', 'Ftp://h/x'],
)
def test_transport_rejects_non_http_schemes_case_insensitively(
    monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    opened = _install(monkeypatch, _ok())
    with pytest.raises(ValueError, match='Unsupported URL scheme'):
        UrllibTransport().send(HttpRequest('GET', url))
    assert opened.requests == []


def test_transport_accepts_uppercase_https_scheme(monkeypatch: pytest.MonkeyPatch) -> None:
    opened = _install(monkeypatch, _ok())
    response = UrllibTransport().send(HttpRequest('GET', 'HTTPS://api.example.test/v1/items'))
    assert response.status == 200
    assert len(opened.requests) == 1


# MARK: UrllibTransport request building


def test_transport_appends_params_with_question_mark(monkeypatch: pytest.MonkeyPatch) -> None:
    opened = _install(monkeypatch, _ok())
    UrllibTransport().send(
        HttpRequest('get', f'{BASE}/v1/items', params={'q': 'a b', 'tag': ['x', 'y']})
    )
    sent = opened.requests[0]
    assert sent.full_url == f'{BASE}/v1/items?q=a+b&tag=x&tag=y'
    assert sent.get_method() == 'GET'
    assert sent.data is None


def test_transport_appends_params_with_ampersand_to_existing_query(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opened = _install(monkeypatch, _ok())
    UrllibTransport().send(HttpRequest('GET', f'{BASE}/v1/items?page=2', params={'limit': 5}))
    assert opened.requests[0].full_url == f'{BASE}/v1/items?page=2&limit=5'


def test_transport_leaves_url_untouched_without_params(monkeypatch: pytest.MonkeyPatch) -> None:
    opened = _install(monkeypatch, _ok())
    UrllibTransport().send(HttpRequest('GET', f'{BASE}/v1/items'))
    assert opened.requests[0].full_url == f'{BASE}/v1/items'


def test_transport_encodes_json_body_and_defaults_content_type(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opened = _install(monkeypatch, _ok())
    UrllibTransport().send(
        HttpRequest('post', f'{BASE}/v1/items', json={'name': 'widget', 'n': 1}, data=b'ignored')
    )
    sent = opened.requests[0]
    assert sent.data == b'{"name": "widget", "n": 1}'
    assert sent.get_header('Content-type') == 'application/json'
    assert sent.get_method() == 'POST'


def test_transport_keeps_caller_content_type_for_json(monkeypatch: pytest.MonkeyPatch) -> None:
    opened = _install(monkeypatch, _ok())
    UrllibTransport().send(
        HttpRequest(
            'PATCH',
            f'{BASE}/v1/items/1',
            headers={'Content-Type': 'application/merge-patch+json'},
            json={'a': None},
        )
    )
    sent = opened.requests[0]
    assert sent.get_header('Content-type') == 'application/merge-patch+json'
    assert sent.data == b'{"a": null}'


def test_transport_sends_raw_data_without_content_type(monkeypatch: pytest.MonkeyPatch) -> None:
    opened = _install(monkeypatch, _ok())
    UrllibTransport().send(HttpRequest('PUT', f'{BASE}/v1/blob', data=b'\x00raw'))
    sent = opened.requests[0]
    assert sent.data == b'\x00raw'
    assert sent.get_header('Content-type') is None


def test_transport_applies_default_and_explicit_timeouts(monkeypatch: pytest.MonkeyPatch) -> None:
    opened = _install(monkeypatch, _ok())
    transport = UrllibTransport()
    transport.send(HttpRequest('GET', f'{BASE}/a'))
    transport.send(HttpRequest('GET', f'{BASE}/b', timeout=2.5))
    assert opened.timeouts == [DEFAULT_TIMEOUT_SECONDS, 2.5]
    assert DEFAULT_TIMEOUT_SECONDS == 30.0


def test_transport_returns_success_response_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(
        monkeypatch,
        _FakeResponse(201, {'X-Id': '9'}, b'created', f'{BASE}/v1/items/9'),
    )
    response = UrllibTransport().send(HttpRequest('POST', f'{BASE}/v1/items'))
    assert response.status == 201
    assert response.header('x-id') == '9'
    assert response.body == b'created'
    assert response.url == f'{BASE}/v1/items/9'


# MARK: UrllibTransport error mapping


def test_transport_turns_http_error_into_response(monkeypatch: pytest.MonkeyPatch) -> None:
    headers = Message()
    headers['Retry-After'] = '3'
    error = urllib.error.HTTPError(
        f'{BASE}/v1/items', 503, 'Unavailable', headers, io.BytesIO(b'busy')
    )
    _install(monkeypatch, error)
    response = UrllibTransport().send(HttpRequest('GET', f'{BASE}/v1/items'))
    assert response.status == 503
    assert response.header('retry-after') == '3'
    assert response.body == b'busy'
    assert response.url == f'{BASE}/v1/items'


def test_transport_http_error_without_headers_yields_empty_headers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = urllib.error.HTTPError(f'{BASE}/x', 404, 'Not Found', Message(), io.BytesIO(b''))
    error.headers = None  # pyright: ignore[reportAttributeAccessIssue]
    _install(monkeypatch, error)
    response = UrllibTransport().send(HttpRequest('GET', f'{BASE}/x'))
    assert response.status == 404
    assert dict(response.headers) == {}
    assert response.body == b''


def test_transport_maps_timed_out_url_error_to_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, urllib.error.URLError('Connection Timed Out'))
    with pytest.raises(RuntimeTimeoutError, match='timed out') as caught:
        UrllibTransport().send(HttpRequest('GET', f'{BASE}/v1/slow'))
    assert '/v1/slow' in str(caught.value)
    assert isinstance(caught.value.__cause__, urllib.error.URLError)


def test_transport_maps_other_url_error_to_transport_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install(monkeypatch, urllib.error.URLError('name resolution failed'))
    with pytest.raises(TransportError) as caught:
        UrllibTransport().send(HttpRequest('GET', f'{BASE}/v1/items'))
    assert not isinstance(caught.value, RuntimeTimeoutError)
    assert str(caught.value) == f'Request to {BASE}/v1/items failed: name resolution failed'


def test_transport_reraises_runtime_timeout_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    original = RuntimeTimeoutError('already normalized')
    _install(monkeypatch, original)
    with pytest.raises(RuntimeTimeoutError) as caught:
        UrllibTransport().send(HttpRequest('GET', f'{BASE}/x'))
    assert caught.value is original


def test_transport_wraps_os_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, ConnectionResetError('reset by peer'))
    with pytest.raises(TransportError) as caught:
        UrllibTransport().send(HttpRequest('GET', f'{BASE}/x'))
    assert str(caught.value) == f'Request to {BASE}/x failed: reset by peer'
    assert isinstance(caught.value.__cause__, ConnectionResetError)


# MARK: Same-origin redirect boundary


class _RedirectResponse(addinfourl):
    msg: str


def _redirect_fixture(monkeypatch: pytest.MonkeyPatch, location: str) -> list[str]:
    """Route a real opener through a local handler that answers 302 then 200."""
    seen: list[str] = []

    class Handler(urllib.request.BaseHandler):
        def default_open(self, request: urllib.request.Request) -> addinfourl:
            seen.append(request.full_url)
            headers = Message()
            status = 200
            if len(seen) == 1:
                headers['Location'] = location
                status = 302
            response = _RedirectResponse(io.BytesIO(b'{}'), headers, request.full_url, status)
            response.msg = 'Found' if status == 302 else 'OK'
            return response

    build_opener = urllib.request.build_opener

    def local_opener(*handlers: urllib.request.BaseHandler) -> urllib.request.OpenerDirector:
        return build_opener(Handler(), *handlers)

    monkeypatch.setattr(urllib.request, 'build_opener', local_opener)
    return seen


@pytest.mark.parametrize(
    ('start', 'location'),
    [
        ('http://api.example.test/start', 'http://api.example.test:80/next'),
        ('https://api.example.test/start', 'https://API.EXAMPLE.TEST/next'),
        ('https://api.example.test:8443/start', 'https://api.example.test:8443/next'),
    ],
)
def test_redirect_follows_same_origin_with_implicit_ports(
    monkeypatch: pytest.MonkeyPatch, start: str, location: str
) -> None:
    seen = _redirect_fixture(monkeypatch, location)
    response = UrllibTransport().send(HttpRequest('GET', start, {'Authorization': 'Bearer x'}))
    assert response.status == 200
    assert len(seen) == 2


@pytest.mark.parametrize(
    'location',
    [
        'https://user@api.example.test/next',
        'https://api.example.test.attacker.invalid/next',
        'https://api.example.test:80/next',
        'http://api.example.test:443/next',
    ],
)
def test_redirect_refuses_userinfo_and_lookalike_origins(
    monkeypatch: pytest.MonkeyPatch, location: str
) -> None:
    seen = _redirect_fixture(monkeypatch, location)
    client = HttpClient(transport=UrllibTransport(), sleep=_no_sleep)
    with pytest.raises(ConnectorError, match='redirect refused') as caught:
        client.get(f'{BASE}/start', headers={'Authorization': f'Bearer {TOKEN}'})
    assert type(caught.value) is ConnectorError
    assert TOKEN not in str(caught.value)
    assert seen == [f'{BASE}/start']


# MARK: HttpClient URL and header assembly


def test_client_auth_property_defaults_to_no_auth() -> None:
    assert isinstance(HttpClient(transport=MockTransport()).auth, NoAuth)
    strategy = BearerTokenAuth(TOKEN)
    assert HttpClient(transport=MockTransport(), auth=strategy).auth is strategy


def test_client_default_transport_is_urllib() -> None:
    # Observable through the scheme guard: only UrllibTransport raises it.
    client = HttpClient(base_url='file:///etc', sleep=_no_sleep)
    with pytest.raises(ValueError, match='Unsupported URL scheme'):
        client.get('passwd')


@pytest.mark.parametrize(
    ('base_url', 'path', 'expected'),
    [
        (f'{BASE}/', '/v1/items', f'{BASE}/v1/items'),
        (f'{BASE}//', 'v1/items', f'{BASE}/v1/items'),
        (f'{BASE}/api', 'v1/items', f'{BASE}/api/v1/items'),
        (BASE, 'https://other.example.test/abs', 'https://other.example.test/abs'),
        (BASE, 'http://other.example.test/abs', 'http://other.example.test/abs'),
    ],
)
def test_client_resolves_urls(base_url: str, path: str, expected: str) -> None:
    transport = MockTransport([MockResponse(response=json_response({}))])
    HttpClient(base_url=base_url, transport=transport).get(path)
    assert transport.requests[0].url == expected


def test_client_relative_path_error_names_the_path() -> None:
    with pytest.raises(ValueError, match="path='v1/items'"):
        HttpClient(transport=MockTransport()).get('v1/items')


def test_client_merges_headers_with_request_precedence() -> None:
    transport = MockTransport([MockResponse(response=json_response({}))])
    client = _client(transport, default_headers={'Accept': 'application/json', 'X-Env': 'test'})
    client.request(
        'delete',
        '/v1/items/1',
        headers={'X-Env': 'override', 'X-Request-ID': 'caller-id', 'Idempotency-Key': 'hdr'},
        correlation_id='ignored-id',
        idempotency_key='ignored-key',
    )
    sent = transport.requests[0]
    assert sent.method == 'DELETE'
    assert sent.headers == {
        'Accept': 'application/json',
        'X-Env': 'override',
        'User-Agent': DEFAULT_USER_AGENT,
        'X-Request-ID': 'caller-id',
        'Idempotency-Key': 'hdr',
    }


def test_client_user_agent_defaults_and_overrides() -> None:
    transport = MockTransport()
    for _ in range(3):
        transport.enqueue(json_response({}))
    _client(transport).get('/a')
    _client(transport, user_agent='custom/2').get('/b')
    _client(transport, default_headers={'User-Agent': 'explicit/3'}, user_agent='lost').get('/c')
    agents = [r.headers['User-Agent'] for r in transport.requests]
    assert agents == ['maivn-tools/0.1', 'custom/2', 'explicit/3']


def test_client_generates_hex_correlation_id_and_omits_idempotency() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({}))
    transport.enqueue(json_response({}))
    client = _client(transport)
    client.get('/a')
    client.get('/b')
    first, second = (r.headers['X-Request-ID'] for r in transport.requests)
    assert len(first) == 32
    int(first, 16)
    assert first != second
    assert 'Idempotency-Key' not in transport.requests[0].headers


def test_client_timeout_default_and_override() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({}))
    transport.enqueue(json_response({}))
    client = _client(transport, timeout=7.0)
    client.get('/a')
    client.get('/b', timeout=1.5)
    assert [r.timeout for r in transport.requests] == [7.0, 1.5]


def test_client_verb_helpers_send_their_method() -> None:
    transport = MockTransport()
    for _ in range(5):
        transport.enqueue(json_response({}))
    client = _client(transport)
    client.get('/r')
    client.post('/r', json={'a': 1})
    client.put('/r', data=b'x')
    client.patch('/r', json={'b': 2})
    client.delete('/r')
    sent = transport.requests
    assert [r.method for r in sent] == ['GET', 'POST', 'PUT', 'PATCH', 'DELETE']
    assert sent[1].json_body == {'a': 1}
    assert sent[2].data == b'x'
    assert sent[3].json_body == {'b': 2}


def test_client_applies_query_auth_into_params() -> None:
    transport = MockTransport([MockResponse(response=json_response({}))])
    client = _client(transport, auth=ApiKeyAuth(TOKEN, query_param='api_key'))
    client.get('/v1/items', params={'limit': 10})
    sent = transport.requests[0]
    assert sent.params == {'limit': 10, 'api_key': TOKEN}
    assert 'Authorization' not in sent.headers


def test_client_does_not_mutate_caller_mappings() -> None:
    transport = MockTransport([MockResponse(response=json_response({}))])
    params = {'a': 1}
    headers = {'X-A': '1'}
    _client(transport, auth=ApiKeyAuth(TOKEN, header='X-Key')).get(
        '/x', params=params, headers=headers
    )
    assert params == {'a': 1}
    assert headers == {'X-A': '1'}
    assert transport.requests[0].headers['X-Key'] == TOKEN


# MARK: HttpClient retries and backoff


def test_client_retries_transport_errors_with_exponential_backoff() -> None:
    sleeps: list[float] = []
    transport = MockTransport()
    transport.enqueue_error(TransportError('connection reset'))
    transport.enqueue_error(RuntimeTimeoutError('slow'))
    transport.enqueue(json_response({'ok': True}))
    client = _client(
        transport,
        retry=RetryPolicy(max_attempts=3, initial_backoff_seconds=0.5, jitter=False),
        sleep=sleeps.append,
    )
    assert client.get('/x').json() == {'ok': True}
    assert sleeps == [0.5, 1.0]
    assert len(transport.requests) == 3


def test_client_raises_transport_error_when_budget_exhausted() -> None:
    sleeps: list[float] = []
    transport = MockTransport()
    transport.enqueue_error(TransportError('first'))
    transport.enqueue_error(TransportError('second'))
    client = _client(
        transport,
        retry=RetryPolicy(max_attempts=2, initial_backoff_seconds=0.25, jitter=False),
        sleep=sleeps.append,
    )
    with pytest.raises(TransportError, match='second'):
        client.get('/x')
    assert sleeps == [0.25]


def test_client_does_not_retry_non_retryable_connector_error() -> None:
    sleeps: list[float] = []
    transport = MockTransport()
    transport.enqueue_error(ConnectorError('redirect refused'))
    client = _client(transport, sleep=sleeps.append)
    with pytest.raises(ConnectorError, match='redirect refused'):
        client.get('/x')
    assert sleeps == []
    assert len(transport.requests) == 1


@pytest.mark.parametrize('status', [400, 401, 403, 404, 409, 422])
def test_client_does_not_retry_client_errors(status: int) -> None:
    sleeps: list[float] = []
    transport = MockTransport([MockResponse(response=json_response({}, status=status))])
    client = _client(transport, sleep=sleeps.append)
    with pytest.raises(ProviderError) as caught:
        client.get('/x')
    assert caught.value.status == status
    assert sleeps == []
    assert len(transport.requests) == 1


def test_client_returns_3xx_without_error() -> None:
    transport = MockTransport([MockResponse(response=text_response('moved', status=304))])
    assert _client(transport).get('/x').status == 304


def test_client_retry_after_invalid_falls_back_to_backoff() -> None:
    sleeps: list[float] = []
    transport = MockTransport()
    transport.enqueue(
        json_response({}, status=429, headers={'Retry-After': 'Wed, 21 Oct 2026 07:28:00 GMT'})
    )
    transport.enqueue(json_response({'ok': True}))
    client = _client(
        transport,
        retry=RetryPolicy(max_attempts=2, initial_backoff_seconds=1.5, jitter=False),
        sleep=sleeps.append,
    )
    client.get('/x')
    assert sleeps == [1.5]


def test_client_retry_after_is_capped_and_case_insensitive() -> None:
    sleeps: list[float] = []
    transport = MockTransport()
    transport.enqueue(json_response({}, status=429, headers={'retry-after': '120'}))
    transport.enqueue(json_response({}, status=429, headers={'RETRY-AFTER': '0'}))
    transport.enqueue(json_response({'ok': True}))
    client = _client(
        transport,
        retry=RetryPolicy(
            max_attempts=3, initial_backoff_seconds=9, max_backoff_seconds=30, jitter=False
        ),
        sleep=sleeps.append,
    )
    client.get('/x')
    assert sleeps == [30.0, 0.0]


def test_client_ignores_retry_after_on_5xx() -> None:
    sleeps: list[float] = []
    transport = MockTransport()
    transport.enqueue(json_response({}, status=503, headers={'Retry-After': '7'}))
    transport.enqueue(json_response({'ok': True}))
    client = _client(
        transport,
        retry=RetryPolicy(max_attempts=2, initial_backoff_seconds=0.75, jitter=False),
        sleep=sleeps.append,
    )
    client.get('/x')
    assert sleeps == [0.75]


def test_rate_limit_error_carries_retry_after_seconds() -> None:
    transport = MockTransport([MockResponse(response=json_response({}, status=429))])
    transport.enqueue(json_response({}, status=429, headers={'Retry-After': '2.5'}))
    client = _client(transport, retry=_no_retry())
    with pytest.raises(RateLimitError) as no_header:
        client.get('/x')
    assert no_header.value.retry_after_seconds is None
    with pytest.raises(RateLimitError) as with_header:
        client.get('/x')
    assert with_header.value.retry_after_seconds == 2.5


# MARK: HttpClient rate limiting


class _Clock:
    def __init__(self) -> None:
        self.now = 100.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def test_client_waits_for_rate_limit_tokens_before_sending() -> None:
    clock = _Clock()
    bucket = TokenBucket(RateLimitPolicy(requests_per_second=2, burst=1), now=clock)
    transport = MockTransport()
    for _ in range(3):
        transport.enqueue(json_response({}))
    client = _client(transport, rate_limit=bucket, sleep=clock.sleep)
    client.get('/a')
    client.get('/b')
    client.get('/c')
    assert clock.sleeps == [0.5, 0.5]
    assert len(transport.requests) == 3


def test_client_rate_limit_applies_to_each_retry_attempt() -> None:
    clock = _Clock()
    bucket = TokenBucket(RateLimitPolicy(requests_per_second=4, burst=1), now=clock)
    transport = MockTransport()
    transport.enqueue(json_response({}, status=500))
    transport.enqueue(json_response({'ok': True}))
    client = _client(
        transport,
        rate_limit=bucket,
        retry=RetryPolicy(max_attempts=2, initial_backoff_seconds=0.0, jitter=False),
        sleep=clock.sleep,
    )
    client.get('/x')
    # Backoff of 0 seconds, then a 0.25 second token wait before attempt two.
    assert clock.sleeps == [0.0, 0.25]


# MARK: HttpClient error normalization


def test_error_message_format_and_detail() -> None:
    response = json_response(
        {'error': 'missing'},
        status=404,
        headers={'X-Trace': 't1'},
        url=f'{BASE}/v1/items/9',
    )
    transport = MockTransport([MockResponse(response=response)])
    client = _client(transport, retry=_no_retry())
    with pytest.raises(NotFoundError) as caught:
        client.get('/v1/items/9')
    err = caught.value
    assert str(err) == f'HTTP 404 for {BASE}/v1/items/9: {{"error": "missing"}}'
    assert err.public_message() == str(err)
    assert err.status == 404
    assert err.detail == {
        'url': f'{BASE}/v1/items/9',
        'headers': {'Content-Type': 'application/json', 'X-Trace': 't1'},
    }


def test_error_message_marks_empty_body() -> None:
    transport = MockTransport([MockResponse(response=text_response('   \n', status=500))])
    with pytest.raises(RetryableError) as caught:
        _client(transport, retry=_no_retry()).get('/x')
    assert str(caught.value) == 'HTTP 500 for https://example.test/: <empty body>'


def test_error_message_truncates_long_bodies_to_200_chars() -> None:
    body = 'x' * 200
    longer = 'y' * 201
    transport = MockTransport()
    transport.enqueue(text_response(body, status=400))
    transport.enqueue(text_response(longer, status=400))
    client = _client(transport, retry=_no_retry())
    with pytest.raises(ValidationError) as exact:
        client.get('/x')
    assert str(exact.value).endswith(': ' + body)
    with pytest.raises(ValidationError) as truncated:
        client.get('/x')
    assert str(truncated.value).endswith(': ' + 'y' * 200 + '...')


def test_error_maps_unlisted_4xx_to_plain_provider_error() -> None:
    transport = MockTransport([MockResponse(response=text_response('gone', status=410))])
    with pytest.raises(ProviderError) as caught:
        _client(transport).get('/x')
    assert type(caught.value) is ProviderError
    assert len(transport.requests) == 1


def test_errors_never_carry_request_credentials() -> None:
    """Header credentials stay out of the message and the ``detail`` payload."""
    transport = MockTransport()
    transport.enqueue(text_response('denied', status=401))
    transport.enqueue_error(TransportError('network down'))
    client = _client(transport, auth=BearerTokenAuth(TOKEN), retry=_no_retry())
    with pytest.raises(AuthError) as caught:
        client.get('/v1/me')
    assert transport.requests[0].headers['Authorization'] == f'Bearer {TOKEN}'
    assert TOKEN not in str(caught.value)
    assert TOKEN not in repr(caught.value.detail)
    assert 'Authorization' not in caught.value.detail['headers']
    with pytest.raises(TransportError) as transport_failure:
        client.get('/v1/me')
    assert TOKEN not in str(transport_failure.value)


def test_transport_error_message_omits_header_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install(monkeypatch, urllib.error.URLError('connection refused'))
    client = HttpClient(
        base_url=BASE,
        transport=UrllibTransport(),
        auth=BearerTokenAuth(TOKEN),
        retry=_no_retry(),
    )
    with pytest.raises(TransportError) as caught:
        client.get('/v1/me')
    assert TOKEN not in str(caught.value)
    assert caught.value.detail == {}
