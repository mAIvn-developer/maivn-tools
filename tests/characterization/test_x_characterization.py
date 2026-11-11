# pyright: strict
"""Characterization of the X (Twitter) tools: parameters, summaries, id resolution."""

from __future__ import annotations

from typing import Any, cast

import pytest

from maivn_tools.connectors.x import XToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://api.x.com'


def _x() -> tuple[XToolSet, MockTransport]:
    transport = MockTransport()
    return XToolSet(bearer_token='bearer-fake', transport=transport), transport


# MARK: - Construction and users


def test_constructor_requires_a_token_and_normalizes_base_url() -> None:
    with pytest.raises(ValueError, match='bearer_token is required'):
        XToolSet(bearer_token='')
    transport = MockTransport()
    x = XToolSet(
        bearer_token='bearer-fake', base_url='https://x.example.test/', transport=transport
    )
    transport.enqueue(json_response({'data': {}}))
    x.get_me()
    request = transport.requests[0]
    assert request.url == 'https://x.example.test/2/users/me'
    assert request.headers['Authorization'] == 'Bearer bearer-fake'
    assert request.headers['Accept'] == 'application/json'
    assert x.client is x.client


def test_user_lookup_parameters() -> None:
    x, transport = _x()
    for _ in range(6):
        transport.enqueue(json_response({'data': {}}))
    x.get_me()
    x.get_me(user_fields=['public_metrics', 'description'])
    x.get_user(user_id='42', user_fields=['name'])
    x.get_user(username='jack')
    x.get_user(username='jack', user_fields=['name', 'username'])
    x.get_user_by_ids(['1', '2'])
    plain, fields, by_id, by_name, by_name_fields, batch = transport.requests
    assert plain.params == {}
    assert fields.params == {'user.fields': 'public_metrics,description'}
    assert by_id.url == f'{BASE}/2/users/42'
    assert by_id.params == {'user.fields': 'name'}
    assert by_name.url == f'{BASE}/2/users/by/username/jack'
    assert by_name.params == {}
    assert by_name_fields.params == {'user.fields': 'name,username'}
    assert batch.url == f'{BASE}/2/users'
    assert batch.params == {'ids': '1,2'}


def test_user_lookup_validation() -> None:
    x, transport = _x()
    with pytest.raises(ValueError, match='provide user_id or username'):
        x.get_user()
    with pytest.raises(ValueError, match='ids must be non-empty'):
        x.get_user_by_ids([])
    with pytest.raises(ValueError, match='ids must be non-empty'):
        x.get_tweets([])
    assert transport.requests == []


# MARK: - Tweets


def test_get_tweet_and_get_tweets() -> None:
    x, transport = _x()
    for _ in range(3):
        transport.enqueue(json_response({'data': {}}))
    x.get_tweet('123')
    x.get_tweet('123', tweet_fields=['created_at', 'lang'], expansions=['author_id'])
    x.get_tweets(['1', '2', '3'])
    plain, full, batch = transport.requests
    assert plain.url == f'{BASE}/2/tweets/123'
    assert plain.params == {}
    assert full.params == {'tweet.fields': 'created_at,lang', 'expansions': 'author_id'}
    assert batch.params == {'ids': '1,2,3'}
    with pytest.raises(ValueError, match='tweet_id must be a non-empty string'):
        x.get_tweet('')


def test_search_validation_and_parameters() -> None:
    x, transport = _x()
    for _ in range(3):
        transport.enqueue(json_response({'data': []}))
    with pytest.raises(ValueError, match='query must be a non-empty string'):
        x.search_recent_tweets('')
    for bad in (9, 101):
        with pytest.raises(ValueError, match='max_results must be between 10 and 100'):
            x.search_recent_tweets('maivn', max_results=bad)
    x.search_recent_tweets('maivn')
    x.search_recent_tweets(
        'maivn',
        max_results=100,
        next_token='tok',
        start_time='2026-05-01T00:00:00Z',
        end_time='2026-05-02T00:00:00Z',
        tweet_fields=['lang', 'created_at'],
        expansions=['author_id', 'attachments.media_keys'],
    )
    x.search_recent_tweets('maivn', max_results=10, include_metadata=False)
    default, full, raw = transport.requests
    assert default.url == f'{BASE}/2/tweets/search/recent'
    assert default.params == {
        'query': 'maivn',
        'max_results': 10,
        'tweet.fields': 'created_at,public_metrics,author_id',
        'expansions': 'author_id',
    }
    assert full.params == {
        'query': 'maivn',
        'max_results': 100,
        'next_token': 'tok',
        'start_time': '2026-05-01T00:00:00Z',
        'end_time': '2026-05-02T00:00:00Z',
        'tweet.fields': 'lang,created_at,public_metrics,author_id',
        'expansions': 'author_id,attachments.media_keys',
    }
    assert raw.params == {'query': 'maivn', 'max_results': 10}


