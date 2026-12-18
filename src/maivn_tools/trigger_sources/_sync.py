"""Read one metadata-only change page, with no runs for historical records."""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from urllib.parse import quote, urlencode

from ._http import GOOGLE, GRAPH, json_get, news
from ._state import MAX_PAGE, Change, Page, Profile, SourceError

_DRIVE = GOOGLE + '/drive/v3'
_ID = re.compile(r'[A-Za-z0-9!_~-][A-Za-z0-9!_.@~-]{0,199}')
_KEYS: dict[str, set[str]] = {
    'google-drive': {'folder_id'},
    'onedrive': {'drive_id', 'folder_id'},
    'google-calendar': {'calendar_id'},
    'outlook': {'start', 'end'},
    'nasa-news': set(),
    'sqs': {'queue_url', 'fields'},
}


def validate_options(profile: Profile) -> None:
    """Allow one explicit resource. Changing it requires a new connection and baseline."""
    options = profile.options
    expected = _KEYS[profile.source]
    if set(options) != expected or not all(options.values()):
        names = ', '.join('--' + key.replace('_', '-') for key in sorted(expected))
        raise SourceError(f'Use exactly these source options: {names or "none"}.')
    for key, value in options.items():
        if key.endswith('_id') and not _ID.fullmatch(value):
            raise SourceError('Invalid provider resource ID.')
    if profile.source == 'outlook':
        try:
            start = datetime.fromisoformat(options['start'])
            end = datetime.fromisoformat(options['end'])
        except ValueError:
            raise SourceError(
                'Use an explicit Outlook window of up to 90 days with UTC offsets.'
            ) from None
        if (
            start.tzinfo is None
            or end.tzinfo is None
            or not timedelta(0) < end - start <= timedelta(days=90)
        ):
            raise SourceError('Use an explicit Outlook window of up to 90 days with UTC offsets.')
        if end <= datetime.now(UTC):
            raise SourceError(
                'Outlook window has ended. Deliver pending changes, pause and run '
                'rebaseline with the next window.'
            )


def _text(value: object, limit: int = 512) -> str:
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > limit
        or not value.isprintable()
    ):
        raise SourceError('Missing or invalid provider identifier. Cursor unchanged.')
    return value


