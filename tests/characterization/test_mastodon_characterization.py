# pyright: strict
"""Characterization tests for the Mastodon connector."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.mastodon import MastodonToolSet
from maivn_tools.testing import MockTransport, json_response

_BASE = 'https://mastodon.example.test'


def _masto(*bodies: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return MastodonToolSet(
        access_token='masto-secret', instance_url=_BASE + '/', transport=transport
    ), transport


def _vals(*values: Any) -> list[Any]:
    return list(values)


def test_constructor_and_headers() -> None:
    with pytest.raises(ValueError, match='access_token is required'):
        MastodonToolSet(access_token='', instance_url=_BASE)
    with pytest.raises(ValueError, match='instance_url is required'):
        MastodonToolSet(access_token='t', instance_url='')
    tool, transport = _masto({'id': '1'})
    tool.verify_credentials()
    request = transport.requests[0]
    assert request.url == f'{_BASE}/api/v1/accounts/verify_credentials'
    assert request.headers['Authorization'] == 'Bearer masto-secret'
    assert tool.client is tool.client


def test_simple_reads() -> None:
    tool, transport = _masto(*[{}] * 8)
    tool.get_account('42')
    tool.lookup_account('ada@example.test')
    tool.get_status('99')
    tool.list_notifications()
    tool.list_notifications(types=['mention', 'follow'], limit=5, max_id='7')
    tool.search('python')
    tool.search('python', type='hashtags', resolve=True, limit=3)
    got = [(r.method, r.url.removeprefix(_BASE), r.params) for r in transport.requests[:7]]
    assert got == [
        ('GET', '/api/v1/accounts/42', {}),
        ('GET', '/api/v1/accounts/lookup', {'acct': 'ada@example.test'}),
        ('GET', '/api/v1/statuses/99', {}),
        ('GET', '/api/v1/notifications', {'limit': 20}),
        (
            'GET',
            '/api/v1/notifications',
            {'limit': 5, 'types[]': ['mention', 'follow'], 'max_id': '7'},
        ),
        ('GET', '/api/v2/search', {'q': 'python', 'resolve': 'false', 'limit': 20}),
        (
            'GET',
            '/api/v2/search',
            {'q': 'python', 'resolve': 'true', 'limit': 3, 'type': 'hashtags'},
        ),
    ]


def test_search_type_values_and_validation() -> None:
    tool, transport = _masto({}, {}, {})
    for kind in ('accounts', 'hashtags', 'statuses'):
        tool.search('x', type=kind)
    assert [r.params['type'] for r in transport.requests] == ['accounts', 'hashtags', 'statuses']
    with pytest.raises(ValueError, match='type must be accounts/hashtags/statuses'):
        tool.search('x', type='users')
    assert len(transport.requests) == 3


_STATUS = {
    'id': '1',
    'account': {'acct': 'ada@example.test', 'display_name': 'Ada'},
    'content': '<p>hello</p>',
    'created_at': 't',
    'spoiler_text': 'cw',
    'visibility': 'public',
    'favourites_count': 3,
    'reblogs_count': 2,
    'replies_count': 1,
    'url': 'https://mastodon.example.test/@ada/1',
}


@pytest.mark.parametrize(
    ('method', 'args', 'kwargs', 'path', 'params'),
    [
        (
            'home_timeline',
            (),
            {'limit': 5, 'max_id': 'm', 'since_id': 's'},
            '/api/v1/timelines/home',
            {'limit': 5, 'max_id': 'm', 'since_id': 's'},
        ),
        (
            'public_timeline',
            (),
            {'local': True, 'remote': True, 'only_media': True, 'limit': 5},
            '/api/v1/timelines/public',
            {'local': 'true', 'remote': 'true', 'only_media': 'true', 'limit': 5},
        ),
        (
            'hashtag_timeline',
            ('python',),
            {'limit': 5, 'max_id': 'm'},
            '/api/v1/timelines/tag/python',
            {'limit': 5, 'max_id': 'm'},
        ),
    ],
)
def test_timelines_params_and_summaries(
    method: str, args: tuple[Any, ...], kwargs: dict[str, Any], path: str, params: dict[str, Any]
) -> None:
    tool, transport = _masto([_STATUS, 'junk', {}], [_STATUS], [_STATUS], {'statuses': [_STATUS]})
    result = getattr(tool, method)(*args, **kwargs, include_ids=True)
    assert transport.requests[0].url == _BASE + path
    assert transport.requests[0].params == params
    assert result['statuses'][0] == {
        'status_ref': 'status_1',
        'author': 'ada@example.test',
        'author_name': 'Ada',
        'content': '<p>hello</p>',
        'posted_at': 't',
        'spoiler_text': 'cw',
        'visibility': 'public',
        'favourites_count': 3,
        'reblogs_count': 2,
        'replies_count': 1,
        'url': 'https://mastodon.example.test/@ada/1',
        'status_id': '1',
    }
    assert result['statuses'][1] == {
        'status_ref': 'status_3',
        'author': '',
        'author_name': '',
        'content': '',
        'posted_at': '',
        'spoiler_text': '',
        'visibility': '',
        'favourites_count': 0,
        'reblogs_count': 0,
        'replies_count': 0,
        'url': '',
        'status_id': '',
    }
    plain = getattr(tool, method)(*args)
    assert 'status_id' not in plain['statuses'][0]
    assert getattr(tool, method)(*args, include_metadata=False) == {'statuses': [_STATUS]}
    assert getattr(tool, method)(*args, include_metadata=False) == {'statuses': [_STATUS]}


def test_timeline_defaults_and_odd_payloads() -> None:
    tool, transport = _masto([], {'unexpected': 1}, 'text', {'statuses': [_STATUS]}, [])
    tool.home_timeline()
    tool.public_timeline()
    tool.hashtag_timeline('python')
    assert transport.requests[0].params == {'limit': 20}
    assert transport.requests[1].params == {
        'local': 'false',
        'remote': 'false',
        'only_media': 'false',
        'limit': 20,
    }
    assert transport.requests[2].params == {'limit': 20}
    assert tool.home_timeline() == {
        'statuses': [{**_summary_of(_STATUS), 'status_ref': 'status_1'}]
    }
    assert tool.home_timeline(include_metadata=False) == {'statuses': []}


def _summary_of(status: dict[str, Any]) -> dict[str, Any]:
    account: dict[str, Any] = status['account']
    return {
        'author': account['acct'],
        'author_name': account['display_name'],
        'content': status['content'],
        'posted_at': status['created_at'],
        'spoiler_text': status['spoiler_text'],
        'visibility': status['visibility'],
        'favourites_count': status['favourites_count'],
        'reblogs_count': status['reblogs_count'],
        'replies_count': status['replies_count'],
        'url': status['url'],
    }


def test_post_status_payload_headers_and_validation() -> None:
    tool, transport = _masto({'id': '1'}, {'id': '2'}, {'id': '3'})
    tool.post_status(status='hello')
    tool.post_status(
        status='reply',
        in_reply_to_id='9',
        media_ids=['m1'],
        visibility='direct',
        spoiler_text='cw',
        sensitive=True,
        language='en',
        idempotency_key='key-1',
    )
    tool.post_status(status='', media_ids=['m1'])
    first, second, third = transport.requests
    assert (first.method, first.url) == ('POST', f'{_BASE}/api/v1/statuses')
    assert first.json_body == {'status': 'hello', 'visibility': 'public', 'sensitive': False}
    assert 'Idempotency-Key' not in first.headers
    assert second.json_body == {
        'status': 'reply',
        'visibility': 'direct',
        'sensitive': True,
        'in_reply_to_id': '9',
        'media_ids': ['m1'],
        'spoiler_text': 'cw',
        'language': 'en',
    }
    assert second.headers['Idempotency-Key'] == 'key-1'
    assert third.json_body['status'] == ''
    with pytest.raises(ValueError, match='status or media_ids is required'):
        tool.post_status(status='')
    with pytest.raises(ValueError, match='visibility must be public/unlisted/private/direct'):
        tool.post_status(status='x', visibility='followers')
    for visibility in ('unlisted', 'private'):
        t2, _ = _masto({})
        t2.post_status(status='x', visibility=visibility)
    assert len(transport.requests) == 3


def test_status_actions_and_id_resolution() -> None:
    tool, transport = _masto(*[{}] * 8)
    tool.delete_status('10')
    tool.delete_status({'status_id': '11', 'id': 'ignored'})
    tool.delete_status({'id': '12'})
    tool.delete_status(['13', 'ignored'])
    tool.favourite_status('14')
    tool.reblog_status('15')
    tool.reblog_status({'id': '16'}, visibility='unlisted')
    tool.follow_account('17')
    got = [(r.method, r.url.removeprefix(_BASE), r.json_body) for r in transport.requests]
    assert got == [
        ('DELETE', '/api/v1/statuses/10', None),
        ('DELETE', '/api/v1/statuses/11', None),
        ('DELETE', '/api/v1/statuses/12', None),
        ('DELETE', '/api/v1/statuses/13', None),
        ('POST', '/api/v1/statuses/14/favourite', None),
        ('POST', '/api/v1/statuses/15/reblog', {'visibility': 'public'}),
        ('POST', '/api/v1/statuses/16/reblog', {'visibility': 'unlisted'}),
        ('POST', '/api/v1/accounts/17/follow', None),
    ]


def test_unfollow_and_required_arguments() -> None:
    tool, transport = _masto({})
    tool.unfollow_account('18')
    assert transport.requests[0].url == f'{_BASE}/api/v1/accounts/18/unfollow'
    for bad in _vals('', {}, {'id': ''}, [], None, 5):
        with pytest.raises(ValueError):
            tool.delete_status(bad)
    calls = [
        (lambda: tool.get_account(''), 'account_id is required'),
        (lambda: tool.lookup_account(''), 'acct is required'),
        (lambda: tool.hashtag_timeline(''), 'hashtag is required'),
        (lambda: tool.get_status(''), 'status_id is required'),
        (lambda: tool.follow_account(''), 'account_id is required'),
        (lambda: tool.unfollow_account(''), 'account_id is required'),
        (lambda: tool.search(''), 'query is required'),
    ]
    for call, match in calls:
        with pytest.raises(ValueError, match=match):
            call()
    assert len(transport.requests) == 1
