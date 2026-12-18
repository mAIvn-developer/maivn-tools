"""Bounded reads to fixed public provider endpoints. No redirects or ambient cookies."""

from __future__ import annotations

import http.client
import json
import math
import time
from email.utils import parsedate_to_datetime
from typing import Any, cast
from urllib.parse import urlsplit
from xml.etree import ElementTree

from ._state import RateLimitedError, SourceError

GOOGLE = 'https://www.googleapis.com'
GRAPH = 'https://graph.microsoft.com/v1.0'
NASA = 'https://www.nasa.gov/news-release/feed/'
_LIMIT = 2 * 1024 * 1024
_HOSTS = {'www.googleapis.com', 'graph.microsoft.com', 'openidconnect.googleapis.com'}


def retry_delay(header: str | None) -> int:
    """Return the delay requested by the provider in whole seconds."""
    if isinstance(header, str):
        header = header.strip()
        if header.isascii() and header.isdecimal() and len(header) <= 9:
            return max(1, int(header))
        try:
            when = parsedate_to_datetime(header)
            if when.tzinfo is not None:
                return max(1, math.ceil(when.timestamp() - time.time()))
        except (OverflowError, ValueError, TypeError, OSError):
            pass
    return 60


def _google_quota(response: http.client.HTTPResponse) -> bool:
    """Distinguish a limited Drive or Calendar request from revoked access."""

    def field(value: object, name: str) -> object:
        return cast('dict[str, object]', value).get(name) if isinstance(value, dict) else None

    try:
        payload: object = json.loads(response.read(8192))
    except (ValueError, RecursionError):
        return False
    reasons = field(field(payload, 'error'), 'errors')
    return isinstance(reasons, list) and any(
        field(item, 'reason') in ('rateLimitExceeded', 'userRateLimitExceeded')
        for item in cast('list[object]', reasons)
    )


def _get(url: str, headers: dict[str, str]) -> tuple[int, bytes, str | None]:
    parts = urlsplit(url)
    if (
        parts.scheme != 'https'
        or parts.fragment
        or (parts.netloc not in _HOSTS and (url != NASA or 'Authorization' in headers))
    ):
        raise SourceError('Provider URL is outside the approved service.')
    client = http.client.HTTPSConnection(parts.netloc, timeout=10)
    try:
        path = parts.path + ('?' + parts.query if parts.query else '')
        client.request('GET', path, headers=headers)
        response = client.getresponse()
        if response.status == 410:
            raise SourceError(
                'Sync cursor expired. Pause, reconcile the gap and run rebaseline before resuming.'
            )
        if response.status == 429 or (
            response.status == 403
            and parts.netloc == 'www.googleapis.com'
            and _google_quota(response)
        ):
            raise RateLimitedError(retry_delay(response.getheader('Retry-After')))
        if response.status in (401, 403):
            raise SourceError('Provider access denied. Check account permissions and reconnect.')
        if response.status != 200 and not (url == NASA and response.status == 304):
            raise SourceError(f'Provider returned HTTP {response.status}. Cursor unchanged.')
        body = response.read(_LIMIT + 1)
        if len(body) > _LIMIT:
            raise SourceError('Provider response exceeds 2 MiB. Cursor unchanged.')
        # A sized read can return a short body on an interrupted download.
        # A 304 can advertise the size of the original 200 without a body.
        length = response.getheader('Content-Length')
        if (
            response.status == 200
            and length is not None
            and (not length.isascii() or not length.isdigit() or int(length) != len(body))
        ):
            raise SourceError('Invalid provider response length. Cursor unchanged.')
        return response.status, body, response.getheader('ETag')
    except (OSError, http.client.HTTPException, UnicodeError, ValueError):
        raise SourceError('Could not read the provider response. Retry later.') from None
    finally:
        client.close()


def json_get(url: str, access: str) -> dict[str, Any]:
    if (
        not access
        or not access.isascii()
        or any(ord(char) <= 32 or ord(char) >= 127 for char in access)
    ):
        raise SourceError('Invalid provider sign-in.')
    _, body, _ = _get(
        url,
        {
            'Authorization': f'Bearer {access}',
            'Accept': 'application/json',
            'Prefer': 'odata.maxpagesize=50',
        }
        if url.startswith(GRAPH + '/')
        else {'Authorization': f'Bearer {access}', 'Accept': 'application/json'},
    )
    try:
        result: object = json.loads(body)
    except (ValueError, RecursionError):
        raise SourceError('Provider returned invalid JSON.') from None
    if not isinstance(result, dict):
        raise SourceError('Provider returned an invalid response.')
    return cast('dict[str, Any]', result)


def _complete_feed(body: bytes) -> bool:
    try:
        text = body.decode('utf-8-sig')
        if '<!DOCTYPE' in text or '\x00' in text:
            return False
        root = ElementTree.fromstring(text)
    except (ElementTree.ParseError, ValueError):
        return False
    return root.tag == 'rss' and len(root.findall('channel')) == 1


def news(etag: str | None) -> tuple[bytes, str | None] | None:
    status, body, current = _get(NASA, {'If-None-Match': etag} if etag else {})
    if status == 304:
        return None
    if not _complete_feed(body):
        raise SourceError('Expected a complete NASA RSS feed. Cursor unchanged.')
    return body, current
