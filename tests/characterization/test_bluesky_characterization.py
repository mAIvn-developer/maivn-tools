# pyright: strict
"""Characterization tests for the Bluesky (AT Protocol) connector."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pytest

from maivn_tools.connectors.bluesky import BlueskyToolSet
from maivn_tools.testing import MockTransport, json_response

_BASE = 'https://pds.example.test'
_DID = 'did:plc:me123'
_URI = 'at://did:plc:author/app.bsky.feed.post/3kabc'


def _bsky(*bodies: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    tool = BlueskyToolSet(
        access_jwt='jwt-tok', did=_DID, service_url=_BASE + '/', transport=transport
    )
    return tool, transport


def _vals(*values: Any) -> list[Any]:
    return list(values)


def _created_at(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    assert parsed.tzinfo is not None
    return parsed


def test_constructor_validation_headers_and_properties() -> None:
    with pytest.raises(ValueError, match='access_jwt and did are required'):
        BlueskyToolSet(access_jwt='', did=_DID)
    with pytest.raises(ValueError, match='access_jwt and did are required'):
        BlueskyToolSet(access_jwt='t', did='')
    tool, transport = _bsky({'handle': 'a.test'})
    assert tool.did == _DID
    assert tool.client is tool.client
    tool.get_profile('a.test')
    request = transport.requests[0]
    assert request.url == f'{_BASE}/xrpc/app.bsky.actor.getProfile'
    assert request.params == {'actor': 'a.test'}
    assert request.headers['Authorization'] == 'Bearer jwt-tok'
    default = MockTransport()
    default.enqueue(json_response({}))
    BlueskyToolSet(access_jwt='t', did=_DID, transport=default).get_profile('x')
    assert default.requests[0].url == 'https://bsky.social/xrpc/app.bsky.actor.getProfile'


_POST = {
    'post': {
        'uri': _URI,
        'cid': 'bafycid',
        'author': {'handle': 'ada.test', 'displayName': 'Ada'},
        'record': {'text': 'hello', 'createdAt': '2026-01-01T00:00:00Z'},
        'likeCount': 3,
        'repostCount': 2,
        'replyCount': 1,
    }
}


@pytest.mark.parametrize(
    ('method', 'args', 'path', 'base_params', 'list_key'),
    [
        ('get_timeline', (), '/xrpc/app.bsky.feed.getTimeline', {}, 'feed'),
        (
            'get_author_feed',
            ('ada.test',),
            '/xrpc/app.bsky.feed.getAuthorFeed',
            {'actor': 'ada.test'},
            'feed',
        ),
        ('search_posts', ('cats',), '/xrpc/app.bsky.feed.searchPosts', {'q': 'cats'}, 'posts'),
    ],
)
def test_post_list_tools_params_summary_and_raw(
    method: str, args: tuple[Any, ...], path: str, base_params: dict[str, Any], list_key: str
) -> None:
    item = _POST if list_key == 'feed' else _POST['post']
    tool, transport = _bsky(
        {list_key: [item, 'junk'], 'cursor': 'next'},
        {list_key: [item]},
        {list_key: [item]},
        {'raw': True},
        {},
    )
    full = getattr(tool, method)(*args, limit=5, cursor='c', include_ids=True)
    assert transport.requests[0].url == _BASE + path
    assert transport.requests[0].params == {**base_params, 'limit': 5, 'cursor': 'c'}
    assert full['cursor'] == 'next'
    assert full['posts'][0] == {
        'post_ref': 'post_1',
        'author': 'ada.test',
        'author_name': 'Ada',
        'text': 'hello',
        'posted_at': '2026-01-01T00:00:00Z',
        'like_count': 3,
        'repost_count': 2,
        'reply_count': 1,
        'url': 'https://bsky.app/profile/ada.test/post/3kabc',
        'uri': _URI,
        'cid': 'bafycid',
        'rkey': '3kabc',
    }
    plain = getattr(tool, method)(*args)
    assert transport.requests[1].params == {**base_params, 'limit': 25}
    assert 'uri' not in plain['posts'][0]
    assert plain['cursor'] is None
    getattr(tool, method)(*args)
    assert getattr(tool, method)(*args, include_metadata=False) == {'raw': True}
    assert getattr(tool, method)(*args) == {'posts': [], 'cursor': None}


def test_search_posts_author_filter() -> None:
    tool, transport = _bsky({'posts': []})
    tool.search_posts('cats', author='ada.test')
    assert transport.requests[0].params == {'q': 'cats', 'limit': 25, 'author': 'ada.test'}


def test_post_summary_handles_missing_pieces() -> None:
    bare = {'post': {'uri': 'not-an-at-uri', 'author': 'oops', 'record': 5}}
    flat = {'uri': 'at://did/app.bsky.feed.post/xyz', 'author': {'handle': 'h.test'}, 'record': {}}
    tool, _ = _bsky({'feed': [bare]}, {'posts': [flat]})
    summary = tool.get_timeline(include_ids=True)['posts'][0]
    assert summary['url'] == ''
    assert summary['author'] == ''
    assert summary['text'] == ''
    assert (summary['uri'], summary['cid'], summary['rkey']) == ('not-an-at-uri', '', '')
    assert (summary['like_count'], summary['repost_count'], summary['reply_count']) == (0, 0, 0)
    handle_without_valid_uri = {'uri': 'bad-uri', 'author': {'handle': 'h.test'}, 'record': {}}
    tool2, _ = _bsky({'posts': [handle_without_valid_uri]})
    assert tool2.search_posts('q')['posts'][0]['url'] == ''
    flat_summary = tool.search_posts('q')['posts'][0]
    assert flat_summary['url'] == 'https://bsky.app/profile/h.test/post/xyz'


@pytest.mark.parametrize(
    ('method', 'path', 'key'),
    [
        ('get_followers', '/xrpc/app.bsky.graph.getFollowers', 'followers'),
        ('get_follows', '/xrpc/app.bsky.graph.getFollows', 'follows'),
    ],
)
def test_graph_listing_tools(method: str, path: str, key: str) -> None:
    actor = {'did': 'did:plc:x', 'handle': 'x.test', 'displayName': 'X', 'description': 'bio'}
    tool, transport = _bsky(
        {key: [actor, 'junk', {}], 'cursor': 'n'}, {key: [actor]}, {'raw': 1}, {}
    )
    result = getattr(tool, method)('x.test', limit=3, cursor='c', include_ids=True)
    assert transport.requests[0].url == _BASE + path
    assert transport.requests[0].params == {'actor': 'x.test', 'limit': 3, 'cursor': 'c'}
    assert result['cursor'] == 'n'
    assert result['users'][0] == {
        'user_ref': 'user_1',
        'handle': 'x.test',
        'name': 'X',
        'description': 'bio',
        'url': 'https://bsky.app/profile/x.test',
        'did': 'did:plc:x',
    }
    assert result['users'][1]['url'] == ''
    plain = getattr(tool, method)('x.test')
    assert transport.requests[1].params == {'actor': 'x.test', 'limit': 25}
    assert 'did' not in plain['users'][0]
    assert getattr(tool, method)('x.test', include_metadata=False) == {'raw': 1}
    assert getattr(tool, method)('x.test') == {'users': [], 'cursor': None}


def test_required_arguments_are_checked_before_requests() -> None:
    tool, transport = _bsky()
    for call in (
        lambda: tool.get_profile(''),
        lambda: tool.get_author_feed(''),
        lambda: tool.search_posts(''),
        lambda: tool.follow(''),
        lambda: tool.get_followers(''),
        lambda: tool.get_follows(''),
    ):
        with pytest.raises(ValueError, match='is required'):
            call()
    assert transport.requests == []


def test_create_post_record_shape() -> None:
    tool, transport = _bsky({'uri': _URI, 'cid': 'c'}, {'uri': _URI})
    assert tool.create_post(text='hello') == {'uri': _URI, 'cid': 'c'}
    tool.create_post(
        text='',
        reply={'root': {}, 'parent': {}},
        embed={'$type': 'app.bsky.embed.images'},
        langs=['en'],
    )
    first, second = transport.requests
    assert (first.method, first.url) == ('POST', f'{_BASE}/xrpc/com.atproto.repo.createRecord')
    body = first.json_body
    assert (body['repo'], body['collection']) == (_DID, 'app.bsky.feed.post')
    assert body['record']['$type'] == 'app.bsky.feed.post'
    assert body['record']['text'] == 'hello'
    assert set(body['record']) == {'$type', 'text', 'createdAt'}
    _created_at(body['record']['createdAt'])
    record = second.json_body['record']
    assert record['reply'] == {'root': {}, 'parent': {}}
    assert record['embed'] == {'$type': 'app.bsky.embed.images'}
    assert record['langs'] == ['en']
    with pytest.raises(ValueError, match='text or embed is required'):
        tool.create_post(text='')
    assert len(transport.requests) == 2


def test_delete_post_resolves_rkeys() -> None:
    tool, transport = _bsky({}, {}, {}, {}, {}, {})
    tool.delete_post('3kplain')
    tool.delete_post(_URI)
    tool.delete_post({'rkey': '3kdict'})
    tool.delete_post({'uri': _URI})
    tool.delete_post({'post': {'uri': 'at://d/app.bsky.feed.post/3knested'}})
    tool.delete_post([{'rkey': '3klist'}, {'rkey': 'ignored'}])
    assert [r.json_body['rkey'] for r in transport.requests] == [
        '3kplain',
        '3kabc',
        '3kdict',
        '3kabc',
        '3knested',
        '3klist',
    ]
    assert all(r.url == f'{_BASE}/xrpc/com.atproto.repo.deleteRecord' for r in transport.requests)
    assert transport.requests[0].json_body == {
        'repo': _DID,
        'collection': 'app.bsky.feed.post',
        'rkey': '3kplain',
    }


def test_delete_post_rejects_unresolvable_input() -> None:
    tool, transport = _bsky()
    for bad in _vals('', {}, {'rkey': ''}, {'uri': 'nouri'}, [], 5):
        with pytest.raises(ValueError):
            tool.delete_post(bad)
    assert transport.requests == []


@pytest.mark.parametrize(
    ('method', 'collection'),
    [('like', 'app.bsky.feed.like'), ('repost', 'app.bsky.feed.repost')],
)
def test_like_and_repost_subjects(method: str, collection: str) -> None:
    tool, transport = _bsky({}, {}, {}, {})
    getattr(tool, method)(_POST)
    getattr(tool, method)(_POST['post'])
    getattr(tool, method)([_POST])
    getattr(tool, method)(uri='at://d/app.bsky.feed.post/x', cid='cidx')
    subjects = [r.json_body['record']['subject'] for r in transport.requests]
    assert subjects == [
        {'uri': _URI, 'cid': 'bafycid'},
        {'uri': _URI, 'cid': 'bafycid'},
        {'uri': _URI, 'cid': 'bafycid'},
        {'uri': 'at://d/app.bsky.feed.post/x', 'cid': 'cidx'},
    ]
    body = transport.requests[0].json_body
    assert (body['repo'], body['collection']) == (_DID, collection)
    assert body['record']['$type'] == collection
    _created_at(body['record']['createdAt'])


@pytest.mark.parametrize('method', ['like', 'repost'])
def test_like_and_repost_reject_missing_refs(method: str) -> None:
    tool, transport = _bsky()
    for kwargs in ({}, {'uri': 'at://x'}, {'cid': 'c'}):
        with pytest.raises(ValueError, match='provide post dict or uri\\+cid'):
            getattr(tool, method)(**kwargs)
    for post in _vals({}, {'uri': 'u'}, {'post': {'uri': 'u'}}, {'uri': '', 'cid': 'c'}, []):
        with pytest.raises(ValueError, match='could not resolve uri and cid'):
            getattr(tool, method)(post)
    assert transport.requests == []


def test_follow_record() -> None:
    tool, transport = _bsky({'uri': 'x'})
    tool.follow('did:plc:friend')
    body = transport.requests[0].json_body
    assert (body['repo'], body['collection']) == (_DID, 'app.bsky.graph.follow')
    assert body['record']['subject'] == 'did:plc:friend'
    assert body['record']['$type'] == 'app.bsky.graph.follow'
    _created_at(body['record']['createdAt'])
