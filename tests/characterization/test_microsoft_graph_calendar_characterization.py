# pyright: strict
"""Characterization of the Outlook Calendar tools: request shapes and defensive parsing."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.auth.oauth import OAuth2Token
from maivn_tools.connectors.microsoft_graph import OutlookCalendarToolSet
from maivn_tools.connectors.microsoft_graph._shared import make_graph_client
from maivn_tools.testing import MockTransport, json_response

# MARK: - Helpers


def _calendar(user: str = 'me') -> tuple[OutlookCalendarToolSet, MockTransport]:
    transport = MockTransport()
    return OutlookCalendarToolSet(token='at-graph', user=user, transport=transport), transport


# MARK: - Construction and shared client


def test_calendar_rejects_empty_user() -> None:
    with pytest.raises(ValueError, match='user must be a non-empty string'):
        OutlookCalendarToolSet(token='at-graph', user='')


def test_other_user_uses_users_prefix() -> None:
    calendar, transport = _calendar('alice@example.test')
    transport.enqueue(json_response({'value': []}))
    calendar.list_calendar_groups()
    request = transport.requests[0]
    assert request.method == 'GET'
    assert request.url == (
        'https://graph.microsoft.com/v1.0/users/alice@example.test/calendarGroups'
    )


def test_graph_client_accepts_token_object_and_provider() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({}))
    transport.enqueue(json_response({}))
    make_graph_client(OAuth2Token(access_token='obj-token'), transport=transport).get('/x')
    make_graph_client(lambda: OAuth2Token(access_token='fn-token'), transport=transport).get('/x')
    assert [r.headers['Authorization'] for r in transport.requests] == [
        'Bearer obj-token',
        'Bearer fn-token',
    ]
    assert all(r.headers['Accept'] == 'application/json' for r in transport.requests)


def test_graph_client_rejects_empty_string_and_bad_type() -> None:
    with pytest.raises(ValueError, match='Token string must be non-empty'):
        make_graph_client('')
    with pytest.raises(TypeError, match='OAuth2TokenProvider callable'):
        make_graph_client(42)  # type: ignore[arg-type]


# MARK: - Calendars


def test_list_calendars_summarizes_and_skips_non_dict_entries() -> None:
    calendar, transport = _calendar()
    transport.enqueue(
        json_response(
            {
                'value': [
                    {'id': 'cal-a', 'name': 'Work', 'color': 'blue', 'isDefaultCalendar': True},
                    'garbage',
                    {'id': 'cal-b', 'name': 'Home', 'canEdit': True},
                ],
                '@odata.nextLink': 'https://graph.microsoft.com/v1.0/next',
            }
        )
    )
    result = calendar.list_calendars()
    assert transport.requests[0].url.endswith('/me/calendars')
    assert result['calendars'] == [
        {
            'calendar_ref': 'calendar_1',
            'name': 'Work',
            'color': 'blue',
            'is_default': True,
            'can_edit': False,
        },
        {
            'calendar_ref': 'calendar_3',
            'name': 'Home',
            'color': '',
            'is_default': False,
            'can_edit': True,
        },
    ]
    assert result['nextLink'] == 'https://graph.microsoft.com/v1.0/next'


def test_list_calendars_include_ids_and_non_list_value() -> None:
    calendar, transport = _calendar()
    transport.enqueue(json_response({'value': [{'id': 'cal-a', 'name': 'Work'}]}))
    transport.enqueue(json_response({'value': {'unexpected': True}}))
    with_ids = calendar.list_calendars(include_ids=True)
    assert with_ids['calendars'][0]['calendar_id'] == 'cal-a'
    assert with_ids['nextLink'] is None
    assert calendar.list_calendars()['calendars'] == []


def test_get_calendar_primary_and_by_id_and_dict() -> None:
    calendar, transport = _calendar()
    for _ in range(3):
        transport.enqueue(json_response({'id': 'x'}))
    calendar.get_calendar()
    calendar.get_calendar('cal-1')
    calendar.get_calendar({'calendar_id': 'cal-2'})
    assert [r.url.removeprefix('https://graph.microsoft.com/v1.0') for r in transport.requests] == [
        '/me/calendar',
        '/me/calendars/cal-1',
        '/me/calendars/cal-2',
    ]


def test_calendar_id_resolution_errors() -> None:
    calendar, _ = _calendar()
    with pytest.raises(ValueError, match='calendar_id must be a non-empty string'):
        calendar.get_calendar('')
    with pytest.raises(ValueError, match="'calendar_id' or 'id'"):
        calendar.get_calendar({'id': '', 'other': 'x'})
    with pytest.raises(ValueError, match='string or dict with an id'):
        calendar.get_calendar(123)


def test_calendar_id_dict_prefers_calendar_id_then_id() -> None:
    calendar, transport = _calendar()
    transport.enqueue(json_response({}))
    transport.enqueue(json_response({}))
    calendar.get_calendar({'calendar_id': 'first', 'id': 'second'})
    calendar.get_calendar({'id': 'only-id'})
    assert transport.requests[0].url.endswith('/me/calendars/first')
    assert transport.requests[1].url.endswith('/me/calendars/only-id')


def test_create_update_delete_calendar() -> None:
    calendar, transport = _calendar()
    transport.enqueue(json_response({'id': 'new'}))
    transport.enqueue(json_response({'id': 'new', 'name': 'Renamed'}))
    transport.enqueue(json_response({}, status=204))
    assert calendar.create_calendar('Team', color='green') == {'id': 'new'}
    calendar.update_calendar({'id': 'new'}, {'name': 'Renamed'})
    assert calendar.delete_calendar('new') == {'id': 'new', 'deleted': True}
    created, updated, deleted = transport.requests
    assert (created.method, created.json_body) == ('POST', {'name': 'Team', 'color': 'green'})
    assert (updated.method, updated.json_body) == ('PATCH', {'name': 'Renamed'})
    assert updated.url.endswith('/me/calendars/new')
    assert (deleted.method, deleted.url.endswith('/me/calendars/new')) == ('DELETE', True)


def test_create_calendar_without_color_and_validation() -> None:
    calendar, transport = _calendar()
    transport.enqueue(json_response({}))
    calendar.create_calendar('Team')
    assert transport.requests[0].json_body == {'name': 'Team'}
    with pytest.raises(ValueError, match='name must be a non-empty string'):
        calendar.create_calendar('')
    with pytest.raises(ValueError, match='patch must contain at least one field'):
        calendar.update_calendar('cal', {})


# MARK: - Events


def test_list_events_plain_and_calendar_scoped() -> None:
    calendar, transport = _calendar()
    for _ in range(4):
        transport.enqueue(json_response({'value': []}))
    calendar.list_events()
    calendar.list_events(calendar_id='cal-1')
    calendar.list_events(start='2026-05-01T00:00:00Z', end='2026-05-02T00:00:00Z')
    calendar.list_events(
        calendar_id={'id': 'cal-2'},
        start='2026-05-01T00:00:00Z',
        end='2026-05-02T00:00:00Z',
        top=5,
        filter="subject eq 'x'",
    )
    plain, scoped, view, scoped_view = transport.requests
    base = 'https://graph.microsoft.com/v1.0'
    assert plain.url == f'{base}/me/events'
    assert plain.params == {'$top': 25}
    assert scoped.url == f'{base}/me/calendars/cal-1/events'
    assert view.url == f'{base}/me/calendarView'
    assert view.params == {
        '$top': 25,
        'startDateTime': '2026-05-01T00:00:00Z',
        'endDateTime': '2026-05-02T00:00:00Z',
    }
    assert scoped_view.url == f'{base}/me/calendars/cal-2/calendarView'
    assert scoped_view.params['$filter'] == "subject eq 'x'"
    assert scoped_view.params['$top'] == 5


def test_list_events_with_only_start_uses_events_path() -> None:
    calendar, transport = _calendar()
    transport.enqueue(json_response({'value': []}))
    calendar.list_events(start='2026-05-01T00:00:00Z')
    request = transport.requests[0]
    assert request.url.endswith('/me/events')
    assert request.params['startDateTime'] == '2026-05-01T00:00:00Z'
    assert 'endDateTime' not in request.params


@pytest.mark.parametrize('top', [0, 1001])
def test_list_events_validates_top(top: int) -> None:
    calendar, transport = _calendar()
    with pytest.raises(ValueError, match='top must be between 1 and 1000'):
        calendar.list_events(top=top)
    assert transport.requests == []


def test_list_events_raw_payload_when_metadata_disabled() -> None:
    calendar, transport = _calendar()
    raw = {'value': [{'id': 'e1', 'subject': 'S'}], '@odata.context': 'ctx'}
    transport.enqueue(json_response(raw))
    assert calendar.list_events(include_metadata=False) == raw


def test_list_events_summary_full_shape() -> None:
    calendar, transport = _calendar()
    transport.enqueue(
        json_response(
            {
                'value': [
                    {
                        'id': 'evt-1',
                        'iCalUId': 'ical-1',
                        'subject': 'Planning',
                        'start': {'dateTime': '2026-05-14T15:00:00', 'timeZone': 'UTC'},
                        'end': {'dateTime': '2026-05-14T16:00:00', 'timeZone': 'UTC'},
                        'location': {'displayName': 'Room 4'},
                        'organizer': {
                            'emailAddress': {'name': 'Alice', 'address': 'alice@example.test'}
                        },
                        'attendees': [
                            {'emailAddress': {'address': 'bob@example.test'}},
                            {'emailAddress': {'address': 7}},
                            {'emailAddress': 'nope'},
                            'nope',
                        ],
                        'isOnlineMeeting': True,
                        'isAllDay': True,
                    },
                    'not-a-dict',
                    {
                        'id': 'evt-3',
                        'organizer': {'emailAddress': {'address': 'only@example.test'}},
                    },
                ],
                '@odata.nextLink': 'https://graph.microsoft.com/v1.0/more',
            }
        )
    )
    result = calendar.list_events(include_ids=True)
    first, second = result['events']
    assert first == {
        'event_ref': 'event_1',
        'subject': 'Planning',
        'start_time': '2026-05-14T15:00:00',
        'end_time': '2026-05-14T16:00:00',
        'location': 'Room 4',
        'organizer': 'Alice <alice@example.test>',
        'attendees': ['bob@example.test'],
        'is_online_meeting': True,
        'is_all_day': True,
        'event_id': 'evt-1',
        'i_cal_uid': 'ical-1',
    }
    assert second['event_ref'] == 'event_3'
    assert second['organizer'] == 'only@example.test'
    assert second['event_id'] == 'evt-3'
    assert 'i_cal_uid' not in second
    assert result['nextLink'] == 'https://graph.microsoft.com/v1.0/more'


def test_list_events_summary_handles_malformed_fields_and_hides_ids() -> None:
    calendar, transport = _calendar()
    transport.enqueue(
        json_response(
            {
                'value': [
                    {
                        'id': 'evt-1',
                        'start': 'bad',
                        'end': ['bad'],
                        'location': 'bad',
                        'organizer': 'bad',
                        'attendees': 'bad',
                    },
                    {'organizer': {'emailAddress': 'bad'}},
                    {'organizer': {'emailAddress': {'name': 'Nameless'}}},
                ]
            }
        )
    )
    result = calendar.list_events()
    assert 'nextLink' not in result
    first, second, third = result['events']
    assert first['start_time'] == ''
    assert first['end_time'] == ''
    assert first['location'] == ''
    assert first['organizer'] == ''
    assert first['attendees'] == []
    assert first['is_online_meeting'] is False
    assert 'event_id' not in first
    assert second['organizer'] == ''
    assert third['organizer'] == 'Nameless'


def test_list_events_non_list_value_yields_no_events() -> None:
    calendar, transport = _calendar()
    transport.enqueue(json_response({'value': 'oops'}))
    assert calendar.list_events() == {'events': []}


def test_get_create_update_delete_event() -> None:
    calendar, transport = _calendar()
    transport.enqueue(json_response({'id': 'evt-1'}))
    transport.enqueue(json_response({'id': 'evt-2'}))
    transport.enqueue(json_response({'id': 'evt-2'}))
    transport.enqueue(json_response({'id': 'evt-3'}))
    transport.enqueue(json_response({}, status=204))
    calendar.get_event({'event_id': 'evt-1'})
    calendar.create_event(
        'Sync',
        start={'dateTime': '2026-05-14T15:00:00', 'timeZone': 'UTC'},
        end={'dateTime': '2026-05-14T16:00:00', 'timeZone': 'UTC'},
        body={'contentType': 'text', 'content': 'Agenda'},
        attendees=[{'emailAddress': {'address': 'bob@example.test'}}],
        location={'displayName': 'Room 4'},
        calendar_id={'id': 'cal-9'},
    )
    calendar.create_event(
        'Plain',
        start={'dateTime': 'a', 'timeZone': 'UTC'},
        end={'dateTime': 'b', 'timeZone': 'UTC'},
    )
    calendar.update_event(['', {'id': 'evt-3'}], {'subject': 'New'})
    result = calendar.delete_event('evt-3')
    got, created, plain, updated, deleted = transport.requests
    assert got.url.endswith('/me/events/evt-1')
    assert created.url.endswith('/me/calendars/cal-9/events')
    assert created.json_body == {
        'subject': 'Sync',
        'start': {'dateTime': '2026-05-14T15:00:00', 'timeZone': 'UTC'},
        'end': {'dateTime': '2026-05-14T16:00:00', 'timeZone': 'UTC'},
        'body': {'contentType': 'text', 'content': 'Agenda'},
        'attendees': [{'emailAddress': {'address': 'bob@example.test'}}],
        'location': {'displayName': 'Room 4'},
    }
    assert plain.url.endswith('/me/events')
    assert set(plain.json_body) == {'subject', 'start', 'end'}
    assert (updated.method, updated.url.endswith('/me/events/evt-3')) == ('PATCH', True)
    assert updated.json_body == {'subject': 'New'}
    assert deleted.method == 'DELETE'
    assert result == {'deleted': True, 'status': 204}


def test_event_validation_errors() -> None:
    calendar, transport = _calendar()
    start: dict[str, Any] = {'dateTime': 'a', 'timeZone': 'UTC'}
    with pytest.raises(ValueError, match='subject must be a non-empty string'):
        calendar.create_event('', start=start, end=start)
    with pytest.raises(ValueError, match='patch must be a non-empty dict'):
        calendar.update_event('evt', {})
    with pytest.raises(ValueError, match='event_id must be a non-empty string'):
        calendar.get_event('')
    with pytest.raises(ValueError, match="'event_id' or 'id'"):
        calendar.get_event({'id': ''})
    with pytest.raises(ValueError, match='no valid event id found in list'):
        calendar.get_event(['', {}])
    with pytest.raises(ValueError, match='string, dict, or list with an id'):
        calendar.get_event(5)
    assert transport.requests == []


def test_list_event_instances() -> None:
    calendar, transport = _calendar()
    transport.enqueue(json_response({'value': [{'id': 'i1', 'subject': 'Standup'}]}))
    transport.enqueue(json_response({'value': [{'id': 'i1'}]}))
    summary = calendar.list_event_instances(
        {'id': 'series'}, '2026-05-01T00:00:00Z', '2026-05-31T00:00:00Z', top=3
    )
    raw = calendar.list_event_instances(
        'series', 's', 'e', include_metadata=False, include_ids=True
    )
    first = transport.requests[0]
    assert first.url.endswith('/me/events/series/instances')
    assert first.params == {
        'startDateTime': '2026-05-01T00:00:00Z',
        'endDateTime': '2026-05-31T00:00:00Z',
        '$top': 3,
    }
    assert summary['events'][0]['subject'] == 'Standup'
    assert raw == {'value': [{'id': 'i1'}]}
    with pytest.raises(ValueError, match='top must be between 1 and 1000'):
        calendar.list_event_instances('series', 's', 'e', top=0)


def test_respond_cancel_forward() -> None:
    calendar, transport = _calendar()
    for _ in range(4):
        transport.enqueue(json_response({}, status=202))
    responded = calendar.respond_to_event('evt', 'accept')
    declined = calendar.respond_to_event(
        'evt', 'decline', comment='Out of office', send_response=False
    )
    cancelled = calendar.cancel_event('evt', comment='Moved')
    bare_cancel = calendar.cancel_event('evt')
    assert responded == {'responded': True, 'response': 'accept', 'status': 202}
    assert declined['response'] == 'decline'
    assert cancelled == {'cancelled': True, 'status': 202}
    assert bare_cancel == {'cancelled': True, 'status': 202}
    accept, decline, cancel, bare = transport.requests
    assert accept.url.endswith('/me/events/evt/accept')
    assert accept.json_body == {'sendResponse': True}
    assert decline.json_body == {'sendResponse': False, 'comment': 'Out of office'}
    assert cancel.url.endswith('/me/events/evt/cancel')
    assert cancel.json_body == {'comment': 'Moved'}
    assert bare.json_body is None


def test_respond_validates_response_word() -> None:
    calendar, transport = _calendar()
    with pytest.raises(ValueError, match='accept, decline, tentativelyAccept'):
        calendar.respond_to_event('evt', 'maybe')
    assert transport.requests == []


def test_forward_event() -> None:
    calendar, transport = _calendar()
    transport.enqueue(json_response({}, status=202))
    transport.enqueue(json_response({}, status=202))
    assert calendar.forward_event('evt', ['a@example.test'], comment='FYI') == {
        'forwarded': True,
        'status': 202,
    }
    calendar.forward_event('evt', ['b@example.test'])
    with_comment, without = transport.requests
    assert with_comment.url.endswith('/me/events/evt/forward')
    assert with_comment.json_body == {
        'toRecipients': [{'emailAddress': {'address': 'a@example.test'}}],
        'comment': 'FYI',
    }
    assert 'comment' not in without.json_body
    with pytest.raises(ValueError, match='to_recipients must be non-empty'):
        calendar.forward_event('evt', [])


# MARK: - Scheduling


def test_find_meeting_times_payload_and_validation() -> None:
    calendar, transport = _calendar()
    transport.enqueue(json_response({'meetingTimeSuggestions': []}))
    transport.enqueue(json_response({'meetingTimeSuggestions': []}))
    calendar.find_meeting_times(attendees=['a@example.test'])
    calendar.find_meeting_times(
        attendees=['a@example.test', 'b@example.test'],
        meeting_duration_minutes=45,
        time_constraint={'timeslots': []},
        location_constraint={'isRequired': False},
        max_candidates=3,
    )
    default, full = transport.requests
    assert default.url.endswith('/me/findMeetingTimes')
    assert default.json_body == {
        'attendees': [{'emailAddress': {'address': 'a@example.test'}, 'type': 'required'}],
        'meetingDuration': 'PT30M',
        'maxCandidates': 10,
    }
    assert full.json_body['meetingDuration'] == 'PT45M'
    assert full.json_body['maxCandidates'] == 3
    assert full.json_body['timeConstraint'] == {'timeslots': []}
    assert full.json_body['locationConstraint'] == {'isRequired': False}
    with pytest.raises(ValueError, match='at least one address'):
        calendar.find_meeting_times(attendees=[])
    for minutes in (4, 1441):
        with pytest.raises(ValueError, match='between 5 and 1440'):
            calendar.find_meeting_times(
                attendees=['a@example.test'], meeting_duration_minutes=minutes
            )


def test_free_busy_payload_and_validation() -> None:
    calendar, transport = _calendar()
    transport.enqueue(json_response({'value': []}))
    calendar.free_busy(
        '2026-05-14T00:00:00', '2026-05-15T00:00:00', ['a@example.test'], interval=15
    )
    request = transport.requests[0]
    assert request.method == 'POST'
    assert request.url.endswith('/me/calendar/getSchedule')
    assert request.json_body == {
        'schedules': ['a@example.test'],
        'startTime': {'dateTime': '2026-05-14T00:00:00', 'timeZone': 'UTC'},
        'endTime': {'dateTime': '2026-05-15T00:00:00', 'timeZone': 'UTC'},
        'availabilityViewInterval': 15,
    }
    with pytest.raises(ValueError, match='at least one principal'):
        calendar.free_busy('a', 'b', [])
    for interval in (4, 1441):
        with pytest.raises(ValueError, match='between 5 and 1440 minutes'):
            calendar.free_busy('a', 'b', ['x'], interval=interval)


def test_interval_and_duration_bounds_are_inclusive() -> None:
    calendar, transport = _calendar()
    for _ in range(4):
        transport.enqueue(json_response({}))
    for minutes in (5, 1440):
        calendar.free_busy('a', 'b', ['x'], interval=minutes)
        calendar.find_meeting_times(attendees=['x'], meeting_duration_minutes=minutes)
    assert len(transport.requests) == 4
    assert transport.requests[2].json_body['availabilityViewInterval'] == 1440
    assert transport.requests[3].json_body['meetingDuration'] == 'PT1440M'
