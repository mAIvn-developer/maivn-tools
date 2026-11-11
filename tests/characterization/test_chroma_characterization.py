# pyright: strict
"""Characterization tests for the Chroma connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.chroma import ChromaToolSet
from maivn_tools.testing import MockTransport, json_response

ROOT = 'http://chroma.test:8000'
BASE = f'{ROOT}/api/v2/tenants/default_tenant/databases/default_database'


def _chroma(*bodies: Any, **kwargs: Any) -> tuple[ChromaToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    options: dict[str, Any] = {'base_url': f'{ROOT}/'}
    options.update(kwargs)
    return ChromaToolSet(transport=transport, **options), transport


def test_auth_modes_tenant_and_database() -> None:
    chroma, transport = _chroma({'nanosecond heartbeat': 1})
    chroma.heartbeat()
    assert transport.requests[0].url == f'{ROOT}/api/v2/heartbeat'
    assert 'Authorization' not in transport.requests[0].headers
    assert chroma.client.auth is not None
    authed, authed_transport = _chroma({}, auth_token='chroma-token', tenant='t1', database='d1')
    authed.heartbeat()
    assert authed_transport.requests[0].headers['Authorization'] == 'Bearer chroma-token'
    scoped, scoped_transport = _chroma([], tenant='t1', database='d1')
    scoped.list_collections()
    assert scoped_transport.requests[0].url == f'{ROOT}/api/v2/tenants/t1/databases/d1/collections'
    with pytest.raises(ValueError, match='base_url is required'):
        ChromaToolSet(base_url='')
    local = MockTransport()
    local.enqueue(json_response({}))
    ChromaToolSet(transport=local).heartbeat()
    assert local.requests[0].url == 'http://localhost:8000/api/v2/heartbeat'


# MARK: - Collections


def test_list_collections_summaries() -> None:
    chroma, transport = _chroma(
        [
            {'id': 'c1', 'name': 'docs', 'metadata': {'k': 'v'}, 'dimension': 384},
            'junk',
            {'id': 'c3', 'name': 'bare'},
        ],
        {'not': 'a list'},
    )
    result = chroma.list_collections(include_ids=True)
    assert transport.requests[0].url == f'{BASE}/collections'
    assert result['collections'][0] == {
        'collection_ref': 'collection_1',
        'name': 'docs',
        'metadata': {'k': 'v'},
        'dimension': 384,
        'collection_id': 'c1',
    }
    assert result['collections'][1] == {
        'collection_ref': 'collection_3',
        'name': 'bare',
        'metadata': {},
        'dimension': None,
        'collection_id': 'c3',
    }
    assert chroma.list_collections() == {'collections': []}


def test_collection_summaries_hide_ids_by_default() -> None:
    chroma, _ = _chroma([{'id': 'c1', 'name': 'docs'}])
    assert 'collection_id' not in chroma.list_collections()['collections'][0]


_COLLECTION_IDS: list[tuple[Any, str]] = [
    ('c1', 'c1'),
    ({'id': 'c2'}, 'c2'),
    ({'collection_id': 'c3'}, 'c3'),
    ({'id': 5, 'collection_id': 'c4'}, 'c4'),
    ([{'x': 1}, {'id': 'c5'}], 'c5'),
    (('c6', 'other'), 'c6'),
]


@pytest.mark.parametrize(('candidate', 'expected'), _COLLECTION_IDS)
def test_collection_id_resolution(candidate: Any, expected: str) -> None:
    chroma, transport = _chroma({}, {'deleted': True})
    chroma.get_collection(candidate)
    assert transport.requests[0].url == f'{BASE}/collections/{expected}'


_BAD_COLLECTION_IDS: list[Any] = ['', {}, {'id': 5}, [], [{}], [''], None, 7]


@pytest.mark.parametrize('candidate', _BAD_COLLECTION_IDS)
def test_collection_id_failures_make_no_request(candidate: Any) -> None:
    chroma, transport = _chroma()
    with pytest.raises(ValueError, match='collection_id is required'):
        chroma.get_collection(candidate)
    with pytest.raises(ValueError, match='collection_id is required'):
        chroma.delete_collection(candidate)
    assert transport.requests == []


def test_create_and_delete_collection() -> None:
    chroma, transport = _chroma({'id': 'c1'}, {'id': 'c2'}, {})
    chroma.create_collection(
        name='docs',
        metadata={'hnsw:space': 'cosine'},
        get_or_create=True,
        configuration={'hnsw': {'space': 'cosine'}},
    )
    chroma.create_collection(name='plain')
    assert chroma.delete_collection({'id': 'c1'}) == {
        'collection_id': 'c1',
        'deleted': True,
        'status': 200,
    }
    full, plain, delete = transport.requests
    assert (full.method, full.url) == ('POST', f'{BASE}/collections')
    assert full.json_body == {
        'name': 'docs',
        'get_or_create': True,
        'metadata': {'hnsw:space': 'cosine'},
        'configuration': {'hnsw': {'space': 'cosine'}},
    }
    assert plain.json_body == {'name': 'plain', 'get_or_create': False}
    assert (delete.method, delete.url) == ('DELETE', f'{BASE}/collections/c1')
    with pytest.raises(ValueError, match='name is required'):
        chroma.create_collection(name='')


# MARK: - Records


def test_add_and_upsert() -> None:
    chroma, transport = _chroma({}, {}, {}, {})
    embeddings = [[0.1, 0.2], [0.3, 0.4]]
    chroma.add(
        collection_id='c1',
        ids=['a', 'b'],
        embeddings=embeddings,
        metadatas=[{'k': 1}, {'k': 2}],
        documents=['one', 'two'],
    )
    chroma.add(collection_id='c1', ids=['a', 'b'], embeddings=embeddings)
    chroma.upsert(
        collection_id='c1',
        ids=['a', 'b'],
        embeddings=embeddings,
        metadatas=[{}, {}],
        documents=['x', 'y'],
    )
    chroma.upsert(collection_id='c1', ids=['a', 'b'], embeddings=embeddings)
    add, add_bare, upsert, upsert_bare = transport.requests
    assert (add.method, add.url) == ('POST', f'{BASE}/collections/c1/add')
    assert add.json_body == {
        'ids': ['a', 'b'],
        'embeddings': embeddings,
        'metadatas': [{'k': 1}, {'k': 2}],
        'documents': ['one', 'two'],
    }
    assert add_bare.json_body == {'ids': ['a', 'b'], 'embeddings': embeddings}
    assert upsert.url == f'{BASE}/collections/c1/upsert'
    assert upsert.json_body['documents'] == ['x', 'y']
    assert upsert_bare.json_body == {'ids': ['a', 'b'], 'embeddings': embeddings}


def test_add_and_upsert_validation() -> None:
    chroma, transport = _chroma()
    for call in (chroma.add, chroma.upsert):
        with pytest.raises(ValueError, match='embeddings must have the same length as ids'):
            call(collection_id='c1', ids=['a'], embeddings=[[1.0], [2.0]])
        with pytest.raises(ValueError, match='collection_id and ids are required'):
            call(collection_id='', ids=['a'], embeddings=[[1.0]])
        with pytest.raises(ValueError, match='collection_id and ids are required'):
            call(collection_id='c1', ids=[], embeddings=[[1.0]])
        with pytest.raises(ValueError, match='embeddings is required'):
            call(collection_id='c1', ids=['a'], embeddings=[])
    assert transport.requests == []


def test_query_get_delete_and_count() -> None:
    chroma, transport = _chroma({}, {}, {}, {}, {}, {}, {})
    chroma.query(
        collection_id='c1',
        query_embeddings=[[0.1, 0.2]],
        n_results=3,
        where={'k': 'v'},
        where_document={'$contains': 'x'},
        include=['documents', 'distances'],
    )
    chroma.query(collection_id='c1', query_embeddings=[[0.1]])
    chroma.get_documents(
        collection_id='c1',
        ids=['a'],
        where={'k': 'v'},
        limit=5,
        offset=2,
        include=['metadatas'],
    )
    chroma.get_documents(collection_id='c1')
    chroma.delete_documents(collection_id='c1', ids=['a'])
    chroma.delete_documents(collection_id='c1', where={'k': 'v'})
    chroma.count_documents('c1')
    query, query_bare, get, get_bare, delete_ids, delete_where, count = transport.requests
    assert query.url == f'{BASE}/collections/c1/query'
    assert query.json_body == {
        'n_results': 3,
        'query_embeddings': [[0.1, 0.2]],
        'where': {'k': 'v'},
        'where_document': {'$contains': 'x'},
        'include': ['documents', 'distances'],
    }
    assert query_bare.json_body == {'n_results': 10, 'query_embeddings': [[0.1]]}
    assert get.url == f'{BASE}/collections/c1/get'
    assert get.json_body == {
        'ids': ['a'],
        'where': {'k': 'v'},
        'limit': 5,
        'offset': 2,
        'include': ['metadatas'],
    }
    assert get_bare.json_body == {}
    assert delete_ids.url == f'{BASE}/collections/c1/delete'
    assert delete_ids.json_body == {'ids': ['a']}
    assert delete_where.json_body == {'where': {'k': 'v'}}
    assert (count.method, count.url) == ('GET', f'{BASE}/collections/c1/count')


def test_remaining_validation() -> None:
    chroma, transport = _chroma()
    with pytest.raises(ValueError, match='collection_id is required'):
        chroma.query(collection_id='', query_embeddings=[[0.1]])
    with pytest.raises(ValueError, match='query_embeddings is required'):
        chroma.query(collection_id='c1', query_embeddings=[])
    with pytest.raises(ValueError, match='collection_id is required'):
        chroma.get_documents(collection_id='')
    with pytest.raises(ValueError, match='collection_id is required'):
        chroma.delete_documents(collection_id='', ids=['a'])
    with pytest.raises(ValueError, match='Provide ids or where'):
        chroma.delete_documents(collection_id='c1')
    with pytest.raises(ValueError, match='collection_id is required'):
        chroma.count_documents('')
    assert transport.requests == []
