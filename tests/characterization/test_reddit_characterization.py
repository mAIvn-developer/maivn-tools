# pyright: strict
"""Characterization tests for the Reddit connector (form posts, thing ids, summaries)."""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs

import pytest

from maivn_tools.connectors.reddit import RedditToolSet
from maivn_tools.testing import MockTransport, RecordedRequest, json_response

_BASE = 'https://oauth.reddit.test'


def _reddit(*bodies: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    tool = RedditToolSet(
        access_token='reddit-secret',
        user_agent='maivn-tests/1.0',
        base_url=_BASE + '/',
        transport=transport,
    )
    return tool, transport


def _vals(*values: Any) -> list[Any]:
    return list(values)


def _form(request: RecordedRequest) -> dict[str, str]:
    assert request.data is not None
    assert request.headers['Content-Type'] == 'application/x-www-form-urlencoded'
    return {k: v[0] for k, v in parse_qs(request.data.decode(), keep_blank_values=True).items()}


def test_constructor_and_headers() -> None:
    with pytest.raises(ValueError, match='access_token is required'):
        RedditToolSet(access_token='', user_agent='ua')
    with pytest.raises(ValueError, match='user_agent is required'):
        RedditToolSet(access_token='t', user_agent='')
    tool, transport = _reddit({'name': 'me'})
    tool.get_me()
    request = transport.requests[0]
    assert request.url == f'{_BASE}/api/v1/me'
    assert request.headers['Authorization'] == 'Bearer reddit-secret'
    assert request.headers['User-Agent'] == 'maivn-tests/1.0'
    assert tool.client is tool.client
    default = MockTransport()
    default.enqueue(json_response({}))
    RedditToolSet(access_token='t', user_agent='ua', transport=default).get_me()
    assert default.requests[0].url == 'https://oauth.reddit.com/api/v1/me'


def test_simple_reads() -> None:
    tool, transport = _reddit({}, {}, {}, {}, {})
    tool.list_subscribed_subreddits()
    tool.list_subscribed_subreddits(limit=5, after='t5_x')
    tool.get_subreddit_about('python')
    tool.get_post(subreddit='python', post_id='abc123')
    got = [(r.method, r.url.removeprefix(_BASE), r.params) for r in transport.requests[:4]]
    assert got == [
        ('GET', '/subreddits/mine/subscriber', {'limit': 25}),
        ('GET', '/subreddits/mine/subscriber', {'limit': 5, 'after': 't5_x'}),
        ('GET', '/r/python/about', {}),
        ('GET', '/r/python/comments/abc123', {}),
    ]


_POST = {
    'data': {
        'name': 't3_abc',
        'id': 'abc',
        'title': 'Hello',
        'author': 'ada',
        'subreddit': 'python',
        'created_utc': 1700000000,
        'score': 42,
        'num_comments': 3,
        'permalink': '/r/python/comments/abc/hello/',
        'url': 'https://example.test/x',
        'selftext': 'x' * 600,
    }
}


@pytest.mark.parametrize(
    ('method', 'args', 'path', 'base_params'),
    [
        ('list_subreddit_posts', ('python',), '/r/python/hot', {}),
        ('search', ('asyncio',), '/search', {'q': 'asyncio', 'sort': 'relevance'}),
    ],
)
def test_post_listings_params_summary_and_raw(
    method: str, args: tuple[Any, ...], path: str, base_params: dict[str, Any]
) -> None:
    link = {'data': {'name': 't3_def', 'id': 'def', 'url': 'https://example.test/direct'}}
    tool, transport = _reddit(
        {'data': {'children': [_POST, 'junk', link], 'after': 't3_abc', 'before': None}},
        {'data': {'children': [_POST]}},
        {'raw': True},
        {'data': 'oops'},
        {},
    )
    result = getattr(tool, method)(*args, limit=5, after='t3_prev', include_ids=True)
    request = transport.requests[0]
    assert request.url == _BASE + path
    assert request.params['limit'] == 5
    assert request.params['after'] == 't3_prev'
    assert result['after'] == 't3_abc'
    assert result['before'] is None
    assert result['posts'][0] == {
        'post_ref': 'post_1',
        'title': 'Hello',
        'author': 'ada',
        'subreddit': 'python',
        'posted_at': 1700000000,
        'score': 42,
        'num_comments': 3,
        'url': 'https://www.reddit.com/r/python/comments/abc/hello/',
        'selftext': 'x' * 500,
        'thing_id': 't3_abc',
        'post_id': 'abc',
    }
    assert result['posts'][1]['url'] == 'https://example.test/direct'
    assert result['posts'][1]['selftext'] == ''
    assert result['posts'][1]['post_ref'] == 'post_3'
    plain = getattr(tool, method)(*args)
    assert 'thing_id' not in plain['posts'][0]
    assert transport.requests[1].params['limit'] == 10
    assert 'after' not in transport.requests[1].params
    assert getattr(tool, method)(*args, include_metadata=False) == {'raw': True}
    assert getattr(tool, method)(*args) == {'posts': [], 'after': None, 'before': None}
    assert base_params.items() <= transport.requests[0].params.items()


def test_list_subreddit_posts_sort_time_and_validation() -> None:
    tool, transport = _reddit(*[{'data': {'children': []}}] * 5)
    for sort in ('hot', 'new', 'top', 'rising', 'controversial'):
        tool.list_subreddit_posts('python', sort=sort)
    assert [r.url.rsplit('/', 1)[1] for r in transport.requests] == [
        'hot',
        'new',
        'top',
        'rising',
        'controversial',
    ]
    tool2, transport2 = _reddit({'data': {'children': []}})
    tool2.list_subreddit_posts('python', sort='top', time='week')
    assert transport2.requests[0].params == {'limit': 10, 't': 'week'}
    with pytest.raises(ValueError, match='sort must be hot/new/top/rising/controversial'):
        tool.list_subreddit_posts('python', sort='best')
    with pytest.raises(ValueError, match='subreddit must be a non-empty string'):
        tool.list_subreddit_posts('')
    with pytest.raises(ValueError, match='subreddit must be a non-empty string'):
        tool.get_subreddit_about('')
    assert len(transport.requests) == 5


def test_search_scoping_and_validation() -> None:
    tool, transport = _reddit({'data': {'children': []}}, {'data': {'children': []}})
    tool.search('asyncio', subreddit='python', sort='top', limit=3)
    tool.search('asyncio')
    scoped, unscoped = transport.requests
    assert scoped.url == f'{_BASE}/r/python/search'
    assert scoped.params == {'q': 'asyncio', 'sort': 'top', 'limit': 3, 'restrict_sr': 'true'}
    assert unscoped.url == f'{_BASE}/search'
    assert 'restrict_sr' not in unscoped.params
    with pytest.raises(ValueError, match='query must be a non-empty string'):
        tool.search('')
    with pytest.raises(ValueError, match='sort must be relevance/hot/top/new/comments'):
        tool.search('x', sort='best')
    for sort in ('relevance', 'hot', 'top', 'new', 'comments'):
        t2, _ = _reddit({'data': {'children': []}})
        t2.search('x', sort=sort)


def test_submit_post_forms() -> None:
    tool, transport = _reddit({'json': {'errors': []}}, {'json': {'errors': []}})
    tool.submit_post(subreddit='python', title='Hello', text='body')
    tool.submit_post(
        subreddit='python', title='Link', kind='link', url='https://example.test/a?b=c d'
    )
    first, second = transport.requests
    assert (first.method, first.url) == ('POST', f'{_BASE}/api/submit')
    assert _form(first) == {
        'sr': 'python',
        'title': 'Hello',
        'kind': 'self',
        'api_type': 'json',
        'text': 'body',
    }
    assert _form(second) == {
        'sr': 'python',
        'title': 'Link',
        'kind': 'link',
        'api_type': 'json',
        'url': 'https://example.test/a?b=c d',
    }
    assert first.json_body is None


def test_submit_post_validation() -> None:
    tool, transport = _reddit()
    with pytest.raises(ValueError, match='subreddit and title are required'):
        tool.submit_post(subreddit='', title='t', text='x')
    with pytest.raises(ValueError, match='subreddit and title are required'):
        tool.submit_post(subreddit='s', title='', text='x')
    with pytest.raises(ValueError, match='kind must be self or link'):
        tool.submit_post(subreddit='s', title='t', kind='video')
    with pytest.raises(ValueError, match='text is required when kind=self'):
        tool.submit_post(subreddit='s', title='t')
    with pytest.raises(ValueError, match='url is required when kind=link'):
        tool.submit_post(subreddit='s', title='t', kind='link')
    assert transport.requests == []


def test_comment_vote_save_unsave_subscribe_delete_forms() -> None:
    tool, transport = _reddit(*[{'ok': True}] * 9)
    tool.submit_comment(parent='t3_abc', text='nice & clean')
    tool.vote(thing={'name': 't3_abc'}, direction=-1)
    tool.vote(thing='t3_abc', direction=0)
    tool.save('t3_abc')
    tool.save({'fullname': 't1_x'}, category='later')
    tool.unsave([{'data': {'name': 't1_y'}}])
    tool.subscribe('python')
    tool.subscribe('python', unsubscribe=True)
    tool.delete_thing({'thing_id': 't3_del'})
    got = [(r.url.removeprefix(_BASE), _form(r)) for r in transport.requests]
    assert got == [
        ('/api/comment', {'thing_id': 't3_abc', 'text': 'nice & clean', 'api_type': 'json'}),
        ('/api/vote', {'id': 't3_abc', 'dir': '-1'}),
        ('/api/vote', {'id': 't3_abc', 'dir': '0'}),
        ('/api/save', {'id': 't3_abc'}),
        ('/api/save', {'id': 't1_x', 'category': 'later'}),
        ('/api/unsave', {'id': 't1_y'}),
        ('/api/subscribe', {'action': 'sub', 'sr_name': 'python'}),
        ('/api/subscribe', {'action': 'unsub', 'sr_name': 'python'}),
        ('/api/del', {'id': 't3_del'}),
    ]
    assert all(r.method == 'POST' for r in transport.requests)


def test_vote_direction_values() -> None:
    tool, transport = _reddit({}, {}, {})
    for direction in (1, 0, -1):
        tool.vote(thing='t3_a', direction=direction)
    assert [_form(r)['dir'] for r in transport.requests] == ['1', '0', '-1']
    with pytest.raises(ValueError, match='direction must be 1, 0, or -1'):
        tool.vote(thing='t3_a', direction=2)
    assert len(transport.requests) == 3


def test_thing_id_resolution_shapes_and_errors() -> None:
    tool, transport = _reddit(*[{}] * 7)
    tool.delete_thing({'thing_id': 'a', 'name': 'b'})
    tool.delete_thing({'name': 'c'})
    tool.delete_thing({'fullname': 'd'})
    tool.delete_thing({'data': {'name': 'e'}})
    tool.delete_thing({'data': {'fullname': 'f'}})
    tool.delete_thing(['g', 'ignored'])
    tool.delete_thing([{'data': {'thing_id': 'h'}}])
    assert [_form(r)['id'] for r in transport.requests] == list('acdefgh')
    for bad in _vals('', {}, {'data': {}}, {'name': ''}, [], None, 5):
        with pytest.raises(ValueError):
            tool.delete_thing(bad)
    with pytest.raises(ValueError, match='text is required'):
        tool.submit_comment(parent='t3_a', text='')
    with pytest.raises(ValueError, match='subreddit is required'):
        tool.subscribe('')
    assert len(transport.requests) == 7
