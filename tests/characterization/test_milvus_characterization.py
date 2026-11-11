# pyright: strict
"""Characterization tests for the Milvus connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.milvus import MilvusToolSet
from maivn_tools.testing import MockTransport, json_response

ROOT = 'https://milvus.example.test:19530'
V2 = f'{ROOT}/v2/vectordb'


def _milvus(*bodies: Any, **kwargs: Any) -> tuple[MilvusToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    options: dict[str, Any] = {'base_url': f'{ROOT}/', 'token': 'root:fake'}
    options.update(kwargs)
    return MilvusToolSet(transport=transport, **options), transport


def test_auth_modes_and_database_selection() -> None:
    milvus, transport = _milvus({'code': 0, 'data': []})
    milvus.list_collections()
    request = transport.requests[0]
    assert (request.method, request.url) == ('POST', f'{V2}/collections/list')
    assert request.headers['Authorization'] == 'Bearer root:fake'
    assert request.json_body == {'dbName': 'default'}
    assert milvus.client.auth is not None
    anonymous, anonymous_transport = _milvus({'data': []}, token=None, db_name='analytics')
    anonymous.list_collections()
    assert 'Authorization' not in anonymous_transport.requests[0].headers
    assert anonymous_transport.requests[0].json_body == {'dbName': 'analytics'}
    with pytest.raises(ValueError, match='base_url is required'):
        MilvusToolSet(base_url='')


# MARK: - Collections


def test_list_collections_summaries() -> None:
    milvus, transport = _milvus(
        {
            'code': 0,
            'data': [
                'plain_name',
                {'collectionName': 'rich', 'extra': 1},
                {'name': 'legacy'},
                {},
                42,
            ],
        },
        {'code': 0, 'data': 'bad'},
        'oops',
    )
    result = milvus.list_collections(include_ids=True)
    assert result['code'] == 0
    assert result['collections'] == [
        {'collection_ref': 'collection_1', 'name': 'plain_name'},
        {
            'collection_ref': 'collection_2',
            'name': 'rich',
            'raw': {'collectionName': 'rich', 'extra': 1},
        },
        {'collection_ref': 'collection_3', 'name': 'legacy', 'raw': {'name': 'legacy'}},
        {'collection_ref': 'collection_4', 'name': '', 'raw': {}},
    ]
    plain = milvus.list_collections()
    assert plain == {'collections': [], 'code': 0}
    assert milvus.list_collections() == {'collections': [], 'code': None}
    assert len(transport.requests) == 3


def test_collection_summaries_hide_raw_records_by_default() -> None:
    milvus, _ = _milvus({'data': [{'collectionName': 'rich', 'secret': 1}]})
    assert milvus.list_collections()['collections'] == [
        {'collection_ref': 'collection_1', 'name': 'rich'}
    ]


_NAMES: list[tuple[Any, str]] = [
    ('docs', 'docs'),
    ({'collection_name': 'a'}, 'a'),
    ({'collectionName': 'b'}, 'b'),
    ({'name': 'c'}, 'c'),
    ({'collection_name': 5, 'name': 'd'}, 'd'),
    ([{'x': 1}, 'e'], 'e'),
    (('f',), 'f'),
]


@pytest.mark.parametrize(('candidate', 'expected'), _NAMES)
def test_collection_name_resolution(candidate: Any, expected: str) -> None:
    milvus, transport = _milvus({'code': 0}, {'code': 0})
    milvus.describe_collection(candidate)
    milvus.drop_collection(candidate)
    describe, drop = transport.requests
    assert describe.url == f'{V2}/collections/describe'
    assert describe.json_body == {'collectionName': expected, 'dbName': 'default'}
    assert drop.url == f'{V2}/collections/drop'
    assert drop.json_body == {'collectionName': expected, 'dbName': 'default'}


_BAD_NAMES: list[Any] = ['', {}, {'name': 5}, [], [{}], [''], None, 7]


@pytest.mark.parametrize('candidate', _BAD_NAMES)
def test_collection_name_failures_make_no_request(candidate: Any) -> None:
    milvus, transport = _milvus()
    with pytest.raises(ValueError, match='collection_name is required'):
        milvus.describe_collection(candidate)
    with pytest.raises(ValueError, match='collection_name is required'):
        milvus.drop_collection(candidate)
    assert transport.requests == []


def test_create_collection() -> None:
    milvus, transport = _milvus({'code': 0}, {'code': 0})
    milvus.create_collection(
        collection_name='docs',
        dimension=768,
        metric_type='L2',
        primary_field='pk',
        vector_field='emb',
        id_type='VarChar',
    )
    milvus.create_collection(collection_name='docs', dimension=8)
    full, bare = transport.requests
    assert (full.method, full.url) == ('POST', f'{V2}/collections/create')
    assert full.json_body == {
        'collectionName': 'docs',
        'dimension': 768,
        'metricType': 'L2',
        'primaryFieldName': 'pk',
        'vectorFieldName': 'emb',
        'idType': 'VarChar',
        'dbName': 'default',
    }
    assert bare.json_body['metricType'] == 'COSINE'
    assert bare.json_body['primaryFieldName'] == 'id'
    assert bare.json_body['vectorFieldName'] == 'vector'
    assert bare.json_body['idType'] == 'Int64'
    with pytest.raises(ValueError, match='collection_name and a positive dimension are required'):
        milvus.create_collection(collection_name='', dimension=8)
    with pytest.raises(ValueError, match='collection_name and a positive dimension are required'):
        milvus.create_collection(collection_name='docs', dimension=0)
    with pytest.raises(ValueError, match='metric_type must be'):
        milvus.create_collection(collection_name='docs', dimension=8, metric_type='EUCLID')


# MARK: - Entities


def test_insert_and_upsert() -> None:
    milvus, transport = _milvus({}, {}, {}, {})
    rows = [{'id': 1, 'vector': [0.1, 0.2]}]
    milvus.insert(collection_name='docs', data=rows, partition_name='p1')
    milvus.insert(collection_name='docs', data=rows)
    milvus.upsert(collection_name='docs', data=rows, partition_name='p1')
    milvus.upsert(collection_name='docs', data=rows)
    insert, insert_bare, upsert, upsert_bare = transport.requests
    assert insert.url == f'{V2}/entities/insert'
    assert insert.json_body == {
        'collectionName': 'docs',
        'data': rows,
        'partitionName': 'p1',
        'dbName': 'default',
    }
    assert insert_bare.json_body == {'collectionName': 'docs', 'data': rows, 'dbName': 'default'}
    assert upsert.url == f'{V2}/entities/upsert'
    assert upsert.json_body['partitionName'] == 'p1'
    assert 'partitionName' not in upsert_bare.json_body
    for call in (milvus.insert, milvus.upsert):
        with pytest.raises(ValueError, match='collection_name and data are required'):
            call(collection_name='', data=rows)
        with pytest.raises(ValueError, match='collection_name and data are required'):
            call(collection_name='docs', data=[])


def test_search_get_and_query() -> None:
    milvus, transport = _milvus({}, {}, {}, {}, {}, {})
    milvus.search(
        collection_name='docs',
        data=[[0.1, 0.2]],
        limit=3,
        anns_field='emb',
        filter='year > 2020',
        output_fields=['title'],
        partition_names=['p1'],
    )
    milvus.search(collection_name='docs', data=[[0.1]])
    milvus.get_entities(
        collection_name='docs', ids=[1, 'a'], output_fields=['t'], partition_names=['p']
    )
    milvus.get_entities(collection_name='docs', ids=[1])
    milvus.query(collection_name='docs', filter='id > 0', output_fields=['t'], limit=5, offset=2)
    milvus.query(collection_name='docs', filter='id > 0')
    search, search_bare, get, get_bare, query, query_bare = transport.requests
    assert search.url == f'{V2}/entities/search'
    assert search.json_body == {
        'collectionName': 'docs',
        'data': [[0.1, 0.2]],
        'limit': 3,
        'annsField': 'emb',
        'filter': 'year > 2020',
        'outputFields': ['title'],
        'partitionNames': ['p1'],
        'dbName': 'default',
    }
    assert search_bare.json_body == {
        'collectionName': 'docs',
        'data': [[0.1]],
        'limit': 10,
        'annsField': 'vector',
        'dbName': 'default',
    }
    assert get.url == f'{V2}/entities/get'
    assert get.json_body == {
        'collectionName': 'docs',
        'id': [1, 'a'],
        'outputFields': ['t'],
        'partitionNames': ['p'],
        'dbName': 'default',
    }
    assert get_bare.json_body == {'collectionName': 'docs', 'id': [1], 'dbName': 'default'}
    assert query.url == f'{V2}/entities/query'
    assert query.json_body == {
        'collectionName': 'docs',
        'filter': 'id > 0',
        'limit': 5,
        'offset': 2,
        'outputFields': ['t'],
        'dbName': 'default',
    }
    assert 'outputFields' not in query_bare.json_body
    assert query_bare.json_body['limit'] == 100
    with pytest.raises(ValueError, match='collection_name and data are required'):
        milvus.search(collection_name='docs', data=[])
    with pytest.raises(ValueError, match='collection_name and ids are required'):
        milvus.get_entities(collection_name='docs', ids=[])
    with pytest.raises(ValueError, match='collection_name and filter are required'):
        milvus.query(collection_name='docs', filter='')


def test_delete_entities_and_partitions() -> None:
    milvus, transport = _milvus({}, {}, {}, {})
    milvus.delete_entities(collection_name='docs', filter='year < 2000', partition_name='p1')
    milvus.delete_entities(collection_name='docs', ids=[1, 2])
    milvus.create_partition(collection_name='docs', partition_name='p2')
    by_filter, by_ids, partition = transport.requests[:3]
    assert by_filter.url == f'{V2}/entities/delete'
    assert by_filter.json_body == {
        'collectionName': 'docs',
        'filter': 'year < 2000',
        'partitionName': 'p1',
        'dbName': 'default',
    }
    assert by_ids.json_body == {'collectionName': 'docs', 'id': [1, 2], 'dbName': 'default'}
    assert partition.url == f'{V2}/partitions/create'
    assert partition.json_body == {
        'collectionName': 'docs',
        'partitionName': 'p2',
        'dbName': 'default',
    }
    with pytest.raises(ValueError, match='Provide filter or ids'):
        milvus.delete_entities(collection_name='docs')
    with pytest.raises(ValueError, match='collection_name is required'):
        milvus.delete_entities(collection_name='', ids=[1])
    with pytest.raises(ValueError, match='collection_name and partition_name are required'):
        milvus.create_partition(collection_name='docs', partition_name='')
