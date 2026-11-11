# pyright: strict
"""Characterization tests for the Segment connector (tracking API + public API)."""

from __future__ import annotations

import base64
from typing import Any

import pytest

from maivn_tools.connectors.segment import SegmentToolSet
from maivn_tools.testing import MockTransport, json_response

_TRACK = 'https://api.segment.io'
_PUBLIC = 'https://api.segmentapis.com'


def _seg(
    *bodies: Any, write_key: str | None = 'wk-secret', token: str | None = 'pub-secret'
) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return SegmentToolSet(
        write_key=write_key, public_api_token=token, transport=transport
    ), transport


def test_constructor_requires_a_credential_and_scopes_each_client() -> None:
    with pytest.raises(ValueError, match='at least one of write_key or public_api_token'):
        SegmentToolSet()
    tool, transport = _seg({'success': True}, {'data': {}})
    tool.track(user_id='u1', event='Signed Up')
    tool.get_workspace()
    tracking, public = transport.requests
    assert tracking.url == f'{_TRACK}/v1/track'
    assert (
        base64.b64decode(tracking.headers['Authorization'].removeprefix('Basic ')).decode()
        == 'wk-secret:'
    )
    assert public.url == f'{_PUBLIC}/workspace'
    assert public.headers['Authorization'] == 'Bearer pub-secret'
    assert public.headers['Accept'] == 'application/vnd.segment.v1+json'
    assert public.headers['Content-Type'] == 'application/vnd.segment.v1+json'
    assert 'wk-secret' not in public.headers['Authorization']
    assert 'pub-secret' not in tracking.headers['Authorization']


def test_client_property_prefers_public_then_tracking() -> None:
    both, _ = _seg()
    only_write, _ = _seg(token=None)
    only_public, _ = _seg(write_key=None)
    assert both.client is both._public  # noqa: SLF001
    assert only_write.client is only_write._tracking  # noqa: SLF001
    assert only_public.client is only_public._public  # noqa: SLF001


def test_missing_client_errors_name_the_missing_credential() -> None:
    write_only, transport = _seg(token=None)
    public_only, transport2 = _seg(write_key=None)
    with pytest.raises(ValueError, match='public_api_token must be set'):
        write_only.get_workspace()
    for call in (
        write_only.list_sources,
        lambda: write_only.get_source('s'),
        write_only.list_destinations,
        write_only.list_warehouses,
    ):
        with pytest.raises(ValueError, match='public_api_token must be set'):
            call()
    for call in (
        lambda: public_only.track(user_id='u', event='e'),
        lambda: public_only.identify(user_id='u'),
        lambda: public_only.group(user_id='u', group_id='g'),
        lambda: public_only.page(user_id='u'),
        lambda: public_only.batch(batch=[{'type': 'track'}]),
    ):
        with pytest.raises(ValueError, match='write_key must be set'):
            call()
    assert transport.requests == []
    assert transport2.requests == []


# (method, kwargs, path, json body)
_TRACKING: list[tuple[str, dict[str, Any], str, dict[str, Any]]] = [
    (
        'track',
        {'user_id': 'u1', 'event': 'Signed Up'},
        '/v1/track',
        {'event': 'Signed Up', 'userId': 'u1'},
    ),
    (
        'track',
        {
            'anonymous_id': 'a1',
            'event': 'Viewed',
            'properties': {'plan': 'pro'},
            'context': {'ip': '203.0.113.7'},
        },
        '/v1/track',
        {
            'event': 'Viewed',
            'anonymousId': 'a1',
            'properties': {'plan': 'pro'},
            'context': {'ip': '203.0.113.7'},
        },
    ),
    ('identify', {'user_id': 'u1'}, '/v1/identify', {'userId': 'u1'}),
    (
        'identify',
        {
            'anonymous_id': 'a1',
            'user_id': 'u1',
            'traits': {'email': 'a@example.test'},
            'context': {'x': 1},
        },
        '/v1/identify',
        {
            'userId': 'u1',
            'anonymousId': 'a1',
            'traits': {'email': 'a@example.test'},
            'context': {'x': 1},
        },
    ),
    ('group', {'user_id': 'u1', 'group_id': 'g1'}, '/v1/group', {'groupId': 'g1', 'userId': 'u1'}),
    (
        'group',
        {'anonymous_id': 'a1', 'group_id': 'g1', 'traits': {'plan': 'pro'}},
        '/v1/group',
        {'groupId': 'g1', 'anonymousId': 'a1', 'traits': {'plan': 'pro'}},
    ),
    ('page', {'user_id': 'u1'}, '/v1/page', {'userId': 'u1'}),
    (
        'page',
        {'anonymous_id': 'a1', 'name': 'Home', 'properties': {'path': '/'}},
        '/v1/page',
        {'name': 'Home', 'anonymousId': 'a1', 'properties': {'path': '/'}},
    ),
    (
        'batch',
        {'batch': [{'type': 'track', 'event': 'e'}]},
        '/v1/batch',
        {'batch': [{'type': 'track', 'event': 'e'}]},
    ),
    (
        'batch',
        {'batch': [{'type': 'track'}], 'context': {'library': 'x'}},
        '/v1/batch',
        {'batch': [{'type': 'track'}], 'context': {'library': 'x'}},
    ),
]


