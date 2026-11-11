# pyright: strict
"""Azure DevOps field names are JSON Pointer tokens, not URL segments (U06-D2 follow-up)."""

from __future__ import annotations

import json
from typing import Any

from maivn_tools.connectors.azure_devops import AzureDevOpsToolSet
from maivn_tools.testing import MockTransport, json_response


def _paths() -> tuple[AzureDevOpsToolSet, MockTransport]:
    transport = MockTransport()
    for _ in range(2):
        transport.enqueue(json_response({}))
    return AzureDevOpsToolSet(organization='acme', pat='pat-fake', transport=transport), transport


def _ops(transport: MockTransport, index: int) -> list[dict[str, Any]]:
    return json.loads((transport.requests[index].data or b'[]').decode())


def test_field_names_are_escaped_as_rfc_6901_tokens() -> None:
    devops, transport = _paths()

    devops.update_work_item(7, {'Custom.A/B~C': 1, 'System.Title': 't'})
    devops.create_work_item('proj', type='Bug', title='t', extra_fields={'Custom.Odd Name': 2})

    assert [op['path'] for op in _ops(transport, 0)] == [
        '/fields/Custom.A~1B~0C',
        '/fields/System.Title',
    ]
    assert '/fields/Custom.Odd Name' in [op['path'] for op in _ops(transport, 1)]
