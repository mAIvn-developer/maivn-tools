# pyright: strict
"""Characterization of the OneDrive / SharePoint tools: id resolution, summaries, validation."""

from __future__ import annotations

import base64
from typing import Any

import pytest

from maivn_tools.connectors.microsoft_graph import MicrosoftFilesToolSet
from maivn_tools.runtime.http import HttpResponse
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://graph.microsoft.com/v1.0'


def _files(drive_root: str = 'me/drive') -> tuple[MicrosoftFilesToolSet, MockTransport]:
    transport = MockTransport()
    return MicrosoftFilesToolSet(token='at-graph', drive_root=drive_root, transport=transport), (
        transport
    )


# MARK: - Item id resolution


def test_item_id_accepts_dict_keys_in_priority_order() -> None:
    files, transport = _files()
    for _ in range(3):
        transport.enqueue(json_response({}))
    files.get_item({'id': 'last', 'folder_id': 'folder-1', 'item_id': 'first'})
    files.get_item({'id': 'last', 'file_id': 'file-1'})
    files.get_item({'id': 'plain'})
    assert [r.url for r in transport.requests] == [
        f'{BASE}/me/drive/items/first',
        f'{BASE}/me/drive/items/file-1',
        f'{BASE}/me/drive/items/plain',
    ]


def test_item_id_accepts_sequences_first_usable_wins() -> None:
    files, transport = _files()
    transport.enqueue(json_response({}))
    transport.enqueue(json_response({}))
    files.get_item([{}, '', {'id': 'from-list'}])
    files.get_item(({'item_id': 'from-tuple'},))
    assert transport.requests[0].url.endswith('/items/from-list')
    assert transport.requests[1].url.endswith('/items/from-tuple')


_BAD_ITEM_IDS: list[tuple[Any, str]] = [
    ('', 'item_id must be a non-empty string'),
    ({'name': 'x'}, 'no item_id/file_id/folder_id/id'),
    ({'id': ''}, 'no item_id/file_id/folder_id/id'),
    ([], 'no usable item id in candidate sequence'),
    ([{}, ''], 'no usable item id in candidate sequence'),
    (42, 'string or a drive-item dict'),
    (None, 'string or a drive-item dict'),
]


@pytest.mark.parametrize(('candidate', 'message'), _BAD_ITEM_IDS)
def test_item_id_rejects_unusable_candidates(candidate: Any, message: str) -> None:
    files, transport = _files()
    with pytest.raises(ValueError, match=message):
        files.get_item(candidate)
    assert transport.requests == []


# MARK: - Listing and summaries


def test_list_root_children_validates_top_before_request() -> None:
    files, transport = _files()
    for top in (0, 1001):
        with pytest.raises(ValueError, match='top must be between 1 and 1000'):
            files.list_root_children(top=top)
    assert transport.requests == []


def test_summaries_for_files_folders_owners_and_parent_ids() -> None:
    files, transport = _files()
    transport.enqueue(
        json_response(
            {
                'value': [
                    {
                        'id': 'f1',
                        'name': 'spec.docx',
                        'size': 10,
                        'lastModifiedDateTime': '2026-05-01T00:00:00Z',
                        'webUrl': 'https://example.test/spec',
                        'createdBy': {'user': {'displayName': 'Alice', 'email': 'a@example.test'}},
                        'file': {'mimeType': 'application/msword'},
                        'parentReference': {'id': 'parent-1'},
                    },
                    'junk',
                    {
                        'id': 'd1',
                        'name': 'Docs',
                        'folder': {},
                        'createdBy': {'user': {'email': 'only@example.test'}},
                        'file': {'mimeType': ''},
                        'parentReference': {'path': '/drive/root'},
                    },
                    {'id': 'n1', 'file': 'not-a-dict', 'parentReference': 'nope'},
                ],
                '@odata.nextLink': f'{BASE}/me/drive/root/children?$skiptoken=abc',
            }
        )
    )
    result = files.list_root_children(include_ids=True)
    assert transport.requests[0].params == {'$top': 25}
    assert result['next_link'] == f'{BASE}/me/drive/root/children?$skiptoken=abc'
    file_item, folder_item, bare = result['items']
    assert file_item == {
        'item_ref': 'item_1',
        'name': 'spec.docx',
        'kind': 'file',
        'size': 10,
        'modified_time': '2026-05-01T00:00:00Z',
        'owner': 'Alice',
        'web_url': 'https://example.test/spec',
        'mime_type': 'application/msword',
        'item_id': 'f1',
        'parent_id': 'parent-1',
    }
    assert folder_item['folder_ref'] == 'folder_3'
    assert folder_item['kind'] == 'folder'
    assert folder_item['owner'] == 'only@example.test'
    assert 'mime_type' not in folder_item
    assert 'parent_id' not in folder_item
    assert bare['item_ref'] == 'item_4'
    assert bare['owner'] == ''
    assert bare['size'] == 0
    assert 'parent_id' not in bare


