"""Provider replies must be complete before we can record a new feed revision."""

from __future__ import annotations

from unittest.mock import Mock

import pytest

from maivn_tools.trigger_sources import _http as http
from maivn_tools.trigger_sources._state import SourceError

_FEED = b'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel/></rss>'


def _reply(
    monkeypatch: pytest.MonkeyPatch, body: bytes, *, status: int = 200, length: str | None = None
) -> Mock:
    client = Mock()
    response = client.getresponse.return_value
    response.status = status
    response.getheader.side_effect = {'ETag': 'tag', 'Content-Length': length}.get
    response.read.return_value = body
    monkeypatch.setattr(http.http.client, 'HTTPSConnection', Mock(return_value=client))
    return client


def test_conditional_feed_read_and_not_modified(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _reply(monkeypatch, _FEED, length=str(len(_FEED)))
    assert http.news(None) == (_FEED, 'tag')
    client.close.assert_called_once()
    second = _reply(monkeypatch, b'', status=304, length=str(len(_FEED)))
    assert http.news('tag') is None
    second.request.assert_called_once_with(
        'GET', '/news-release/feed/', headers={'If-None-Match': 'tag'}
    )
    second.close.assert_called_once()


@pytest.mark.parametrize(
    'body',
    [
        b'<rss><channel><item>',
        b'<rss><channel></rss>',
        b'<html><!-- <rss><channel> --></html>',
        b'<!DOCTYPE rss [<!ENTITY x "data">]><rss><channel>&x;</channel></rss>',
        b'<rss><channel>\xff</channel></rss>',
        b'<rss><channel></channel><channel></channel></rss>',
    ],
)
def test_invalid_feed_never_counts_as_a_change(
    monkeypatch: pytest.MonkeyPatch, body: bytes
) -> None:
    client = _reply(monkeypatch, body)
    with pytest.raises(SourceError, match='RSS'):
        http.news('old')
    client.close.assert_called_once()


@pytest.mark.parametrize('length', ['-1', 'invalid', str(len(_FEED) + 1)])
def test_declared_size_must_match(monkeypatch: pytest.MonkeyPatch, length: str) -> None:
    client = _reply(monkeypatch, _FEED, length=length)
    with pytest.raises(SourceError, match='length'):
        http.news(None)
    client.close.assert_called_once()


def test_oversized_response_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _reply(monkeypatch, b'x' * (2 * 1024 * 1024 + 1))
    with pytest.raises(SourceError, match='2 MiB'):
        http.news(None)
    client.getresponse.return_value.read.assert_called_once_with(2 * 1024 * 1024 + 1)
    client.close.assert_called_once()
