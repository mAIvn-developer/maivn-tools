# pyright: strict
"""Characterization of the Instagram tools: query-string token, field merging, summaries."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.instagram import InstagramToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://graph.facebook.com/v25.0'


def _ig() -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return InstagramToolSet(access_token='ig-fake', transport=transport), transport


def _params(**extra: Any) -> dict[str, Any]:
    return {'access_token': 'ig-fake', **extra}


# MARK: - Construction and simple reads


def test_constructor_and_account_reads() -> None:
    with pytest.raises(ValueError, match='access_token is required'):
        InstagramToolSet(access_token='')
    ig, transport = _ig()
    for _ in range(5):
        transport.enqueue(json_response({'id': '1'}))
    ig.get_account('u1')
    ig.get_account('u1', fields=['username', 'followers_count'])
    ig.get_media('m1')
    ig.get_media('m1', fields=['caption'])
    ig.list_stories('u1')
    plain, fields, media, media_fields, stories = transport.requests
    assert plain.url == f'{BASE}/u1'
    assert plain.params == _params()
    assert fields.params == _params(fields='username,followers_count')
    assert media.url == f'{BASE}/m1'
    assert media_fields.params == _params(fields='caption')
    assert stories.url == f'{BASE}/u1/stories'
    for call in (ig.get_account, ig.get_media, ig.list_stories):
        with pytest.raises(ValueError, match='must be a non-empty string'):
            call('')
    assert ig.client is ig.client


# MARK: - Media and comments


def test_media_listing() -> None:
    ig, transport = _ig()
    body: dict[str, Any] = {
        'data': [
            {
                'id': 'm1',
                'caption': 'Hello',
                'media_type': 'IMAGE',
                'permalink': 'https://instagram.com/p/m1',
                'timestamp': 't',
                'like_count': 3,
                'comments_count': 1,
            },
            'junk',
            {},
        ],
        'paging': {'cursors': {'after': 'a'}},
    }
    for _ in range(4):
        transport.enqueue(json_response(body))
    result = ig.list_media('u1', limit=5, after='a0', fields=['username'], include_ids=True)
    plain = ig.list_media('u1')
    raw = ig.list_media('u1', include_metadata=False)
    raw_fields = ig.list_media('u1', include_metadata=False, fields=['id'])
    first, second, third, fourth = transport.requests
    assert first.url == f'{BASE}/u1/media'
    assert first.params == _params(
        limit=5,
        after='a0',
        fields='username,caption,media_type,permalink,timestamp,like_count,comments_count',
    )
    assert second.params == _params(
        limit=10, fields='caption,media_type,permalink,timestamp,like_count,comments_count'
    )
    assert third.params == _params(limit=10)
    assert fourth.params == _params(limit=10, fields='id')
    assert raw == body
    assert raw_fields == body
    assert result['media'][0] == {
        'media_ref': 'media_1',
        'caption': 'Hello',
        'media_type': 'IMAGE',
        'permalink': 'https://instagram.com/p/m1',
        'posted_at': 't',
        'like_count': 3,
        'comments_count': 1,
        'media_id': 'm1',
    }
    assert result['media'][1]['media_ref'] == 'media_3'
    assert result['paging'] == {'cursors': {'after': 'a'}}
    assert 'media_id' not in plain['media'][0]


def test_comment_listing_and_actions() -> None:
    ig, transport = _ig()
    body: dict[str, Any] = {
        'data': [
            {'id': 'c1', 'username': 'bob', 'text': 'nice', 'timestamp': 't', 'like_count': 2},
            {'id': 'c2', 'from': {'username': 'cat'}, 'text': 'cool'},
            'junk',
            {},
        ],
        'paging': {},
    }
    for _ in range(3):
        transport.enqueue(json_response(body))
    for _ in range(3):
        transport.enqueue(json_response({'id': 'x'}))
    result = ig.list_comments('m1', limit=5, include_ids=True)
    plain = ig.list_comments('m1')
    raw = ig.list_comments('m1', include_metadata=False)
    ig.reply_to_comment('c1', message='Thanks!')
    ig.hide_comment('c1')
    ig.delete_comment('c1')
    first, second, third, reply, hide, delete = transport.requests
    assert first.url == f'{BASE}/m1/comments'
    assert first.params == _params(limit=5, fields='username,text,timestamp,like_count')
    assert second.params == _params(limit=25, fields='username,text,timestamp,like_count')
    assert third.params == _params(limit=25)
    assert raw == body
    assert result['comments'][0] == {
        'comment_ref': 'comment_1',
        'author': 'bob',
        'text': 'nice',
        'posted_at': 't',
        'like_count': 2,
        'comment_id': 'c1',
    }
    assert result['comments'][1]['author'] == 'cat'
    assert result['comments'][2]['comment_ref'] == 'comment_4'
    assert 'comment_id' not in plain['comments'][0]
    assert (reply.method, reply.url, reply.json_body) == (
        'POST',
        f'{BASE}/c1/replies',
        {'message': 'Thanks!'},
    )
    assert hide.json_body == {'hide': True}
    assert delete.method == 'DELETE'
    with pytest.raises(ValueError, match='media_id must be a non-empty string'):
        ig.list_comments('')
    with pytest.raises(ValueError, match='comment_id and message must be non-empty'):
        ig.reply_to_comment('c1', message='')
    with pytest.raises(ValueError, match='comment_id must be a non-empty string'):
        ig.hide_comment('')
    with pytest.raises(ValueError, match='comment_id must be a non-empty string'):
        ig.delete_comment('')


def test_hide_comment_can_unhide() -> None:
    ig, transport = _ig()
    transport.enqueue(json_response({'success': True}))
    ig.hide_comment('c1', hide=False)
    assert transport.requests[0].json_body == {'hide': False}


# MARK: - Publishing and insights


def test_container_publish_and_status() -> None:
    ig, transport = _ig()
    for _ in range(5):
        transport.enqueue(json_response({'id': 'c1'}))
    ig.create_media_container('u1', image_url='https://example.test/a.png', caption='Hi')
    ig.create_media_container('u1', video_url='https://example.test/a.mp4', media_type='REELS')
    ig.create_media_container(
        'u1', children=['c1', 'c2'], media_type='CAROUSEL', is_carousel_item=False
    )
    ig.publish_media('u1', creation_id='c1')
    ig.get_container_status('c1')
    image, video, carousel, publish, status = transport.requests
    assert image.url == f'{BASE}/u1/media'
    assert image.json_body == {'image_url': 'https://example.test/a.png', 'caption': 'Hi'}
    assert video.json_body == {'video_url': 'https://example.test/a.mp4', 'media_type': 'REELS'}
    assert carousel.json_body == {
        'media_type': 'CAROUSEL',
        'is_carousel_item': False,
        'children': 'c1,c2',
    }
    assert publish.url == f'{BASE}/u1/media_publish'
    assert publish.json_body == {'creation_id': 'c1'}
    assert status.params == _params(fields='status_code,status')
    with pytest.raises(ValueError, match='ig_user_id must be a non-empty string'):
        ig.create_media_container('', image_url='x')
    with pytest.raises(ValueError, match='provide image_url, video_url, or children'):
        ig.create_media_container('u1')
    with pytest.raises(ValueError, match='ig_user_id and creation_id must be non-empty'):
        ig.publish_media('u1', creation_id='')
    with pytest.raises(ValueError, match='container_id must be a non-empty string'):
        ig.get_container_status('')


def test_insights() -> None:
    ig, transport = _ig()
    for _ in range(3):
        transport.enqueue(json_response({'data': []}))
    ig.get_media_insights('m1', metric=['reach', 'saved'])
    ig.get_account_insights('u1', metric=['impressions'])
    ig.get_account_insights('u1', metric=['reach'], period='week', since='s', until='u')
    media, account, ranged = transport.requests
    assert media.url == f'{BASE}/m1/insights'
    assert media.params == _params(metric='reach,saved')
    assert account.url == f'{BASE}/u1/insights'
    assert account.params == _params(metric='impressions', period='day')
    assert ranged.params == _params(metric='reach', period='week', since='s', until='u')
    with pytest.raises(ValueError, match='media_id and metric must be non-empty'):
        ig.get_media_insights('m1', metric=[])
    with pytest.raises(ValueError, match='ig_user_id and metric must be non-empty'):
        ig.get_account_insights('', metric=['reach'])
