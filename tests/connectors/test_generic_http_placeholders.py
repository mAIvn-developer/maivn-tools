# pyright: strict
"""Generic HTTP path placeholders cannot change the endpoint or host (U06-D30)."""

from __future__ import annotations

import pytest

from maivn_tools.auth.bearer import BearerTokenAuth
from maivn_tools.connectors.generic_api import GenericHttpConnector, HttpEndpoint
from maivn_tools.core.metadata import AuthMode, ProviderMetadata
from maivn_tools.testing import MockTransport, json_response

METADATA = ProviderMetadata(
    name='example', display_name='Example', version='0.1.0', auth_modes=(AuthMode.BEARER,)
)


def _tool(path: str) -> tuple[object, MockTransport]:
    transport = MockTransport()
    transport.enqueue(json_response({}))
    connector = GenericHttpConnector(
        metadata=METADATA,
        base_url='https://api.example.test',
        auth=BearerTokenAuth('SECRET'),
        transport=transport,
        endpoints=[HttpEndpoint(name='tool', method='GET', path=path)],
    )
    return connector.tools()[0], transport


def test_a_placeholder_value_stays_one_segment() -> None:
    tool, transport = _tool('/users/{uid}/profile')

    tool(uid='../admin?x=1#')  # type: ignore[operator]

    assert transport.requests[0].url == (
        'https://api.example.test/users/..%2Fadmin%3Fx%3D1%23/profile'
    )


def test_a_leading_placeholder_cannot_name_another_host() -> None:
    tool, transport = _tool('{res}/list')

    tool(res='https://evil.example/steal')  # type: ignore[operator]

    assert transport.requests[0].url.startswith('https://api.example.test/')
    assert 'evil.example/' not in transport.requests[0].url


@pytest.mark.parametrize('value', ['..', '.'])
def test_dot_segments_are_refused_before_any_request(value: str) -> None:
    tool, transport = _tool('/users/{uid}')

    with pytest.raises(ValueError, match='path segment'):
        tool(uid=value)  # type: ignore[operator]

    assert transport.requests == []
