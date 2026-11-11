# pyright: strict
"""1Password's heartbeat can report a dead server (U06-D28)."""

from __future__ import annotations

from maivn_tools.connectors.onepassword import OnePasswordToolSet
from maivn_tools.runtime.errors import TransportError
from maivn_tools.runtime.retries import RetryPolicy
from maivn_tools.testing import MockTransport, json_response


def _toolset(transport: MockTransport) -> OnePasswordToolSet:
    toolset = OnePasswordToolSet(
        base_url='https://connect.example.test', access_token='t', transport=transport
    )
    toolset.client._retry = RetryPolicy(max_attempts=1)  # pyright: ignore[reportPrivateUsage]  # noqa: SLF001
    return toolset


def test_an_error_status_is_reported_as_not_alive() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({'message': 'down'}, status=503))

    assert _toolset(transport).get_heartbeat() == {'status': 503, 'alive': False}


def test_an_unreachable_server_is_reported_as_not_alive() -> None:
    transport = MockTransport()
    transport.enqueue_error(TransportError('connection refused'))

    assert _toolset(transport).get_heartbeat() == {'status': None, 'alive': False}


def test_a_healthy_server_is_alive() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({}, status=200))

    assert _toolset(transport).get_heartbeat() == {'status': 200, 'alive': True}
