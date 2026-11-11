# pyright: strict
"""Characterization tests for the Pinecone connector (control plane + data plane)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.pinecone import PineconeToolSet
from maivn_tools.testing import MockTransport, json_response

_CONTROL = 'https://control.example.test'
_HOST = 'https://idx-abc.svc.example.test'


def _pc(*bodies: Any, index_host: str | None = _HOST + '/') -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    tool = PineconeToolSet(
        api_key='pc-secret',
        index_host=index_host,
        control_plane_url=_CONTROL + '/',
        transport=transport,
    )
    return tool, transport


def _vals(*values: Any) -> list[Any]:
    return list(values)


def test_constructor_headers_and_plane_separation() -> None:
    with pytest.raises(ValueError, match='api_key is required'):
        PineconeToolSet(api_key='')
    tool, transport = _pc({'indexes': []}, {})
    tool.list_indexes()
    tool.describe_index_stats()
    control, data = transport.requests
    assert control.url == f'{_CONTROL}/indexes'
    assert data.url == f'{_HOST}/describe_index_stats'
    for request in (control, data):
        assert request.headers['Api-Key'] == 'pc-secret'
        assert request.headers['X-Pinecone-API-Version'] == '2025-10'
    assert tool.client is tool.client
    default = MockTransport()
    default.enqueue(json_response({'indexes': []}))
    PineconeToolSet(api_key='k', transport=default).list_indexes()
    assert default.requests[0].url == 'https://api.pinecone.io/indexes'


def test_data_plane_requires_index_host() -> None:
    tool, transport = _pc(index_host=None)
    calls = [
        tool.describe_index_stats,
        lambda: tool.upsert(vectors=[{'id': '1', 'values': [0.1]}]),
        lambda: tool.query(top_k=1, id='1'),
        lambda: tool.fetch(ids=['1']),
        lambda: tool.delete_vectors(ids=['1']),
        lambda: tool.update_vector(id='1'),
    ]
    for call in calls:
        with pytest.raises(ValueError, match='index_host must be set in the constructor'):
            call()
    assert transport.requests == []


def test_list_indexes_summary_and_odd_payloads() -> None:
    record = {
        'name': 'docs',
        'dimension': 1536,
        'metric': 'cosine',
        'status': {'ready': True, 'state': 'Ready'},
        'host': 'docs-abc.svc.pinecone.io',
        'spec': {'serverless': {'cloud': 'aws', 'region': 'us-east-1'}},
    }
    tool, _ = _pc(
        {'indexes': [record, 'junk', {'status': 'odd'}]},
        {'indexes': [record]},
        {'indexes': 'oops'},
        ['not', 'a', 'dict'],
    )
    result = tool.list_indexes(include_ids=True)
    assert result['indexes'][0] == {
        'index_ref': 'index_1',
        'name': 'docs',
        'dimension': 1536,
        'metric': 'cosine',
        'status': 'Ready',
        'host': 'docs-abc.svc.pinecone.io',
        'spec': {'serverless': {'cloud': 'aws', 'region': 'us-east-1'}},
        'raw': record,
    }
    assert result['indexes'][1] == {
        'index_ref': 'index_3',
        'name': '',
        'dimension': None,
        'metric': '',
        'status': '',
        'host': '',
        'spec': {},
        'raw': {'status': 'odd'},
    }
    assert 'raw' not in tool.list_indexes()['indexes'][0]
    assert tool.list_indexes() == {'indexes': []}
    assert tool.list_indexes() == {'indexes': []}


def test_describe_and_delete_index_name_resolution() -> None:
    tool, transport = _pc(*[{}] * 8)
    tool.describe_index('docs')
    tool.describe_index({'name': 'a', 'index_name': 'ignored'})
    tool.describe_index({'index_name': 'b'})
    tool.describe_index([{}, 'c'])
    assert tool.delete_index('docs') == {'name': 'docs', 'deleted': True, 'status': 200}
    tool.delete_index({'name': 'd'})
    tool.delete_index(('e',))
    got = [(r.method, r.url.removeprefix(_CONTROL)) for r in transport.requests[:7]]
    assert got == [
        ('GET', '/indexes/docs'),
        ('GET', '/indexes/a'),
        ('GET', '/indexes/b'),
        ('GET', '/indexes/c'),
        ('DELETE', '/indexes/docs'),
        ('DELETE', '/indexes/d'),
        ('DELETE', '/indexes/e'),
    ]
    for bad in _vals('', {}, {'name': 5}, [], [{}], None, 5):
        with pytest.raises(ValueError, match='name is required'):
            tool.describe_index(bad)
        with pytest.raises(ValueError, match='name is required'):
            tool.delete_index(bad)
    assert len(transport.requests) == 7


def test_create_index_bodies_and_validation() -> None:
    tool, transport = _pc({}, {}, {}, {}, {})
    tool.create_index(name='docs', dimension=3)
    tool.create_index(
        name='docs',
        dimension=3,
        metric='dotproduct',
        spec={'serverless': {'cloud': 'aws', 'region': 'us-east-1'}},
        deletion_protection='enabled',
    )
    for metric in ('cosine', 'euclidean', 'dotproduct'):
        tool.create_index(name='docs', dimension=1, metric=metric)
    assert (transport.requests[0].method, transport.requests[0].url) == (
        'POST',
        f'{_CONTROL}/indexes',
    )
    assert transport.requests[0].json_body == {
        'name': 'docs',
        'dimension': 3,
        'metric': 'cosine',
        'deletion_protection': 'disabled',
    }
    assert transport.requests[1].json_body == {
        'name': 'docs',
        'dimension': 3,
        'metric': 'dotproduct',
        'deletion_protection': 'enabled',
        'spec': {'serverless': {'cloud': 'aws', 'region': 'us-east-1'}},
    }
    with pytest.raises(ValueError, match='name and a positive dimension are required'):
        tool.create_index(name='', dimension=3)
    with pytest.raises(ValueError, match='name and a positive dimension are required'):
        tool.create_index(name='docs', dimension=0)
    with pytest.raises(ValueError, match='metric must be cosine/euclidean/dotproduct'):
        tool.create_index(name='docs', dimension=3, metric='manhattan')
    assert len(transport.requests) == 5


def test_data_plane_request_bodies() -> None:
    tool, transport = _pc(*[{'ok': True}] * 9)
    vectors = [{'id': 'v1', 'values': [0.1, 0.2], 'metadata': {'k': 'v'}}]
    tool.upsert(vectors=vectors)
    tool.upsert(vectors=vectors, namespace='ns')
    tool.query(vector=[0.1, 0.2])
    tool.query(
        top_k=3,
        id='v1',
        namespace='ns',
        filter={'k': {'$eq': 'v'}},
        include_values=True,
        include_metadata=False,
    )
    tool.fetch(ids=['v1', 'v2'])
    tool.fetch(ids=['v1'], namespace='ns')
    tool.update_vector(id='v1', values=[0.3], set_metadata={'k': 'w'}, namespace='ns')
    tool.update_vector(id='v1')
    got = [
        (r.method, r.url.removeprefix(_HOST), r.params, r.json_body) for r in transport.requests[:8]
    ]
    assert got == [
        ('POST', '/vectors/upsert', {}, {'vectors': vectors}),
        ('POST', '/vectors/upsert', {}, {'vectors': vectors, 'namespace': 'ns'}),
        (
            'POST',
            '/query',
            {},
            {'topK': 10, 'includeValues': False, 'includeMetadata': True, 'vector': [0.1, 0.2]},
        ),
        (
            'POST',
            '/query',
            {},
            {
                'topK': 3,
                'includeValues': True,
                'includeMetadata': False,
                'id': 'v1',
                'namespace': 'ns',
                'filter': {'k': {'$eq': 'v'}},
            },
        ),
        ('GET', '/vectors/fetch', {'ids': ['v1', 'v2']}, None),
        ('GET', '/vectors/fetch', {'ids': ['v1'], 'namespace': 'ns'}, None),
        (
            'POST',
            '/vectors/update',
            {},
            {'id': 'v1', 'values': [0.3], 'setMetadata': {'k': 'w'}, 'namespace': 'ns'},
        ),
        ('POST', '/vectors/update', {}, {'id': 'v1'}),
    ]


def test_delete_vectors_bodies() -> None:
    tool, transport = _pc({}, {}, {}, {})
    tool.delete_vectors(ids=['v1'])
    tool.delete_vectors(delete_all=True, namespace='ns')
    tool.delete_vectors(filter={'k': 'v'})
    tool.delete_vectors(ids=['v1'], namespace='ns', filter={'k': 'v'}, delete_all=False)
    bodies = [r.json_body for r in transport.requests]
    assert bodies == [
        {'deleteAll': False, 'ids': ['v1']},
        {'deleteAll': True, 'namespace': 'ns'},
        {'deleteAll': False, 'filter': {'k': 'v'}},
        {'deleteAll': False, 'ids': ['v1'], 'namespace': 'ns', 'filter': {'k': 'v'}},
    ]
    assert all(r.url == f'{_HOST}/vectors/delete' for r in transport.requests)
    with pytest.raises(ValueError, match='Provide ids, filter, or delete_all=True'):
        tool.delete_vectors()
    with pytest.raises(ValueError, match='Provide ids, filter, or delete_all=True'):
        tool.delete_vectors(ids=[], filter={})


def test_validation_errors() -> None:
    tool, transport = _pc()
    calls = [
        (lambda: tool.upsert(vectors=[]), 'vectors must be non-empty'),
        (lambda: tool.query(top_k=0, id='1'), 'top_k must be positive'),
        (tool.query, 'Provide exactly one of vector or id'),
        (lambda: tool.query(vector=[0.1], id='1'), 'Provide exactly one of vector or id'),
        (lambda: tool.fetch(ids=[]), 'ids must be non-empty'),
        (lambda: tool.update_vector(id=''), 'id is required'),
    ]
    for call, match in calls:
        with pytest.raises(ValueError, match=match):
            call()
    assert transport.requests == []
