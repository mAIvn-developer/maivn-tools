# pyright: strict
"""Characterization tests for the Google Drive connector (U06 child B)."""

from __future__ import annotations

import base64
from typing import Any

import pytest

from maivn_tools.connectors.google_workspace import GoogleDriveToolSet
from maivn_tools.runtime.http import HttpResponse
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://www.googleapis.com/drive/v3'
ALL = 'true'


def _drive(*bodies: Any) -> tuple[GoogleDriveToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return GoogleDriveToolSet(token='tok', transport=transport), transport


# MARK: - Search


def test_search_files_params_and_summaries() -> None:
    connector, transport = _drive(
        {
            'files': [
                {
                    'id': 'f1',
                    'name': 'Doc',
                    'mimeType': 'text/plain',
                    'modifiedTime': 't',
                    'size': '12',
                    'owners': [{'displayName': 'Owner', 'emailAddress': 'o@example.test'}],
                    'parents': ['p1'],
                },
                'junk',
                {
                    'id': 'd1',
                    'mimeType': 'application/vnd.google-apps.folder',
                    'owners': [{'emailAddress': 'only@example.test'}],
                },
                {'id': 'x', 'owners': ['bad']},
            ],
            'nextPageToken': 'np',
        }
    )
    result = connector.search_files(
        "name contains 'x'", page_size=5, page_token='pt', order_by=None, include_ids=True
    )
    request = transport.requests[0]
    assert request.url == f'{BASE}/files'
    assert request.params == {
        'pageSize': 5,
        'fields': 'files(id,name,mimeType,modifiedTime,size,owners,parents),nextPageToken',
        'includeItemsFromAllDrives': 'true',
        'supportsAllDrives': ALL,
        'corpora': 'allDrives',
        'q': "name contains 'x'",
        'pageToken': 'pt',
    }
    assert result['nextPageToken'] == 'np'
    assert result['files'][0] == {
        'file_ref': 'file_1',
        'name': 'Doc',
        'mime_type': 'text/plain',
        'modified_time': 't',
        'size': '12',
        'owner': 'Owner',
        'file_id': 'f1',
        'parents': ['p1'],
    }
    assert result['files'][1]['folder_ref'] == 'folder_3'
    assert result['files'][1]['owner'] == 'only@example.test'
    assert result['files'][1]['file_id'] == 'd1'
    assert 'parents' not in result['files'][1]
    assert result['files'][2]['owner'] == ''


def test_search_files_defaults_hide_ids_and_sort_by_modified() -> None:
    connector, transport = _drive({'files': [{'id': 'secret', 'name': 'n'}]})
    result = connector.search_files()
    assert transport.requests[0].params['orderBy'] == 'modifiedTime desc'
    assert 'q' not in transport.requests[0].params
    assert 'file_id' not in result['files'][0]


def test_search_files_raw_mode_requests_compact_fields() -> None:
    connector, transport = _drive({'files': [], 'x': 1}, {'files': []})
    assert connector.search_files(include_metadata=False) == {'files': [], 'x': 1}
    assert (
        transport.requests[0].params['fields']
        == 'files(id,name,mimeType,modifiedTime,size,owners),nextPageToken'
    )
    connector.search_files(include_metadata=False, fields='files(id)')
    assert transport.requests[1].params['fields'] == 'files(id)'


def test_search_files_validates_page_size() -> None:
    connector, _ = _drive()
    for bad in (0, 1001):
        with pytest.raises(ValueError, match='between 1 and 1000'):
            connector.search_files(page_size=bad)


# MARK: - Identifier resolution


@pytest.mark.parametrize(
    ('candidate', 'expected'),
    [
        ('plain', 'plain'),
        ({'file_id': 'a'}, 'a'),
        ({'folder_id': 'b'}, 'b'),
        ({'id': 'c', 'file_id': ''}, 'c'),
        ([{'x': 1}, '', 'd'], 'd'),
        (({'id': 'e'},), 'e'),
    ],
)
def test_file_id_extraction(candidate: Any, expected: str) -> None:
    connector, transport = _drive({})
    connector.get_file(candidate)
    assert transport.requests[0].url == f'{BASE}/files/{expected}'


@pytest.mark.parametrize(
    ('candidate', 'message'),
    [
        ('', 'non-empty string'),
        ({'x': 1}, 'no file_id/folder_id/id'),
        ([{'x': 1}], 'no usable file id'),
        (5, 'string or a file/folder dict'),
    ],
)
def test_file_id_rejections_make_no_request(candidate: Any, message: str) -> None:
    connector, transport = _drive()
    with pytest.raises(ValueError, match=message):
        connector.get_file(candidate)
    assert transport.requests == []


# MARK: - Reads


def test_get_file_default_and_custom_fields() -> None:
    connector, transport = _drive({'id': 'f'}, {'id': 'f'})
    connector.get_file('f')
    connector.get_file('f', fields='id')
    assert transport.requests[0].params == {
        'fields': 'id,name,mimeType,parents,modifiedTime,size,owners',
        'supportsAllDrives': ALL,
    }
    assert transport.requests[1].params['fields'] == 'id'


def test_download_and_export_return_base64_content() -> None:
    transport = MockTransport()
    transport.enqueue(
        HttpResponse(
            status=200, headers={'Content-Type': 'image/png'}, body=b'\x00\x01bin', url='u'
        )
    )
    transport.enqueue(HttpResponse(status=200, headers={}, body=b'%PDF', url='u'))
    connector = GoogleDriveToolSet(token='tok', transport=transport)
    downloaded = connector.download_file({'file_id': 'f'})
    assert downloaded == {
        'file_id': 'f',
        'content_base64': base64.b64encode(b'\x00\x01bin').decode(),
        'size': 5,
        'content_type': 'image/png',
    }
    assert transport.requests[0].params == {'alt': 'media', 'supportsAllDrives': ALL}
    exported = connector.export_file('doc', 'application/pdf')
    assert exported == {
        'file_id': 'doc',
        'mime_type': 'application/pdf',
        'content_base64': base64.b64encode(b'%PDF').decode(),
        'size': 4,
    }
    assert transport.requests[1].url == f'{BASE}/files/doc/export'
    assert transport.requests[1].params == {
        'mimeType': 'application/pdf',
        'supportsAllDrives': ALL,
    }
    with pytest.raises(ValueError, match='mime_type'):
        connector.export_file('doc', '')


# MARK: - Writes


def test_create_folder_and_shortcut() -> None:
    connector, transport = _drive({}, {}, {}, {})
    connector.create_folder('F', parent_id='p')
    connector.create_folder('Bare')
    connector.create_shortcut('target', 'Link', parent_id='p')
    connector.create_shortcut('target', 'Link2')
    folder, bare, shortcut, bare_shortcut = transport.requests
    for request in (folder, bare, shortcut, bare_shortcut):
        assert (request.method, request.url) == ('POST', f'{BASE}/files')
        assert request.params == {'supportsAllDrives': ALL}
    assert folder.json_body == {
        'name': 'F',
        'mimeType': 'application/vnd.google-apps.folder',
        'parents': ['p'],
    }
    assert 'parents' not in bare.json_body
    assert shortcut.json_body == {
        'name': 'Link',
        'mimeType': 'application/vnd.google-apps.shortcut',
        'shortcutDetails': {'targetId': 'target'},
        'parents': ['p'],
    }
    assert 'parents' not in bare_shortcut.json_body
    with pytest.raises(ValueError, match='name'):
        connector.create_folder('')
    with pytest.raises(ValueError, match='target_id and name'):
        connector.create_shortcut('', 'n')
    with pytest.raises(ValueError, match='target_id and name'):
        connector.create_shortcut('t', '')


def test_delete_trash_untrash_rename_and_update() -> None:
    transport = MockTransport()
    transport.enqueue(HttpResponse(status=204, headers={}, body=b'', url='u'))
    for _ in range(4):
        transport.enqueue(json_response({}))
    connector = GoogleDriveToolSet(token='tok', transport=transport)
    assert connector.delete_file('f') == {'deleted': True, 'status': 204}
    connector.trash_file('f')
    connector.untrash_file('f')
    connector.rename_file('f', 'New')
    connector.update_file_metadata('f', {'description': 'd'})
    delete, trash, untrash, rename, update = transport.requests
    assert (delete.method, delete.url, delete.params) == (
        'DELETE',
        f'{BASE}/files/f',
        {'supportsAllDrives': ALL},
    )
    assert (trash.method, trash.json_body) == ('PATCH', {'trashed': True})
    assert untrash.json_body == {'trashed': False}
    assert rename.json_body == {'name': 'New'}
    assert update.json_body == {'description': 'd'}
    for request in (trash, untrash, rename, update):
        assert request.url == f'{BASE}/files/f'
        assert request.params == {'supportsAllDrives': ALL}
    with pytest.raises(ValueError, match='new_name'):
        connector.rename_file('f', '')
    with pytest.raises(ValueError, match='patch'):
        connector.update_file_metadata('f', {})


def test_copy_and_move_file() -> None:
    connector, transport = _drive({}, {}, {}, {})
    connector.copy_file('f', name='Copy', parent_id='p')
    connector.copy_file('f')
    connector.move_file('f', add_parent_id='new', remove_parent_id='old')
    connector.move_file('f', add_parent_id='new')
    copy, bare, move, move_bare = transport.requests
    assert copy.url == f'{BASE}/files/f/copy'
    assert copy.json_body == {'name': 'Copy', 'parents': ['p']}
    assert bare.json_body == {}
    assert (move.method, move.url, move.json_body) == ('PATCH', f'{BASE}/files/f', {})
    assert move.params == {
        'addParents': 'new',
        'supportsAllDrives': ALL,
        'removeParents': 'old',
    }
    assert 'removeParents' not in move_bare.params
    with pytest.raises(ValueError, match='add_parent_id'):
        connector.move_file('f', add_parent_id='')


def test_empty_trash_reports_status() -> None:
    transport = MockTransport()
    transport.enqueue(HttpResponse(status=204, headers={}, body=b'', url='u'))
    connector = GoogleDriveToolSet(token='tok', transport=transport)
    assert connector.empty_trash() == {'emptied': True, 'status': 204}
    assert (transport.requests[0].method, transport.requests[0].url) == (
        'DELETE',
        f'{BASE}/files/trash',
    )


# MARK: - Revisions and permissions


def test_revisions() -> None:
    connector, transport = _drive({'revisions': []}, {'revisions': []}, {'id': 'r'}, {})
    connector.list_revisions('f', page_size=3, page_token='p')
    connector.list_revisions('f')
    connector.get_revision('f', 'r')
    assert connector.delete_revision('f', 'r') == {
        'file_id': 'f',
        'revision_id': 'r',
        'deleted': True,
    }
    assert transport.requests[0].url == f'{BASE}/files/f/revisions'
    assert transport.requests[0].params == {'pageSize': 3, 'pageToken': 'p'}
    assert transport.requests[1].params == {'pageSize': 100}
    assert transport.requests[2].url == f'{BASE}/files/f/revisions/r'
    assert (transport.requests[3].method, transport.requests[3].url) == (
        'DELETE',
        f'{BASE}/files/f/revisions/r',
    )
    for bad in (0, 1001):
        with pytest.raises(ValueError, match='page_size'):
            connector.list_revisions('f', page_size=bad)
    with pytest.raises(ValueError, match='revision_id'):
        connector.get_revision('f', '')
    with pytest.raises(ValueError, match='revision_id'):
        connector.delete_revision('f', '')


def test_permissions() -> None:
    connector, transport = _drive({'permissions': []}, {'id': 'p'}, {'id': 'p2'}, {'id': 'p'}, {})
    connector.list_permissions('f')
    connector.share_file(
        'f',
        'user',
        'writer',
        email_address='a@example.test',
        domain='example.test',
        send_notification_email=True,
    )
    connector.share_file('f', 'anyone', 'reader')
    connector.update_permission('f', 'p', {'role': 'reader'})
    assert connector.revoke_permission('f', 'p') == {
        'file_id': 'f',
        'permission_id': 'p',
        'deleted': True,
    }
    lst, share, bare, update, revoke = transport.requests
    assert lst.url == f'{BASE}/files/f/permissions'
    assert share.params == {'sendNotificationEmail': 'true', 'supportsAllDrives': ALL}
    assert share.json_body == {
        'type': 'user',
        'role': 'writer',
        'emailAddress': 'a@example.test',
        'domain': 'example.test',
    }
    assert bare.params['sendNotificationEmail'] == 'false'
    assert bare.json_body == {'type': 'anyone', 'role': 'reader'}
    assert (update.method, update.url, update.json_body) == (
        'PATCH',
        f'{BASE}/files/f/permissions/p',
        {'role': 'reader'},
    )
    assert (revoke.method, revoke.url, revoke.params) == (
        'DELETE',
        f'{BASE}/files/f/permissions/p',
        {'supportsAllDrives': ALL},
    )


def test_permission_validation() -> None:
    connector, transport = _drive()
    with pytest.raises(ValueError, match='permission_type'):
        connector.share_file('f', 'team', 'reader')
    with pytest.raises(ValueError, match='role must be'):
        connector.share_file('f', 'user', 'admin')
    with pytest.raises(ValueError, match='permission_id'):
        connector.update_permission('f', '', {'role': 'r'})
    with pytest.raises(ValueError, match='patch'):
        connector.update_permission('f', 'p', {})
    with pytest.raises(ValueError, match='permission_id'):
        connector.revoke_permission('f', '')
    assert transport.requests == []


# MARK: - Drives and changes


def test_drives_changes_and_about() -> None:
    connector, transport = _drive({'drives': []}, {'drives': []}, {}, {}, {}, {})
    connector.list_drives(page_size=10, page_token='p')
    connector.list_drives()
    connector.list_changes('tok', include_removed=False, page_size=5)
    connector.get_changes_start_page_token()
    connector.get_about()
    connector.get_about('user')
    assert transport.requests[0].params == {'pageSize': 10, 'pageToken': 'p'}
    assert transport.requests[1].params == {'pageSize': 50}
    assert transport.requests[2].url == f'{BASE}/changes'
    assert transport.requests[2].params == {
        'pageToken': 'tok',
        'pageSize': 5,
        'includeRemoved': 'false',
        'includeItemsFromAllDrives': 'true',
        'supportsAllDrives': ALL,
    }
    assert transport.requests[3].url == f'{BASE}/changes/startPageToken'
    assert transport.requests[4].params == {'fields': 'user,storageQuota,maxUploadSize'}
    assert transport.requests[5].params == {'fields': 'user'}
    for bad in (0, 101):
        with pytest.raises(ValueError, match='between 1 and 100'):
            connector.list_drives(page_size=bad)
    with pytest.raises(ValueError, match='page_token'):
        connector.list_changes('')
    with pytest.raises(ValueError, match='page_size'):
        connector.list_changes('t', page_size=0)
    with pytest.raises(ValueError, match='page_size'):
        connector.list_changes('t', page_size=1001)


def test_client_property() -> None:
    connector, _ = _drive()
    assert connector.client.auth is not None
