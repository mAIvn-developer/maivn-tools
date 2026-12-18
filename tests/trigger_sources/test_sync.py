"""One connection has one account, one watched resource and no historical deliveries."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import pytest

from maivn_tools.trigger_sources import _sync as sync
from maivn_tools.trigger_sources._http import GRAPH
from maivn_tools.trigger_sources._state import Page, Profile, Source, SourceError

DRIVE = GRAPH + '/drives/drive/root/delta'
CALENDAR = GRAPH + '/me/calendarView/delta'


def profile(source: Source, **options: str) -> Profile:
    result = Profile(binding='p', source=source, options=options)
    sync.validate_options(result)
    return result


def outlook() -> Profile:
    now = datetime.now(UTC)
    return profile('outlook', start=now.isoformat(), end=(now + timedelta(days=7)).isoformat())


def test_drive_metadata_scoped_to_direct_children(monkeypatch: pytest.MonkeyPatch) -> None:
    store = profile('google-drive', folder_id='chosen')
    folder = 'application/vnd.google-apps.folder'
    obj = {'parents': ['chosen'], 'id': 'doc', 'mimeType': 'application/pdf', 'version': '4'}
    read = Mock(
        side_effect=[
            {'id': 'chosen', 'mimeType': folder, 'trashed': False},
            {'startPageToken': 'first'},
            {
                'nextPageToken': 'more',
                'changes': [
                    {'removed': True},
                    {'file': dict(obj, parents=['other'])},
                    {'file': dict(obj, mimeType=folder)},
                    {'file': dict(obj, trashed=True)},
                    {'fileId': 'doc', 'file': dict(obj, name='private', webViewLink='private')},
                ],
            },
            {'newStartPageToken': 'second', 'changes': []},
        ]
    )
    monkeypatch.setattr(sync, 'json_get', read)
    store.progress = sync.next_page(store, 'access')
    assert not store.progress.pending and store.progress.token == 'first'
    store.progress = sync.next_page(store, 'access')
    [item] = store.progress.pending
    assert (item.resource, item.item, item.version) == ('google-drive:chosen', 'doc', '4')
    assert 'private' not in store.model_dump_json()
    store.progress.pending.clear()
    result = sync.next_page(store, 'access')
    assert result.token == 'second' and not result.page
    assert 'pageToken=more' in read.call_args.args[0]


def test_google_calendar_no_baseline_fanout_keeps_sync_token_across_pages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = profile('google-calendar', calendar_id='primary')
    private = [{'id': 'appointment', 'etag': 'v2', 'summary': 'private'}]
    read = Mock(
        side_effect=[
            {'items': private, 'nextPageToken': 'baseline2'},
            {'items': private, 'nextSyncToken': 'start'},
            {'items': private, 'nextPageToken': 'updates2'},
            {'items': [{'id': 'gone', 'status': 'cancelled'}], 'nextSyncToken': 'next'},
            {'items': [{'id': 'gone', 'status': 'cancelled'}], 'nextSyncToken': 'next'},
        ]
    )
    monkeypatch.setattr(sync, 'json_get', read)
    for _ in range(2):
        store.progress = sync.next_page(store, 'a')
        assert not store.progress.pending
    store.progress = sync.next_page(store, 'a')
    assert store.progress.pending[0].version == 'v2' and 'private' not in store.model_dump_json()
    store.progress.pending.clear()
    page = sync.next_page(store, 'a')
    assert page == sync.next_page(store, 'a')
    assert page.token == 'next' and page.pending[0].cancelled
    query = parse_qs(urlsplit(str(read.call_args.args[0])).query)
    assert query['syncToken'] == ['start'] and query['pageToken'] == ['updates2']


def test_onedrive_validates_folder_and_follows_only_saved_drive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = profile('onedrive', drive_id='drive', folder_id='docs')
    parent = {'driveId': 'drive', 'id': 'docs'}
    body = {'parentReference': parent, 'file': {}, 'id': 'f', 'eTag': 'v2', 'name': 'private'}
    first = DRIVE + "(token='one')"
    read = Mock(
        side_effect=[
            {'id': 'docs', 'folder': {}, 'parentReference': parent},
            {'@odata.deltaLink': first, 'value': []},
            {
                '@odata.nextLink': DRIVE + '?$skiptoken=b',
                'value': [
                    body,
                    dict(body, deleted={}),
                    dict(body, parentReference=dict(parent, driveId='wrong')),
                    dict(body, parentReference=dict(parent, id='elsewhere')),
                    {'folder': {}},
                ],
            },
            {'@odata.deltaLink': DRIVE + '?token=two', 'value': []},
        ]
    )
    monkeypatch.setattr(sync, 'json_get', read)
    store.progress = sync.next_page(store, 'access')
    assert read.call_args.args[0] == DRIVE + '?token=latest&$top=50'
    store.progress = sync.next_page(store, 'access')
    assert read.call_args.args[0] == first
    [change] = store.progress.pending
    assert change.resource == 'onedrive:drive:docs' and change.version == 'v2'
    store.progress.pending.clear()
    assert sync.next_page(store, 'access').token == DRIVE + '?token=two'
    assert read.call_args.args[0] == DRIVE + '?$skiptoken=b'


@pytest.mark.parametrize(
    'link',
    [
        'https://bad.invalid/?token=2',
        GRAPH + '/me/mailFolders/delta?token=1',
        DRIVE + '?a#fragment',
        GRAPH + '/drives/other/root/delta?token=b',
        DRIVE + '/../files?token=1',
        DRIVE + '?token=1\r\nX:bad',
    ],
)
def test_no_credential_on_wrong_continuation(monkeypatch: pytest.MonkeyPatch, link: str) -> None:
    store = profile('onedrive', drive_id='drive', folder_id='docs')
    store.progress = Page(token=DRIVE + '?token=old')
    read = Mock(return_value={'value': [], '@odata.nextLink': link})
    monkeypatch.setattr(sync, 'json_get', read)
    with pytest.raises(SourceError, match=r'delta link|invalid provider identifier'):
        sync.next_page(store, 'sensitive')
    store.progress.page = link
    with pytest.raises(SourceError, match=r'delta link|invalid provider identifier'):
        sync.next_page(store, 'sensitive')
    assert read.call_count == 1


def test_outlook_window_removal_is_not_a_cancellation(monkeypatch: pytest.MonkeyPatch) -> None:
    store = outlook()
    read = Mock(
        side_effect=[
            {
                '@odata.nextLink': CALENDAR + '?$skiptoken=next',
                'value': [{'id': 'moved', 'changeKey': 'v1'}],
            },
            {
                '@odata.deltaLink': CALENDAR + '?$deltatoken=one',
                'value': [{'id': 'old', 'changeKey': 'v1'}],
            },
            {
                '@odata.deltaLink': CALENDAR + '?$deltatoken=two',
                'value': [
                    {'id': 'outside', '@removed': {}},
                    {'id': 'moved', '@removed': {'reason': 'deleted'}},
                    {'id': 'old', 'changeKey': 'v2', 'isCancelled': True, 'attendees': ['private']},
                ],
            },
        ]
    )
    monkeypatch.setattr(sync, 'json_get', read)
    for _ in range(2):
        store.progress = sync.next_page(store, 'access')
        assert store.progress.pending == []
    assert len(store.progress.known) == 2
    changed = sync.next_page(store, 'access')
    assert [(c.item, c.removed, c.cancelled) for c in changed.pending] == [
        ('moved', True, False),
        ('old', False, True),
    ]
    assert len(changed.known) == 1 and 'private' not in changed.model_dump_json()


BAD_PAGES: list[dict[str, object]] = [
    {},
    {'nextSyncToken': 'a'},
    {'nextSyncToken': 'a', 'nextPageToken': 'b', 'items': []},
    {'nextPageToken': 'more', 'items': [{}] * 101},
    {'nextSyncToken': 'new', 'items': [{'id': 'missing-revision'}]},
]


@pytest.mark.parametrize('data', BAD_PAGES)
def test_bad_page_never_advances_cursor(
    monkeypatch: pytest.MonkeyPatch, data: dict[str, object]
) -> None:
    store = profile('google-calendar', calendar_id='primary')
    store.progress = Page(token='old')
    monkeypatch.setattr(sync, 'json_get', Mock(return_value=data))
    with pytest.raises(SourceError):
        sync.next_page(store, 'access')
    assert store.progress == Page(token='old')


def test_reject_ambiguous_resources_or_unbounded_windows() -> None:
    with pytest.raises(SourceError):
        profile('nasa-news', url='https://other.invalid')
    with pytest.raises(SourceError):
        profile('google-drive', folder_id='../files')
    with pytest.raises(SourceError):
        profile('outlook', start='2036-01-01', end='2036-01-03')
    with pytest.raises(SourceError):
        profile('outlook', start='2036-01-01T00:00Z', end='2036-12-01T00:00Z')