def test_list_without_ids_has_no_item_id_and_no_next_link() -> None:
    files, transport = _files()
    transport.enqueue(json_response({'value': [{'id': 'f1', 'name': 'a'}]}))
    transport.enqueue(json_response({'value': None}))
    result = files.list_root_children()
    assert 'item_id' not in result['items'][0]
    assert 'next_link' not in result
    assert files.list_root_children() == {'items': []}


def test_raw_payload_when_metadata_disabled_for_each_listing_tool() -> None:
    files, transport = _files()
    raw = {'value': [{'id': 'x'}]}
    for _ in range(3):
        transport.enqueue(json_response(raw))
    assert files.list_root_children(include_metadata=False) == raw
    assert files.search_files('budget', include_metadata=False) == raw
    assert files.list_children('folder-1', include_metadata=False) == raw
    assert transport.requests[1].url == f"{BASE}/me/drive/root/search(q='budget')"
    assert transport.requests[2].url == f'{BASE}/me/drive/items/folder-1/children'


def test_search_validates_inputs() -> None:
    files, transport = _files()
    with pytest.raises(ValueError, match='query must be a non-empty string'):
        files.search_files('')
    with pytest.raises(ValueError, match='top must be between 1 and 1000'):
        files.search_files('x', top=0)
    with pytest.raises(ValueError, match='top must be between 1 and 1000'):
        files.list_children('folder', top=1001)
    with pytest.raises(ValueError, match='top must be between 1 and 1000'):
        files.list_versions('item', top=0)
    assert transport.requests == []


def test_list_children_and_versions_use_top_param() -> None:
    files, transport = _files()
    transport.enqueue(json_response({'value': []}))
    transport.enqueue(json_response({'value': []}))
    files.list_children({'folder_id': 'fld'}, top=7)
    files.list_versions('item-1', top=3)
    assert transport.requests[0].params == {'$top': 7}
    assert transport.requests[1].url.endswith('/items/item-1/versions')
    assert transport.requests[1].params == {'$top': 3}


# MARK: - Download / upload / mutate


def test_download_file_encodes_body() -> None:
    files, transport = _files()
    transport.enqueue(
        HttpResponse(
            status=200,
            headers={'Content-Type': 'application/pdf'},
            body=b'%PDF-1.7',
            url='https://example.test/',
        )
    )
    result = files.download_file({'item_id': 'doc-1'})
    assert result == {
        'item_id': 'doc-1',
        'content_base64': base64.b64encode(b'%PDF-1.7').decode(),
        'size': 8,
        'content_type': 'application/pdf',
    }
    assert transport.requests[0].url.endswith('/items/doc-1/content')


def test_upload_small_file_sends_bytes_and_content_type() -> None:
    files, transport = _files()
    transport.enqueue(json_response({'id': 'new'}))
    payload = base64.b64encode(b'hello').decode()
    assert files.upload_small_file('parent', 'a.txt', payload, content_type='text/plain') == {
        'id': 'new'
    }
    request = transport.requests[0]
    assert request.method == 'PUT'
    assert request.url == f'{BASE}/me/drive/items/parent:/a.txt:/content'
    assert request.data == b'hello'
    assert request.headers['Content-Type'] == 'text/plain'


