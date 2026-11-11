# pyright: strict
"""Characterization tests for the YouTube connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.youtube import YouTubeToolSet
from maivn_tools.runtime.http import HttpResponse
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://www.googleapis.com/youtube/v3'


def _yt(*bodies: Any) -> tuple[YouTubeToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return YouTubeToolSet(token='yt-token', transport=transport), transport


def test_bearer_token_auth() -> None:
    yt, transport = _yt({'items': []})
    yt.list_channels(mine=True)
    assert transport.requests[0].headers['Authorization'] == 'Bearer yt-token'
    assert yt.client.auth is not None


# MARK: - Channels, videos, search


def test_list_channels_params() -> None:
    yt, transport = _yt({'items': []}, {'items': []})
    yt.list_channels(mine=True, id=['c1', 'c2'], for_handle='@h', for_username='u', part=['id'])
    yt.list_channels(mine=False)
    full, bare = transport.requests
    assert full.url == f'{BASE}/channels'
    assert full.params == {
        'part': 'id',
        'mine': 'true',
        'id': 'c1,c2',
        'forHandle': '@h',
        'forUsername': 'u',
    }
    assert bare.params == {'part': 'snippet,statistics', 'mine': 'false'}


def test_list_videos_summaries() -> None:
    yt, transport = _yt(
        {
            'items': [
                {
                    'id': 'v1',
                    'snippet': {
                        'title': 'T',
                        'channelTitle': 'Chan',
                        'publishedAt': 'p',
                        'description': 'd',
                        'channelId': 'UC1',
                    },
                    'statistics': {'viewCount': '1200', 'likeCount': '30', 'commentCount': '4'},
                    'contentDetails': {'duration': 'PT1M'},
                },
                'junk',
                {'id': {'playlistId': 'PL1'}, 'snippet': {}},
                {'id': {'videoId': 'v4'}, 'snippet': {'channelId': ''}},
                {},
            ],
            'nextPageToken': 'np',
            'pageInfo': {'totalResults': 5},
        }
    )
    result = yt.list_videos(id=['v1', 'v2'], part=['snippet'], include_ids=True)
    request = transport.requests[0]
    assert request.url == f'{BASE}/videos'
    assert request.params == {'id': 'v1,v2', 'part': 'snippet'}
    assert result['next_page_token'] == 'np'
    assert result['page_info'] == {'totalResults': 5}
    first, playlist, video4, empty = result['videos']
    assert first == {
        'video_ref': 'video_1',
        'title': 'T',
        'channel': 'Chan',
        'posted_at': 'p',
        'description': 'd',
        'view_count': 1200,
        'like_count': 30,
        'comment_count': 4,
        'duration': 'PT1M',
        'url': 'https://www.youtube.com/watch?v=v1',
        'video_id': 'v1',
        'channel_id': 'UC1',
    }
    assert playlist['video_ref'] == 'video_3'
    assert playlist['video_id'] == 'PL1'
    assert video4['video_id'] == 'v4'
    assert 'channel_id' not in video4
    assert empty['url'] == ''
    assert empty['view_count'] == 0


def test_list_videos_defaults_raw_and_validation() -> None:
    yt, transport = _yt({'items': [{'id': 'v1'}]}, {'items': [], 'x': 1})
    summary = yt.list_videos(id=['v1'])
    assert transport.requests[0].params['part'] == 'snippet,statistics,contentDetails'
    assert 'video_id' not in summary['videos'][0]
    assert yt.list_videos(id=['v1'], include_metadata=False) == {'items': [], 'x': 1}
    with pytest.raises(ValueError, match='id must be non-empty'):
        yt.list_videos(id=[])


def test_search_params_and_summaries() -> None:
    yt, transport = _yt(
        {'items': [{'id': {'videoId': 'v1'}, 'snippet': {'title': 'T'}}, 'junk']},
        {'items': []},
        {'items': [], 'raw': 1},
    )
    result = yt.search(
        q='cats',
        channel_id='UC1',
        type=['video', 'playlist'],
        order='date',
        max_results=3,
        page_token='pt',
        include_ids=True,
    )
    request = transport.requests[0]
    assert request.url == f'{BASE}/search'
    assert request.params == {
        'part': 'snippet',
        'maxResults': 3,
        'q': 'cats',
        'channelId': 'UC1',
        'type': 'video,playlist',
        'order': 'date',
        'pageToken': 'pt',
    }
    assert result['videos'][0]['video_id'] == 'v1'
    yt.search()
    assert transport.requests[1].params == {'part': 'snippet', 'maxResults': 10}
    assert yt.search(include_metadata=False) == {'items': [], 'raw': 1}


# MARK: - Playlists


def test_list_playlists_and_items() -> None:
    yt, transport = _yt({}, {}, {}, {})
    yt.list_playlists(mine=True, channel_id='UC1', id=['p1', 'p2'], max_results=5, page_token='pt')
    yt.list_playlists()
    yt.list_playlist_items('PL1', max_results=7, page_token='pt')
    yt.list_playlist_items('PL1')
    full, bare, items, items_bare = transport.requests
    assert full.url == f'{BASE}/playlists'
    assert full.params == {
        'part': 'snippet,contentDetails',
        'maxResults': 5,
        'mine': 'true',
        'channelId': 'UC1',
        'id': 'p1,p2',
        'pageToken': 'pt',
    }
    assert bare.params == {'part': 'snippet,contentDetails', 'maxResults': 25}
    assert items.url == f'{BASE}/playlistItems'
    assert items.params == {
        'playlistId': 'PL1',
        'part': 'snippet,contentDetails',
        'maxResults': 7,
        'pageToken': 'pt',
    }
    assert 'pageToken' not in items_bare.params
    with pytest.raises(ValueError, match='playlist_id must be a non-empty string'):
        yt.list_playlist_items('')


def test_add_and_delete_playlist_item() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({'id': 'pi1'}))
    transport.enqueue(json_response({'id': 'pi2'}))
    transport.enqueue(HttpResponse(status=204, headers={}, body=b'', url='u'))
    yt = YouTubeToolSet(token='t', transport=transport)
    yt.add_to_playlist(playlist_id='PL1', video_id='v1', position=0)
    yt.add_to_playlist(playlist_id='PL1', video_id='v2')
    assert yt.delete_playlist_item('pi1') == {'id': 'pi1', 'deleted': True, 'status': 204}
    with_position, bare, delete = transport.requests
    assert (with_position.method, with_position.url) == ('POST', f'{BASE}/playlistItems')
    assert with_position.params == {'part': 'snippet'}
    assert with_position.json_body == {
        'snippet': {
            'playlistId': 'PL1',
            'resourceId': {'kind': 'youtube#video', 'videoId': 'v1'},
            'position': 0,
        }
    }
    assert 'position' not in bare.json_body['snippet']
    assert (delete.method, delete.url, delete.params) == (
        'DELETE',
        f'{BASE}/playlistItems',
        {'id': 'pi1'},
    )
    with pytest.raises(ValueError, match='playlist_id and video_id'):
        yt.add_to_playlist(playlist_id='', video_id='v')
    with pytest.raises(ValueError, match='playlist_id and video_id'):
        yt.add_to_playlist(playlist_id='PL', video_id='')
    with pytest.raises(ValueError, match='playlist_item_id'):
        yt.delete_playlist_item('')


# MARK: - Video writes


def test_update_video_parts() -> None:
    yt, transport = _yt({'id': 'v1'}, {'id': 'v1'}, {'id': 'v1'})
    yt.update_video(video_id='v1', snippet={'title': 'T'}, status={'privacyStatus': 'private'})
    yt.update_video(video_id='v1', snippet={'title': 'T'})
    yt.update_video(video_id='v1', status={'privacyStatus': 'public'})
    both, snippet_only, status_only = transport.requests
    assert (both.method, both.url) == ('PUT', f'{BASE}/videos')
    assert both.params == {'part': 'snippet,status'}
    assert both.json_body == {
        'id': 'v1',
        'snippet': {'title': 'T'},
        'status': {'privacyStatus': 'private'},
    }
    assert snippet_only.params == {'part': 'snippet'}
    assert status_only.params == {'part': 'status'}
    with pytest.raises(ValueError, match='video_id must be a non-empty string'):
        yt.update_video(video_id='', snippet={'a': 1})
    with pytest.raises(ValueError, match='provide snippet or status'):
        yt.update_video(video_id='v1')


_VIDEO_CANDIDATES: list[tuple[Any, str]] = [
    ('v1', 'v1'),
    ({'video_id': 'v2'}, 'v2'),
    ({'videoId': 'v3'}, 'v3'),
    ({'id': 'v4'}, 'v4'),
    ({'id': {'videoId': 'v5'}}, 'v5'),
    ({'video_id': '', 'videoId': 'v6'}, 'v6'),
    ([{'id': 'v7'}, 'other'], 'v7'),
]


@pytest.mark.parametrize(('candidate', 'expected'), _VIDEO_CANDIDATES)
def test_delete_video_resolves_ids(candidate: Any, expected: str) -> None:
    transport = MockTransport()
    transport.enqueue(HttpResponse(status=204, headers={}, body=b'', url='u'))
    yt = YouTubeToolSet(token='t', transport=transport)
    assert yt.delete_video(candidate) == {'id': expected, 'deleted': True, 'status': 204}
    request = transport.requests[0]
    assert (request.method, request.url, request.params) == (
        'DELETE',
        f'{BASE}/videos',
        {'id': expected},
    )


_BAD_VIDEO_CANDIDATES: list[Any] = ['', {}, {'id': {'videoId': ''}}, {'id': 5}, [], 7, None]


@pytest.mark.parametrize('candidate', _BAD_VIDEO_CANDIDATES)
def test_delete_video_rejects_unresolvable_input(candidate: Any) -> None:
    yt, transport = _yt()
    with pytest.raises(ValueError, match=r'video_id|could not resolve'):
        yt.delete_video(candidate)
    assert transport.requests == []


# MARK: - Comments


def test_list_comment_threads_summaries() -> None:
    yt, transport = _yt(
        {
            'items': [
                {
                    'id': 'th1',
                    'snippet': {
                        'totalReplyCount': 2,
                        'topLevelComment': {
                            'id': 'c1',
                            'snippet': {
                                'authorDisplayName': 'Ann',
                                'textDisplay': 'Nice',
                                'publishedAt': 'p',
                                'likeCount': 3,
                            },
                        },
                    },
                },
                'junk',
                {'id': 'th3', 'snippet': {'topLevelComment': {'snippet': {'textOriginal': 'raw'}}}},
                {},
            ],
            'nextPageToken': 'np',
            'pageInfo': {'totalResults': 3},
        }
    )
    result = yt.list_comment_threads(
        video_id='v1', max_results=5, page_token='pt', order='relevance', include_ids=True
    )
    request = transport.requests[0]
    assert request.url == f'{BASE}/commentThreads'
    assert request.params == {
        'part': 'snippet,replies',
        'maxResults': 5,
        'videoId': 'v1',
        'pageToken': 'pt',
        'order': 'relevance',
    }
    assert result['next_page_token'] == 'np'
    assert result['page_info'] == {'totalResults': 3}
    first, second, third = result['comments']
    assert first == {
        'comment_ref': 'comment_1',
        'author': 'Ann',
        'text': 'Nice',
        'posted_at': 'p',
        'like_count': 3,
        'reply_count': 2,
        'thread_id': 'th1',
        'comment_id': 'c1',
    }
    assert second['comment_ref'] == 'comment_3'
    assert second['text'] == 'raw'
    assert second['reply_count'] == 0
    assert third['text'] == ''
    assert third['thread_id'] == ''


def test_list_comment_threads_scope_and_raw_mode() -> None:
    yt, transport = _yt({'items': [{'id': 't'}]}, {'items': [], 'raw': 1})
    summary = yt.list_comment_threads(channel_id='UC1')
    assert transport.requests[0].params == {
        'part': 'snippet,replies',
        'maxResults': 10,
        'channelId': 'UC1',
    }
    assert 'thread_id' not in summary['comments'][0]
    both = yt.list_comment_threads(video_id='v1', channel_id='UC1', include_metadata=False)
    assert both == {'items': [], 'raw': 1}
    assert 'channelId' not in transport.requests[1].params
    with pytest.raises(ValueError, match='provide video_id or channel_id'):
        yt.list_comment_threads()


def test_post_comment() -> None:
    yt, transport = _yt({'id': 't1'}, {'id': 't2'})
    yt.post_comment(video_id='v1', channel_id='UC1', text='Hello')
    yt.post_comment(channel_id='UC1', text='Channel talk')
    video, channel = transport.requests
    assert (video.method, video.url, video.params) == (
        'POST',
        f'{BASE}/commentThreads',
        {'part': 'snippet'},
    )
    assert video.json_body == {
        'snippet': {
            'topLevelComment': {'snippet': {'textOriginal': 'Hello'}},
            'videoId': 'v1',
            'channelId': 'UC1',
        }
    }
    assert channel.json_body == {
        'snippet': {
            'topLevelComment': {'snippet': {'textOriginal': 'Channel talk'}},
            'channelId': 'UC1',
        }
    }
    with pytest.raises(ValueError, match='text must be a non-empty string'):
        yt.post_comment(video_id='v1', channel_id='UC1', text='')
    with pytest.raises(ValueError, match='provide video_id or channel_id'):
        yt.post_comment(text='x')
    with pytest.raises(ValueError, match='channel_id is required alongside video_id'):
        yt.post_comment(video_id='v1', text='x')
