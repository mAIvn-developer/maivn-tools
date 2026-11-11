# pyright: strict
"""Characterization tests for the Supabase connector (U06 child B)."""

from __future__ import annotations

from typing import Any, cast

import pytest

from maivn_tools.connectors.supabase import SupabaseToolSet
from maivn_tools.runtime.http import HttpResponse
from maivn_tools.testing import MockTransport, json_response, text_response

BASE = 'https://proj.supabase.test'


def _any(value: object) -> Any:
    return value


def _d(value: object) -> dict[str, Any]:
    return cast('dict[str, Any]', value)


def _sb(*bodies: Any, **kwargs: Any) -> tuple[SupabaseToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return (
        SupabaseToolSet(project_url=f'{BASE}/', api_key='anon-key', transport=transport, **kwargs),
        transport,
    )


# MARK: - Construction and auth


def test_auth_headers_and_token_override() -> None:
    sb, transport = _sb({'users': []})
    sb.list_users()
    headers = transport.requests[0].headers
    assert headers['apikey'] == 'anon-key'
    assert headers['Authorization'] == 'Bearer anon-key'
    impersonating, impersonating_transport = _sb({'users': []}, access_token='user-jwt')
    impersonating.list_users()
    sent = impersonating_transport.requests[0].headers
    assert sent['apikey'] == 'anon-key'
    assert sent['Authorization'] == 'Bearer user-jwt'
    assert impersonating.client.auth.describe() == {
        'mode': 'api_key',
        'headers': ['apikey', 'Authorization'],
    }


def test_constructor_requires_url_and_key() -> None:
    with pytest.raises(ValueError, match='project_url and api_key are required'):
        SupabaseToolSet(project_url='', api_key='k')
    with pytest.raises(ValueError, match='project_url and api_key are required'):
        SupabaseToolSet(project_url=BASE, api_key='')


def test_caller_headers_cannot_override_credentials() -> None:
    sb, transport = _sb({})
    sb.invoke_function('hello', headers={'apikey': 'evil', 'Authorization': 'Bearer evil'})
    sent = transport.requests[0].headers
    assert sent['apikey'] == 'anon-key'
    assert sent['Authorization'] == 'Bearer anon-key'


# MARK: - select


def test_select_builds_query_headers_and_returns_envelope() -> None:
    sb, transport = _sb(
        [{'id': 1}],
    )
    result = sb.select(
        'items',
        select='id,name',
        filter={'id': 'eq.1', 'status': 'in.(a,b)'},
        order='id.desc',
        limit=5,
        offset=10,
        range_start=0,
        range_end=4,
        schema='private',
        count='exact',
    )
    request = transport.requests[0]
    assert (request.method, request.url) == ('GET', f'{BASE}/rest/v1/items')
    assert request.params == {
        'select': 'id,name',
        'id': 'eq.1',
        'status': 'in.(a,b)',
        'order': 'id.desc',
        'limit': '5',
        'offset': '10',
    }
    assert request.headers['Accept-Profile'] == 'private'
    assert request.headers['Range'] == '0-4'
    assert request.headers['Range-Unit'] == 'items'
    assert request.headers['Prefer'] == 'count=exact'
    assert result['status'] == 200
    assert result['body'] == [{'id': 1}]
    assert result['headers']['Content-Type'] == 'application/json'


def test_select_defaults() -> None:
    sb, transport = _sb([])
    sb.select('items')
    request = transport.requests[0]
    assert request.params == {'select': '*', 'limit': '100'}
    assert request.headers['Accept-Profile'] == 'public'
    assert 'Range' not in request.headers
    assert 'Prefer' not in request.headers
    custom, custom_transport = _sb([], schema='tenant')
    custom.select('items', limit=None)
    assert custom_transport.requests[0].headers['Accept-Profile'] == 'tenant'
    assert custom_transport.requests[0].params == {'select': '*'}


def test_select_range_needs_both_ends() -> None:
    sb, transport = _sb([], [])
    sb.select('items', range_start=0)
    sb.select('items', range_end=3)
    for request in transport.requests:
        assert 'Range' not in request.headers


def test_select_head_and_unparseable_bodies() -> None:
    transport = MockTransport()
    transport.enqueue(
        HttpResponse(status=200, headers={'Content-Range': '0-0/42'}, body=b'', url='u')
    )
    transport.enqueue(text_response('not json'))
    sb = SupabaseToolSet(project_url=BASE, api_key='k', transport=transport)
    head = sb.select('items', head=True, count='planned')
    assert transport.requests[0].method == 'HEAD'
    assert transport.requests[0].headers['Prefer'] == 'count=planned'
    assert head['body'] is None
    assert head['headers']['Content-Range'] == '0-0/42'
    assert sb.select('items')['body'] is None


def test_select_validation() -> None:
    sb, transport = _sb()
    with pytest.raises(ValueError, match='table must be a non-empty string'):
        sb.select('')
    with pytest.raises(ValueError, match='filter column must match'):
        sb.select('items', filter={'bad col': 'eq.1'})
    with pytest.raises(ValueError, match='count must be exact/planned/estimated'):
        sb.select('items', count='all')
    assert transport.requests == []


@pytest.mark.parametrize(
    'table',
    [
        'items; drop table users',
        'a/b',
        '../auth',
        'items?select=*',
        '1items',
        'it ems',
        'items-x',
        'a.b',
    ],
)
def test_table_names_that_are_not_identifiers_are_refused(table: str) -> None:
    sb, transport = _sb()
    for call in (
        lambda: sb.select(table),
        lambda: sb.insert(table, {'a': 1}),
        lambda: sb.update(table, filter={'id': 'eq.1'}, values={'a': 1}),
        lambda: sb.delete(table, filter={'id': 'eq.1'}),
        lambda: sb.rpc(table),
    ):
        with pytest.raises(ValueError, match='must match'):
            call()
    assert transport.requests == []


# MARK: - insert, update, delete


def test_insert_headers_and_params() -> None:
    sb, transport = _sb([{'id': 1}], [], [])
    rows = [{'name': 'a'}, {'name': 'b'}]
    assert sb.insert('items', rows, upsert=True, on_conflict='name', schema='private') == [
        {'id': 1}
    ]
    sb.insert('items', {'name': 'x'}, return_representation=False)
    sb.insert('items', {'name': 'x'}, return_representation=False, upsert=True)
    upsert, minimal, minimal_upsert = transport.requests
    assert (upsert.method, upsert.url) == ('POST', f'{BASE}/rest/v1/items')
    assert upsert.json_body == rows
    assert upsert.params == {'on_conflict': 'name'}
    assert upsert.headers['Prefer'] == 'return=representation,resolution=merge-duplicates'
    assert upsert.headers['Content-Profile'] == 'private'
    assert minimal.json_body == {'name': 'x'}
    assert 'Prefer' not in minimal.headers
    assert minimal.params == {}
    assert minimal_upsert.headers['Prefer'] == 'resolution=merge-duplicates'
    with pytest.raises(ValueError, match='rows must be non-empty'):
        sb.insert('items', [])


def test_update_requires_filter_and_values() -> None:
    sb, transport = _sb([{'id': 1}], [])
    assert sb.update('items', filter={'id': 'eq.1'}, values={'name': 'n'}, schema='private') == [
        {'id': 1}
    ]
    sb.update('items', filter={'id': 'eq.1'}, values={'name': 'n'}, return_representation=False)
    full, minimal = transport.requests
    assert (full.method, full.url) == ('PATCH', f'{BASE}/rest/v1/items')
    assert full.params == {'id': 'eq.1'}
    assert full.json_body == {'name': 'n'}
    assert full.headers['Prefer'] == 'return=representation'
    assert full.headers['Content-Profile'] == 'private'
    assert 'Prefer' not in minimal.headers
    with pytest.raises(ValueError, match='refuse to update all rows'):
        sb.update('items', filter={}, values={'a': 1})
    with pytest.raises(ValueError, match='values must be non-empty'):
        sb.update('items', filter={'id': 'eq.1'}, values={})
    with pytest.raises(ValueError, match='filter column must match'):
        sb.update('items', filter={'id;': 'eq.1'}, values={'a': 1})


def test_delete_requires_filter_and_reports_status() -> None:
    transport = MockTransport()
    transport.enqueue(HttpResponse(status=204, headers={}, body=b'', url='u'))
    sb = SupabaseToolSet(project_url=BASE, api_key='k', transport=transport)
    assert sb.delete('items', filter={'id': 'eq.1'}, schema='private') == {
        'table': 'items',
        'deleted': True,
        'status': 204,
    }
    request = transport.requests[0]
    assert (request.method, request.url, request.params) == (
        'DELETE',
        f'{BASE}/rest/v1/items',
        {'id': 'eq.1'},
    )
    assert request.headers['Content-Profile'] == 'private'
    with pytest.raises(ValueError, match='refuse to delete all rows'):
        sb.delete('items', filter={})
    with pytest.raises(ValueError, match='filter column must match'):
        sb.delete('items', filter={'id or 1=1': 'eq.1'})


# MARK: - rpc and vectors


def test_rpc_and_match_vectors() -> None:
    sb, transport = _sb({'ok': 1}, [], [])
    assert sb.rpc('my_fn', args={'a': 1}, schema='private') == {'ok': 1}
    sb.rpc('my_fn')
    rpc, bare = transport.requests[0], transport.requests[1]
    assert (rpc.method, rpc.url) == ('POST', f'{BASE}/rest/v1/rpc/my_fn')
    assert rpc.json_body == {'a': 1}
    assert rpc.headers['Content-Profile'] == 'private'
    assert bare.json_body == {}
    assert bare.headers['Content-Profile'] == 'public'


def test_match_vectors_arguments() -> None:
    sb, transport = _sb([], [])
    sb.match_vectors(
        function_name='match_docs',
        embedding=[0.1, 0.2],
        match_count=3,
        match_threshold=0.5,
        extra_args={'filter': {'kind': 'a'}},
        schema='private',
    )
    sb.match_vectors(function_name='match_docs', embedding=[0.1])
    full, bare = transport.requests
    assert full.url == f'{BASE}/rest/v1/rpc/match_docs'
    assert full.json_body == {
        'query_embedding': [0.1, 0.2],
        'match_count': 3,
        'match_threshold': 0.5,
        'filter': {'kind': 'a'},
    }
    assert full.headers['Content-Profile'] == 'private'
    assert bare.json_body == {'query_embedding': [0.1], 'match_count': 10}
    with pytest.raises(ValueError, match='embedding must be a non-empty list'):
        sb.match_vectors(function_name='match_docs', embedding=[])
    with pytest.raises(ValueError, match='function_name must match'):
        sb.match_vectors(function_name='bad-name', embedding=[0.1])


# MARK: - Auth admin


def test_list_users_summaries() -> None:
    sb, transport = _sb(
        {
            'users': [
                {
                    'id': 'u1',
                    'email': 'a@example.test',
                    'phone': '+15550100',
                    'role': 'authenticated',
                    'created_at': 'c',
                    'last_sign_in_at': 'l',
                    'email_confirmed_at': 'ec',
                    'confirmed_at': 'cc',
                },
                'junk',
                {'id': 'u3', 'confirmed_at': 'cc'},
            ],
            'total': 3,
            'next_page': 2,
            'last_page': 4,
        }
    )
    result = sb.list_users(page=2, per_page=3, include_ids=True)
    request = transport.requests[0]
    assert request.url == f'{BASE}/auth/v1/admin/users'
    assert request.params == {'page': 2, 'per_page': 3}
    assert result['page'] == 2
    assert result['per_page'] == 3
    assert result['total'] == 3
    assert result['next_page'] == 2
    assert result['last_page'] == 4
    assert result['users'][0] == {
        'user_ref': 'user_1',
        'user_id': 'u1',
        'email': 'a@example.test',
        'phone': '+15550100',
        'role': 'authenticated',
        'created_at': 'c',
        'last_sign_in_at': 'l',
        'confirmed_at': 'ec',
    }
    assert result['users'][1]['user_ref'] == 'user_3'
    assert result['users'][1]['confirmed_at'] == 'cc'
    assert result['users'][1]['email'] == ''


def test_list_users_defaults_and_raw_mode() -> None:
    sb, transport = _sb({'users': [{'id': 'secret'}]}, {'users': None}, {'users': [], 'x': 1})
    summary = sb.list_users()
    assert transport.requests[0].params == {'page': 1, 'per_page': 25}
    assert 'user_id' not in summary['users'][0]
    for key in ('total', 'next_page', 'last_page'):
        assert key not in summary
    assert sb.list_users()['users'] == []
    assert sb.list_users(include_metadata=False) == {'users': [], 'x': 1}


def test_user_crud_requests() -> None:
    sb, transport = _sb({'id': 'u1'}, {'id': 'u2'}, {'id': 'u1'}, {})
    sb.get_user(_any({'user_id': 'u1'}))
    sb.create_user(
        email='a@example.test',
        phone='+15550100',
        password='pw',
        email_confirm=True,
        phone_confirm=True,
        user_metadata={'n': 1},
        app_metadata={'r': 'x'},
    )
    sb.update_user({'id': 'u1'}, {'email': 'b@example.test'})
    assert sb.delete_user([{'x': 1}, 'u1']) == {'id': 'u1', 'deleted': True}
    get, create, update, delete = transport.requests
    assert get.url == f'{BASE}/auth/v1/admin/users/u1'
    assert (create.method, create.url) == ('POST', f'{BASE}/auth/v1/admin/users')
    assert create.json_body == {
        'email': 'a@example.test',
        'phone': '+15550100',
        'password': 'pw',
        'email_confirm': True,
        'phone_confirm': True,
        'user_metadata': {'n': 1},
        'app_metadata': {'r': 'x'},
    }
    assert (update.method, update.url, update.json_body) == (
        'PUT',
        f'{BASE}/auth/v1/admin/users/u1',
        {'email': 'b@example.test'},
    )
    assert (delete.method, delete.url) == ('DELETE', f'{BASE}/auth/v1/admin/users/u1')


def test_create_user_minimal_and_validation() -> None:
    sb, transport = _sb({'id': 'u'})
    sb.create_user(phone='+15550100')
    assert transport.requests[0].json_body == {'phone': '+15550100'}
    with pytest.raises(ValueError, match='email or phone is required'):
        sb.create_user()
    with pytest.raises(ValueError, match='fields must be a non-empty dict'):
        sb.update_user('u1', {})


@pytest.mark.parametrize(
    'candidate',
    ['', {}, {'id': 5}, [], [{}], 7, None, {'a': {'b': 1}}],
)
def test_identifier_extraction_failures(candidate: Any) -> None:
    sb, transport = _sb()
    with pytest.raises(ValueError, match=r'identifier|could not extract'):
        sb.get_user(candidate)
    assert transport.requests == []


def test_identifier_extraction_finds_nested_ids() -> None:
    sb, transport = _sb({}, {})
    sb.get_user(_any({'meta': {'x': 1}, 'user': {'id': 'nested-1'}}))
    sb.get_user(_any(({'bad': 1}, {'user_id': 'listed'})))
    assert transport.requests[0].url == f'{BASE}/auth/v1/admin/users/nested-1'
    assert transport.requests[1].url == f'{BASE}/auth/v1/admin/users/listed'


def test_invite_user() -> None:
    sb, transport = _sb({'id': 'u'}, {'id': 'u'})
    sb.invite_user('a@example.test', data={'team': 'x'})
    sb.invite_user('b@example.test')
    with_data, bare = transport.requests
    assert with_data.url == f'{BASE}/auth/v1/invite'
    assert with_data.json_body == {'email': 'a@example.test', 'data': {'team': 'x'}}
    assert bare.json_body == {'email': 'b@example.test'}
    with pytest.raises(ValueError, match='email must be a non-empty string'):
        sb.invite_user('')


# MARK: - Storage


def test_list_buckets_summaries_and_raw() -> None:
    sb, transport = _sb(
        [
            {
                'id': 'b1',
                'name': 'Docs',
                'public': True,
                'file_size_limit': 10,
                'allowed_mime_types': ['image/png'],
                'created_at': 'c',
            },
            'junk',
            {'id': 'b3'},
        ],
        {'not': 'a list'},
        [{'id': 'raw'}],
    )
    result = _d(sb.list_buckets())
    assert transport.requests[0].url == f'{BASE}/storage/v1/bucket'
    assert result['buckets'][0] == {
        'bucket_ref': 'bucket_1',
        'bucket_id': 'b1',
        'name': 'Docs',
        'public': True,
        'file_size_limit': 10,
        'allowed_mime_types': ['image/png'],
        'created_at': 'c',
    }
    assert result['buckets'][1] == {
        'bucket_ref': 'bucket_3',
        'bucket_id': 'b3',
        'name': 'b3',
        'public': False,
        'file_size_limit': None,
        'allowed_mime_types': [],
        'created_at': '',
    }
    assert _d(sb.list_buckets()) == {'buckets': []}
    assert sb.list_buckets(include_metadata=False) == [{'id': 'raw'}]


def test_create_and_delete_bucket() -> None:
    sb, transport = _sb({'name': 'b'}, {'name': 'c'}, {})
    sb.create_bucket(
        bucket_id='b',
        name='Bucket',
        public=True,
        file_size_limit=100,
        allowed_mime_types=['text/plain'],
    )
    sb.create_bucket(bucket_id='c')
    assert sb.delete_bucket({'name': 'c'}) == {'id': 'c', 'deleted': True}
    full, bare, delete = transport.requests
    assert (full.method, full.url) == ('POST', f'{BASE}/storage/v1/bucket')
    assert full.json_body == {
        'id': 'b',
        'name': 'Bucket',
        'public': True,
        'file_size_limit': 100,
        'allowed_mime_types': ['text/plain'],
    }
    assert bare.json_body == {'id': 'c', 'name': 'c', 'public': False}
    assert (delete.method, delete.url) == ('DELETE', f'{BASE}/storage/v1/bucket/c')
    with pytest.raises(ValueError, match='bucket_id must be a non-empty string'):
        sb.create_bucket(bucket_id='')


def test_list_objects_summaries_and_raw() -> None:
    sb, transport = _sb(
        [
            {
                'name': 'a.txt',
                'metadata': {'size': 12, 'mimetype': 'text/plain'},
                'updated_at': 'u',
                'created_at': 'c',
            },
            'junk',
            {'name': 'b', 'metadata': 'bad'},
        ],
        'not-a-list',
        [{'name': 'raw'}],
    )
    result = _d(
        sb.list_objects(
            {'bucket_id': 'docs'}, prefix='dir/', limit=5, offset=2, sort_by='created_at'
        )
    )
    request = transport.requests[0]
    assert (request.method, request.url) == ('POST', f'{BASE}/storage/v1/object/list/docs')
    assert request.json_body == {
        'prefix': 'dir/',
        'limit': 5,
        'offset': 2,
        'sortBy': {'column': 'created_at', 'order': 'asc'},
    }
    assert result['bucket_id'] == 'docs'
    assert result['objects'][0] == {
        'object_ref': 'object_1',
        'name': 'a.txt',
        'size': 12,
        'content_type': 'text/plain',
        'updated_at': 'u',
        'created_at': 'c',
    }
    assert result['objects'][1] == {
        'object_ref': 'object_3',
        'name': 'b',
        'size': None,
        'content_type': '',
        'updated_at': '',
        'created_at': '',
    }
    assert _d(sb.list_objects('docs'))['objects'] == []
    assert transport.requests[1].json_body == {
        'prefix': '',
        'limit': 25,
        'offset': 0,
        'sortBy': {'column': 'name', 'order': 'asc'},
    }
    assert sb.list_objects('docs', include_metadata=False) == [{'name': 'raw'}]


def test_signed_url_and_delete_object() -> None:
    sb, transport = _sb({'signedURL': '/x'}, {'signedURL': '/y'}, {})
    sb.create_signed_url({'id': 'docs'}, 'dir/a.txt', expires_in=60, download=True)
    sb.create_signed_url('docs', 'a.txt')
    assert sb.delete_object('docs', 'dir/a.txt') == {
        'bucket': 'docs',
        'path': 'dir/a.txt',
        'deleted': True,
    }
    signed, plain, delete = transport.requests
    assert (signed.method, signed.url) == ('POST', f'{BASE}/storage/v1/object/sign/docs/dir/a.txt')
    assert signed.json_body == {'expiresIn': 60, 'download': True}
    assert plain.json_body == {'expiresIn': 3600}
    assert (delete.method, delete.url) == ('DELETE', f'{BASE}/storage/v1/object/docs/dir/a.txt')
    with pytest.raises(ValueError, match='path must be a non-empty string'):
        sb.create_signed_url('docs', '')
    with pytest.raises(ValueError, match='path must be a non-empty string'):
        sb.delete_object('docs', '')


# MARK: - Edge functions


def test_invoke_function_json_and_text_responses() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({'answer': 42}, status=201))
    transport.enqueue(text_response('plain text'))
    sb = SupabaseToolSet(project_url=BASE, api_key='k', transport=transport)
    result = sb.invoke_function('hello', body={'q': 1}, headers={'X-Trace': 't'})
    assert result == {'status': 201, 'body': {'answer': 42}}
    assert sb.invoke_function('hello') == {'status': 200, 'body': 'plain text'}
    first, second = transport.requests
    assert (first.method, first.url) == ('POST', f'{BASE}/functions/v1/hello')
    assert first.json_body == {'q': 1}
    assert first.headers['X-Trace'] == 't'
    assert second.json_body == {}
    with pytest.raises(ValueError, match='function_name must be a non-empty string'):
        sb.invoke_function('')
