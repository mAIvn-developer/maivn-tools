# pyright: strict
"""Characterization tests for the Notion connector (request shapes, validation, summaries)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.notion import NotionToolSet
from maivn_tools.testing import MockTransport, json_response

_BASE = 'https://api.notion.test'


def _notion(*bodies: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    tool = NotionToolSet(token='secret_tok', base_url=_BASE + '/', transport=transport)
    return tool, transport


def test_constructor_requires_token_and_version_and_sends_headers() -> None:
    with pytest.raises(ValueError, match='token is required'):
        NotionToolSet(token='')
    with pytest.raises(ValueError, match='notion_version is required'):
        NotionToolSet(token='t', notion_version='')
    tool, transport = _notion({'object': 'user'})
    tool.get_self()
    request = transport.requests[0]
    assert request.url == f'{_BASE}/v1/users/me'
    assert request.headers['Authorization'] == 'Bearer secret_tok'
    assert request.headers['Notion-Version'] == '2022-06-28'
    assert tool.client is tool.client
    custom = MockTransport()
    custom.enqueue(json_response({}))
    NotionToolSet(token='t', notion_version='2099-01-01', transport=custom).get_self()
    assert custom.requests[0].headers['Notion-Version'] == '2099-01-01'
    assert custom.requests[0].url == 'https://api.notion.com/v1/users/me'


_PAGE = 'abc-123'
# (method, args, kwargs, http method, path, params, json body)
_CASES: list[tuple[str, tuple[Any, ...], dict[str, Any], str, str, dict[str, Any], Any]] = [
    ('get_user', ('u1',), {}, 'GET', '/v1/users/u1', {}, None),
    ('list_users', (), {}, 'GET', '/v1/users', {'page_size': 100}, None),
    (
        'list_users',
        (),
        {'start_cursor': 'c', 'page_size': 5},
        'GET',
        '/v1/users',
        {'page_size': 5, 'start_cursor': 'c'},
        None,
    ),
    ('get_page', (_PAGE,), {}, 'GET', f'/v1/pages/{_PAGE}', {}, None),
    ('get_page', ({'page_id': _PAGE},), {}, 'GET', f'/v1/pages/{_PAGE}', {}, None),
    ('get_page', ({'id': _PAGE},), {}, 'GET', f'/v1/pages/{_PAGE}', {}, None),
    ('get_page', ([{'x': 1}, {'id': _PAGE}],), {}, 'GET', f'/v1/pages/{_PAGE}', {}, None),
    (
        'get_page_property',
        (_PAGE, 'title'),
        {},
        'GET',
        f'/v1/pages/{_PAGE}/properties/title',
        {'page_size': 100},
        None,
    ),
    (
        'get_page_property',
        (_PAGE, 'title'),
        {'start_cursor': 'c', 'page_size': 7},
        'GET',
        f'/v1/pages/{_PAGE}/properties/title',
        {'page_size': 7, 'start_cursor': 'c'},
        None,
    ),
    (
        'create_page',
        (),
        {'parent': {'database_id': 'd'}, 'properties': {'Name': {}}},
        'POST',
        '/v1/pages',
        {},
        {'parent': {'database_id': 'd'}, 'properties': {'Name': {}}},
    ),
    (
        'create_page',
        (),
        {
            'parent': {'page_id': 'p'},
            'properties': {},
            'children': [{'type': 'paragraph'}],
            'icon': {'emoji': 'x'},
            'cover': {'type': 'external'},
        },
        'POST',
        '/v1/pages',
        {},
        {
            'parent': {'page_id': 'p'},
            'properties': {},
            'children': [{'type': 'paragraph'}],
            'icon': {'emoji': 'x'},
            'cover': {'type': 'external'},
        },
    ),
    (
        'update_page',
        (_PAGE,),
        {'properties': {'Name': {}}},
        'PATCH',
        f'/v1/pages/{_PAGE}',
        {},
        {'properties': {'Name': {}}},
    ),
    (
        'update_page',
        (_PAGE,),
        {'archived': False, 'icon': {'emoji': 'x'}, 'cover': {'type': 'external'}},
        'PATCH',
        f'/v1/pages/{_PAGE}',
        {},
        {'archived': False, 'icon': {'emoji': 'x'}, 'cover': {'type': 'external'}},
    ),
    ('archive_page', (_PAGE,), {}, 'PATCH', f'/v1/pages/{_PAGE}', {}, {'archived': True}),
    ('get_database', ('d1',), {}, 'GET', '/v1/databases/d1', {}, None),
    (
        'query_database',
        ('d1',),
        {},
        'POST',
        '/v1/databases/d1/query',
        {},
        {'page_size': 25},
    ),
    (
        'query_database',
        ('d1',),
        {
            'filter': {'property': 'Done', 'checkbox': {'equals': True}},
            'sorts': [{'timestamp': 'created_time'}],
            'start_cursor': 'c',
            'page_size': 10,
        },
        'POST',
        '/v1/databases/d1/query',
        {},
        {
            'page_size': 10,
            'filter': {'property': 'Done', 'checkbox': {'equals': True}},
            'sorts': [{'timestamp': 'created_time'}],
            'start_cursor': 'c',
        },
    ),
    (
        'create_database',
        (),
        {
            'parent': {'page_id': 'p'},
            'title': [{'text': {'content': 'T'}}],
            'properties': {'Name': {}},
        },
        'POST',
        '/v1/databases',
        {},
        {
            'parent': {'page_id': 'p'},
            'title': [{'text': {'content': 'T'}}],
            'properties': {'Name': {}},
        },
    ),
    (
        'create_database',
        (),
        {
            'parent': {'page_id': 'p'},
            'title': [{'text': {'content': 'T'}}],
            'properties': {'Name': {}},
            'icon': {'emoji': 'x'},
            'cover': {'type': 'external'},
            'is_inline': True,
        },
        'POST',
        '/v1/databases',
        {},
        {
            'parent': {'page_id': 'p'},
            'title': [{'text': {'content': 'T'}}],
            'properties': {'Name': {}},
            'icon': {'emoji': 'x'},
            'cover': {'type': 'external'},
            'is_inline': True,
        },
    ),
    (
        'update_database',
        ('d1',),
        {'title': [{'text': {'content': 'N'}}]},
        'PATCH',
        '/v1/databases/d1',
        {},
        {'title': [{'text': {'content': 'N'}}]},
    ),
    (
        'update_database',
        ('d1',),
        {'description': [{'text': {'content': 'D'}}], 'properties': {'X': None}},
        'PATCH',
        '/v1/databases/d1',
        {},
        {'description': [{'text': {'content': 'D'}}], 'properties': {'X': None}},
    ),
    ('get_block', ('b1',), {}, 'GET', '/v1/blocks/b1', {}, None),
    ('list_block_children', ('b1',), {}, 'GET', '/v1/blocks/b1/children', {'page_size': 100}, None),
    (
        'list_block_children',
        ('b1',),
        {'start_cursor': 'c', 'page_size': 3},
        'GET',
        '/v1/blocks/b1/children',
        {'page_size': 3, 'start_cursor': 'c'},
        None,
    ),
    (
        'append_block_children',
        ('b1', [{'type': 'paragraph'}]),
        {},
        'PATCH',
        '/v1/blocks/b1/children',
        {},
        {'children': [{'type': 'paragraph'}]},
    ),
    (
        'append_block_children',
        ('b1', [{'type': 'paragraph'}]),
        {'after': 'b0'},
        'PATCH',
        '/v1/blocks/b1/children',
        {},
        {'children': [{'type': 'paragraph'}], 'after': 'b0'},
    ),
    (
        'update_block',
        ('b1', {'paragraph': {}}),
        {},
        'PATCH',
        '/v1/blocks/b1',
        {},
        {'paragraph': {}},
    ),
    ('delete_block', ('b1',), {}, 'DELETE', '/v1/blocks/b1', {}, None),
    (
        'list_comments',
        ('b1',),
        {},
        'GET',
        '/v1/comments',
        {'block_id': 'b1', 'page_size': 100},
        None,
    ),
    (
        'list_comments',
        ('b1',),
        {'start_cursor': 'c', 'page_size': 2},
        'GET',
        '/v1/comments',
        {'block_id': 'b1', 'page_size': 2, 'start_cursor': 'c'},
        None,
    ),
    (
        'create_comment',
        (),
        {'parent': {'page_id': 'p'}, 'rich_text': [{'text': {'content': 'hi'}}]},
        'POST',
        '/v1/comments',
        {},
        {'rich_text': [{'text': {'content': 'hi'}}], 'parent': {'page_id': 'p'}},
    ),
    (
        'create_comment',
        (),
        {'discussion_id': 'dis', 'rich_text': [{'text': {'content': 'hi'}}]},
        'POST',
        '/v1/comments',
        {},
        {'rich_text': [{'text': {'content': 'hi'}}], 'discussion_id': 'dis'},
    ),
]


@pytest.mark.parametrize(('method', 'args', 'kwargs', 'verb', 'path', 'params', 'body'), _CASES)
def test_request_shapes(  # noqa: PLR0913
    method: str,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
    verb: str,
    path: str,
    params: dict[str, Any],
    body: Any,
) -> None:
    tool, transport = _notion({'ok': True})
    getattr(tool, method)(*args, **kwargs)
    request = transport.requests[0]
    assert (request.method, request.url, request.params, request.json_body) == (
        verb,
        _BASE + path,
        params,
        body,
    )
    assert len(transport.requests) == 1


_VALIDATION: list[tuple[str, tuple[Any, ...], dict[str, Any], str]] = [
    ('get_user', ('',), {}, 'user_id'),
    ('list_users', (), {'page_size': 0}, 'page_size'),
    ('list_users', (), {'page_size': 101}, 'page_size'),
    ('search', ('x',), {'filter_type': 'block'}, "filter_type must be 'page' or 'database'"),
    ('search', ('x',), {'sort_direction': 'up'}, "sort_direction must be 'ascending'"),
    ('search', ('x',), {'page_size': 0}, 'page_size'),
    ('search', ('x',), {'page_size': 101}, 'page_size'),
    ('get_page', ('',), {}, 'page_id'),
    ('get_page', (None,), {}, 'could not extract Notion page id'),
    ('get_page', ({'nope': 1},), {}, 'could not extract Notion page id'),
    ('get_page', ([{'x': 1}],), {}, 'could not extract Notion page id'),
    ('get_page_property', (_PAGE, ''), {}, 'property_id'),
    ('create_page', (), {'parent': {}, 'properties': {}}, 'parent must be a non-empty dict'),
    ('update_page', (_PAGE,), {}, 'at least one of properties/archived/icon/cover'),
    ('get_database', ('',), {}, 'database_id'),
    ('query_database', ('',), {}, 'database_id'),
    ('query_database', ('d',), {'page_size': 0}, 'page_size'),
    ('query_database', ('d',), {'page_size': 101}, 'page_size'),
    ('create_database', (), {'parent': {}, 'title': [{}], 'properties': {'a': 1}}, 'parent'),
    ('create_database', (), {'parent': {'a': 1}, 'title': [], 'properties': {'a': 1}}, 'title'),
    ('create_database', (), {'parent': {'a': 1}, 'title': [{}], 'properties': {}}, 'properties'),
    ('update_database', ('',), {}, 'database_id'),
    ('update_database', ('d',), {}, 'at least one of title/description/properties'),
    ('get_block', ('',), {}, 'block_id'),
    ('list_block_children', ('',), {}, 'block_id'),
    ('list_block_children', ('b',), {'page_size': 0}, 'page_size'),
    ('list_block_children', ('b',), {'page_size': 101}, 'page_size'),
    ('append_block_children', ('', [{}]), {}, 'block_id'),
    ('append_block_children', ('b', []), {}, 'children must be a non-empty list'),
    ('update_block', ('', {'a': 1}), {}, 'block_id'),
    ('update_block', ('b', {}), {}, 'fields must be a non-empty dict'),
    ('delete_block', ('',), {}, 'block_id'),
    ('list_comments', ('',), {}, 'block_id'),
    ('create_comment', (), {'rich_text': [{}]}, 'either parent or discussion_id'),
    ('create_comment', (), {'parent': {'page_id': 'p'}, 'rich_text': []}, 'rich_text'),
]


@pytest.mark.parametrize(('method', 'args', 'kwargs', 'match'), _VALIDATION)
def test_validation_errors_are_raised_before_any_request(
    method: str, args: tuple[Any, ...], kwargs: dict[str, Any], match: str
) -> None:
    tool, transport = _notion()
    with pytest.raises(ValueError, match=match):
        getattr(tool, method)(*args, **kwargs)
    assert transport.requests == []


def test_page_size_boundaries_are_inclusive() -> None:
    tool, transport = _notion({}, {}, {}, {})
    tool.list_users(page_size=1)
    tool.list_users(page_size=100)
    tool.search('x', page_size=1)
    tool.search('x', page_size=100)
    assert [r.params.get('page_size') or r.json_body['page_size'] for r in transport.requests] == [
        1,
        100,
        1,
        100,
    ]


def test_search_payload_variants() -> None:
    tool, transport = _notion({'results': []}, {'results': []}, {'raw': True})
    tool.search()
    tool.search(
        'roadmap',
        filter_type='database',
        sort_direction='descending',
        start_cursor='c',
        page_size=5,
    )
    assert tool.search('x', include_metadata=False) == {'raw': True}
    assert transport.requests[0].url == f'{_BASE}/v1/search'
    assert transport.requests[0].json_body == {'query': '', 'page_size': 25}
    assert transport.requests[1].json_body == {
        'query': 'roadmap',
        'page_size': 5,
        'filter': {'value': 'database', 'property': 'object'},
        'sort': {'direction': 'descending', 'timestamp': 'last_edited_time'},
        'start_cursor': 'c',
    }
    for value in ('page', 'database'):
        t2, tr2 = _notion({})
        t2.search('x', filter_type=value)
        assert tr2.requests[0].json_body['filter']['value'] == value
    for value in ('ascending', 'descending'):
        t3, tr3 = _notion({})
        t3.search('x', sort_direction=value)
        assert tr3.requests[0].json_body['sort']['direction'] == value


def test_search_summarizes_pages_databases_and_other_objects() -> None:
    page = {
        'object': 'page',
        'id': 'pg-1',
        'url': 'https://notion.test/pg-1',
        'last_edited_time': 't1',
        'archived': True,
        'parent': {'type': 'workspace'},
        'properties': {
            'Status': {'type': 'select'},
            'Name': {
                'type': 'title',
                'title': [{'plain_text': 'Roadmap'}, {'text': {'content': ' Q3'}}],
            },
        },
    }
    database = {'object': 'database', 'id': 'db-1', 'title': [{'plain_text': 'Tasks'}]}
    odd = {'object': 'block', 'id': 'bl-1', 'properties': 'oops', 'parent': 'x'}
    no_title = {'object': 'page', 'properties': {'Tags': {'type': 'multi_select'}, 'junk': 5}}
    payload = {
        'results': [page, 'junk', database, odd, no_title],
        'next_cursor': 'nc',
        'has_more': True,
    }
    tool, _ = _notion(payload, payload)
    result = tool.search('x', include_ids=True)
    assert result['next_cursor'] == 'nc'
    assert result['has_more'] is True
    assert result['results'][0] == {
        'page_ref': 'page_1',
        'object': 'page',
        'title': 'Roadmap Q3',
        'url': 'https://notion.test/pg-1',
        'last_edited_time': 't1',
        'archived': True,
        'parent_type': 'workspace',
        'page_id': 'pg-1',
    }
    assert result['results'][1] == {
        'result_ref': 'result_3',
        'object': 'database',
        'title': 'Tasks',
        'url': '',
        'last_edited_time': '',
        'archived': False,
        'page_id': 'db-1',
    }
    assert result['results'][2]['title'] == ''
    assert 'parent_type' not in result['results'][2]
    assert result['results'][3]['title'] == ''
    plain = tool.search('x')
    assert 'page_id' not in plain['results'][0]


def test_summaries_without_cursor_fields_and_with_malformed_results() -> None:
    tool, _ = _notion({'results': 'oops'}, {'results': None}, {})
    for _ in range(3):
        assert tool.search('x') == {'results': []}


def test_query_database_summary_and_raw() -> None:
    tool, _ = _notion(
        {
            'results': [
                {
                    'object': 'page',
                    'id': 'p',
                    'properties': {'t': {'type': 'title', 'title': 'bad'}},
                }
            ]
        },
        {'raw': 1},
    )
    result = tool.query_database('d1', include_ids=True)
    assert result['results'][0]['title'] == ''
    assert result['results'][0]['page_id'] == 'p'
    assert tool.query_database('d1', include_metadata=False) == {'raw': 1}


def test_title_rich_text_without_text_is_empty() -> None:
    tool, _ = _notion(
        {'results': [{'object': 'database', 'title': [{'plain_text': 5}, 'junk', {}]}]},
        {'results': [{'object': 'database', 'title': 'oops'}]},
    )
    assert tool.search('x')['results'][0]['title'] == ''
    assert tool.search('x')['results'][0]['title'] == ''