def test_search_summaries_resolve_authors_and_skip_junk() -> None:
    x, transport = _x()
    transport.enqueue(
        json_response(
            {
                'data': [
                    {
                        'id': '111',
                        'author_id': 'u1',
                        'text': 'hello',
                        'created_at': '2026-05-01T00:00:00Z',
                        'public_metrics': {
                            'like_count': 3,
                            'retweet_count': 2,
                            'reply_count': 1,
                        },
                    },
                    'junk',
                    {'id': '222', 'author_id': 'unknown-user', 'text': 'anon'},
                    {'id': '333'},
                ],
                'includes': {
                    'users': [
                        {'id': 'u1', 'username': 'alice'},
                        'junk',
                        {'id': 5, 'username': 'bad-id'},
                        {'id': 'u2', 'username': None},
                    ]
                },
                'meta': {'next_token': 'next', 'result_count': 3},
            }
        )
    )
    result = x.search_recent_tweets('maivn', include_ids=True)
    first, anon, bare = result['tweets']
    assert first == {
        'tweet_ref': 'tweet_1',
        'author': 'alice',
        'text': 'hello',
        'posted_at': '2026-05-01T00:00:00Z',
        'like_count': 3,
        'repost_count': 2,
        'reply_count': 1,
        'url': 'https://x.com/alice/status/111',
        'tweet_id': '111',
        'author_id': 'u1',
    }
    assert anon['author'] == ''
    assert anon['url'] == 'https://x.com/i/status/222'
    assert anon['tweet_ref'] == 'tweet_3'
    assert 'author_id' in anon
    assert 'author_id' not in bare
    assert result['next_token'] == 'next'
    assert result['result_count'] == 3


def test_search_without_meta_counts_summaries() -> None:
    x, transport = _x()
    transport.enqueue(json_response({'data': [{'id': '1'}, {'id': '2'}], 'meta': 'oops'}))
    result = x.search_recent_tweets('maivn')
    assert result['result_count'] == 2
    assert result['next_token'] is None


def test_user_tweets_parameters_and_summaries() -> None:
    x, transport = _x()
    for _ in range(4):
        transport.enqueue(json_response({'data': [{'id': '9', 'text': 't'}, 'junk']}))
    with pytest.raises(ValueError, match='user_id must be a non-empty string'):
        x.get_user_tweets('')
    default = x.get_user_tweets('u1')
    x.get_user_tweets(
        'u1',
        max_results=5,
        pagination_token='pt',
        exclude=['retweets', 'replies'],
        tweet_fields=['lang'],
    )
    raw = x.get_user_tweets('u1', include_metadata=False)
    raw_fields = x.get_user_tweets('u1', include_metadata=False, tweet_fields=['lang'])
    plain, full, raw_request, raw_fields_request = transport.requests
    assert plain.url == f'{BASE}/2/users/u1/tweets'
    assert plain.params == {'max_results': 10, 'tweet.fields': 'created_at,public_metrics'}
    assert full.params == {
        'max_results': 5,
        'pagination_token': 'pt',
        'exclude': 'retweets,replies',
        'tweet.fields': 'lang,created_at,public_metrics',
    }
    assert raw_request.params == {'max_results': 10}
    assert raw_fields_request.params == {'max_results': 10, 'tweet.fields': 'lang'}
    assert raw == {'data': [{'id': '9', 'text': 't'}, 'junk']}
    assert raw_fields == raw
    assert default['tweets'][0]['url'] == 'https://x.com/i/status/9'
    assert len(default['tweets']) == 1


def test_user_mentions_parameters_and_summaries() -> None:
    x, transport = _x()
    transport.enqueue(
        json_response(
            {
                'data': [{'id': '7', 'author_id': 'u9', 'text': 'hey'}, 'junk'],
                'includes': {'users': [{'id': 'u9', 'username': 'bob'}]},
                'meta': {'next_token': 'nt', 'result_count': 1},
            }
        )
    )
    transport.enqueue(json_response({'data': []}))
    transport.enqueue(json_response({'data': []}))
    result = x.get_user_mentions('u1', pagination_token='pt', max_results=7, include_ids=True)
    x.get_user_mentions('u1')
    raw = x.get_user_mentions('u1', include_metadata=False)
    first, plain, raw_request = transport.requests
    assert first.url == f'{BASE}/2/users/u1/mentions'
    assert first.params == {
        'max_results': 7,
        'pagination_token': 'pt',
        'tweet.fields': 'created_at,public_metrics,author_id',
        'expansions': 'author_id',
    }
    assert 'pagination_token' not in plain.params
    assert raw_request.params == {'max_results': 10}
    assert raw == {'data': []}
    assert result['tweets'][0]['author'] == 'bob'
    assert result['tweets'][0]['tweet_id'] == '7'
    assert result['next_token'] == 'nt'
    with pytest.raises(ValueError, match='user_id must be a non-empty string'):
        x.get_user_mentions('')


