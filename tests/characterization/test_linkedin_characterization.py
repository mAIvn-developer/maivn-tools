# pyright: strict
"""Characterization tests for the LinkedIn connector."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.linkedin import LinkedInToolSet
from maivn_tools.testing import MockTransport, json_response

_BASE = 'https://linkedin.example.test'
_POST_URN = 'urn:li:share:123'
_POST_URN_ENC = 'urn%3Ali%3Ashare%3A123'
_AUTHOR = 'urn:li:person:abc'


def _li(*bodies: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return LinkedInToolSet(
        access_token='li-secret', base_url=_BASE + '/', transport=transport
    ), transport


def _vals(*values: Any) -> list[Any]:
    return list(values)


def test_constructor_and_headers() -> None:
    with pytest.raises(ValueError, match='access_token is required'):
        LinkedInToolSet(access_token='')
    tool, transport = _li({'sub': 'x'})
    tool.get_userinfo()
    request = transport.requests[0]
    assert request.url == f'{_BASE}/v2/userinfo'
    assert request.headers['Authorization'] == 'Bearer li-secret'
    assert request.headers['LinkedIn-Version'] == '202605'
    assert request.headers['X-Restli-Protocol-Version'] == '2.0.0'
    assert tool.client is tool.client
    custom = MockTransport()
    custom.enqueue(json_response({}))
    LinkedInToolSet(access_token='t', linkedin_version='202401', transport=custom).get_userinfo()
    assert custom.requests[0].headers['LinkedIn-Version'] == '202401'
    assert custom.requests[0].url == 'https://api.linkedin.com/v2/userinfo'


def test_get_me_projection() -> None:
    tool, transport = _li({}, {})
    tool.get_me()
    tool.get_me(projection='(id,localizedFirstName)')
    assert transport.requests[0].url == f'{_BASE}/v2/me'
    assert transport.requests[0].params == {}
    assert transport.requests[1].params == {'projection': '(id,localizedFirstName)'}


def test_create_post_bodies() -> None:
    tool, transport = _li({'id': 'p1'}, {'id': 'p2'}, {'id': 'p3'})
    tool.create_post(author_urn=_AUTHOR, commentary='hello')
    tool.create_post(
        author_urn=_AUTHOR,
        commentary='one image',
        visibility='CONNECTIONS',
        media=[{'id': 'urn:li:image:1'}],
        feed_distribution='NONE',
        lifecycle_state='DRAFT',
    )
    tool.create_post(
        author_urn=_AUTHOR,
        commentary='two images',
        visibility='LOGGED_IN',
        media=[{'id': 'urn:li:image:1'}, {'id': 'urn:li:image:2'}],
    )
    first, second, third = transport.requests
    assert (first.method, first.url) == ('POST', f'{_BASE}/rest/posts')
    assert first.json_body == {
        'author': _AUTHOR,
        'commentary': 'hello',
        'visibility': 'PUBLIC',
        'distribution': {
            'feedDistribution': 'MAIN_FEED',
            'targetEntities': [],
            'thirdPartyDistributionChannels': [],
        },
        'lifecycleState': 'PUBLISHED',
        'isReshareDisabledByAuthor': False,
    }
    assert second.json_body['visibility'] == 'CONNECTIONS'
    assert second.json_body['distribution']['feedDistribution'] == 'NONE'
    assert second.json_body['lifecycleState'] == 'DRAFT'
    assert second.json_body['content'] == {'media': {'id': 'urn:li:image:1'}}
    assert third.json_body['content'] == {
        'multiImage': {'images': [{'id': 'urn:li:image:1'}, {'id': 'urn:li:image:2'}]}
    }


def test_create_post_validation() -> None:
    tool, transport = _li()
    with pytest.raises(ValueError, match='author_urn and commentary must be non-empty'):
        tool.create_post(author_urn='', commentary='x')
    with pytest.raises(ValueError, match='author_urn and commentary must be non-empty'):
        tool.create_post(author_urn=_AUTHOR, commentary='')
    with pytest.raises(ValueError, match='visibility must be PUBLIC/CONNECTIONS/LOGGED_IN'):
        tool.create_post(author_urn=_AUTHOR, commentary='x', visibility='PRIVATE')
    assert transport.requests == []


def test_post_urns_are_percent_encoded_in_paths() -> None:
    tool, transport = _li({}, {}, {}, {}, {})
    tool.get_post(_POST_URN)
    assert tool.delete_post(_POST_URN) == {'urn': _POST_URN, 'deleted': True, 'status': 200}
    tool.delete_post({'urn': _POST_URN, 'id': 'ignored'})
    tool.create_comment(post_urn=_POST_URN, actor_urn=_AUTHOR, message='nice')
    tool.list_comments(_POST_URN, count=5)
    got = [(r.method, r.url.removeprefix(_BASE), r.params, r.json_body) for r in transport.requests]
    assert got == [
        ('GET', f'/rest/posts/{_POST_URN_ENC}', {}, None),
        ('DELETE', f'/rest/posts/{_POST_URN_ENC}', {}, None),
        ('DELETE', f'/rest/posts/{_POST_URN_ENC}', {}, None),
        (
            'POST',
            f'/rest/socialActions/{_POST_URN_ENC}/comments',
            {},
            {'actor': _AUTHOR, 'object': _POST_URN, 'message': {'text': 'nice'}},
        ),
        ('GET', f'/rest/socialActions/{_POST_URN_ENC}/comments', {'count': 5}, None),
    ]


def test_hostile_urn_cannot_change_the_path() -> None:
    tool, transport = _li({})
    tool.get_post('urn:li:share:1/../../organizations/9?x=1')
    path = transport.requests[0].url.removeprefix(_BASE)
    assert path.startswith('/rest/posts/')
    assert '/' not in path.removeprefix('/rest/posts/')
    assert '?' not in path


def test_post_urn_resolution() -> None:
    tool, transport = _li(*[{}] * 4)
    tool.delete_post({'post_urn': 'u1', 'urn': 'ignored'})
    tool.delete_post({'urn': 'u2'})
    tool.delete_post({'id': 'u3'})
    tool.delete_post(['u4', 'ignored'])
    assert [r.url.rsplit('/', 1)[1] for r in transport.requests] == ['u1', 'u2', 'u3', 'u4']
    for bad in _vals('', {}, {'urn': ''}, [], [{}], None, 5):
        with pytest.raises(ValueError):
            tool.delete_post(bad)
    assert len(transport.requests) == 4


def test_list_posts_for_author() -> None:
    post = {
        'id': 'urn:li:share:1',
        'author': _AUTHOR,
        'commentary': 'hello',
        'publishedAt': 'pub',
        'createdAt': 'cre',
        'visibility': 'PUBLIC',
        'lifecycleState': 'PUBLISHED',
    }
    tool, transport = _li(
        {'elements': [post, 'junk', {'urn': 'u', 'createdAt': 'c'}], 'paging': {'count': 3}},
        {'elements': [post]},
        {'raw': True},
        {},
    )
    result = tool.list_posts_for_author(author_urn=_AUTHOR, count=5, start=10, include_ids=True)
    request = transport.requests[0]
    assert request.url == f'{_BASE}/rest/posts'
    assert request.params == {'q': 'author', 'author': _AUTHOR, 'count': 5, 'start': 10}
    assert request.headers['X-RestLi-Method'] == 'FINDER'
    assert result['paging'] == {'count': 3}
    assert result['posts'][0] == {
        'post_ref': 'post_1',
        'author': _AUTHOR,
        'commentary': 'hello',
        'posted_at': 'pub',
        'visibility': 'PUBLIC',
        'lifecycle_state': 'PUBLISHED',
        'post_urn': 'urn:li:share:1',
    }
    assert result['posts'][1]['post_urn'] == 'u'
    assert result['posts'][1]['posted_at'] == 'c'
    plain = tool.list_posts_for_author(author_urn=_AUTHOR)
    assert transport.requests[1].params['count'] == 10
    assert 'post_urn' not in plain['posts'][0]
    assert tool.list_posts_for_author(author_urn=_AUTHOR, include_metadata=False) == {'raw': True}
    assert tool.list_posts_for_author(author_urn=_AUTHOR) == {'posts': [], 'paging': None}
    with pytest.raises(ValueError, match='author_urn must be a non-empty string'):
        tool.list_posts_for_author(author_urn='')


def test_list_comments_summary_and_raw() -> None:
    comment = {'id': 'c1', 'actor': _AUTHOR, 'message': {'text': 'nice'}, 'createdAt': 't'}
    tool, transport = _li(
        {'elements': [comment, 'junk', {'message': 'odd'}], 'paging': {'total': 2}},
        {'elements': [comment]},
        {'raw': 1},
        {},
    )
    result = tool.list_comments(_POST_URN, include_ids=True)
    assert transport.requests[0].params == {'count': 25}
    assert result['paging'] == {'total': 2}
    assert result['comments'][0] == {
        'comment_ref': 'comment_1',
        'actor': _AUTHOR,
        'text': 'nice',
        'posted_at': 't',
        'comment_id': 'c1',
    }
    assert result['comments'][1]['text'] == ''
    assert 'comment_id' not in tool.list_comments(_POST_URN)['comments'][0]
    assert tool.list_comments(_POST_URN, include_metadata=False) == {'raw': 1}
    assert tool.list_comments(_POST_URN) == {'comments': [], 'paging': None}


def test_organization_reads_and_validation() -> None:
    tool, transport = _li({}, {})
    tool.get_organization('12345')
    tool.list_organization_acls()
    assert transport.requests[0].url == f'{_BASE}/rest/organizations/12345'
    assert transport.requests[1].url == f'{_BASE}/rest/organizationAcls'
    assert transport.requests[1].params == {'q': 'roleAssignee'}
    calls = [
        (lambda: tool.get_post(''), 'post_urn must be a non-empty string'),
        (
            lambda: tool.create_comment(post_urn='', actor_urn='a', message='m'),
            'post_urn, actor_urn, and message',
        ),
        (
            lambda: tool.create_comment(post_urn='p', actor_urn='', message='m'),
            'post_urn, actor_urn, and message',
        ),
        (
            lambda: tool.create_comment(post_urn='p', actor_urn='a', message=''),
            'post_urn, actor_urn, and message',
        ),
        (lambda: tool.list_comments(''), 'post_urn must be a non-empty string'),
        (lambda: tool.get_organization(''), 'organization_id must be a non-empty string'),
    ]
    for call, match in calls:
        with pytest.raises(ValueError, match=match):
            call()
    assert len(transport.requests) == 2
