# pyright: strict
"""Characterization tests for the Meta (Facebook Graph) connector."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.meta import MetaToolSet
from maivn_tools.testing import MockTransport, json_response

_BASE = 'https://graph.example.test'


def _meta(*bodies: Any, **kwargs: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    tool = MetaToolSet(
        access_token='meta-secret', base_url=_BASE + '/', transport=transport, **kwargs
    )
    return tool, transport


def _vals(*values: Any) -> list[Any]:
    return list(values)


def test_constructor_and_token_travels_as_query_parameter() -> None:
    with pytest.raises(ValueError, match='access_token is required'):
        MetaToolSet(access_token='')
    tool, transport = _meta({'id': '1'})
    tool.get_me()
    request = transport.requests[0]
    assert request.url == f'{_BASE}/v24.0/me'
    assert request.params == {'access_token': 'meta-secret'}
    assert 'Authorization' not in request.headers
    assert tool.client is tool.client
    custom, transport2 = _meta({'id': '1'}, graph_version='v20.0')
    custom.get_me()
    assert transport2.requests[0].url == f'{_BASE}/v20.0/me'
    default = MockTransport()
    default.enqueue(json_response({}))
    MetaToolSet(access_token='t', transport=default).get_me()
    assert default.requests[0].url == 'https://graph.facebook.com/v24.0/me'


def test_simple_reads_and_fields() -> None:
    tool, transport = _meta(*[{}] * 6)
    tool.get_me(fields=['id', 'name'])
    tool.list_accounts()
    tool.get_page('123')
    tool.get_page('123', fields=['about'])
    tool.get_page_insights(
        '123', metric=['page_impressions'], period='week', since='2026-01-01', until='2026-01-31'
    )
    tool.get_post_insights('123_456', metric=['post_clicks', 'post_reactions'])
    token = {'access_token': 'meta-secret'}
    got = [(r.url.removeprefix(_BASE), r.params) for r in transport.requests]
    assert got == [
        ('/v24.0/me', {**token, 'fields': 'id,name'}),
        ('/v24.0/me/accounts', token),
        ('/v24.0/123', token),
        ('/v24.0/123', {**token, 'fields': 'about'}),
        (
            '/v24.0/123/insights',
            {
                **token,
                'metric': 'page_impressions',
                'period': 'week',
                'since': '2026-01-01',
                'until': '2026-01-31',
            },
        ),
        ('/v24.0/123_456/insights', {**token, 'metric': 'post_clicks,post_reactions'}),
    ]


def test_insights_default_period() -> None:
    tool, transport = _meta({})
    tool.get_page_insights('123', metric=['m'])
    assert transport.requests[0].params == {
        'access_token': 'meta-secret',
        'metric': 'm',
        'period': 'day',
    }


_POST = {
    'id': '123_1',
    'message': 'hello',
    'story': 'story loses to message',
    'created_time': 't',
    'permalink_url': 'https://facebook.test/p/1',
}


def test_list_page_posts_fields_summary_and_raw() -> None:
    tool, transport = _meta(
        {'data': [_POST, {'id': '123_2', 'story': 'a story'}, 'junk'], 'paging': {'next': 'n'}},
        {'data': [_POST]},
        {'raw': True},
        {'data': []},
        {},
    )
    result = tool.list_page_posts(
        '123', limit=5, after='cur', fields=['id', 'message'], include_ids=True
    )
    request = transport.requests[0]
    assert request.url == f'{_BASE}/v24.0/123/posts'
    assert request.params == {
        'access_token': 'meta-secret',
        'limit': 5,
        'after': 'cur',
        'fields': 'id,message,story,created_time,permalink_url',
    }
    assert result['paging'] == {'next': 'n'}
    assert result['posts'][0] == {
        'post_ref': 'post_1',
        'message': 'hello',
        'posted_at': 't',
        'permalink_url': 'https://facebook.test/p/1',
        'post_id': '123_1',
    }
    assert result['posts'][1]['message'] == 'a story'
    assert result['posts'][1]['posted_at'] == ''
    plain = tool.list_page_posts('123')
    assert transport.requests[1].params['fields'] == 'message,story,created_time,permalink_url'
    assert 'post_id' not in plain['posts'][0]
    assert tool.list_page_posts('123', fields=['id'], include_metadata=False) == {'raw': True}
    assert transport.requests[2].params['fields'] == 'id'
    assert tool.list_page_posts('123') == {'posts': [], 'paging': None}
    tool.list_page_posts('123', include_metadata=False)
    assert 'fields' not in transport.requests[4].params


def test_publish_page_post_payloads() -> None:
    tool, transport = _meta({'id': '1'}, {'id': '2'}, {'id': '3'}, {'id': '4'})
    tool.publish_page_post('123', message='hello')
    tool.publish_page_post('123', link='https://example.test', published=False)
    tool.publish_page_post('123', message='later', scheduled_publish_time=1_800_000_000)
    tool.publish_page_post(
        '123', message='later', published=True, scheduled_publish_time=1_800_000_000
    )
    bodies = [r.json_body for r in transport.requests]
    assert bodies == [
        {'published': True, 'message': 'hello'},
        {'published': False, 'link': 'https://example.test'},
        {'published': False, 'message': 'later', 'scheduled_publish_time': 1_800_000_000},
        {'published': False, 'message': 'later', 'scheduled_publish_time': 1_800_000_000},
    ]
    assert transport.requests[0].url == f'{_BASE}/v24.0/123/feed'
    assert transport.requests[0].method == 'POST'
    with pytest.raises(ValueError, match='provide message or link'):
        tool.publish_page_post('123')


def test_list_post_comments_fields_summary_and_raw() -> None:
    comment = {
        'id': 'c1',
        'from': {'name': 'Ada'},
        'message': 'nice',
        'created_time': 't',
        'like_count': 3,
    }
    tool, transport = _meta(
        {'data': [comment, 'junk', {'from': 'odd'}], 'paging': {'cursors': {}}},
        {'data': [comment]},
        {'raw': True},
        {},
    )
    result = tool.list_post_comments('123_1', limit=5, after='cur', include_ids=True)
    request = transport.requests[0]
    assert request.url == f'{_BASE}/v24.0/123_1/comments'
    assert request.params == {
        'access_token': 'meta-secret',
        'limit': 5,
        'fields': 'from,message,created_time,like_count',
        'after': 'cur',
    }
    assert result['paging'] == {'cursors': {}}
    assert result['comments'][0] == {
        'comment_ref': 'comment_1',
        'author': 'Ada',
        'message': 'nice',
        'posted_at': 't',
        'like_count': 3,
        'comment_id': 'c1',
    }
    assert result['comments'][1]['author'] == ''
    assert result['comments'][1]['like_count'] == 0
    plain = tool.list_post_comments('123_1')
    assert 'comment_id' not in plain['comments'][0]
    assert tool.list_post_comments('123_1', include_metadata=False) == {'raw': True}
    assert 'fields' not in transport.requests[2].params
    assert tool.list_post_comments('123_1') == {'comments': [], 'paging': None}


def test_comment_and_post_mutations() -> None:
    tool, transport = _meta(*[{'success': True}] * 5)
    tool.reply_to_comment('c1', message='thanks')
    tool.delete_comment('c1')
    tool.delete_post('123_1')
    tool.delete_post({'post_id': '123_2', 'id': 'ignored'})
    tool.delete_post([{'id': '123_3'}, 'ignored'])
    got = [(r.method, r.url.removeprefix(_BASE), r.json_body) for r in transport.requests]
    assert got == [
        ('POST', '/v24.0/c1/comments', {'message': 'thanks'}),
        ('DELETE', '/v24.0/c1', None),
        ('DELETE', '/v24.0/123_1', None),
        ('DELETE', '/v24.0/123_2', None),
        ('DELETE', '/v24.0/123_3', None),
    ]


def test_validation_errors_are_raised_before_any_request() -> None:
    tool, transport = _meta()
    calls = [
        (lambda: tool.get_page(''), 'page_id must be a non-empty string'),
        (lambda: tool.list_page_posts(''), 'page_id must be a non-empty string'),
        (lambda: tool.publish_page_post(''), 'page_id must be a non-empty string'),
        (lambda: tool.list_post_comments(''), 'post_id must be a non-empty string'),
        (
            lambda: tool.reply_to_comment('', message='m'),
            'comment_id and message must be non-empty',
        ),
        (
            lambda: tool.reply_to_comment('c', message=''),
            'comment_id and message must be non-empty',
        ),
        (lambda: tool.delete_comment(''), 'comment_id must be a non-empty string'),
        (lambda: tool.get_page_insights('', metric=['m']), 'page_id and metric must be non-empty'),
        (lambda: tool.get_page_insights('p', metric=[]), 'page_id and metric must be non-empty'),
        (lambda: tool.get_post_insights('', metric=['m']), 'post_id and metric must be non-empty'),
        (lambda: tool.get_post_insights('p', metric=[]), 'post_id and metric must be non-empty'),
    ]
    for call, match in calls:
        with pytest.raises(ValueError, match=match):
            call()
    for bad in _vals('', {}, {'id': ''}, [], None, 5):
        with pytest.raises(ValueError):
            tool.delete_post(bad)
    assert transport.requests == []
