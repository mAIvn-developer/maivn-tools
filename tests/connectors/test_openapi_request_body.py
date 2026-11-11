# pyright: strict
"""OpenAPI request bodies are sent as the body, not wrapped (U06-D34)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.generic_api import (
    GenericHttpConnector,
    HttpEndpoint,
    OpenAPIConnector,
)
from maivn_tools.core.metadata import AuthMode, ProviderMetadata
from maivn_tools.testing import MockTransport, json_response

METADATA = ProviderMetadata(
    name='pets', display_name='Pets', version='0.1.0', auth_modes=(AuthMode.NONE,)
)
DOCUMENT: dict[str, Any] = {
    'openapi': '3.0.0',
    'paths': {
        '/pets': {
            'post': {'operationId': 'createPet', 'requestBody': {'content': {}}},
        },
    },
}


def test_the_request_body_value_is_the_json_body() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({'id': 1}))
    connector = GenericHttpConnector(
        metadata=METADATA,
        base_url='https://pets.example.test',
        endpoints=OpenAPIConnector(DOCUMENT).endpoints(),
        transport=transport,
    )
    (create_pet,) = connector.tools()

    create_pet(body={'name': 'rex', 'tag': 'dog'})

    assert transport.requests[0].json_body == {'name': 'rex', 'tag': 'dog'}


def test_a_field_named_body_still_works_for_hand_written_endpoints() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({}))
    connector = GenericHttpConnector(
        metadata=METADATA,
        base_url='https://api.example.test',
        endpoints=[HttpEndpoint(name='comment', method='POST', path='/c', body_params=('body',))],
        transport=transport,
    )
    (comment,) = connector.tools()

    comment(body='Looks good')

    assert transport.requests[0].json_body == {'body': 'Looks good'}


def test_body_param_is_refused_on_get_and_with_body_params() -> None:
    with pytest.raises(ValueError, match='body'):
        HttpEndpoint(name='x', method='GET', path='/x', body_param='body')
    with pytest.raises(ValueError, match='body'):
        HttpEndpoint(name='x', method='POST', path='/x', body_param='b', body_params=('c',))
