# pyright: strict
"""Characterization tests for the Dropbox connector (RPC bodies, path resolution, summaries)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.dropbox import DropboxToolSet
from maivn_tools.testing import MockTransport, json_response

_BASE = 'https://api.dropbox.test'


def _dbx(*bodies: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return DropboxToolSet(token='dbx-token', base_url=_BASE + '/', transport=transport), transport


def test_constructor_and_rpc_posting() -> None:
    with pytest.raises(ValueError, match='token is required'):
        DropboxToolSet(token='')
    tool, transport = _dbx({'name': {}}, {'used': 1})
    tool.get_current_account()
    tool.get_space_usage()
    first, second = transport.requests
    assert (first.method, first.url, first.json_body) == (
        'POST',
        f'{_BASE}/2/users/get_current_account',
        {},
    )
    assert second.url == f'{_BASE}/2/users/get_space_usage'
    assert first.headers['Authorization'] == 'Bearer dbx-token'
    assert tool.client is tool.client
    default = MockTransport()
    default.enqueue(json_response({}))
    DropboxToolSet(token='t', transport=default).get_current_account()
    assert default.requests[0].url == 'https://api.dropboxapi.com/2/users/get_current_account'


# (method, args, kwargs, path, json body)
_RPC: list[tuple[str, tuple[Any, ...], dict[str, Any], str, dict[str, Any]]] = [
    (
        'list_folder',
        (),
        {},
        '/2/files/list_folder',
        {'path': '', 'recursive': False, 'include_deleted': False, 'limit': 25},
    ),
    (
        'list_folder',
        ('/docs',),
        {'recursive': True, 'include_deleted': True, 'limit': None},
        '/2/files/list_folder',
        {'path': '/docs', 'recursive': True, 'include_deleted': True},
    ),
    (
        'list_folder',
        ({'path_display': '/Docs'},),
        {'limit': 5},
        '/2/files/list_folder',
        {'path': '/Docs', 'recursive': False, 'include_deleted': False, 'limit': 5},
    ),
    ('list_folder_continue', ('cur',), {}, '/2/files/list_folder/continue', {'cursor': 'cur'}),
    (
        'get_metadata',
        ('/a.txt',),
        {},
        '/2/files/get_metadata',
        {'path': '/a.txt', 'include_deleted': False},
    ),
    (
        'get_metadata',
        ({'path_lower': '/a.txt'},),
        {'include_deleted': True},
        '/2/files/get_metadata',
        {'path': '/a.txt', 'include_deleted': True},
    ),
    (
        'search',
        ('report',),
        {},
        '/2/files/search_v2',
        {'query': 'report', 'options': {'max_results': 25}},
    ),
    (
        'search',
        ('report',),
        {'path': '/docs', 'max_results': 10},
        '/2/files/search_v2',
        {'query': 'report', 'options': {'max_results': 10, 'path': '/docs'}},
    ),
    ('get_temporary_link', ('/a.txt',), {}, '/2/files/get_temporary_link', {'path': '/a.txt'}),
    (
        'create_folder',
        ('/new',),
        {},
        '/2/files/create_folder_v2',
        {'path': '/new', 'autorename': False},
    ),
    (
        'create_folder',
        ('/new',),
        {'autorename': True},
        '/2/files/create_folder_v2',
        {'path': '/new', 'autorename': True},
    ),
    (
        'move',
        (),
        {'from_path': '/a', 'to_path': '/b'},
        '/2/files/move_v2',
        {'from_path': '/a', 'to_path': '/b', 'autorename': False, 'allow_shared_folder': False},
    ),
    (
        'move',
        (),
        {
            'from_path': {'id': 'id:abc'},
            'to_path': '/b',
            'autorename': True,
            'allow_shared_folder': True,
        },
        '/2/files/move_v2',
        {'from_path': 'id:abc', 'to_path': '/b', 'autorename': True, 'allow_shared_folder': True},
    ),
    (
        'copy',
        (),
        {'from_path': '/a', 'to_path': '/b', 'autorename': True},
        '/2/files/copy_v2',
        {'from_path': '/a', 'to_path': '/b', 'autorename': True},
    ),
    ('delete', ('/a',), {}, '/2/files/delete_v2', {'path': '/a'}),
    ('restore', (), {'path': '/a', 'rev': 'r1'}, '/2/files/restore', {'path': '/a', 'rev': 'r1'}),
    (
        'list_revisions',
        ('/a',),
        {},
        '/2/files/list_revisions',
        {'path': '/a', 'limit': 10, 'mode': 'path'},
    ),
    (
        'list_revisions',
        ('/a',),
        {'limit': 3},
        '/2/files/list_revisions',
        {'path': '/a', 'limit': 3, 'mode': 'path'},
    ),
    (
        'create_shared_link',
        ('/a',),
        {},
        '/2/sharing/create_shared_link_with_settings',
        {'path': '/a'},
    ),
    (
        'create_shared_link',
        ('/a',),
        {'require_password': True, 'link_password': 'pw', 'audience': 'team'},
        '/2/sharing/create_shared_link_with_settings',
        {
            'path': '/a',
            'settings': {'require_password': True, 'link_password': 'pw', 'audience': 'team'},
        },
    ),
    (
        'create_shared_link',
        ('/a',),
        {'audience': 'public'},
        '/2/sharing/create_shared_link_with_settings',
        {'path': '/a', 'settings': {'audience': 'public'}},
    ),
    ('list_shared_links', (), {}, '/2/sharing/list_shared_links', {}),
    (
        'list_shared_links',
        (),
        {'path': '/a', 'cursor': 'c'},
        '/2/sharing/list_shared_links',
        {'path': '/a', 'cursor': 'c'},
    ),
    ('list_file_requests', (), {}, '/2/file_requests/list_v2', {'limit': 1000}),
    ('list_file_requests', (), {'limit': 5}, '/2/file_requests/list_v2', {'limit': 5}),
    (
        'create_file_request',
        (),
        {'title': 'Upload', 'destination': '/uploads'},
        '/2/file_requests/create',
        {'title': 'Upload', 'destination': '/uploads'},
    ),
    (
        'create_file_request',
        (),
        {'title': 'Upload', 'destination': '/uploads', 'deadline_iso': '2026-12-31T00:00:00Z'},
        '/2/file_requests/create',
        {
            'title': 'Upload',
            'destination': '/uploads',
            'deadline': {'deadline': '2026-12-31T00:00:00Z'},
        },
    ),
]


@pytest.mark.parametrize(('method', 'args', 'kwargs', 'path', 'body'), _RPC)
def test_rpc_request_shapes(
    method: str, args: tuple[Any, ...], kwargs: dict[str, Any], path: str, body: dict[str, Any]
) -> None:
    tool, transport = _dbx({'ok': True})
    getattr(tool, method)(*args, **kwargs)
    request = transport.requests[0]
    assert (request.method, request.url, request.json_body) == ('POST', _BASE + path, body)
    assert request.params == {}


def test_revoke_shared_link_returns_confirmation() -> None:
    tool, transport = _dbx({})
    assert tool.revoke_shared_link('https://dropbox.test/s/abc') == {
        'url': 'https://dropbox.test/s/abc',
        'revoked': True,
    }
    assert transport.requests[0].url == f'{_BASE}/2/sharing/revoke_shared_link'
    assert transport.requests[0].json_body == {'url': 'https://dropbox.test/s/abc'}


_VALIDATION: list[tuple[str, tuple[Any, ...], dict[str, Any], str]] = [
    ('list_folder_continue', ('',), {}, 'cursor must be a non-empty string'),
    ('get_metadata', ('',), {}, 'path must be a non-empty string'),
    ('get_metadata', (None,), {}, 'path must be a string or a Dropbox entry dict'),
    ('get_metadata', (5,), {}, 'path must be a string or a Dropbox entry dict'),
    ('get_metadata', ({'nope': 1},), {}, 'dict candidate has no Dropbox path'),
    ('get_metadata', ({'metadata': {'nope': 1}},), {}, 'dict candidate has no Dropbox path'),
    (
        'get_metadata',
        ({'metadata': {'metadata': {'nope': 1}}},),
        {},
        'dict candidate has no Dropbox path',
    ),
    ('get_metadata', ([],), {}, 'no usable Dropbox path'),
    ('get_metadata', ([{'x': 1}],), {}, 'no usable Dropbox path'),
    ('list_folder', ([],), {}, 'no usable Dropbox path'),
    ('search', ('',), {}, 'query must be a non-empty string'),
    ('search', ('x',), {'max_results': 0}, 'max_results must be between 1 and 1000'),
    ('search', ('x',), {'max_results': 1001}, 'max_results must be between 1 and 1000'),
    ('create_folder', ('',), {}, 'path must be a non-empty string'),
    ('move', (), {'from_path': '/a', 'to_path': ''}, 'to_path must be non-empty'),
    ('copy', (), {'from_path': '/a', 'to_path': ''}, 'to_path must be non-empty'),
    ('move', (), {'from_path': '', 'to_path': '/b'}, 'path must be a non-empty string'),
    ('delete', ('',), {}, 'path must be a non-empty string'),
    ('restore', (), {'path': '', 'rev': 'r'}, 'path and rev must be non-empty'),
    ('restore', (), {'path': '/a', 'rev': ''}, 'path and rev must be non-empty'),
    ('revoke_shared_link', ('',), {}, 'url must be a non-empty string'),
    ('create_file_request', (), {'title': '', 'destination': '/d'}, 'title and destination'),
    ('create_file_request', (), {'title': 't', 'destination': ''}, 'title and destination'),
]


@pytest.mark.parametrize(('method', 'args', 'kwargs', 'match'), _VALIDATION)
def test_validation_errors_are_raised_before_any_request(
    method: str, args: tuple[Any, ...], kwargs: dict[str, Any], match: str
) -> None:
    tool, transport = _dbx()
    with pytest.raises(ValueError, match=match):
        getattr(tool, method)(*args, **kwargs)
    assert transport.requests == []


def test_search_limit_boundaries_are_inclusive() -> None:
    tool, transport = _dbx({}, {})
    tool.search('x', max_results=1)
    tool.search('x', max_results=1000)
    assert [r.json_body['options']['max_results'] for r in transport.requests] == [1, 1000]


def test_path_resolution_from_nested_entries() -> None:
    tool, transport = _dbx(*[{}] * 6)
    tool.get_metadata({'metadata': {'path_display': '/via-metadata'}})
    tool.get_metadata({'metadata': {'metadata': {'path_lower': '/via-inner'}}})
    tool.get_metadata({'metadata': {'nope': 1, 'metadata': {'id': 'id:deep'}}})
    tool.get_metadata([{'nothing': 1}, {'path': '/via-list'}])
    tool.get_metadata(({'id': 'id:tuple'},))
    tool.list_folder(('/via-tuple',))
    assert [r.json_body['path'] for r in transport.requests] == [
        '/via-metadata',
        '/via-inner',
        'id:deep',
        '/via-list',
        'id:tuple',
        '/via-tuple',
    ]


def test_list_folder_summaries_cursor_and_raw() -> None:
    payload = {
        'entries': [
            {
                '.tag': 'folder',
                'name': 'Docs',
                'path_display': '/Docs',
                'id': 'id:1',
            },
            {
                '.tag': 'file',
                'name': 'a.txt',
                'path_lower': '/docs/a.txt',
                'size': 12,
                'server_modified': 't1',
                'id': 'id:2',
                'rev': 'rev2',
            },
            {'.tag': 'deleted', 'name': 'gone', 'client_modified': 't0', 'id': 'id:3'},
            {'name': 'untagged'},
            'junk',
        ],
        'has_more': True,
        'cursor': 'next-cursor',
    }
    tool, _ = _dbx(payload, payload, payload, {'raw': 1})
    result = tool.list_folder('/Docs', include_ids=True)
    assert result['has_more'] is True
    assert result['cursor'] == 'next-cursor'
    assert result['items'][0] == {
        'folder_ref': 'folder_1',
        'name': 'Docs',
        'kind': 'folder',
        'path': '/Docs',
        'size': 0,
        'modified_time': '',
        'id': 'id:1',
    }
    assert result['items'][1] == {
        'file_ref': 'file_2',
        'name': 'a.txt',
        'kind': 'file',
        'path': '/docs/a.txt',
        'size': 12,
        'modified_time': 't1',
        'id': 'id:2',
        'rev': 'rev2',
    }
    assert result['items'][2]['entry_ref'] == 'entry_3'
    assert result['items'][2]['modified_time'] == 't0'
    assert result['items'][3] == {
        'entry_ref': 'entry_4',
        'name': 'untagged',
        'kind': '',
        'path': '',
        'size': 0,
        'modified_time': '',
    }
    plain = tool.list_folder('/Docs')
    assert all('id' not in item for item in plain['items'])
    continued = tool.list_folder_continue('cur', include_ids=True)
    assert continued['items'][1]['rev'] == 'rev2'
    assert tool.list_folder_continue('cur', include_metadata=False) == {'raw': 1}


def test_list_folder_raw_and_missing_pagination_fields() -> None:
    tool, _ = _dbx(
        {'entries': 'oops'},
        {'entries': None},
        {'entries': [{'.tag': 'file', 'id': 'i'}]},
        {'raw': 2},
    )
    assert tool.list_folder('/x') == {'items': []}
    assert tool.list_folder('/x') == {'items': []}
    only_id = tool.list_folder('/x', include_ids=True)['items'][0]
    assert only_id['id'] == 'i'
    assert 'rev' not in only_id
    assert tool.list_folder('/x', include_metadata=False) == {'raw': 2}


def test_search_summarizes_nested_match_metadata() -> None:
    payload = {
        'matches': [
            {
                'metadata': {
                    'metadata': {
                        '.tag': 'file',
                        'name': 'a.txt',
                        'path_display': '/a.txt',
                        'id': 'id:1',
                    }
                }
            },
            {'metadata': {'.tag': 'folder', 'name': 'F', 'path_display': '/F'}},
            {'metadata': 'oops', '.tag': 'file', 'name': 'flat'},
            {'metadata': {'metadata': 'oops', '.tag': 'file', 'name': 'half'}},
            'junk',
        ],
        'has_more': False,
    }
    tool, transport = _dbx(payload, {'raw': True})
    result = tool.search('a', include_ids=True)
    assert [i.get('name') for i in result['items']] == ['a.txt', 'F', 'flat', 'half']
    assert result['items'][0]['id'] == 'id:1'
    assert result['items'][1]['folder_ref'] == 'folder_2'
    assert 'has_more' not in result
    assert 'cursor' not in result
    assert tool.search('a', include_metadata=False) == {'raw': True}
    assert transport.requests[0].json_body == {'query': 'a', 'options': {'max_results': 25}}