# MARK: - Writes


def test_post_tweet_bodies() -> None:
    x, transport = _x()
    for _ in range(3):
        transport.enqueue(json_response({'data': {'id': '1'}}))
    x.post_tweet('hello')
    x.post_tweet(
        'full',
        reply_to_tweet_id='5',
        quote_tweet_id='6',
        media_ids=['m1'],
        reply_settings='following',
        poll={'options': [{'label': 'a'}, {'label': 'b'}], 'duration_minutes': 60},
    )
    x.post_tweet('', media_ids=['m1'])
    plain, full, media_only = transport.requests
    assert (plain.method, plain.url) == ('POST', f'{BASE}/2/tweets')
    assert plain.json_body == {'text': 'hello'}
    assert full.json_body == {
        'text': 'full',
        'reply': {'in_reply_to_tweet_id': '5'},
        'quote_tweet_id': '6',
        'media': {'media_ids': ['m1']},
        'reply_settings': 'following',
        'poll': {'options': [{'label': 'a'}, {'label': 'b'}], 'duration_minutes': 60},
    }
    assert media_only.json_body['media'] == {'media_ids': ['m1']}
    with pytest.raises(ValueError, match='text or media_ids must be provided'):
        x.post_tweet('')


def test_tweet_id_resolution_shapes() -> None:
    x, transport = _x()
    for _ in range(6):
        transport.enqueue(json_response({'data': {'deleted': True}}))
    x.delete_tweet('1')
    x.delete_tweet({'tweet_id': '2', 'id': 'ignored'})
    x.delete_tweet({'id': '3'})
    x.delete_tweet({'tweets': [{'id': '4'}]})
    x.delete_tweet(cast('Any', [{'tweet_id': '5'}]))
    x.delete_tweet(cast('Any', ['6']))
    assert [r.url.rsplit('/', 1)[1] for r in transport.requests] == ['1', '2', '3', '4', '5', '6']
    assert all(r.method == 'DELETE' for r in transport.requests)


_BAD_TWEETS: list[Any] = [
    '',
    {},
    {'id': ''},
    {'tweets': []},
    {'tweets': ['junk']},
    {'tweets': [{}]},
    [],
    7,
]


@pytest.mark.parametrize('candidate', _BAD_TWEETS)
def test_tweet_id_resolution_failures(candidate: Any) -> None:
    x, transport = _x()
    with pytest.raises(ValueError, match=r'tweet_id must be a non-empty string|could not resolve'):
        x.delete_tweet(candidate)
    assert transport.requests == []


def test_like_retweet_follow_endpoints() -> None:
    x, transport = _x()
    for _ in range(6):
        transport.enqueue(json_response({'data': {}}))
    x.like_tweet(user_id='u1', tweet={'id': '10'})
    x.unlike_tweet(user_id='u1', tweet='10')
    x.retweet(user_id='u1', tweet='11')
    x.unretweet(user_id='u1', tweet='11')
    x.follow_user(user_id='u1', target_user_id='u2')
    x.unfollow_user(user_id='u1', target_user_id='u2')
    like, unlike, rt, unrt, follow, unfollow = transport.requests
    assert (like.method, like.url, like.json_body) == (
        'POST',
        f'{BASE}/2/users/u1/likes',
        {'tweet_id': '10'},
    )
    assert (unlike.method, unlike.url) == ('DELETE', f'{BASE}/2/users/u1/likes/10')
    assert (rt.method, rt.url, rt.json_body) == (
        'POST',
        f'{BASE}/2/users/u1/retweets',
        {'tweet_id': '11'},
    )
    assert (unrt.method, unrt.url) == ('DELETE', f'{BASE}/2/users/u1/retweets/11')
    assert (follow.url, follow.json_body) == (
        f'{BASE}/2/users/u1/following',
        {'target_user_id': 'u2'},
    )
    assert (unfollow.method, unfollow.url) == ('DELETE', f'{BASE}/2/users/u1/following/u2')


