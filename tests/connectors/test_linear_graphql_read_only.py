# pyright: strict
"""Linear's READ graphql tool refuses mutations (U06-D32)."""

from __future__ import annotations

import pytest

from maivn_tools.connectors.linear import LinearToolSet
from maivn_tools.testing import MockTransport, json_response


def _linear() -> tuple[LinearToolSet, MockTransport]:
    transport = MockTransport()
    transport.enqueue(json_response({'data': {'viewer': {'id': 'u1'}}}))
    return LinearToolSet(api_key='k', transport=transport), transport


@pytest.mark.parametrize(
    'document',
    [
        'mutation { issueArchive(id: "1") { success } }',
        '  MUTATION Archive { issueArchive(id: "1") { success } }',
        'query Q { viewer { id } }\nmutation M { issueDelete(id: "1") { success } }',
        'subscription { issueUpdates { id } }',
        '# a comment with { braces\nmutation { issueDelete(id: "1") { success } }',
        # GraphQL also ends a comment at a carriage return (review of 299d6da).
        '# comment\rmutation { issueDelete(id: "1") { success } }',
        # Unbalanced documents are refused rather than guessed at.
        '} mutation { issueDelete(id: "1") { success } }',
        'query { viewer { id }',
    ],
)
def test_mutation_documents_are_refused_before_any_request(document: str) -> None:
    linear, transport = _linear()

    with pytest.raises(ValueError, match='read-only'):
        linear.graphql(document)

    assert transport.requests == []


@pytest.mark.parametrize(
    'document',
    [
        '{ viewer { id } }',
        'query Viewer { viewer { id name } }',
        'query { issues(filter: { title: { contains: "mutation" } }) { nodes { id } } }',
        '# mutation in a comment\nquery { viewer { id } }',
        'fragment F on User { id }\nquery { viewer { ...F } }',
    ],
)
def test_read_documents_still_run(document: str) -> None:
    linear, transport = _linear()

    linear.graphql(document)

    assert len(transport.requests) == 1