def test_upload_small_file_validation() -> None:
    files, transport = _files()
    with pytest.raises(ValueError, match='parent_id must be a non-empty string'):
        files.upload_small_file('', 'a', 'AA==')
    with pytest.raises(ValueError, match='name must be a non-empty string'):
        files.upload_small_file('p', '', 'AA==')
    with pytest.raises(ValueError, match='content_base64 must be a non-empty string'):
        files.upload_small_file('p', 'a', '')
    too_big = base64.b64encode(b'x' * (4 * 1024 * 1024 + 1)).decode()
    with pytest.raises(ValueError, match='limited to 4 MB'):
        files.upload_small_file('p', 'a', too_big)
    assert transport.requests == []


def test_upload_small_file_accepts_exactly_four_megabytes() -> None:
    files, transport = _files()
    transport.enqueue(json_response({'id': 'ok'}))
    exact = base64.b64encode(b'x' * (4 * 1024 * 1024)).decode()
    files.upload_small_file('p', 'big.bin', exact)
    assert transport.requests[0].data is not None
    assert len(transport.requests[0].data) == 4 * 1024 * 1024


def test_delete_rename_update_move() -> None:
    files, transport = _files()
    transport.enqueue(json_response({}, status=204))
    for _ in range(3):
        transport.enqueue(json_response({'id': 'i'}))
    assert files.delete_item('i') == {'deleted': True, 'status': 204}
    files.rename_item({'id': 'i'}, 'new.txt')
    files.update_item_metadata('i', {'description': 'd'})
    files.move_item('i', 'parent-2')
    delete, rename, update, move = transport.requests
    assert (delete.method, delete.url) == ('DELETE', f'{BASE}/me/drive/items/i')
    assert (rename.method, rename.json_body) == ('PATCH', {'name': 'new.txt'})
    assert update.json_body == {'description': 'd'}
    assert move.json_body == {'parentReference': {'id': 'parent-2'}}


def test_mutation_validation_errors() -> None:
    files, transport = _files()
    with pytest.raises(ValueError, match='new_name must be non-empty'):
        files.rename_item('i', '')
    with pytest.raises(ValueError, match='patch must contain at least one field'):
        files.update_item_metadata('i', {})
    with pytest.raises(ValueError, match='new_parent_id must be non-empty'):
        files.move_item('i', '')
    with pytest.raises(ValueError, match='version_id must be non-empty'):
        files.restore_version('i', '')
    with pytest.raises(ValueError, match='permission_id must be non-empty'):
        files.revoke_permission('i', '')
    assert transport.requests == []


def test_copy_item_payload_variants() -> None:
    files, transport = _files()
    location = 'https://example.test/monitor/1'
    for _ in range(4):
        transport.enqueue(
            json_response({}, status=202, headers={'Location': location}),
        )
    assert files.copy_item('i') == {'status': 202, 'monitor_url': location}
    files.copy_item('i', new_parent_id='p')
    files.copy_item('i', new_name='copy.txt')
    files.copy_item('i', new_parent_id='p', new_name='both.txt')
    bodies = [r.json_body for r in transport.requests]
    assert bodies == [
        None,
        {'parentReference': {'id': 'p'}},
        {'name': 'copy.txt'},
        {'parentReference': {'id': 'p'}, 'name': 'both.txt'},
    ]
    assert transport.requests[0].url.endswith('/items/i/copy')


def test_upload_session_and_versions() -> None:
    files, transport = _files()
    transport.enqueue(json_response({'uploadUrl': 'https://upload.example.test/s'}))
    transport.enqueue(json_response({}, status=204))
    session = files.create_upload_session('parent', 'big.bin', conflict_behavior='fail')
    restored = files.restore_version('i', 'v2')
    assert session == {'uploadUrl': 'https://upload.example.test/s'}
    assert transport.requests[0].url.endswith('/items/parent:/big.bin:/createUploadSession')
    assert transport.requests[0].json_body == {
        'item': {'@microsoft.graph.conflictBehavior': 'fail', 'name': 'big.bin'}
    }
    assert restored == {'restored': True, 'status': 204}
    assert transport.requests[1].url.endswith('/items/i/versions/v2/restoreVersion')