def test_engagement_tools_require_ids() -> None:
    x, transport = _x()
    with pytest.raises(ValueError, match='user_id must be non-empty'):
        x.like_tweet(user_id='', tweet='1')
    with pytest.raises(ValueError, match='user_id must be non-empty'):
        x.unlike_tweet(user_id='', tweet='1')
    with pytest.raises(ValueError, match='user_id must be non-empty'):
        x.retweet(user_id='', tweet='1')
    with pytest.raises(ValueError, match='user_id must be non-empty'):
        x.unretweet(user_id='', tweet='1')
    with pytest.raises(ValueError, match='user_id and target_user_id must be non-empty'):
        x.follow_user(user_id='u1', target_user_id='')
    with pytest.raises(ValueError, match='user_id and target_user_id must be non-empty'):
        x.unfollow_user(user_id='', target_user_id='u2')
    assert transport.requests == []


# MARK: - Followers, lists, DMs


def test_followers_and_following_summaries() -> None:
    x, transport = _x()
    body: dict[str, Any] = {
        'data': [
            {
                'id': 'u2',
                'username': 'alice',
                'name': 'Alice',
                'public_metrics': {'followers_count': 10, 'following_count': 4},
            },
            'junk',
            {'id': 'u3'},
        ],
        'meta': {'next_token': 'nt', 'result_count': 2},
    }
    for _ in range(6):
        transport.enqueue(json_response(body))
    followers = x.get_followers('u1', max_results=50, pagination_token='pt', include_ids=True)
    following = x.get_following('u1', max_results=50, pagination_token='pt', include_ids=True)
    x.get_followers('u1')
    x.get_following('u1')
    raw_followers = x.get_followers('u1', include_metadata=False)
    raw_following = x.get_following('u1', include_metadata=False)
    requests = transport.requests
    assert requests[0].url == f'{BASE}/2/users/u1/followers'
    assert requests[0].params == {
        'max_results': 50,
        'pagination_token': 'pt',
        'user.fields': 'username,name,public_metrics',
    }
    assert requests[1].url == f'{BASE}/2/users/u1/following'
    assert requests[1].params == requests[0].params
    assert 'pagination_token' not in requests[2].params
    assert requests[4].params == {'max_results': 25}
    assert requests[5].params == {'max_results': 25}
    for result in (followers, following):
        first, bare = result['users']
        assert first == {
            'user_ref': 'user_1',
            'handle': 'alice',
            'name': 'Alice',
            'follower_count': 10,
            'following_count': 4,
            'url': 'https://x.com/alice',
            'user_id': 'u2',
        }
        assert bare['user_ref'] == 'user_3'
        assert bare['url'] == ''
        assert result['next_token'] == 'nt'
        assert result['result_count'] == 2
    assert raw_followers == body
    assert raw_following == body


def test_followers_without_meta_count_their_summaries() -> None:
    x, transport = _x()
    transport.enqueue(json_response({'data': [{'id': 'u2'}], 'meta': []}))
    transport.enqueue(json_response({'data': [{'id': 'u2'}]}))
    assert x.get_followers('u1')['result_count'] == 1
    assert x.get_following('u1')['next_token'] is None
    with pytest.raises(ValueError, match='user_id must be a non-empty string'):
        x.get_followers('')
    with pytest.raises(ValueError, match='user_id must be a non-empty string'):
        x.get_following('')


def test_lists_and_direct_messages() -> None:
    x, transport = _x()
    for _ in range(6):
        transport.enqueue(json_response({'data': {}}))
    x.list_owned_lists('u1')
    x.create_list(name='Friends')
    x.create_list(name='Close', description='Inner circle', private=True)
    x.delete_list('l1')
    x.send_dm(participant_id='u2', text='hi')
    owned, plain, private, deleted, dm = transport.requests[:5]
    assert owned.url == f'{BASE}/2/users/u1/owned_lists'
    assert plain.json_body == {'name': 'Friends', 'private': False}
    assert private.json_body == {'name': 'Close', 'private': True, 'description': 'Inner circle'}
    assert (deleted.method, deleted.url) == ('DELETE', f'{BASE}/2/lists/l1')
    assert dm.url == f'{BASE}/2/dm_conversations/with/u2/messages'
    assert dm.json_body == {'text': 'hi'}
    for call, message in (
        (lambda: x.list_owned_lists(''), 'user_id must be a non-empty string'),
        (lambda: x.create_list(name=''), 'name must be a non-empty string'),
        (lambda: x.delete_list(''), 'list_id must be a non-empty string'),
        (lambda: x.send_dm(participant_id='', text='hi'), 'participant_id and text'),
        (lambda: x.send_dm(participant_id='u2', text=''), 'participant_id and text'),
    ):
        with pytest.raises(ValueError, match=message):
            call()
