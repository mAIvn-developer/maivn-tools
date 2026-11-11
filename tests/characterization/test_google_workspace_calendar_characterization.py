# pyright: strict
"""Characterization tests for the Google Calendar connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.google_workspace import GoogleCalendarToolSet
from maivn_tools.runtime.http import HttpResponse
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://www.googleapis.com/calendar/v3'


def _cal(*bodies: Any) -> tuple[GoogleCalendarToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return GoogleCalendarToolSet(token='tok', transport=transport), transport


# MARK: - Listing


def test_list_calendars_summaries_and_ids() -> None:
    connector, transport = _cal(
        {
            'items': [
                {
                    'id': 'cal-1',
                    'summary': 'Work',
                    'description': 'd',
                    'timeZone': 'UTC',
                    'accessRole': 'owner',
                    'primary': True,
                },
                'junk',
                {'id': 'cal-3'},
            ],
            'nextPageToken': 'n',
        },
        {'items': 'bad'},
    )
    result = connector.list_calendars(max_results=7, include_ids=True)
    assert transport.requests[0].url == f'{BASE}/users/me/calendarList'
    assert transport.requests[0].params == {'maxResults': 7}
    assert result['nextPageToken'] == 'n'
    assert result['calendars'][0] == {
        'calendar_ref': 'calendar_1',
        'summary': 'Work',
        'description': 'd',
        'time_zone': 'UTC',
        'access_role': 'owner',
        'primary': True,
        'calendar_id': 'cal-1',
    }
    assert result['calendars'][1]['calendar_ref'] == 'calendar_3'
    assert result['calendars'][1]['primary'] is False
    assert connector.list_calendars() == {'calendars': [], 'nextPageToken': None}


def test_list_calendars_hides_ids_by_default_and_validates_range() -> None:
    connector, _ = _cal({'items': [{'id': 'secret'}]})
    assert 'calendar_id' not in connector.list_calendars()['calendars'][0]
    for bad in (0, 251):
        with pytest.raises(ValueError, match='between 1 and 250'):
            connector.list_calendars(max_results=bad)


def test_list_events_params_and_summary_shape() -> None:
    connector, transport = _cal(
        {
            'items': [
                {
                    'id': 'e1',
                    'iCalUID': 'u1',
                    'recurringEventId': 'r1',
                    'summary': 'Standup',
                    'start': {'dateTime': '2026-01-01T09:00:00Z'},
                    'end': {'date': '2026-01-02'},
                    'organizer': {'displayName': 'Org', 'email': 'o@example.test'},
                    'attendees': [{'email': 'a@example.test'}, {'name': 'x'}, 'junk'],
                    'status': 'confirmed',
                    'htmlLink': 'https://cal/e1',
                    'location': 'Room',
                },
                'junk',
                {'organizer': {'email': 'only@example.test'}, 'start': 'bad', 'end': 'bad'},
                {'organizer': {'displayName': 'NameOnly'}, 'attendees': 'bad'},
                {'organizer': 'not-a-dict'},
            ],
            'nextPageToken': 'np',
            'nextSyncToken': 'ns',
            'timeZone': 'UTC',
        }
    )
    result = connector.list_events(
        'cal@example.test',
        time_min='2026-01-01T00:00:00Z',
        time_max='2026-02-01T00:00:00Z',
        q='stand',
        max_results=3,
        page_token='pt',
        single_events=False,
        order_by=None,
        include_ids=True,
    )
    request = transport.requests[0]
    assert request.url == f'{BASE}/calendars/cal%40example.test/events'
    assert request.params == {
        'maxResults': 3,
        'singleEvents': 'false',
        'timeMin': '2026-01-01T00:00:00Z',
        'timeMax': '2026-02-01T00:00:00Z',
        'q': 'stand',
        'pageToken': 'pt',
    }
    first, second, third, fourth = result['events']
    assert first == {
        'event_ref': 'event_1',
        'summary': 'Standup',
        'start_time': '2026-01-01T09:00:00Z',
        'end_time': '2026-01-02',
        'location': 'Room',
        'organizer': 'Org <o@example.test>',
        'attendees': ['a@example.test'],
        'status': 'confirmed',
        'html_link': 'https://cal/e1',
        'event_id': 'e1',
        'i_cal_uid': 'u1',
        'recurring_event_id': 'r1',
    }
    assert second['event_ref'] == 'event_3'
    assert second['organizer'] == 'only@example.test'
    assert second['start_time'] == ''
    assert third['organizer'] == 'NameOnly'
    assert third['attendees'] == []
    assert third['event_id'] == ''
    assert fourth['organizer'] == ''
    assert 'i_cal_uid' not in third
    assert result['nextPageToken'] == 'np'
    assert result['nextSyncToken'] == 'ns'
    assert result['timeZone'] == 'UTC'


def test_list_events_defaults_raw_mode_and_validation() -> None:
    connector, transport = _cal({'items': [], 'extra': 1}, {'items': 'bad'})
    raw = connector.list_events(include_metadata=False)
    assert raw == {'items': [], 'extra': 1}
    assert transport.requests[0].url == f'{BASE}/calendars/primary/events'
    assert transport.requests[0].params == {
        'maxResults': 25,
        'singleEvents': 'true',
        'orderBy': 'startTime',
    }
    assert connector.list_events() == {'events': []}
    for bad in (0, 2501):
        with pytest.raises(ValueError, match='between 1 and 2500'):
            connector.list_events(max_results=bad)


def test_list_event_instances() -> None:
    connector, transport = _cal({'items': [{'id': 'i1', 'summary': 'S'}]}, {'items': []})
    result = connector.list_event_instances(
        {'event_id': 'ev'},
        {'id': 'c1'},
        time_min='a',
        time_max='b',
        page_token='p',
        max_results=5,
        include_ids=True,
    )
    request = transport.requests[0]
    assert request.url == f'{BASE}/calendars/c1/events/ev/instances'
    assert request.params == {'maxResults': 5, 'timeMin': 'a', 'timeMax': 'b', 'pageToken': 'p'}
    assert result['events'][0]['event_id'] == 'i1'
    assert connector.list_event_instances('ev', include_metadata=False) == {'items': []}
    assert transport.requests[1].params == {'maxResults': 25}
    with pytest.raises(ValueError, match='between 1 and 2500'):
        connector.list_event_instances('ev', max_results=0)


# MARK: - Identifier resolution


@pytest.mark.parametrize(
    ('event_id', 'expected'),
    [
        ('plain', 'plain'),
        ({'event_id': 'from-key'}, 'from-key'),
        ({'id': 'from-id'}, 'from-id'),
        ({'event_id': '', 'id': 'fallback'}, 'fallback'),
        ([{'nope': 1}, '', 'third'], 'third'),
    ],
)
def test_event_id_accepts_strings_dicts_and_lists(event_id: Any, expected: str) -> None:
    connector, transport = _cal({'id': expected})
    connector.get_event(event_id)
    assert transport.requests[0].url == f'{BASE}/calendars/primary/events/{expected}'


@pytest.mark.parametrize(
    ('event_id', 'message'),
    [
        ('', 'non-empty string'),
        ({'x': 1}, "non-empty 'event_id' or 'id'"),
        ([{'x': 1}, ''], 'no valid event id found in list'),
        (42, 'string, dict, or list'),
    ],
)
def test_event_id_rejections(event_id: Any, message: str) -> None:
    connector, transport = _cal()
    with pytest.raises(ValueError, match=message):
        connector.get_event(event_id)
    assert transport.requests == []


@pytest.mark.parametrize(
    ('calendar_id', 'message'),
    [
        ('', 'non-empty string'),
        ({'x': 1}, "non-empty 'calendar_id' or 'id'"),
        (7, 'string or dict'),
    ],
)
def test_calendar_id_rejections(calendar_id: Any, message: str) -> None:
    connector, _ = _cal()
    with pytest.raises(ValueError, match=message):
        connector.get_calendar(calendar_id)


def test_get_calendar_accepts_dict_with_calendar_id_key() -> None:
    connector, transport = _cal({'id': 'c'})
    connector.get_calendar({'calendar_id': 'c'})
    assert transport.requests[0].url == f'{BASE}/calendars/c'


# MARK: - Event writes


def test_create_event_payload_and_params() -> None:
    connector, transport = _cal({'id': 'new'}, {'id': 'new2'})
    start = {'dateTime': 's'}
    end = {'dateTime': 'e'}
    connector.create_event(
        'Lunch',
        start=start,
        end=end,
        calendar_id={'id': 'c1'},
        description='d',
        location='l',
        attendees=[{'email': 'a@example.test'}],
        send_updates='all',
    )
    connector.create_event('Bare', start=start, end=end)
    full, bare = transport.requests
    assert (full.method, full.url) == ('POST', f'{BASE}/calendars/c1/events')
    assert full.params == {'sendUpdates': 'all'}
    assert full.json_body == {
        'summary': 'Lunch',
        'start': start,
        'end': end,
        'description': 'd',
        'location': 'l',
        'attendees': [{'email': 'a@example.test'}],
    }
    assert bare.params == {}
    assert bare.json_body == {'summary': 'Bare', 'start': start, 'end': end}
    with pytest.raises(ValueError, match='summary'):
        connector.create_event('', start=start, end=end)


def test_update_and_delete_event() -> None:
    connector, transport = _cal({'id': 'e'}, {'id': 'e'})
    connector.update_event('e', {'summary': 'New'}, send_updates='none')
    connector.update_event('e', {'summary': 'New'})
    patch_with, patch_without = transport.requests
    assert (patch_with.method, patch_with.url) == ('PATCH', f'{BASE}/calendars/primary/events/e')
    assert patch_with.params == {'sendUpdates': 'none'}
    assert patch_with.json_body == {'summary': 'New'}
    assert patch_without.params == {}
    with pytest.raises(ValueError, match='patch'):
        connector.update_event('e', {})


def test_delete_event_reports_status_and_send_updates() -> None:
    transport = MockTransport()
    transport.enqueue(HttpResponse(status=204, headers={}, body=b'', url='u'))
    transport.enqueue(HttpResponse(status=204, headers={}, body=b'', url='u'))
    connector = GoogleCalendarToolSet(token='tok', transport=transport)
    assert connector.delete_event('e', send_updates='all') == {'deleted': True, 'status': 204}
    connector.delete_event('e', 'c')
    first, second = transport.requests
    assert (first.method, first.url, first.params) == (
        'DELETE',
        f'{BASE}/calendars/primary/events/e',
        {'sendUpdates': 'all'},
    )
    assert second.url == f'{BASE}/calendars/c/events/e'
    assert second.params == {}


def test_quick_add_and_move_event() -> None:
    connector, transport = _cal({}, {}, {}, {})
    connector.quick_add_event('Lunch tomorrow', send_updates='all')
    connector.quick_add_event('Dinner')
    connector.move_event('e', 'dest', send_updates='none')
    connector.move_event('e', {'id': 'dest2'}, 'src')
    q1, q2, m1, m2 = transport.requests
    assert q1.url == f'{BASE}/calendars/primary/events/quickAdd'
    assert q1.params == {'text': 'Lunch tomorrow', 'sendUpdates': 'all'}
    assert q2.params == {'text': 'Dinner'}
    assert m1.url == f'{BASE}/calendars/primary/events/e/move'
    assert m1.params == {'destination': 'dest', 'sendUpdates': 'none'}
    assert m2.url == f'{BASE}/calendars/src/events/e/move'
    assert m2.params == {'destination': 'dest2'}
    with pytest.raises(ValueError, match='text'):
        connector.quick_add_event('')


def test_respond_to_event_updates_existing_attendee_case_insensitively() -> None:
    connector, transport = _cal(
        {
            'attendees': [
                'junk',
                {'email': 7},
                {'email': 'Me@Example.test', 'responseStatus': 'needsAction'},
                {'email': 'other@example.test', 'responseStatus': 'accepted'},
            ]
        },
        {'id': 'e'},
    )
    connector.respond_to_event('e', 'accepted', 'me@example.test', send_updates='all')
    get, patch = transport.requests
    assert get.url == f'{BASE}/calendars/primary/events/e'
    assert patch.method == 'PATCH'
    assert patch.params == {'sendUpdates': 'all'}
    assert patch.json_body == {
        'attendees': [
            'junk',
            {'email': 7},
            {'email': 'Me@Example.test', 'responseStatus': 'accepted'},
            {'email': 'other@example.test', 'responseStatus': 'accepted'},
        ]
    }


def test_respond_to_event_appends_missing_attendee() -> None:
    connector, transport = _cal({}, {'id': 'e'})
    connector.respond_to_event('e', 'declined', 'new@example.test')
    assert transport.requests[1].json_body == {
        'attendees': [{'email': 'new@example.test', 'responseStatus': 'declined'}]
    }


def test_respond_to_event_validation() -> None:
    connector, transport = _cal()
    with pytest.raises(ValueError, match='response_status'):
        connector.respond_to_event('e', 'maybe', 'a@example.test')
    with pytest.raises(ValueError, match='attendee_email'):
        connector.respond_to_event('e', 'accepted', '')
    assert transport.requests == []


# MARK: - Calendars, ACL, settings


def test_calendar_crud() -> None:
    connector, transport = _cal({'id': 'n'}, {'id': 'n'}, {'id': 'n'}, {}, {})
    connector.create_calendar('Team', description='d', time_zone='UTC', location='NYC')
    connector.create_calendar('Bare')
    connector.update_calendar({'id': 'cal'}, {'summary': 'X'})
    assert connector.delete_calendar('cal') == {'id': 'cal', 'deleted': True}
    assert connector.clear_calendar() == {'id': 'primary', 'cleared': True}
    full, bare, patch, delete, clear = transport.requests
    assert full.url == f'{BASE}/calendars'
    assert full.json_body == {
        'summary': 'Team',
        'description': 'd',
        'timeZone': 'UTC',
        'location': 'NYC',
    }
    assert bare.json_body == {'summary': 'Bare'}
    assert (patch.method, patch.url, patch.json_body) == (
        'PATCH',
        f'{BASE}/calendars/cal',
        {'summary': 'X'},
    )
    assert (delete.method, delete.url) == ('DELETE', f'{BASE}/calendars/cal')
    assert (clear.method, clear.url) == ('POST', f'{BASE}/calendars/primary/clear')


def test_calendar_validation_and_primary_delete_refusal() -> None:
    connector, transport = _cal()
    with pytest.raises(ValueError, match='summary'):
        connector.create_calendar('')
    with pytest.raises(ValueError, match='patch'):
        connector.update_calendar('c', {})
    with pytest.raises(ValueError, match='primary calendar'):
        connector.delete_calendar('primary')
    assert transport.requests == []


def test_acl_rules() -> None:
    connector, transport = _cal({'items': []}, {'id': 'r'}, {'id': 'r2'}, {})
    connector.list_acl()
    connector.create_acl_rule(
        'c', 'user', 'reader', scope_value='u@example.test', send_notifications=False
    )
    connector.create_acl_rule('c', 'default', 'none')
    assert connector.delete_acl_rule('c', 'rule1') == {'id': 'rule1', 'deleted': True}
    lst, user_rule, default_rule, delete = transport.requests
    assert lst.url == f'{BASE}/calendars/primary/acl'
    assert user_rule.params == {'sendNotifications': 'false'}
    assert user_rule.json_body == {
        'role': 'reader',
        'scope': {'type': 'user', 'value': 'u@example.test'},
    }
    assert default_rule.params == {}
    assert default_rule.json_body == {'role': 'none', 'scope': {'type': 'default'}}
    assert (delete.method, delete.url) == ('DELETE', f'{BASE}/calendars/c/acl/rule1')


def test_acl_validation() -> None:
    connector, _ = _cal()
    with pytest.raises(ValueError, match='scope_type'):
        connector.create_acl_rule('c', 'team', 'reader')
    with pytest.raises(ValueError, match='role'):
        connector.create_acl_rule('c', 'user', 'admin')
    with pytest.raises(ValueError, match='rule_id'):
        connector.delete_acl_rule('c', '')


def test_settings_colors_and_free_busy() -> None:
    connector, transport = _cal({}, {}, {}, {})
    connector.list_settings()
    connector.get_colors()
    connector.free_busy('a', 'b', ['primary', {'id': 'c2'}], timezone='UTC')
    connector.free_busy('a', 'b', ['x'])
    settings, colors, busy, plain = transport.requests
    assert settings.url == f'{BASE}/users/me/settings'
    assert colors.url == f'{BASE}/colors'
    assert (busy.method, busy.url) == ('POST', f'{BASE}/freeBusy')
    assert busy.json_body == {
        'timeMin': 'a',
        'timeMax': 'b',
        'items': [{'id': 'primary'}, {'id': 'c2'}],
        'timeZone': 'UTC',
    }
    assert 'timeZone' not in plain.json_body
    with pytest.raises(ValueError, match='at least one calendar'):
        connector.free_busy('a', 'b', [])


def test_client_property_exposes_http_client() -> None:
    connector, _ = _cal()
    assert connector.client is connector.client
    assert connector.client.auth is not None
