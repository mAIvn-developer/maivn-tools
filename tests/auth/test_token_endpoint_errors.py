# pyright: strict
"""Token-endpoint rejections are value-free; code exchanges are never retried (U06-D26)."""

from __future__ import annotations

import pytest

from maivn_tools.auth.oauth_flow import OAuth2EndpointConfig, OAuth2Flow, OAuth2ProviderError
from maivn_tools.runtime.errors import ProviderError
from maivn_tools.testing import MockTransport, json_response, text_response

ENDPOINTS = OAuth2EndpointConfig(
    authorize_url='https://auth.example.test/authorize',
    token_url='https://auth.example.test/token',
    device_authorization_url='https://auth.example.test/device',
)
TOKEN = {'access_token': 'at', 'token_type': 'Bearer', 'expires_in': 3600}


def _no_sleep(_seconds: float) -> None:
    return None


def _flow(transport: MockTransport) -> OAuth2Flow:
    return OAuth2Flow(
        client_id='client-1',
        client_secret='client-secret',
        endpoints=ENDPOINTS,
        transport=transport,
    )


@pytest.mark.parametrize(('status', 'code'), [(400, 'invalid_grant'), (401, 'invalid_client')])
def test_rfc6749_error_responses_become_value_free_provider_errors(status: int, code: str) -> None:
    transport = MockTransport()
    transport.enqueue(
        json_response(
            {'error': code, 'error_description': 'refresh_token=do-not-leak was revoked'},
            status=status,
        )
    )

    with pytest.raises(OAuth2ProviderError) as caught:
        _flow(transport).refresh('rt-secret')

    error = caught.value
    assert error.code == code
    assert str(error) == 'OAuth token endpoint rejected the grant'
    assert error.__cause__ is None
    assert error.__context__ is None
    assert len(transport.requests) == 1


def test_a_rejection_without_a_usable_code_carries_none() -> None:
    transport = MockTransport()
    transport.enqueue(text_response('<html>refresh_token=do-not-leak</html>', status=400))

    with pytest.raises(OAuth2ProviderError) as caught:
        _flow(transport).refresh('rt-secret')

    assert caught.value.code is None
    assert caught.value.__context__ is None


def test_device_polling_reports_authorization_pending_as_a_code() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({'error': 'authorization_pending'}, status=400))

    with pytest.raises(OAuth2ProviderError) as caught:
        _flow(transport).poll_device_code('device-secret')

    assert caught.value.code == 'authorization_pending'


def test_an_authorization_code_exchange_is_sent_once_even_on_a_server_error() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({'error': 'temporarily_unavailable'}, status=503))
    transport.enqueue(json_response(TOKEN))

    with pytest.raises(ProviderError):
        _flow(transport).exchange_code('code-1', redirect_uri='https://app.example.test/cb')

    assert len(transport.requests) == 1


def test_refresh_is_not_replayed_after_a_server_error() -> None:
    # A token POST that reached the server may have rotated the refresh token (U06-D37).
    transport = MockTransport()
    transport.enqueue(json_response({'error': 'temporarily_unavailable'}, status=503))
    transport.enqueue(json_response(TOKEN))
    flow = _flow(transport)
    flow._http._sleep = _no_sleep  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]

    with pytest.raises(ProviderError) as raised:
        flow.refresh('rt-secret')

    assert 'rt-secret' not in str(raised.value)
    assert len(transport.requests) == 1
