# pyright: strict
"""Characterization tests for ``maivn_tools.testing`` (the MockTransport test double)."""

from __future__ import annotations

import pytest

from maivn_tools.runtime import HttpRequest, HttpResponse, RetryableError
from maivn_tools.testing import (
    MockResponse,
    MockTransport,
    RecordedRequest,
    json_response,
    text_response,
)


def _request(method: str = 'GET', url: str = 'https://api.example.test/x') -> HttpRequest:
    return HttpRequest(
        method, url, headers={'A': '1'}, params={'p': 1}, json={'j': 1}, data=b'd', timeout=2.0
    )


def test_transport_records_a_snapshot_of_each_request() -> None:
    transport = MockTransport([MockResponse(response=json_response({'ok': True}))])
    request = _request()
    response = transport.send(request)
    request.headers['A'] = 'mutated'
    request.params['p'] = 2
    assert response.json() == {'ok': True}
    assert transport.requests == [
        RecordedRequest(
            method='GET',
            url='https://api.example.test/x',
            headers={'A': '1'},
            params={'p': 1},
            json_body={'j': 1},
            data=b'd',
            timeout=2.0,
        )
    ]
    transport.requests.clear()
    assert len(transport.requests) == 1


def test_enqueue_accepts_bare_responses_and_factories_in_fifo_order() -> None:
    transport = MockTransport()
    transport.enqueue(text_response('first'))
    transport.enqueue(
        MockResponse(response=lambda req: text_response(f'echo {req.method} {req.url}'))
    )
    assert transport.send(_request()).text() == 'first'
    assert transport.send(_request('POST')).text() == 'echo POST https://api.example.test/x'


def test_enqueue_error_raises_the_given_exception() -> None:
    transport = MockTransport()
    error = RetryableError('upstream down')
    transport.enqueue_error(error)
    with pytest.raises(RetryableError) as caught:
        transport.send(_request())
    assert caught.value is error
    assert len(transport.requests) == 1


def test_mock_response_raise_error_and_validation() -> None:
    error = ValueError('boom')
    with pytest.raises(ValueError, match='boom'):
        MockResponse(raise_error=error).resolve(_request())
    with pytest.raises(ValueError, match="exactly one of 'response' or 'raise_error'"):
        MockResponse()
    with pytest.raises(ValueError, match="exactly one of 'response' or 'raise_error'"):
        MockResponse(response=text_response('x'), raise_error=error)


def test_match_predicate_mismatch_and_empty_queue_messages() -> None:
    transport = MockTransport(
        [MockResponse(response=text_response('x'), match=lambda req: req.method == 'POST')]
    )
    with pytest.raises(
        AssertionError, match=r'did not match request: GET https://api.example.test/x'
    ):
        transport.send(_request())
    with pytest.raises(AssertionError, match=r'no queued response for DELETE https://h.test/'):
        transport.send(_request('DELETE', 'https://h.test/'))
    assert [r.method for r in transport.requests] == ['GET', 'DELETE']


def test_response_builders() -> None:
    json_resp = json_response(
        {'a': [1, 'é']}, status=201, headers={'X-Id': '7'}, url='https://h.test/j'
    )
    assert isinstance(json_resp, HttpResponse)
    assert (json_resp.status, json_resp.url) == (201, 'https://h.test/j')
    assert dict(json_resp.headers) == {'Content-Type': 'application/json', 'X-Id': '7'}
    assert json_resp.body == b'{"a": [1, "\\u00e9"]}'
    text = text_response('héllo', status=404, headers={'Content-Type': 'text/csv'})
    assert dict(text.headers) == {'Content-Type': 'text/csv'}
    assert text.body == 'héllo'.encode()
    assert (text.status, text.url) == (404, 'https://example.test/')
    default = text_response('x')
    assert dict(default.headers) == {'Content-Type': 'text/plain; charset=utf-8'}
    assert json_response(None).status == 200
