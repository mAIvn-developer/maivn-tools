# pyright: strict
"""Characterization tests for the Qdrant connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.qdrant import QdrantToolSet
from maivn_tools.testing import MockTransport, json_response

ROOT = 'https://qdrant.example.test:6333'


def _qdrant(*bodies: Any, **kwargs: Any) -> tuple[QdrantToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    options: dict[str, Any] = {'base_url': f'{ROOT}/'}
    options.update(kwargs)
    return QdrantToolSet(transport=transport, **options), transport


def test_auth_modes_and_validation() -> None:
    qdrant, transport = _qdrant({'result': {'collections': []}})
    qdrant.list_collections()
    assert transport.requests[0].url == f'{ROOT}/collections'
    assert 'api-key' not in transport.requests[0].headers
    assert qdrant.client.auth is not None
    keyed, keyed_transport = _qdrant({'result': {}}, api_key='qd-fake')
    keyed.list_collections()
    assert keyed_transport.requests[0].headers['api-key'] == 'qd-fake'
    with pytest.raises(ValueError, match='base_url is required'):
        QdrantToolSet(base_url='')
    local = MockTransport()
    local.enqueue(json_response({'result': {}}))
    QdrantToolSet(transport=local).list_collections()
    assert local.requests[0].url == 'http://localhost:6333/collections'


# MARK: - Collections


def test_list_collections_summaries() -> None:
    qdrant, transport = _qdrant(
        {'result': {'collections': [{'name': 'docs'}, 'junk', {'name': 'faq', 'extra': 1}]}},
        {'result': 'bad'},
        {'result': {'collections': 'bad'}},
    )
    result = qdrant.list_collections(include_ids=True)
    assert result['collections'] == [
        {'collection_ref': 'collection_1', 'name': 'docs', 'raw': {'name': 'docs'}},
        {'collection_ref': 'collection_3', 'name': 'faq', 'raw': {'name': 'faq', 'extra': 1}},
    ]
    assert qdrant.list_collections() == {'collections': []}
    assert qdrant.list_collections() == {'collections': []}
    assert len(transport.requests) == 3


def test_collection_summaries_hide_raw_records_by_default() -> None:
    qdrant, _ = _qdrant({'result': {'collections': [{'name': 'docs', 'secret': 1}]}})
    assert qdrant.list_collections()['collections'] == [
        {'collection_ref': 'collection_1', 'name': 'docs'}
    ]


_NAMES: list[tuple[Any, str]] = [
    ('docs', 'docs'),
    ({'collection': 'a'}, 'a'),
    ({'collection_name': 'b'}, 'b'),
    ({'name': 'c'}, 'c'),
    ({'collection': 5, 'name': 'd'}, 'd'),
    ([{'x': 1}, 'e'], 'e'),
    (('f', 'other'), 'f'),
]


@pytest.mark.parametrize(('candidate', 'expected'), _NAMES)
def test_collection_name_resolution(candidate: Any, expected: str) -> None:
    qdrant, transport = _qdrant({}, {})
    qdrant.get_collection(candidate)
    qdrant.delete_collection(candidate)
    get, delete = transport.requests
    assert get.url == f'{ROOT}/collections/{expected}'
    assert (delete.method, delete.url) == ('DELETE', f'{ROOT}/collections/{expected}')


_BAD_NAMES: list[Any] = ['', {}, {'name': 5}, [], [{}], [''], None, 7]


@pytest.mark.parametrize('candidate', _BAD_NAMES)
def test_collection_name_failures_make_no_request(candidate: Any) -> None:
    qdrant, transport = _qdrant()
    with pytest.raises(ValueError, match='name is required'):
        qdrant.get_collection(candidate)
    with pytest.raises(ValueError, match='name is required'):
        qdrant.delete_collection(candidate)
    assert transport.requests == []


def test_create_collection() -> None:
    qdrant, transport = _qdrant({}, {})
    qdrant.create_collection(
        name='docs',
        vector_size=768,
        distance='Dot',
        hnsw_config={'m': 16},
        on_disk_payload=True,
    )
    qdrant.create_collection(name='docs', vector_size=8)
    full, bare = transport.requests
    assert (full.method, full.url) == ('PUT', f'{ROOT}/collections/docs')
    assert full.json_body == {
        'vectors': {'size': 768, 'distance': 'Dot'},
        'on_disk_payload': True,
        'hnsw_config': {'m': 16},
    }
    assert bare.json_body == {
        'vectors': {'size': 8, 'distance': 'Cosine'},
        'on_disk_payload': False,
    }
    with pytest.raises(ValueError, match='name and a positive vector_size are required'):
        qdrant.create_collection(name='', vector_size=8)
    with pytest.raises(ValueError, match='name and a positive vector_size are required'):
        qdrant.create_collection(name='docs', vector_size=0)
    with pytest.raises(ValueError, match='distance must be'):
        qdrant.create_collection(name='docs', vector_size=8, distance='Hamming')


# MARK: - Points


def test_upsert_search_retrieve_scroll() -> None:
    qdrant, transport = _qdrant({}, {}, {}, {}, {}, {}, {}, {})
    points = [{'id': 1, 'vector': [0.1, 0.2], 'payload': {'k': 'v'}}]
    qdrant.upsert_points(collection='docs', points=points, wait=False)
    qdrant.upsert_points(collection='docs', points=points)
    qdrant.search(
        collection='docs',
        vector=[0.1, 0.2],
        limit=3,
        with_payload=False,
        with_vector=True,
        filter={'must': []},
        score_threshold=0.5,
        offset=2,
    )
    qdrant.search(collection='docs', vector=[0.1])
    qdrant.retrieve_points(collection='docs', ids=[1, 'a'], with_payload=False, with_vector=True)
    qdrant.retrieve_points(collection='docs', ids=[1])
    qdrant.scroll(
        collection='docs', limit=5, offset='next', filter={'must': []}, with_payload=False
    )
    qdrant.scroll(collection='docs')
    upsert, upsert_wait, search, search_bare, retrieve, retrieve_bare, scroll, scroll_bare = (
        transport.requests
    )
    assert (upsert.method, upsert.url, upsert.params) == (
        'PUT',
        f'{ROOT}/collections/docs/points',
        {'wait': 'false'},
    )
    assert upsert.json_body == {'points': points}
    assert upsert_wait.params == {'wait': 'true'}
    assert search.url == f'{ROOT}/collections/docs/points/search'
    assert search.json_body == {
        'vector': [0.1, 0.2],
        'limit': 3,
        'with_payload': False,
        'with_vector': True,
        'filter': {'must': []},
        'score_threshold': 0.5,
        'offset': 2,
    }
    assert search_bare.json_body == {
        'vector': [0.1],
        'limit': 10,
        'with_payload': True,
        'with_vector': False,
    }
    assert retrieve.url == f'{ROOT}/collections/docs/points'
    assert retrieve.json_body == {'ids': [1, 'a'], 'with_payload': False, 'with_vector': True}
    assert retrieve_bare.json_body == {'ids': [1], 'with_payload': True, 'with_vector': False}
    assert scroll.url == f'{ROOT}/collections/docs/points/scroll'
    assert scroll.json_body == {
        'limit': 5,
        'with_payload': False,
        'offset': 'next',
        'filter': {'must': []},
    }
    assert scroll_bare.json_body == {'limit': 100, 'with_payload': True}


def test_delete_points_and_payload_index() -> None:
    qdrant, transport = _qdrant({}, {}, {}, {})
    qdrant.delete_points(collection='docs', ids=[1, 2], wait=False)
    qdrant.delete_points(collection='docs', filter={'must': []})
    qdrant.create_payload_index(collection='docs', field_name='year', field_schema='integer')
    qdrant.create_payload_index(
        collection='docs', field_name='title', field_schema={'type': 'text'}
    )
    by_ids, by_filter, index, index_schema = transport.requests
    assert (by_ids.method, by_ids.url, by_ids.params) == (
        'POST',
        f'{ROOT}/collections/docs/points/delete',
        {'wait': 'false'},
    )
    assert by_ids.json_body == {'points': [1, 2]}
    assert by_filter.json_body == {'filter': {'must': []}}
    assert by_filter.params == {'wait': 'true'}
    assert (index.method, index.url, index.json_body) == (
        'PUT',
        f'{ROOT}/collections/docs/index',
        {'field_name': 'year', 'field_schema': 'integer'},
    )
    assert index_schema.json_body['field_schema'] == {'type': 'text'}


def test_point_validation() -> None:
    qdrant, transport = _qdrant()
    with pytest.raises(ValueError, match='collection and points are required'):
        qdrant.upsert_points(collection='', points=[{'id': 1}])
    with pytest.raises(ValueError, match='collection and points are required'):
        qdrant.upsert_points(collection='docs', points=[])
    with pytest.raises(ValueError, match='collection and vector are required'):
        qdrant.search(collection='docs', vector=[])
    with pytest.raises(ValueError, match='collection and ids are required'):
        qdrant.retrieve_points(collection='docs', ids=[])
    with pytest.raises(ValueError, match='collection is required'):
        qdrant.scroll(collection='')
    with pytest.raises(ValueError, match='collection is required'):
        qdrant.delete_points(collection='', ids=[1])
    with pytest.raises(ValueError, match='Provide ids or filter'):
        qdrant.delete_points(collection='docs')
    with pytest.raises(ValueError, match='collection, field_name, and field_schema are required'):
        qdrant.create_payload_index(collection='docs', field_name='', field_schema='integer')
    assert transport.requests == []
