# pyright: strict
"""Characterization tests for the Buffer connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.buffer import BufferToolSet
from maivn_tools.testing import MockTransport, json_response

ENDPOINT = 'https://api.buffer.com'


def _buffer(*bodies: Any) -> tuple[BufferToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return BufferToolSet(api_key='buf-fake', transport=transport), transport


def _data(**fields: Any) -> dict[str, Any]:
    return {'data': fields}


def test_requests_are_graphql_posts_to_the_single_endpoint() -> None:
    buffer, transport = _buffer(_data(account={'id': 'a1'}))
    assert buffer.get_user() == {'account': {'id': 'a1'}}
    request = transport.requests[0]
    assert (request.method, request.url) == ('POST', ENDPOINT)
    assert request.headers['Authorization'] == 'Bearer buf-fake'
    assert 'query Account' in request.json_body['query']
    assert 'variables' not in request.json_body
    assert buffer.client.auth is not None


def test_constructor_validation_and_endpoint_override() -> None:
    with pytest.raises(ValueError, match='api_key is required'):
        BufferToolSet(api_key='')
    transport = MockTransport()
    transport.enqueue(json_response(_data(channels=[])))
    BufferToolSet(
        api_key='k', base_url='https://buffer.test/gql/', transport=transport
    ).list_profiles()
    assert transport.requests[0].url == 'https://buffer.test/gql'


def test_graphql_errors_raise_and_unexpected_envelopes_are_empty() -> None:
    buffer, _ = _buffer(
        {'errors': [{'message': 'Not authorised'}], 'data': None},
        [1, 2],
        {'data': None},
        {'data': 'str'},
    )
    with pytest.raises(
        ValueError, match="Buffer GraphQL error: \\[\\{'message': 'Not authorised'\\}\\]"
    ):
        buffer.get_user()
    assert buffer.get_user() == {}
    assert buffer.get_user() == {}
    assert buffer.get_user() == {}


# MARK: - Reads


def test_profile_queries_pass_ids_as_variables() -> None:
    buffer, transport = _buffer(
        _data(channels=[{'id': 'c1'}]), _data(channel={'id': 'c1'}), _data(post={'id': 'p1'})
    )
    assert buffer.list_profiles() == {'channels': [{'id': 'c1'}]}
    buffer.get_profile('c1')
    buffer.get_update('p1')
    channels, channel, post = transport.requests
    assert 'query Channels' in channels.json_body['query']
    assert 'query Channel(' in channel.json_body['query']
    assert channel.json_body['variables'] == {'id': 'c1'}
    assert 'query Post(' in post.json_body['query']
    assert post.json_body['variables'] == {'id': 'p1'}
    with pytest.raises(ValueError, match='profile_id is required'):
        buffer.get_profile('')
    with pytest.raises(ValueError, match='update_id is required'):
        buffer.get_update('')


def test_hostile_ids_stay_inside_graphql_variables() -> None:
    buffer, transport = _buffer(_data(post=None))
    hostile = 'p1") { id } mutation { deletePost(id: "x'
    buffer.get_update(hostile)
    request = transport.requests[0]
    assert request.json_body['variables'] == {'id': hostile}
    assert hostile not in request.json_body['query']


def _posts(*nodes: Any, has_next: bool = True, end: str | None = 'cur') -> dict[str, Any]:
    return _data(
        posts={
            'edges': [{'node': node, 'cursor': 'c'} for node in nodes],
            'pageInfo': {'hasNextPage': has_next, 'endCursor': end},
        }
    )


def test_list_pending_and_sent_updates() -> None:
    node = {
        'id': 'p1',
        'text': 'hello',
        'status': 'scheduled',
        'scheduledAt': 100,
        'sentAt': 0,
        'service': 'twitter',
        'channelId': 'c1',
        'author': {'name': 'Ann'},
    }
    buffer, transport = _buffer(_posts(node), _posts(node, has_next=False, end=None), _posts())
    pending = buffer.list_pending_updates('c1', first=5, after='cursor-1', include_ids=True)
    sent = buffer.list_sent_updates('c1')
    request = transport.requests[0]
    assert request.json_body['variables'] == {
        'channelId': 'c1',
        'status': 'pending',
        'first': 5,
        'after': 'cursor-1',
    }
    assert pending == {
        'updates': [
            {
                'update_ref': 'update_1',
                'text': 'hello',
                'status': 'scheduled',
                'scheduled_at': 100,
                'sent_at': 0,
                'service': 'twitter',
                'author': 'Ann',
                'update_id': 'p1',
                'profile_id': 'c1',
            }
        ],
        'has_next_page': True,
        'end_cursor': 'cur',
    }
    assert transport.requests[1].json_body['variables'] == {
        'channelId': 'c1',
        'status': 'sent',
        'first': 10,
    }
    assert 'update_id' not in sent['updates'][0]
    assert sent['has_next_page'] is False
    assert sent['end_cursor'] is None
    assert buffer.list_pending_updates('c1', include_metadata=False) == {
        'edges': [],
        'pageInfo': {'hasNextPage': True, 'endCursor': 'cur'},
    }
    with pytest.raises(ValueError, match='profile_id is required'):
        buffer.list_pending_updates('')


def test_update_summaries_tolerate_odd_nodes() -> None:
    buffer, _ = _buffer(
        _data(
            posts={
                'edges': [
                    'junk',
                    {'node': 'junk'},
                    {'node': {'id': 'p2', 'author': 'bad'}},
                    {'node': {'id': 'p3', 'author': {'name': 5}, 'channelId': ''}},
                ],
                'pageInfo': 'bad',
            }
        ),
        _data(posts='bad'),
        _data(posts={'edges': 'bad'}),
    )
    result = buffer.list_pending_updates('c1', include_ids=True)
    assert [u['update_ref'] for u in result['updates']] == ['update_1', 'update_2']
    assert result['updates'][0]['author'] == ''
    assert result['updates'][0]['update_id'] == 'p2'
    assert 'profile_id' not in result['updates'][0]
    assert result['updates'][1]['author'] == ''
    assert result['has_next_page'] is False
    assert buffer.list_sent_updates('c1') == {
        'updates': [],
        'has_next_page': False,
        'end_cursor': None,
    }
    assert buffer.list_sent_updates('c1')['updates'] == []


def test_interactions() -> None:
    buffer, transport = _buffer(_data(post={'interactions': {}}), _data(post=None))
    buffer.get_update_interactions('p1', event='like', first=3, after='c')
    buffer.get_update_interactions('p1')
    assert transport.requests[0].json_body['variables'] == {
        'id': 'p1',
        'event': 'like',
        'first': 3,
        'after': 'c',
    }
    assert transport.requests[1].json_body['variables'] == {
        'id': 'p1',
        'event': 'mention',
        'first': 20,
    }
    with pytest.raises(ValueError, match='update_id is required'):
        buffer.get_update_interactions('')


# MARK: - Writes


def test_create_update_input_flags() -> None:
    buffer, transport = _buffer(_data(createPost={}), _data(createPost={}))
    buffer.create_update(
        profile_ids=['c1', 'c2'],
        text='Launch day',
        media={'photo': 'https://img.example.test/a.png'},
        scheduled_at=1_800_000_000,
        shorten=False,
        now=True,
        top=True,
    )
    buffer.create_update(profile_ids=['c1'], text='Plain')
    full, bare = transport.requests
    assert 'mutation CreatePost' in full.json_body['query']
    assert full.json_body['variables'] == {
        'input': {
            'channelIds': ['c1', 'c2'],
            'text': 'Launch day',
            'shorten': False,
            'media': {'photo': 'https://img.example.test/a.png'},
            'scheduledAt': 1_800_000_000,
            'now': True,
            'top': True,
        }
    }
    assert bare.json_body['variables'] == {
        'input': {'channelIds': ['c1'], 'text': 'Plain', 'shorten': True}
    }
    with pytest.raises(ValueError, match='profile_ids and text are required'):
        buffer.create_update(profile_ids=[], text='x')
    with pytest.raises(ValueError, match='profile_ids and text are required'):
        buffer.create_update(profile_ids=['c1'], text='')


_UPDATE_REFS: list[tuple[Any, str]] = [
    ('p1', 'p1'),
    ({'update_id': 'p2'}, 'p2'),
    ({'id': 'p3'}, 'p3'),
    ({'_id': 'p4'}, 'p4'),
    ({'update_id': '', 'id': 'p5'}, 'p5'),
    ([{'id': 'p6'}, 'other'], 'p6'),
]


@pytest.mark.parametrize(('candidate', 'expected'), _UPDATE_REFS)
def test_update_reference_resolution(candidate: Any, expected: str) -> None:
    buffer, transport = _buffer(_data(sharePostNow={}), _data(deletePost={}))
    buffer.share_update_now(candidate)
    buffer.destroy_update(candidate)
    share, destroy = transport.requests
    assert 'mutation SharePostNow' in share.json_body['query']
    assert share.json_body['variables'] == {'id': expected}
    assert 'mutation DeletePost' in destroy.json_body['query']
    assert destroy.json_body['variables'] == {'id': expected}


_BAD_UPDATE_REFS: list[tuple[Any, str]] = [
    ('', 'update_id must be a non-empty string'),
    ({}, 'could not resolve update_id from input'),
    ({'id': 5}, 'could not resolve update_id from input'),
    ([], 'could not resolve update_id from input'),
    (None, 'could not resolve update_id from input'),
]


@pytest.mark.parametrize(('candidate', 'message'), _BAD_UPDATE_REFS)
def test_update_reference_failures_make_no_request(candidate: Any, message: str) -> None:
    buffer, transport = _buffer()
    with pytest.raises(ValueError, match=message):
        buffer.destroy_update(candidate)
    assert transport.requests == []


def test_update_update_requires_a_change() -> None:
    buffer, transport = _buffer(_data(updatePost={}), _data(updatePost={}))
    buffer.update_update({'id': 'p1'}, text='New text', scheduled_at=1_800_000_000, media={'a': 1})
    buffer.update_update('p1', text='Only text')
    full, minimal = transport.requests
    assert 'mutation UpdatePost' in full.json_body['query']
    assert full.json_body['variables'] == {
        'input': {'id': 'p1', 'text': 'New text', 'scheduledAt': 1_800_000_000, 'media': {'a': 1}}
    }
    assert minimal.json_body['variables'] == {'input': {'id': 'p1', 'text': 'Only text'}}
    with pytest.raises(ValueError, match='at least one of text/scheduled_at/media is required'):
        buffer.update_update('p1')
    assert len(transport.requests) == 2
