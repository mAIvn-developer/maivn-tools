# pyright: strict
"""Characterization of the Threads tools: query-string token, field merging, summaries."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.threads import ThreadsToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://graph.threads.net/v1.0'


def _th() -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return ThreadsToolSet(access_token='th-fake', transport=transport), transport


def _params(**extra: Any) -> dict[str, Any]:
    return {'access_token': 'th-fake', **extra}


# MARK: - Construction


def test_constructor_token_query_and_versioned_base() -> None:
    with pytest.raises(ValueError, match='access_token is required'):
        ThreadsToolSet(access_token='')
    th, transport = _th()
    transport.enqueue(json_response({'id': '1'}))
    th.get_me()
    assert transport.requests[0].url == f'{BASE}/me'
    assert transport.requests[0].params == _params()
    pinned_transport = MockTransport()
    pinned_transport.enqueue(json_response({}))
    pinned = ThreadsToolSet(
        access_token='t',
        graph_version='v2.0',
        base_url='https://th.example.test/',
        transport=pinned_transport,
    )
    pinned.get_me()
    assert pinned_transport.requests[0].url == 'https://th.example.test/v2.0/me'
    assert th.client is th.client


# MARK: - Reads


def test_profile_and_thread_field_selection() -> None:
    th, transport = _th()
    for _ in range(4):
        transport.enqueue(json_response({}))
    th.get_me(fields=['id', 'username'])
    th.get_thread('m1')
    th.get_thread('m1', fields=['text'])
    th.get_container_status('c1')
    assert transport.requests[0].params == _params(fields='id,username')
    assert transport.requests[1].url == f'{BASE}/m1'
    assert transport.requests[1].params == _params()
    assert transport.requests[2].params == _params(fields='text')
    assert transport.requests[3].params == _params(fields='status,error_message')
    with pytest.raises(ValueError, match='media_id is required'):
        th.get_thread('')
    with pytest.raises(ValueError, match='container_id is required'):
        th.get_container_status('')


def test_list_threads_parameters_and_summary() -> None:
    th, transport = _th()
    body: dict[str, Any] = {
        'data': [
            {
                'id': 'p1',
                'username': 'ann',
                'text': 'hello',
                'timestamp': 't',
                'media_type': 'TEXT',
                'permalink': 'https://threads.net/p1',
            },
            'junk',
            {},
        ],
        'paging': {'cursors': {'after': 'x'}},
    }
    for _ in range(4):
        transport.enqueue(json_response(body))
    result = th.list_threads(
        'u1', fields=['like_count'], limit=5, after='a', since='s', until='u', include_ids=True
    )
    plain = th.list_threads('u1')
    raw = th.list_threads('u1', include_metadata=False)
    raw_fields = th.list_threads('u1', include_metadata=False, fields=['id'])
    first, second, third, fourth = transport.requests
    assert first.url == f'{BASE}/u1/threads'
    assert first.params == _params(
        limit=5,
        fields='like_count,id,text,media_type,permalink,timestamp,username',
        after='a',
        since='s',
        until='u',
    )
    assert second.params == _params(
        limit=10, fields='id,text,media_type,permalink,timestamp,username'
    )
    assert third.params == _params(limit=10)
    assert fourth.params == _params(limit=10, fields='id')
    assert raw == body
    assert raw_fields == body
    assert result['posts'][0] == {
        'post_ref': 'post_1',
        'author': 'ann',
        'text': 'hello',
        'posted_at': 't',
        'media_type': 'TEXT',
        'permalink': 'https://threads.net/p1',
        'post_id': 'p1',
    }
    assert result['posts'][1]['post_ref'] == 'post_3'
    assert result['paging'] == {'cursors': {'after': 'x'}}
    assert 'post_id' not in plain['posts'][0]
    with pytest.raises(ValueError, match='user_id is required'):
        th.list_threads('')


def test_list_replies_parameters_and_summary() -> None:
    th, transport = _th()
    body: dict[str, Any] = {
        'data': [
            {'id': 'r1', 'username': 'bob', 'text': 'nice', 'timestamp': 't', 'permalink': 'p'},
            'junk',
            {},
        ],
        'paging': {},
    }
    for _ in range(4):
        transport.enqueue(json_response(body))
    result = th.list_replies('m1', fields=['like_count'], reverse=True, include_ids=True)
    plain = th.list_replies('m1')
    raw = th.list_replies('m1', include_metadata=False)
    raw_fields = th.list_replies('m1', include_metadata=False, fields=['id'])
    first, second, third, fourth = transport.requests
    assert first.url == f'{BASE}/m1/replies'
    assert first.params == _params(
        reverse='true', fields='like_count,id,text,username,timestamp,permalink'
    )
    assert second.params == _params(reverse='false', fields='id,text,username,timestamp,permalink')
    assert third.params == _params(reverse='false')
    assert fourth.params == _params(reverse='false', fields='id')
    assert raw == body
    assert raw_fields == body
    assert result['replies'][0] == {
        'reply_ref': 'reply_1',
        'author': 'bob',
        'text': 'nice',
        'posted_at': 't',
        'permalink': 'p',
        'reply_id': 'r1',
    }
    assert result['replies'][1]['reply_ref'] == 'reply_3'
    assert 'reply_id' not in plain['replies'][0]
    with pytest.raises(ValueError, match='media_id is required'):
        th.list_replies('')


# MARK: - Writes and insights


def test_media_container_validation_and_bodies() -> None:
    th, transport = _th()
    for _ in range(4):
        transport.enqueue(json_response({'id': 'c1'}))
    th.create_media_container('u1', media_type='TEXT', text='hi', reply_to_id='r0')
    th.create_media_container('u1', media_type='IMAGE', image_url='https://example.test/a.png')
    th.create_media_container('u1', media_type='VIDEO', video_url='https://example.test/a.mp4')
    th.create_media_container('u1', media_type='CAROUSEL', children=['c1', 'c2'])
    text, image, video, carousel = transport.requests
    assert text.url == f'{BASE}/u1/threads'
    assert text.params == _params(media_type='TEXT', text='hi', reply_to_id='r0')
    assert image.params == _params(media_type='IMAGE', image_url='https://example.test/a.png')
    assert video.params == _params(media_type='VIDEO', video_url='https://example.test/a.mp4')
    assert carousel.params == _params(media_type='CAROUSEL', children='c1,c2')
    with pytest.raises(ValueError, match='user_id is required'):
        th.create_media_container('', media_type='TEXT')
    with pytest.raises(ValueError, match='media_type must be TEXT/IMAGE/VIDEO/CAROUSEL'):
        th.create_media_container('u1', media_type='GIF')
    with pytest.raises(ValueError, match='image_url is required for IMAGE media'):
        th.create_media_container('u1', media_type='IMAGE')
    with pytest.raises(ValueError, match='video_url is required for VIDEO media'):
        th.create_media_container('u1', media_type='VIDEO')
    with pytest.raises(ValueError, match='children is required for CAROUSEL media'):
        th.create_media_container('u1', media_type='CAROUSEL')
    assert len(transport.requests) == 4


def test_publish_hide_and_insights() -> None:
    th, transport = _th()
    for _ in range(5):
        transport.enqueue(json_response({}))
    th.publish_media(user_id='u1', creation_id='c1')
    th.hide_reply('r1')
    th.hide_reply('r1', hide=False)
    th.get_media_insights('m1', metric=['views', 'likes'])
    th.get_user_insights('u1', metric=['views'], since='s', until='u')
    publish, hide, unhide, media, user = transport.requests
    assert (publish.method, publish.url) == ('POST', f'{BASE}/u1/threads_publish')
    assert publish.params == _params(creation_id='c1')
    assert hide.url == f'{BASE}/r1/manage_reply'
    assert hide.params == _params(hide='true')
    assert unhide.params == _params(hide='false')
    assert media.url == f'{BASE}/m1/insights'
    assert media.params == _params(metric='views,likes')
    assert user.url == f'{BASE}/u1/threads_insights'
    assert user.params == _params(metric='views', since='s', until='u')
    transport.enqueue(json_response({}))
    th.get_user_insights('u1', metric=['views'])
    assert transport.requests[-1].params == _params(metric='views')
    with pytest.raises(ValueError, match='user_id and creation_id are required'):
        th.publish_media(user_id='u1', creation_id='')
    with pytest.raises(ValueError, match='reply_id is required'):
        th.hide_reply('')
    with pytest.raises(ValueError, match='media_id and metric are required'):
        th.get_media_insights('m1', metric=[])
    with pytest.raises(ValueError, match='user_id and metric are required'):
        th.get_user_insights('u1', metric=[])
