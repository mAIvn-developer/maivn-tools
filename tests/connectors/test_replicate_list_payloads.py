# pyright: strict
"""Replicate list tools tolerate a bare JSON list (U06-D11)."""

from __future__ import annotations

import pytest

from maivn_tools.connectors.replicate import ReplicateToolSet
from maivn_tools.testing import MockTransport, json_response


@pytest.mark.parametrize(
    ('tool', 'key'),
    [
        ('list_models', 'models'),
        ('list_predictions', 'predictions'),
        ('list_deployments', 'deployments'),
    ],
)
def test_a_list_payload_yields_an_empty_page(tool: str, key: str) -> None:
    transport = MockTransport()
    transport.enqueue(json_response([]))
    replicate = ReplicateToolSet(api_token='r8_x', transport=transport)

    result = getattr(replicate, tool)()

    assert result == {key: [], 'next': None}