def _doc(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise SourceError('Invalid provider metadata. Cursor unchanged.')
    return cast('dict[str,Any]', value)


def _items(data: dict[str, Any], key: str) -> list[dict[str, Any]]:
    values: object = data.get(key)
    if not isinstance(values, list) or len(cast('list[object]', values)) > MAX_PAGE:
        raise SourceError('Missing or oversized provider page. Cursor unchanged.')
    return [_doc(value) for value in cast('list[object]', values)]


def _cursor(data: dict[str, Any], previous: Page, next_key: str, final_key: str) -> Page:
    if (next_key in data) == (final_key in data):
        raise SourceError('Expected exactly one continuation or completion cursor.')
    if next_key in data:
        return Page(page=_text(data[next_key], 16384), token=previous.token)
    return Page(token=_text(data[final_key], 16384))


def _drive(profile: Profile, access: str) -> Page:
    folder = profile.options['folder_id']
    previous = profile.progress
    if not previous.token:
        info = json_get(f'{_DRIVE}/files/{folder}?fields=id,mimeType,trashed', access)
        if (
            info.get('id') != folder
            or info.get('mimeType') != 'application/vnd.google-apps.folder'
            or info.get('trashed') is not False
        ):
            raise SourceError('Choose an accessible Google Drive folder by ID.')
        start = json_get(f'{_DRIVE}/changes/startPageToken', access)
        return Page(token=_text(start.get('startPageToken'), 16384))
    query = urlencode(
        {
            'pageToken': previous.page or previous.token,
            'pageSize': 50,
            'fields': 'nextPageToken,newStartPageToken,changes(removed,fileId,'
            'file(id,mimeType,parents,trashed,version))',
        }
    )
    data = json_get(f'{_DRIVE}/changes?{query}', access)
    page = _cursor(data, previous, 'nextPageToken', 'newStartPageToken')
    for change in _items(data, 'changes'):
        if change.get('removed') is True:
            continue
        file = _doc(change.get('file'))
        if (
            file.get('trashed') is True
            or file.get('parents') != [folder]
            or file.get('mimeType') == 'application/vnd.google-apps.folder'
        ):
            continue
        item = _text(file.get('id'))
        if item != change.get('fileId'):
            raise SourceError('Google Drive file identity did not match.')
        page.pending.append(
            Change(resource=f'google-drive:{folder}', item=item, version=_text(file.get('version')))
        )
    return page


def _hash(*parts: str) -> str:
    return hashlib.sha256('\0'.join(parts).encode()).hexdigest()


def _calendar(profile: Profile, access: str) -> Page:
    calendar = profile.options['calendar_id']
    previous = profile.progress
    params = {
        'maxResults': '50',
        'showDeleted': 'true',
        'fields': 'nextPageToken,nextSyncToken,items(id,etag,status)',
    }
    if previous.token:
        params['syncToken'] = previous.token
    if previous.page:
        params['pageToken'] = previous.page
    data = json_get(
        f'{GOOGLE}/calendar/v3/calendars/{quote(calendar, safe="")}/events?{urlencode(params)}',
        access,
    )
    page = _cursor(data, previous, 'nextPageToken', 'nextSyncToken')
    records = _items(data, 'items')
    if previous.token:
        for event in records:
            item = _text(event.get('id'))
            cancelled = event.get('status') == 'cancelled'
            revision = event.get('etag')
            if cancelled and not revision:
                revision = _hash('cancelled', item, previous.token)
            page.pending.append(
                Change(
                    resource=f'google-calendar:{calendar}',
                    item=item,
                    version=_text(revision),
                    cancelled=cancelled,
                )
            )
    return page


def _check_link(url: str, base: str) -> str:
    # Graph returns opaque skip/delta tokens. Only follow links to the same
    # resource and method. Never attach a bearer credential to another origin.
    if (
        not (
            url.startswith(base + '?')
            or re.fullmatch(re.escape(base) + r"\(token='[a-zA-Z0-9_.~%=-]+'\)(\?[^#]*)?", url)
        )
        or '#' in url
        or '\\' in url
        or not url.isascii()
        or any(ord(c) <= 32 for c in url)
    ):
        raise SourceError('Microsoft returned a different resource or an invalid delta link.')
    return url


def _graph(
    profile: Profile, access: str, base: str, query: str
) -> tuple[Page, list[dict[str, Any]]]:
    previous = profile.progress
    url = previous.page or previous.token or f'{base}?{query}'
    data = json_get(_check_link(url, base), access)
    page = _cursor(data, previous, '@odata.nextLink', '@odata.deltaLink')
    _check_link(page.page or page.token, base)
    return page, _items(data, 'value')


def _onedrive(profile: Profile, access: str) -> Page:
    drive = profile.options['drive_id']
    folder = profile.options['folder_id']
    base = f'{GRAPH}/drives/{drive}'
    if not profile.progress.token and not profile.progress.page:
        info = json_get(f'{base}/items/{folder}?$select=id,folder,parentReference', access)
        if (
            info.get('id') != folder
            or not isinstance(info.get('folder'), dict)
            or _doc(info.get('parentReference')).get('driveId') != drive
        ):
            raise SourceError('Choose an accessible OneDrive folder in this drive.')
    page, records = _graph(profile, access, base + '/root/delta', 'token=latest&$top=50')
    if profile.progress.token:
        for item in records:
            if 'deleted' in item or 'file' not in item:
                continue
            parent = _doc(item.get('parentReference'))
            if parent.get('driveId') == drive and parent.get('id') == folder:
                page.pending.append(
                    Change(
                        resource=f'onedrive:{drive}:{folder}',
                        item=_text(item.get('id')),
                        version=_text(item.get('eTag')),
                    )
                )
    return page


def _outlook(profile: Profile, access: str) -> Page:
    query = urlencode(
        {'startDateTime': profile.options['start'], 'endDateTime': profile.options['end']}
    )
    page, events = _graph(profile, access, GRAPH + '/me/calendarView/delta', query)
    known = profile.progress.known.copy()
    for event in events:
        item = _text(event.get('id'))
        key = _hash(item)
        removed = '@removed' in event
        cancelled = event.get('isCancelled', False)
        if not isinstance(cancelled, bool):
            raise SourceError('Outlook returned invalid cancellation metadata.')
        if removed:
            old = known.pop(key, None)
            if old is None:
                continue  # A delta can include changes outside the selected window.
            version = _hash('left-window', key, old)
        else:
            version = _text(event.get('changeKey') or event.get('@odata.etag'))
            known[key] = _hash(version)
        if profile.progress.token:
            page.pending.append(
                Change(
                    resource='outlook:primary',
                    item=item,
                    version=version,
                    cancelled=cancelled,
                    removed=removed,
                )
            )
    if len(known) > 5000:
        raise SourceError('More than 5,000 Outlook events. Choose a shorter window.')
    page.known = known
    return page


def next_page(profile: Profile, access: str) -> Page:
    """Return one complete page for durable staging before sending any event."""
    if profile.source == 'nasa-news':
        prior = profile.progress
        result = news(prior.etag)
        if result is None:
            if not prior.token:
                raise SourceError('The first feed poll needs a complete response.')
            return prior
        body, etag = result
        digest = hashlib.sha256(body).hexdigest()
        page = Page(token=digest, etag=etag, revision=prior.revision)
        if prior.token and prior.token != digest:
            page.revision += 1
            page.pending.append(
                Change(resource='nasa-news', item=digest, version=str(page.revision))
            )
        return page
    return {
        'google-drive': _drive,
        'google-calendar': _calendar,
        'onedrive': _onedrive,
        'outlook': _outlook,
    }[profile.source](profile, access)
