# pyright: strict
"""A request that may already have taken effect is not sent again (U06-D37, GR-U06-3).

GET, HEAD, OPTIONS, PUT and DELETE retry as before. Any other method is
retried only when it carries the idempotency header the connector declares,
or when the transport failed before sending any byte of it.
"""

from __future__ import annotations

import http.client
import io
import socket
import ssl
import urllib.error
import urllib.request
from typing import Any

import pytest

from maivn_tools.runtime.errors import ProviderError, TransportError
from maivn_tools.runtime.errors import TimeoutError as ConnectorTimeout
from maivn_tools.runtime.http import (
    HttpClient,
    HttpRequest,
    HttpResponse,
    HttpTransport,
    UrllibTransport,
)


class _Scripted(HttpTransport):
    """Answers each send with the next scripted outcome (an exception or a status)."""

    def __init__(self, *outcomes: BaseException | int) -> None:
        self.outcomes = list(outcomes)
        self.sent: list[HttpRequest] = []

    def send(self, request: HttpRequest) -> HttpResponse:
        self.sent.append(request)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return HttpResponse(status=outcome, headers={}, body=b'{}', url=request.url)


def _client(transport: _Scripted, **kwargs: Any) -> HttpClient:
    return HttpClient(
        base_url='https://api.example.test', transport=transport, sleep=lambda _s: None, **kwargs
    )


def _not_sent() -> TransportError:
    return TransportError('connection refused', request_sent=False)


def test_a_post_that_times_out_after_sending_is_sent_exactly_once() -> None:
    transport = _Scripted(ConnectorTimeout('read timed out'), 200)

    with pytest.raises(ConnectorTimeout):
        _client(transport).post('/orders', json={'qty': 1})

    assert len(transport.sent) == 1


def test_a_post_answered_with_a_server_error_is_not_sent_again() -> None:
    transport = _Scripted(503, 200)

    with pytest.raises(ProviderError):
        _client(transport).post('/orders', json={'qty': 1})

    assert len(transport.sent) == 1


def test_a_post_carrying_the_declared_idempotency_header_is_retried() -> None:
    transport = _Scripted(ConnectorTimeout('read timed out'), 503, 200)
    client = _client(transport, idempotency_header='Idempotency-Key')

    response = client.post('/orders', json={'qty': 1}, idempotency_key='k-1')

    assert response.status == 200
    assert len(transport.sent) == 3


def test_a_declared_header_the_request_does_not_carry_does_not_allow_a_retry() -> None:
    transport = _Scripted(ConnectorTimeout('read timed out'), 200)

    with pytest.raises(ConnectorTimeout):
        _client(transport, idempotency_header='Idempotency-Key').post('/orders', json={})

    assert len(transport.sent) == 1


def test_a_post_that_was_never_sent_is_retried() -> None:
    transport = _Scripted(_not_sent(), 200)

    assert _client(transport).patch('/orders/1', json={}).status == 200
    assert len(transport.sent) == 2


@pytest.mark.parametrize('method', ['GET', 'HEAD', 'OPTIONS', 'PUT', 'DELETE'])
def test_replay_safe_methods_retry_as_before(method: str) -> None:
    transport = _Scripted(ConnectorTimeout('read timed out'), 503, 200)

    assert _client(transport).request(method, '/x').status == 200
    assert len(transport.sent) == 3


@pytest.mark.parametrize(
    ('reason', 'sent'),
    [
        (socket.gaierror(11001, 'getaddrinfo failed'), False),
        (ConnectionRefusedError(10061, 'refused'), False),
        (ssl.SSLCertVerificationError(1, 'certificate verify failed'), False),
        (ConnectionResetError(10054, 'reset'), True),
        (BrokenPipeError(32, 'broken pipe'), True),
    ],
)
def test_the_urllib_transport_says_whether_the_request_left(
    reason: OSError, sent: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    transport = UrllibTransport()

    def _fail(*_args: object, **_kwargs: object) -> object:
        raise urllib.error.URLError(reason)

    monkeypatch.setattr(transport._opener, 'open', _fail)  # pyright: ignore[reportPrivateUsage]  # noqa: SLF001
    request = HttpRequest(method='POST', url='https://api.example.test/x', headers={}, params={})

    with pytest.raises(TransportError) as raised:
        transport.send(request)

    assert raised.value.request_sent is sent


def test_a_transport_error_is_assumed_sent_unless_the_transport_says_otherwise() -> None:
    assert TransportError('boom').request_sent is True


def test_a_refused_hop_after_a_redirect_still_counts_as_sent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The first hop answered 302, so the POST already reached the server
    # (security review of aa6fd16).
    transport = UrllibTransport()
    handlers: list[urllib.request.BaseHandler] = transport._opener.handlers  # pyright: ignore[reportPrivateUsage, reportUnknownMemberType, reportAttributeAccessIssue, reportUnknownVariableType]  # noqa: SLF001
    (redirects,) = [h for h in handlers if isinstance(h, urllib.request.HTTPRedirectHandler)]  # pyright: ignore[reportUnknownVariableType]

    def _redirect_then_refuse(request: urllib.request.Request, **_kwargs: object) -> object:
        redirects.redirect_request(
            request,
            io.BytesIO(),
            302,
            'Found',
            http.client.HTTPMessage(),
            'https://api.example.test/next',
        )
        raise urllib.error.URLError(ConnectionRefusedError(10061, 'refused'))

    monkeypatch.setattr(transport._opener, 'open', _redirect_then_refuse)  # pyright: ignore[reportPrivateUsage]  # noqa: SLF001
    request = HttpRequest(
        method='POST', url='https://api.example.test/charge', headers={}, params={}, data=b'x'
    )

    with pytest.raises(TransportError) as raised:
        transport.send(request)

    assert raised.value.request_sent is True


def test_a_blank_idempotency_value_does_not_allow_a_retry() -> None:
    transport = _Scripted(503, 200)

    with pytest.raises(ProviderError):
        _client(transport, idempotency_header='Idempotency-Key').post(
            '/orders', json={}, headers={'Idempotency-Key': ' '}
        )

    assert len(transport.sent) == 1