def test_folder_and_session_validation() -> None:
    files, transport = _files()
    with pytest.raises(ValueError, match='parent_id and name must be non-empty'):
        files.create_folder('', 'n')
    with pytest.raises(ValueError, match='conflict_behavior must be'):
        files.create_folder('p', 'n', conflict_behavior='merge')
    with pytest.raises(ValueError, match='parent_id and name must be non-empty'):
        files.create_upload_session('p', '')
    with pytest.raises(ValueError, match='conflict_behavior must be'):
        files.create_upload_session('p', 'n', conflict_behavior='merge')
    assert transport.requests == []


def test_create_folder_and_path_lookup() -> None:
    files, transport = _files()
    transport.enqueue(json_response({'id': 'f'}))
    transport.enqueue(json_response({'id': 'p'}))
    files.create_folder('root', 'Reports', conflict_behavior='replace')
    files.get_item_by_path('/Documents/spec.docx/')
    assert transport.requests[0].json_body == {
        'name': 'Reports',
        'folder': {},
        '@microsoft.graph.conflictBehavior': 'replace',
    }
    assert transport.requests[1].url == f'{BASE}/me/drive/root:/Documents/spec.docx'
    with pytest.raises(ValueError, match='path must be a non-empty string'):
        files.get_item_by_path('')


# MARK: - Sharing


def test_create_share_link_options_and_validation() -> None:
    files, transport = _files()
    transport.enqueue(json_response({'link': {}}))
    transport.enqueue(json_response({'link': {}}))
    files.create_share_link('i')
    files.create_share_link(
        'i',
        link_type='edit',
        scope='organization',
        password='s3cret',
        expiration_datetime='2026-12-31T00:00:00Z',
    )
    plain, full = transport.requests
    assert plain.url.endswith('/items/i/createLink')
    assert plain.json_body == {'type': 'view', 'scope': 'anonymous'}
    assert full.json_body == {
        'type': 'edit',
        'scope': 'organization',
        'password': 's3cret',
        'expirationDateTime': '2026-12-31T00:00:00Z',
    }
    with pytest.raises(ValueError, match='link_type must be view, edit, or embed'):
        files.create_share_link('i', link_type='admin')
    with pytest.raises(ValueError, match='scope must be anonymous, organization, or users'):
        files.create_share_link('i', scope='world')


def test_invite_and_revoke_and_listing() -> None:
    files, transport = _files()
    transport.enqueue(json_response({'value': []}))
    transport.enqueue(json_response({'value': []}))
    transport.enqueue(json_response({'value': []}))
    transport.enqueue(json_response({}, status=204))
    files.invite_to_item('i', ['bob@example.test'])
    files.invite_to_item(
        'i',
        ['bob@example.test'],
        roles=['write'],
        require_sign_in=False,
        send_invitation=True,
        message='Please review',
    )
    files.list_permissions('i')
    revoked = files.revoke_permission('i', 'perm-1')
    default, custom, listed, delete = transport.requests
    assert default.json_body == {
        'recipients': [{'email': 'bob@example.test'}],
        'requireSignIn': True,
        'sendInvitation': False,
        'roles': ['read'],
    }
    assert custom.json_body == {
        'recipients': [{'email': 'bob@example.test'}],
        'requireSignIn': False,
        'sendInvitation': True,
        'roles': ['write'],
        'message': 'Please review',
    }
    assert listed.url.endswith('/items/i/permissions')
    assert delete.url.endswith('/items/i/permissions/perm-1')
    assert revoked == {'item_id': 'i', 'permission_id': 'perm-1', 'deleted': True}
    with pytest.raises(ValueError, match='recipients must be non-empty'):
        files.invite_to_item('i', [])


# MARK: - Drive root


def test_drive_root_is_stripped_and_used_for_metadata_endpoints() -> None:
    files, transport = _files('/sites/site-1/drive/')
    for _ in range(3):
        transport.enqueue(json_response({}))
    files.get_drive()
    files.list_recent()
    files.list_shared_with_me()
    assert [r.url for r in transport.requests] == [
        f'{BASE}/sites/site-1/drive',
        f'{BASE}/sites/site-1/drive/recent',
        f'{BASE}/sites/site-1/drive/sharedWithMe',
    ]


def test_empty_drive_root_rejected() -> None:
    with pytest.raises(ValueError, match='drive_root must be a non-empty string'):
        MicrosoftFilesToolSet(token='t', drive_root='')
