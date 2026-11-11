# pyright: strict
"""Characterization tests for the Zoom connector."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.zoom import ZoomToolSet
from maivn_tools.testing import MockTransport, json_response

_BASE = 'https://zoom.example.test'


def _zoom(*bodies: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return ZoomToolSet(token='zoom-secret', base_url=_BASE + '/', transport=transport), transport


def test_constructor_and_headers() -> None:
    with pytest.raises(ValueError, match='token is required'):
        ZoomToolSet(token='')
    tool, transport = _zoom({'id': 'me'})
    tool.get_user()
    request = transport.requests[0]
    assert request.url == f'{_BASE}/v2/users/me'
    assert request.headers['Authorization'] == 'Bearer zoom-secret'
    assert tool.client is tool.client
    default = MockTransport()
    default.enqueue(json_response({}))
    ZoomToolSet(token='t', transport=default).get_user()
    assert default.requests[0].url == 'https://api.zoom.us/v2/users/me'


# (method, args, kwargs, http method, path, params, json body)
_CASES: list[tuple[str, tuple[Any, ...], dict[str, Any], str, str, dict[str, Any], Any]] = [
    ('list_users', (), {}, 'GET', '/v2/users', {'page_size': 25}, None),
    (
        'list_users',
        (),
        {'status': 'inactive', 'page_size': 5, 'page_number': 2, 'next_page_token': 'tok'},
        'GET',
        '/v2/users',
        {'page_size': 5, 'status': 'inactive', 'page_number': 2, 'next_page_token': 'tok'},
        None,
    ),
    ('get_user', ('u1',), {}, 'GET', '/v2/users/u1', {}, None),
    (
        'create_user',
        (),
        {'action': 'create', 'email': 'a@example.test'},
        'POST',
        '/v2/users',
        {},
        {'action': 'create', 'user_info': {'email': 'a@example.test', 'type': 1}},
    ),
    (
        'create_user',
        (),
        {
            'action': 'ssoCreate',
            'email': 'a@example.test',
            'first_name': 'Ada',
            'last_name': 'Lovelace',
            'user_type': 2,
        },
        'POST',
        '/v2/users',
        {},
        {
            'action': 'ssoCreate',
            'user_info': {
                'email': 'a@example.test',
                'type': 2,
                'first_name': 'Ada',
                'last_name': 'Lovelace',
            },
        },
    ),
    ('get_meeting', ('123',), {}, 'GET', '/v2/meetings/123', {}, None),
    ('get_meeting', (123,), {}, 'GET', '/v2/meetings/123', {}, None),
    ('get_meeting', ({'meeting_id': 456},), {}, 'GET', '/v2/meetings/456', {}, None),
    ('get_meeting', ({'id': '789'},), {}, 'GET', '/v2/meetings/789', {}, None),
    (
        'create_meeting',
        (),
        {'topic': 'Standup'},
        'POST',
        '/v2/users/me/meetings',
        {},
        {'topic': 'Standup', 'type': 2},
    ),
    (
        'create_meeting',
        (),
        {
            'user_id': 'u1',
            'topic': 'Standup',
            'type': 8,
            'start_time': '2026-01-01T09:00:00Z',
            'duration': 30,
            'timezone': 'UTC',
            'agenda': 'a',
            'password': 'pw',
            'settings': {'waiting_room': True},
        },
        'POST',
        '/v2/users/u1/meetings',
        {},
        {
            'topic': 'Standup',
            'type': 8,
            'start_time': '2026-01-01T09:00:00Z',
            'duration': 30,
            'timezone': 'UTC',
            'agenda': 'a',
            'password': 'pw',
            'settings': {'waiting_room': True},
        },
    ),
    (
        'list_meeting_participants',
        ('123',),
        {},
        'GET',
        '/v2/report/meetings/123/participants',
        {'page_size': 25},
        None,
    ),
    (
        'list_meeting_participants',
        ('123',),
        {'page_size': 5, 'next_page_token': 'tok'},
        'GET',
        '/v2/report/meetings/123/participants',
        {'page_size': 5, 'next_page_token': 'tok'},
        None,
    ),
    (
        'list_meeting_registrants',
        ('123',),
        {},
        'GET',
        '/v2/meetings/123/registrants',
        {'page_size': 25},
        None,
    ),
    (
        'list_meeting_registrants',
        ('123',),
        {'status': 'approved', 'page_size': 5},
        'GET',
        '/v2/meetings/123/registrants',
        {'page_size': 5, 'status': 'approved'},
        None,
    ),
    ('list_webinars', (), {}, 'GET', '/v2/users/me/webinars', {'page_size': 25}, None),
    (
        'list_webinars',
        ('u1',),
        {'page_size': 3},
        'GET',
        '/v2/users/u1/webinars',
        {'page_size': 3},
        None,
    ),
    ('get_webinar', (555,), {}, 'GET', '/v2/webinars/555', {}, None),
    (
        'create_webinar',
        (),
        {'topic': 'Launch'},
        'POST',
        '/v2/users/me/webinars',
        {},
        {'topic': 'Launch', 'type': 5},
    ),
    (
        'create_webinar',
        (),
        {
            'user_id': 'u1',
            'topic': 'Launch',
            'type': 9,
            'start_time': 't',
            'duration': 60,
            'timezone': 'UTC',
            'agenda': 'a',
        },
        'POST',
        '/v2/users/u1/webinars',
        {},
        {
            'topic': 'Launch',
            'type': 9,
            'start_time': 't',
            'duration': 60,
            'timezone': 'UTC',
            'agenda': 'a',
        },
    ),
    ('list_recordings', (), {}, 'GET', '/v2/users/me/recordings', {'page_size': 25}, None),
    (
        'list_recordings',
        ('u1',),
        {
            'from_date': '2026-01-01',
            'to_date': '2026-01-31',
            'page_size': 5,
            'next_page_token': 'tok',
        },
        'GET',
        '/v2/users/u1/recordings',
        {'page_size': 5, 'from': '2026-01-01', 'to': '2026-01-31', 'next_page_token': 'tok'},
        None,
    ),
    ('get_meeting_recordings', ('123',), {}, 'GET', '/v2/meetings/123/recordings', {}, None),
]


@pytest.mark.parametrize(('method', 'args', 'kwargs', 'verb', 'path', 'params', 'body'), _CASES)
def test_request_shapes(  # noqa: PLR0913
    method: str,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
    verb: str,
    path: str,
    params: dict[str, Any],
    body: Any,
) -> None:
    tool, transport = _zoom({'ok': True})
    assert getattr(tool, method)(*args, **kwargs) == {'ok': True}
    request = transport.requests[0]
    assert (request.method, request.url, request.params, request.json_body) == (
        verb,
        _BASE + path,
        params,
        body,
    )


def test_status_filter_values() -> None:
    tool, transport = _zoom({}, {}, {})
    for status in ('active', 'inactive', 'pending'):
        tool.list_users(status=status)
    assert [r.params['status'] for r in transport.requests] == ['active', 'inactive', 'pending']


def test_write_tools_report_status_and_actions() -> None:
    tool, transport = _zoom({}, {}, {}, {}, {})
    assert tool.update_meeting({'meeting_id': '123'}, {'topic': 'new'}) == {
        'id': '123',
        'updated': True,
        'status': 200,
    }
    assert tool.delete_user('u1') == {'id': 'u1', 'deleted': True, 'action': 'disassociate'}
    assert tool.delete_user('u1', action='delete') == {
        'id': 'u1',
        'deleted': True,
        'action': 'delete',
    }
    assert tool.delete_meeting(123) == {'id': 123, 'deleted': True}
    assert tool.delete_meeting_recordings('123', action='delete') == {
        'id': '123',
        'deleted': True,
        'action': 'delete',
    }
    got = [(r.method, r.url.removeprefix(_BASE), r.params, r.json_body) for r in transport.requests]
    assert got == [
        ('PATCH', '/v2/meetings/123', {}, {'topic': 'new'}),
        ('DELETE', '/v2/users/u1', {'action': 'disassociate'}, None),
        ('DELETE', '/v2/users/u1', {'action': 'delete'}, None),
        (
            'DELETE',
            '/v2/meetings/123',
            {'schedule_for_reminder': 'false', 'cancel_meeting_reminder': 'false'},
            None,
        ),
        ('DELETE', '/v2/meetings/123/recordings', {'action': 'delete'}, None),
    ]


def test_delete_meeting_reminder_flags_and_default_recording_action() -> None:
    tool, transport = _zoom({}, {})
    tool.delete_meeting('123', schedule_for_reminder=True, cancel_meeting_reminder=True)
    tool.delete_meeting_recordings({'id': '123'})
    assert transport.requests[0].params == {
        'schedule_for_reminder': 'true',
        'cancel_meeting_reminder': 'true',
    }
    assert transport.requests[1].params == {'action': 'trash'}


def test_list_meetings_params_summary_and_raw() -> None:
    meeting = {
        'id': 99,
        'topic': 'Standup',
        'start_time': 't',
        'duration': 15,
        'join_url': 'https://z.test/j/99',
    }
    tool, transport = _zoom(
        {'meetings': [meeting, 'junk', {'id': 100}], 'next_page_token': 'n', 'page_size': 5},
        {'meetings': [meeting]},
        {'raw': True},
        {'meetings': 'oops'},
        {'meetings': None},
    )
    result = tool.list_meetings(
        'u1', type='upcoming', page_size=5, next_page_token='tok', include_ids=True
    )
    request = transport.requests[0]
    assert request.url == f'{_BASE}/v2/users/u1/meetings'
    assert request.params == {'type': 'upcoming', 'page_size': 5, 'next_page_token': 'tok'}
    assert result['next_page_token'] == 'n'
    assert result['page_size'] == 5
    assert result['meetings'][0] == {
        'meeting_ref': 'meeting_1',
        'topic': 'Standup',
        'start_time': 't',
        'duration': 15,
        'join_url': 'https://z.test/j/99',
        'meeting_id': 99,
    }
    assert result['meetings'][1] == {
        'meeting_ref': 'meeting_3',
        'topic': '',
        'start_time': '',
        'duration': 0,
        'join_url': '',
        'meeting_id': 100,
    }
    plain = tool.list_meetings()
    assert transport.requests[1].url == f'{_BASE}/v2/users/me/meetings'
    assert transport.requests[1].params == {'type': 'scheduled', 'page_size': 25}
    assert 'meeting_id' not in plain['meetings'][0]
    assert tool.list_meetings(include_metadata=False) == {'raw': True}
    assert tool.list_meetings()['meetings'] == []
    assert tool.list_meetings()['meetings'] == []


def test_list_meetings_accepts_every_documented_type() -> None:
    types = ('scheduled', 'live', 'upcoming', 'upcoming_meetings', 'previous_meetings')
    tool, transport = _zoom(*[{'meetings': []}] * len(types))
    for meeting_type in types:
        tool.list_meetings(type=meeting_type)
    assert [r.params['type'] for r in transport.requests] == list(types)


_VALIDATION: list[tuple[str, tuple[Any, ...], dict[str, Any], str]] = [
    ('list_users', (), {'status': 'banned'}, 'status must be active/inactive/pending'),
    ('get_user', ('',), {}, 'user_id must be a non-empty string'),
    ('create_user', (), {'action': 'nope', 'email': 'a@example.test'}, 'invalid action'),
    ('create_user', (), {'action': 'create', 'email': ''}, 'email must be a non-empty string'),
    ('delete_user', ('',), {}, 'user_id must be a non-empty string'),
    ('delete_user', ('u',), {'action': 'purge'}, 'action must be disassociate or delete'),
    ('list_meetings', ('',), {}, 'user_id must be a non-empty string'),
    ('list_meetings', ('me',), {'type': 'archived'}, 'invalid type'),
    ('get_meeting', ('',), {}, 'meeting_id is required'),
    ('get_meeting', (0,), {}, 'meeting_id is required'),
    ('get_meeting', ({'x': 1},), {}, 'meeting dict must contain meeting_id or id'),
    ('get_meeting', ({'meeting_id': ''},), {}, 'meeting dict must contain meeting_id or id'),
    ('get_meeting', (None,), {}, 'meeting_id must be a string, int, or dict'),
    ('get_meeting', (1.5,), {}, 'meeting_id must be a string, int, or dict'),
    ('create_meeting', (), {'topic': ''}, 'topic must be a non-empty string'),
    ('update_meeting', ('1', {}), {}, 'fields must be a non-empty dict'),
    ('create_webinar', (), {'topic': ''}, 'topic must be a non-empty string'),
    ('delete_meeting_recordings', ('1',), {'action': 'shred'}, 'action must be trash or delete'),
]


@pytest.mark.parametrize(('method', 'args', 'kwargs', 'match'), _VALIDATION)
def test_validation_errors_are_raised_before_any_request(
    method: str, args: tuple[Any, ...], kwargs: dict[str, Any], match: str
) -> None:
    tool, transport = _zoom()
    with pytest.raises(ValueError, match=match):
        getattr(tool, method)(*args, **kwargs)
    assert transport.requests == []


def test_meeting_dict_prefers_meeting_id_over_id() -> None:
    tool, transport = _zoom({})
    tool.get_meeting({'id': 'loses', 'meeting_id': 'wins'})
    assert transport.requests[0].url.endswith('/v2/meetings/wins')
