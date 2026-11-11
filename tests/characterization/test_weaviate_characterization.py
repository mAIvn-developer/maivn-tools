# pyright: strict, reportPrivateUsage=false
"""Characterization of the Weaviate tools: class-name coercion, schema, objects, GraphQL."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.weaviate import WeaviateToolSet
from maivn_tools.connectors.weaviate.connector import _coerce_class_name
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://wv.example.test'


def _wv(api_key: str | None = None) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return WeaviateToolSet(base_url=f'{BASE}/', api_key=api_key, transport=transport), transport


# MARK: - Helpers and construction


def test_class_name_coercion_shapes() -> None:
    assert _coerce_class_name('Article') == 'Article'
    assert _coerce_class_name({'class_name': 'A', 'class': 'B', 'name': 'C'}) == 'A'
    assert _coerce_class_name({'class': 'B', 'name': 'C'}) == 'B'
    assert _coerce_class_name({'name': 'C'}) == 'C'
    assert _coerce_class_name({'class_name': 5, 'name': 'C'}) == 'C'
    assert _coerce_class_name([{}, 'D']) == 'D'
    assert _coerce_class_name((['x'], {'name': 'E'})) == 'x'
    empties: list[Any] = [{}, [], [{}], None, 5, 1.5]
    for empty in empties:
        assert _coerce_class_name(empty) == ''


def test_constructor_and_auth_modes() -> None:
    with pytest.raises(ValueError, match='base_url is required'):
        WeaviateToolSet(base_url='')
    anonymous, anonymous_transport = _wv()
    keyed, keyed_transport = _wv(api_key='wv-fake')
    anonymous_transport.enqueue(json_response({'version': '1'}))
    keyed_transport.enqueue(json_response({'version': '1'}))
    anonymous.get_meta()
    keyed.get_meta()
    assert anonymous_transport.requests[0].url == f'{BASE}/v1/meta'
    assert 'Authorization' not in anonymous_transport.requests[0].headers
    assert keyed_transport.requests[0].headers['Authorization'] == 'Bearer wv-fake'
    assert keyed.client is keyed.client


# MARK: - Schema


def test_class_listing_summaries() -> None:
    wv, transport = _wv()
    body = {
        'classes': [
            {
                'class': 'Article',
                'description': 'News',
                'vectorizer': 'text2vec',
                'vectorIndexType': 'hnsw',
                'replicationConfig': {'factor': 3},
                'properties': [{'name': 'title'}, {'name': 'body'}],
            },
            'junk',
            {'class': 'Bare', 'replicationConfig': 'bad', 'properties': 'bad'},
        ]
    }
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response({'classes': 'bad'}))
    with_raw = wv.list_classes(include_ids=True)
    plain = wv.list_classes()
    odd = wv.list_classes()
    assert transport.requests[0].url == f'{BASE}/v1/schema'
    assert with_raw['classes'][0] == {
        'class_ref': 'class_1',
        'class_name': 'Article',
        'description': 'News',
        'vectorizer': 'text2vec',
        'vector_index_type': 'hnsw',
        'replication_factor': 3,
        'property_count': 2,
        'raw': body['classes'][0],
    }
    bare = with_raw['classes'][1]
    assert bare['class_ref'] == 'class_3'
    assert bare['replication_factor'] is None
    assert bare['property_count'] == 0
    assert 'raw' not in plain['classes'][0]
    assert odd == {'classes': []}


def test_class_lifecycle() -> None:
    wv, transport = _wv()
    transport.enqueue(json_response({'class': 'Article'}))
    transport.enqueue(json_response({'class': 'Article'}))
    transport.enqueue(json_response({}, status=200))
    transport.enqueue(json_response({}, status=200))
    wv.get_class({'class': 'Article'})
    wv.create_class({'class': 'Article', 'vectorizer': 'none'})
    deleted = wv.delete_class('Article')
    deleted_dict = wv.delete_class([{'name': 'Other'}])
    got, created, delete, delete_dict = transport.requests
    assert got.url == f'{BASE}/v1/schema/Article'
    assert (created.method, created.url) == ('POST', f'{BASE}/v1/schema')
    assert created.json_body == {'class': 'Article', 'vectorizer': 'none'}
    assert (delete.method, delete.url) == ('DELETE', f'{BASE}/v1/schema/Article')
    assert delete_dict.url == f'{BASE}/v1/schema/Other'
    assert deleted == {'class': 'Article', 'deleted': True, 'status': 200}
    assert deleted_dict['class'] == 'Other'
    for call in (wv.get_class, wv.delete_class):
        with pytest.raises(ValueError, match='class_name is required'):
            call({})
        with pytest.raises(ValueError, match='class_name is required'):
            call('')
    for bad in ({}, {'vectorizer': 'none'}):
        with pytest.raises(ValueError, match="schema must include a 'class' field"):
            wv.create_class(bad)
    assert len(transport.requests) == 4


# MARK: - Objects


def test_object_reads() -> None:
    wv, transport = _wv()
    for _ in range(3):
        transport.enqueue(json_response({'id': 'o1'}))
    wv.get_object(object_id='o1')
    wv.get_object(object_id='o1', class_name='Article', include=['vector', 'classification'])
    wv.get_object(object_id='o1', class_name='Article', include=[])
    bare, scoped, empty_include = transport.requests
    assert bare.url == f'{BASE}/v1/objects/o1'
    assert bare.params == {}
    assert scoped.url == f'{BASE}/v1/objects/Article/o1'
    assert scoped.params == {'include': 'vector,classification'}
    assert empty_include.params == {'include': ''}
    with pytest.raises(ValueError, match='object_id is required'):
        wv.get_object(object_id='')


def test_object_writes() -> None:
    wv, transport = _wv()
    transport.enqueue(json_response({'id': 'o1'}))
    transport.enqueue(json_response({'id': 'o2'}))
    transport.enqueue(json_response({}))
    transport.enqueue(json_response({}))
    transport.enqueue(json_response({}))
    wv.create_object(class_name='Article', properties={'title': 'T'})
    wv.create_object(class_name='Article', properties={'title': 'T'}, id='o2', vector=[0.1, 0.2])
    wv.update_object(class_name='Article', object_id='o2')
    wv.update_object(class_name='Article', object_id='o2', properties={'title': 'U'}, vector=[0.3])
    deleted = wv.delete_object(class_name='Article', object_id='o2')
    plain, full, bare_update, full_update, delete = transport.requests
    assert (plain.method, plain.url) == ('POST', f'{BASE}/v1/objects')
    assert plain.json_body == {'class': 'Article', 'properties': {'title': 'T'}}
    assert full.json_body == {
        'class': 'Article',
        'properties': {'title': 'T'},
        'id': 'o2',
        'vector': [0.1, 0.2],
    }
    assert (bare_update.method, bare_update.url) == ('PATCH', f'{BASE}/v1/objects/Article/o2')
    assert bare_update.json_body == {'class': 'Article', 'id': 'o2'}
    assert full_update.json_body == {
        'class': 'Article',
        'id': 'o2',
        'properties': {'title': 'U'},
        'vector': [0.3],
    }
    assert (delete.method, delete.url) == ('DELETE', f'{BASE}/v1/objects/Article/o2')
    assert deleted == {'object_id': 'o2', 'deleted': True, 'status': 200}
    with pytest.raises(ValueError, match='class_name and properties are required'):
        wv.create_object(class_name='Article', properties={})
    with pytest.raises(ValueError, match='class_name and object_id are required'):
        wv.update_object(class_name='', object_id='o2')
    with pytest.raises(ValueError, match='class_name and object_id are required'):
        wv.delete_object(class_name='Article', object_id='')
    assert len(transport.requests) == 5


# MARK: - Batch and GraphQL


def test_batch_and_graphql() -> None:
    wv, transport = _wv()
    for _ in range(3):
        transport.enqueue(json_response({}))
    wv.batch_objects([{'class': 'Article', 'properties': {'title': 'T'}}])
    wv.graphql_query('{ Get { Article { title } } }')
    wv.graphql_query('query($n: Int) { x }', variables={'n': 1})
    batch, plain, with_vars = transport.requests
    assert batch.url == f'{BASE}/v1/batch/objects'
    assert batch.json_body == {'objects': [{'class': 'Article', 'properties': {'title': 'T'}}]}
    assert plain.url == f'{BASE}/v1/graphql'
    assert plain.json_body == {'query': '{ Get { Article { title } } }'}
    assert with_vars.json_body == {'query': 'query($n: Int) { x }', 'variables': {'n': 1}}
    with pytest.raises(ValueError, match='objects must be non-empty'):
        wv.batch_objects([])
    with pytest.raises(ValueError, match='query is required'):
        wv.graphql_query('')
