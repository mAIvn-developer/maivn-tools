# pyright: strict
"""Jira v3 text fields are sent as Atlassian Document Format (U06-D18)."""

from __future__ import annotations

from typing import Any

from maivn_tools.connectors.jira import JiraToolSet
from maivn_tools.testing import MockTransport, json_response


def _doc(*lines: str) -> dict[str, Any]:
    return {
        'type': 'doc',
        'version': 1,
        'content': [
            {'type': 'paragraph', 'content': [{'type': 'text', 'text': line}]} for line in lines
        ],
    }


def _jira(count: int) -> tuple[JiraToolSet, MockTransport]:
    transport = MockTransport()
    for _ in range(count):
        transport.enqueue(json_response({'id': '1'}))
    toolset = JiraToolSet(
        base_url='https://acme.atlassian.example.test',
        email='e@x.test',
        api_token='t',
        transport=transport,
    )
    return toolset, transport


def test_plain_text_becomes_a_minimal_adf_document() -> None:
    jira, transport = _jira(4)

    jira.create_issue(
        project_key='OPS', summary='S', issue_type='Task', description='Line one\n\nLine two'
    )
    jira.add_comment('OPS-1', 'Looks good')
    jira.update_comment('OPS-1', '10001', 'Edited')
    jira.add_worklog('OPS-1', time_spent='1h', comment='Paired on it')

    create, comment, update, worklog = transport.requests
    assert create.json_body['fields']['description'] == _doc('Line one', 'Line two')
    assert comment.json_body == {'body': _doc('Looks good')}
    assert update.json_body == {'body': _doc('Edited')}
    assert worklog.json_body['comment'] == _doc('Paired on it')


def test_an_adf_document_passes_through_unchanged() -> None:
    jira, transport = _jira(1)
    rich = _doc('Already ADF')

    jira.add_comment('OPS-1', rich)  # type: ignore[arg-type]

    assert transport.requests[0].json_body == {'body': rich}
