# pyright: strict
"""Characterization tests for the Box connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.box import BoxToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://api.box.com/2.0'


def _box(*bodies: Any) -> tuple[BoxToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return BoxToolSet(token='box-fake', transport=transport), transport


def test_constructor_auth_and_validation() -> None:
    box, transport = _box({'id': '1'})
    box.get_current_user()
    assert transport.requests[0].url == f'{BASE}/users/me'
    assert transport.requests[0].headers['Authorization'] == 'Bearer box-fake'
    assert box.client.auth is not None
    with pytest.raises(ValueError, match='token is required'):
        BoxToolSet(token='')


# MARK: - Identifier resolution

_ID_CASES: list[tuple[Any, str]] = [
    ('42', '42'),
    ({'folder_id': '7'}, '7'),
    ({'file_id': '8', 'id': '9'}, '8'),
    ({'item_id': '10'}, '10'),
    ({'id': '11'}, '11'),
    ({'folder_id': '', 'id': '12'}, '12'),
    ([{'x': 1}, '', {'id': '13'}], '13'),
    (('14',), '14'),
]


@pytest.mark.parametrize(('candidate', 'expected'), _ID_CASES)
def test_folder_id_resolution(candidate: Any, expected: str) -> None:
    box, transport = _box({})
    box.get_folder(candidate)
    assert transport.requests[0].url == f'{BASE}/folders/{expected}'


_BAD_ID_CASES: list[tuple[Any, str]] = [
    ('', 'id must be a non-empty string'),
    ({}, 'dict candidate has no usable Box id'),
    ({'id': 5}, 'dict candidate has no usable Box id'),
    ([], 'no usable Box id in candidate sequence'),
    ([{}, ''], 'no usable Box id in candidate sequence'),
    (7, 'id must be a string or a Box entry dict'),
    (None, 'id must be a string or a Box entry dict'),
]


@pytest.mark.parametrize(('candidate', 'message'), _BAD_ID_CASES)
def test_id_resolution_failures_make_no_request(candidate: Any, message: str) -> None:
    box, transport = _box()
    with pytest.raises(ValueError, match=message):
        box.get_folder(candidate)
    assert transport.requests == []


def test_get_folder_defaults_to_root() -> None:
    box, transport = _box({})
    box.get_folder()
    assert transport.requests[0].url == f'{BASE}/folders/0'


# MARK: - Listing and search


def test_list_folder_items_summaries() -> None:
    box, transport = _box(
        {
            'entries': [
                {
                    'type': 'folder',
                    'id': 'f1',
                    'name': 'Docs',
                    'modified_at': 'm',
                    'owned_by': {'name': 'Ann', 'login': 'ann@example.test'},
                    'parent': {'id': 'p1'},
                },
                {
                    'type': 'file',
                    'id': 'f2',
                    'name': 'a.txt',
                    'size': 12,
                    'owned_by': {'login': 'bob@example.test'},
                    'parent': {'id': ''},
                },
                'junk',
                {'type': 'web_link', 'id': 'w1', 'parent': 'bad'},
            ],
            'total_count': 4,
            'offset': 5,
            'limit': 10,
        }
    )
    result = box.list_folder_items({'folder_id': '77'}, offset=5, limit=10, include_ids=True)
    request = transport.requests[0]
    assert request.url == f'{BASE}/folders/77/items'
    assert request.params == {
        'offset': 5,
        'limit': 10,
        'fields': 'name,size,modified_at,type,parent,owned_by',
    }
    assert result['total_count'] == 4
    assert result['offset'] == 5
    assert result['limit'] == 10
    folder, file, link = result['items']
    assert folder == {
        'folder_ref': 'folder_1',
        'name': 'Docs',
        'kind': 'folder',
        'size': 0,
        'modified_time': 'm',
        'owner': 'Ann',
        'folder_id': 'f1',
        'parent_id': 'p1',
    }
    assert file['file_ref'] == 'file_2'
    assert file['owner'] == 'bob@example.test'
    assert file['file_id'] == 'f2'
    assert 'parent_id' not in file
    assert link['item_ref'] == 'item_4'
    assert link['id'] == 'w1'
    assert 'parent_id' not in link


def test_list_folder_items_defaults_fields_and_raw_mode() -> None:
    box, transport = _box({'entries': [{'type': 'file', 'id': 'f'}]}, {'entries': [], 'x': 1}, {})
    result = box.list_folder_items()
    assert transport.requests[0].url == f'{BASE}/folders/0/items'
    assert transport.requests[0].params == {
        'offset': 0,
        'limit': 25,
        'fields': 'name,size,modified_at,type,parent,owned_by',
    }
    assert 'file_id' not in result['items'][0]
    assert 'total_count' not in result
    assert box.list_folder_items(include_metadata=False) == {'entries': [], 'x': 1}
    assert 'fields' not in transport.requests[1].params
    box.list_folder_items(fields=['name', 'id'], include_metadata=False)
    assert transport.requests[2].params['fields'] == 'name,id'


def test_search_params_and_summaries() -> None:
    box, transport = _box(
        {'entries': [{'type': 'file', 'id': 'f', 'name': 'a'}], 'total_count': 1},
        {'entries': []},
        {'entries': [], 'raw': True},
    )
    result = box.search(
        'report',
        type='file',
        scope='user_content',
        offset=2,
        limit=3,
        file_extensions=['pdf', 'docx'],
        include_ids=True,
    )
    request = transport.requests[0]
    assert request.url == f'{BASE}/search'
    assert request.params == {
        'query': 'report',
        'offset': 2,
        'limit': 3,
        'type': 'file',
        'scope': 'user_content',
        'file_extensions': 'pdf,docx',
        'fields': 'name,size,modified_at,type,parent,owned_by',
    }
    assert result['items'][0]['file_id'] == 'f'
    assert result['total_count'] == 1
    box.search('report')
    assert transport.requests[1].params == {
        'query': 'report',
        'offset': 0,
        'limit': 25,
        'fields': 'name,size,modified_at,type,parent,owned_by',
    }
    assert box.search('report', include_metadata=False) == {'entries': [], 'raw': True}
    assert 'fields' not in transport.requests[2].params
    with pytest.raises(ValueError, match='query must be a non-empty string'):
        box.search('')


# MARK: - Writes


def test_update_and_copy_folder() -> None:
    box, transport = _box({}, {}, {}, {})
    box.update_folder({'folder_id': '5'}, name='New', parent_id='9', description='about')
    box.update_folder('5', parent_id='9')
    box.copy_folder('5', parent_id='9', name='Copy')
    box.copy_folder('5', parent_id='9')
    full, parent_only, copy_named, copy_bare = transport.requests
    assert (full.method, full.url) == ('PUT', f'{BASE}/folders/5')
    assert full.json_body == {'name': 'New', 'parent': {'id': '9'}, 'description': 'about'}
    assert parent_only.json_body == {'parent': {'id': '9'}}
    assert (copy_named.method, copy_named.url) == ('POST', f'{BASE}/folders/5/copy')
    assert copy_named.json_body == {'parent': {'id': '9'}, 'name': 'Copy'}
    assert copy_bare.json_body == {'parent': {'id': '9'}}
    with pytest.raises(ValueError, match='at least one of name/parent_id/description'):
        box.update_folder('5')
    with pytest.raises(ValueError, match='parent_id must be non-empty'):
        box.copy_folder('5', parent_id='')


def test_update_and_copy_file() -> None:
    box, transport = _box({}, {}, {}, {})
    box.update_file({'file_id': '6'}, name='n', parent_id='9', description='d')
    box.update_file('6', description='only')
    box.copy_file('6', parent_id='9', name='Copy', version='v1')
    box.copy_file('6', parent_id='9')
    full, desc_only, copy_full, copy_bare = transport.requests
    assert (full.method, full.url) == ('PUT', f'{BASE}/files/6')
    assert full.json_body == {'name': 'n', 'parent': {'id': '9'}, 'description': 'd'}
    assert desc_only.json_body == {'description': 'only'}
    assert (copy_full.method, copy_full.url) == ('POST', f'{BASE}/files/6/copy')
    assert copy_full.json_body == {'parent': {'id': '9'}, 'name': 'Copy', 'version': 'v1'}
    assert copy_bare.json_body == {'parent': {'id': '9'}}
    with pytest.raises(ValueError, match='at least one of name/parent_id/description'):
        box.update_file('6')
    with pytest.raises(ValueError, match='parent_id must be non-empty'):
        box.copy_file('6', parent_id='')


# MARK: - Collaborations and shared links


def test_list_collaborations() -> None:
    box, transport = _box({'entries': []}, {'entries': []})
    box.list_collaborations(item_id='5', item_type='folder')
    box.list_collaborations(item_id='6', item_type='file')
    assert transport.requests[0].url == f'{BASE}/folders/5/collaborations'
    assert transport.requests[1].url == f'{BASE}/files/6/collaborations'
    with pytest.raises(ValueError, match="item_type must be 'file' or 'folder'"):
        box.list_collaborations(item_id='5', item_type='link')
    with pytest.raises(ValueError, match='item_id must be a non-empty string'):
        box.list_collaborations(item_id='', item_type='file')


def test_create_shared_link() -> None:
    box, transport = _box({}, {}, {})
    box.create_shared_link(
        item_id='5',
        item_type='file',
        access='company',
        password='s3cret',
        unshared_at='2030-01-01T00:00:00Z',
    )
    box.create_shared_link(item_id='6', item_type='folder')
    box.create_shared_link(item_id='7', item_type='file', access='open')
    full, default, explicit_open = transport.requests
    assert (full.method, full.url) == ('PUT', f'{BASE}/files/5')
    assert full.json_body == {
        'shared_link': {
            'access': 'company',
            'password': 's3cret',
            'unshared_at': '2030-01-01T00:00:00Z',
        }
    }
    assert (default.method, default.url) == ('PUT', f'{BASE}/folders/6')
    assert default.json_body == {'shared_link': {'access': 'company'}}
    assert explicit_open.json_body == {'shared_link': {'access': 'open'}}
    with pytest.raises(ValueError, match="item_type must be 'file' or 'folder'"):
        box.create_shared_link(item_id='5', item_type='link')
    with pytest.raises(ValueError, match='item_id must be a non-empty string'):
        box.create_shared_link(item_id='', item_type='file')
    with pytest.raises(ValueError, match='access must be open/company/collaborators'):
        box.create_shared_link(item_id='5', item_type='file', access='public')