@pytest.mark.parametrize(('method', 'kwargs', 'path', 'body'), _TRACKING)
def test_tracking_requests_go_to_the_tracking_api(
    method: str, kwargs: dict[str, Any], path: str, body: dict[str, Any]
) -> None:
    tool, transport = _seg({'success': True})
    assert getattr(tool, method)(**kwargs) == {'success': True}
    request = transport.requests[0]
    assert (request.method, request.url, request.json_body) == ('POST', _TRACK + path, body)


_TRACKING_VALIDATION: list[tuple[str, dict[str, Any], str]] = [
    ('track', {'event': 'e'}, 'user_id or anonymous_id is required'),
    ('track', {'user_id': 'u', 'event': ''}, 'event is required'),
    ('identify', {}, 'user_id or anonymous_id is required'),
    ('group', {'user_id': 'u', 'group_id': ''}, 'group_id is required'),
    ('group', {'group_id': 'g'}, 'user_id or anonymous_id is required'),
    ('page', {}, 'user_id or anonymous_id is required'),
    ('batch', {'batch': []}, 'batch must be non-empty'),
]


@pytest.mark.parametrize(('method', 'kwargs', 'match'), _TRACKING_VALIDATION)
def test_tracking_validation_happens_before_any_request(
    method: str, kwargs: dict[str, Any], match: str
) -> None:
    tool, transport = _seg()
    with pytest.raises(ValueError, match=match):
        getattr(tool, method)(**kwargs)
    assert transport.requests == []


def test_get_source_and_workspace_paths() -> None:
    tool, transport = _seg({'data': {'workspace': {}}}, {'data': {'source': {}}})
    tool.get_workspace()
    tool.get_source('src-1')
    assert [(r.method, r.url) for r in transport.requests] == [
        ('GET', f'{_PUBLIC}/workspace'),
        ('GET', f'{_PUBLIC}/sources/src-1'),
    ]
    with pytest.raises(ValueError, match='source_id is required'):
        tool.get_source('')


_LISTS: list[tuple[str, str, str, str]] = [
    ('list_sources', '/sources', 'sources', 'source'),
    ('list_destinations', '/destinations', 'destinations', 'destination'),
    ('list_warehouses', '/warehouses', 'warehouses', 'warehouse'),
]


@pytest.mark.parametrize(('method', 'path', 'key', 'prefix'), _LISTS)
def test_public_listings_summaries_pagination_and_passthrough(
    method: str, path: str, key: str, prefix: str
) -> None:
    entity = {
        'id': 'id-1',
        'name': 'Web',
        'slug': 'web',
        'enabled': False,
        'metadata': {'slug': 'javascript', 'name': 'JS'},
    }
    alt = {'id': 'id-2', 'displayName': 'Alt', 'isActive': False, 'metadata': {'name': 'Cat'}}
    bare = {'id': 'id-3'}
    tool, transport = _seg(
        {'data': {key: [entity, alt, bare, 'junk'], 'pagination': {'next': 'cur-2'}}},
        {'data': {key: [entity]}},
        {'data': {key: [], 'pagination': 'odd'}},
        {'unexpected': 'shape'},
        {'data': {key: 'oops'}},
        {'data': 'oops'},
    )
    result = getattr(tool, method)(page_size=5, cursor='cur-1', include_ids=True)
    request = transport.requests[0]
    assert request.url == _PUBLIC + path
    assert request.params == {'pagination.count': 5, 'pagination.cursor': 'cur-1'}
    assert result['nextCursor'] == 'cur-2'
    assert result[key][0] == {
        f'{prefix}_ref': f'{prefix}_1',
        'name': 'Web',
        'slug': 'web',
        'enabled': False,
        'category': 'javascript',
        f'{prefix}_id': 'id-1',
    }
    assert result[key][1] == {
        f'{prefix}_ref': f'{prefix}_2',
        'name': 'Alt',
        'slug': '',
        'enabled': False,
        'category': 'Cat',
        f'{prefix}_id': 'id-2',
    }
    assert result[key][2] == {
        f'{prefix}_ref': f'{prefix}_3',
        'name': '',
        'slug': '',
        'enabled': True,
        f'{prefix}_id': 'id-3',
    }
    assert len(result[key]) == 3
    plain = getattr(tool, method)()
    assert transport.requests[1].params == {'pagination.count': 25}
    assert f'{prefix}_id' not in plain[key][0]
    assert plain['nextCursor'] is None
    empty: dict[str, Any] = {key: [], 'nextCursor': None}
    assert getattr(tool, method)() == empty  # non-dict pagination
    assert getattr(tool, method)() == empty  # no data envelope at all
    assert getattr(tool, method)() == {'data': {key: 'oops'}}  # non-list payload is passed through
    assert getattr(tool, method)() == empty  # non-dict data


def test_listing_tolerates_a_json_array_response() -> None:
    tool, _ = _seg([{'id': 1}])
    assert tool.list_sources() == {'sources': [], 'nextCursor': None}
