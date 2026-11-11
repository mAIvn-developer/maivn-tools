# pyright: strict
"""Characterization of the PagerDuty tools: REST vs Events routing, summaries, validation."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.pagerduty import PagerDutyToolSet
from maivn_tools.testing import MockTransport, json_response

API = 'https://api.pagerduty.com'
EVENTS = 'https://events.pagerduty.com'


def _pd(
    *, from_email: str | None = 'oncall@example.test', routing_key: str | None = 'rk-fake'
) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return (
        PagerDutyToolSet(
            api_key='pd-key-fake',
            from_email=from_email,
            events_routing_key=routing_key,
            transport=transport,
        ),
        transport,
    )


# MARK: - Construction and routing


def test_rest_calls_use_token_auth_and_events_calls_do_not() -> None:
    pd, transport = _pd()
    transport.enqueue(json_response({'incidents': []}))
    transport.enqueue(json_response({'status': 'success'}))
    pd.list_incidents()
    pd.trigger_event(summary='Disk full', source='web-1')
    rest, events = transport.requests
    assert rest.headers['Authorization'].startswith('Token token=')
    assert rest.headers['Authorization'].endswith('pd-key-fake')
    assert rest.headers['Accept'] == 'application/vnd.pagerduty+json;version=2'
    assert 'Authorization' not in events.headers
    assert events.url == f'{EVENTS}/v2/enqueue'
    assert pd.client is pd.client
    with pytest.raises(ValueError, match='api_key is required'):
        PagerDutyToolSet(api_key='')


# MARK: - Incident listing and ids


def test_list_incidents_parameters_and_summary() -> None:
    pd, transport = _pd()
    body = {
        'incidents': [
            {
                'id': 'PABC',
                'incident_number': 12,
                'title': 'Down',
                'status': 'triggered',
                'urgency': 'high',
                'service': {'summary': 'API'},
            },
            'junk',
            {'summary': 'fallback title', 'service': 'bad'},
        ],
        'more': True,
    }
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response({'incidents': None}))
    result = pd.list_incidents(
        statuses=['triggered', 'acknowledged'],
        service_ids=['PS1'],
        limit=10,
        offset=5,
        include_ids=True,
    )
    raw = pd.list_incidents(include_metadata=False, limit=200)
    empty = pd.list_incidents()
    first, second, third = transport.requests
    assert first.url == f'{API}/incidents'
    assert first.params == {
        'limit': 10,
        'offset': 5,
        'statuses[]': ['triggered', 'acknowledged'],
        'service_ids[]': ['PS1'],
    }
    assert second.params == {'limit': 200, 'offset': 0}
    assert third.params['limit'] == 25
    assert raw == body
    assert result['more'] is True
    assert result['incidents'][0] == {
        'incident_ref': 'incident_1',
        'incident_number': 12,
        'title': 'Down',
        'status': 'triggered',
        'urgency': 'high',
        'created_at': '',
        'service_name': 'API',
        'incident_id': 'PABC',
    }
    assert result['incidents'][1]['title'] == 'fallback title'
    assert result['incidents'][1]['service_name'] == ''
    assert result['incidents'][1]['incident_ref'] == 'incident_3'
    assert empty == {'incidents': [], 'more': False}
    for bad in (0, 201):
        with pytest.raises(ValueError, match='limit must be between 1 and 200'):
            pd.list_incidents(limit=bad)


def test_incident_id_shapes_and_failures() -> None:
    pd, transport = _pd()
    for _ in range(4):
        transport.enqueue(json_response({'incident': {}}))
    pd.get_incident('PABC')
    pd.get_incident({'incident_id': 'PDEF', 'id': 'ignored'})
    pd.get_incident({'id': 'PGHI'})
    pd.get_incident([{'id': 'PJKL'}])
    assert [r.url.rsplit('/', 1)[1] for r in transport.requests] == ['PABC', 'PDEF', 'PGHI', 'PJKL']
    bad_ids: list[Any] = ['', {}, {'id': ''}, [], 7, None]
    for bad in bad_ids:
        with pytest.raises(ValueError, match='incident_id'):
            pd.get_incident(bad)
    assert len(transport.requests) == 4


# MARK: - Incident mutations


def test_update_incident_body_and_sender() -> None:
    pd, transport = _pd()
    transport.enqueue(json_response({'incident': {}}))
    transport.enqueue(json_response({'incident': {}}))
    transport.enqueue(json_response({'incident': {}}))
    pd.update_incident(
        'PABC',
        status='resolved',
        assignments=[{'assignee': {'id': 'PU1', 'type': 'user_reference'}}],
        priority_id='PRI1',
        resolution='fixed',
    )
    pd.update_incident('PABC', resolution='noted')
    pd.acknowledge_incident({'id': 'PDEF'})
    full, resolution_only, acknowledged = transport.requests
    assert (full.method, full.url) == ('PUT', f'{API}/incidents/PABC')
    assert full.headers['From'] == 'oncall@example.test'
    assert full.json_body == {
        'incident': {
            'type': 'incident_reference',
            'status': 'resolved',
            'assignments': [{'assignee': {'id': 'PU1', 'type': 'user_reference'}}],
            'priority': {'id': 'PRI1', 'type': 'priority_reference'},
            'resolution': 'fixed',
        }
    }
    assert resolution_only.json_body == {
        'incident': {'type': 'incident_reference', 'resolution': 'noted'}
    }
    assert acknowledged.json_body['incident']['status'] == 'acknowledged'


def test_update_and_create_incident_validation() -> None:
    pd, transport = _pd()
    with pytest.raises(ValueError, match='at least one update field is required'):
        pd.update_incident('PABC')
    with pytest.raises(ValueError, match='title and service_id are required'):
        pd.create_incident(title='', service_id='PS1')
    with pytest.raises(ValueError, match='urgency must be high or low'):
        pd.create_incident(title='t', service_id='PS1', urgency='urgent')
    assert transport.requests == []
    no_sender, no_sender_transport = _pd(from_email=None)
    with pytest.raises(ValueError, match='from_email must be set'):
        no_sender.update_incident('PABC', status='resolved')
    with pytest.raises(ValueError, match='from_email must be set'):
        no_sender.create_incident(title='t', service_id='PS1')
    assert no_sender_transport.requests == []


def test_create_incident_body() -> None:
    pd, transport = _pd()
    transport.enqueue(json_response({'incident': {}}))
    transport.enqueue(json_response({'incident': {}}))
    pd.create_incident(title='Down', service_id='PS1')
    pd.create_incident(
        title='Down', service_id='PS1', urgency='low', body='Details', priority_id='PRI1'
    )
    minimal, full = transport.requests
    assert minimal.url == f'{API}/incidents'
    assert minimal.headers['From'] == 'oncall@example.test'
    assert minimal.json_body == {
        'incident': {
            'type': 'incident',
            'title': 'Down',
            'service': {'id': 'PS1', 'type': 'service_reference'},
            'urgency': 'high',
        }
    }
    assert full.json_body['incident']['urgency'] == 'low'
    assert full.json_body['incident']['body'] == {'type': 'incident_body', 'details': 'Details'}
    assert full.json_body['incident']['priority'] == {'id': 'PRI1', 'type': 'priority_reference'}


# MARK: - Events API


def test_trigger_and_resolve_event_bodies() -> None:
    pd, transport = _pd()
    for _ in range(3):
        transport.enqueue(json_response({'status': 'success'}))
    pd.trigger_event(summary='Disk full', source='web-1')
    pd.trigger_event(
        summary='Disk full',
        source='web-1',
        severity='critical',
        dedup_key='dedup-1',
        custom_details={'disk': '/dev/sda1'},
    )
    pd.resolve_event('dedup-1')
    minimal, full, resolve = transport.requests
    assert minimal.json_body == {
        'routing_key': 'rk-fake',
        'event_action': 'trigger',
        'payload': {'summary': 'Disk full', 'source': 'web-1', 'severity': 'error'},
    }
    assert full.json_body['dedup_key'] == 'dedup-1'
    assert full.json_body['payload']['custom_details'] == {'disk': '/dev/sda1'}
    assert full.json_body['payload']['severity'] == 'critical'
    assert resolve.json_body == {
        'routing_key': 'rk-fake',
        'event_action': 'resolve',
        'dedup_key': 'dedup-1',
    }


def test_event_validation() -> None:
    pd, transport = _pd()
    with pytest.raises(ValueError, match='summary and source are required'):
        pd.trigger_event(summary='', source='x')
    with pytest.raises(ValueError, match='severity must be critical/error/warning/info'):
        pd.trigger_event(summary='s', source='x', severity='fatal')
    with pytest.raises(ValueError, match='dedup_key is required'):
        pd.resolve_event('')
    assert transport.requests == []
    keyless, keyless_transport = _pd(routing_key=None)
    with pytest.raises(ValueError, match='events_routing_key must be set'):
        keyless.trigger_event(summary='s', source='x')
    with pytest.raises(ValueError, match='events_routing_key must be set'):
        keyless.resolve_event('d')
    assert keyless_transport.requests == []


# MARK: - Services, schedules, on-calls, users


def test_services_schedules_and_users_listings() -> None:
    pd, transport = _pd()
    transport.enqueue(
        json_response(
            {
                'services': [
                    {'id': 'PS1', 'summary': 'API', 'status': 'active'},
                    'junk',
                    {'name': 'DB'},
                ],
                'more': True,
            }
        )
    )
    transport.enqueue(
        json_response(
            {
                'schedules': [
                    {'id': 'PSC1', 'name': 'Primary', 'time_zone': 'UTC'},
                    'junk',
                    {'summary': 'S'},
                ]
            }
        )
    )
    transport.enqueue(
        json_response(
            {
                'users': [
                    {'id': 'PU1', 'name': 'Ann', 'email': 'a@example.test'},
                    'junk',
                    {'summary': 'U'},
                ]
            }
        )
    )
    for _ in range(3):
        transport.enqueue(json_response({'services': [], 'schedules': [], 'users': []}))
    services = pd.list_services(limit=5, offset=2, include_ids=True)
    schedules = pd.list_schedules(include_ids=True)
    users = pd.list_users(include_ids=True)
    assert pd.list_services(include_metadata=False) == {
        'services': [],
        'schedules': [],
        'users': [],
    }
    assert pd.list_schedules(include_metadata=False)['schedules'] == []
    assert pd.list_users(include_metadata=False)['users'] == []
    assert transport.requests[0].url == f'{API}/services'
    assert transport.requests[0].params == {'limit': 5, 'offset': 2}
    assert services['services'][0]['service_id'] == 'PS1'
    assert services['services'][0]['name'] == 'API'
    assert services['services'][1]['service_ref'] == 'service_3'
    assert services['services'][1]['name'] == 'DB'
    assert services['more'] is True
    assert schedules['schedules'][0]['schedule_id'] == 'PSC1'
    assert schedules['schedules'][1]['name'] == 'S'
    assert schedules['more'] is False
    assert users['users'][0]['email'] == 'a@example.test'
    assert users['users'][1]['name'] == 'U'
    assert users['users'][0]['user_id'] == 'PU1'
    for bad in (0, 101):
        with pytest.raises(ValueError, match='limit must be between 1 and 100'):
            pd.list_services(limit=bad)
        with pytest.raises(ValueError, match='limit must be between 1 and 100'):
            pd.list_schedules(limit=bad)
        with pytest.raises(ValueError, match='limit must be between 1 and 100'):
            pd.list_users(limit=bad)


def test_summaries_hide_ids_by_default() -> None:
    pd, transport = _pd()
    transport.enqueue(json_response({'services': [{'id': 'PS1'}]}))
    transport.enqueue(json_response({'schedules': [{'id': 'PSC1'}]}))
    transport.enqueue(json_response({'users': [{'id': 'PU1'}]}))
    transport.enqueue(json_response({'incidents': [{'id': 'PI1'}]}))
    assert 'service_id' not in pd.list_services()['services'][0]
    assert 'schedule_id' not in pd.list_schedules()['schedules'][0]
    assert 'user_id' not in pd.list_users()['users'][0]
    assert 'incident_id' not in pd.list_incidents()['incidents'][0]


def test_on_call_listing() -> None:
    pd, transport = _pd()
    body = {
        'oncalls': [
            {
                'user': {'id': 'PU1', 'summary': 'Ann'},
                'schedule': {'id': 'PSC1', 'summary': 'Primary'},
                'escalation_level': 1,
                'start': 's',
                'end': 'e',
            },
            'junk',
            {'user': 'bad', 'schedule': 'bad'},
        ]
    }
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response({}))
    transport.enqueue(json_response(body))
    result = pd.list_on_calls(
        schedule_ids=['PSC1'], since='2026-05-01', until='2026-05-02', include_ids=True
    )
    plain = pd.list_on_calls()
    empty = pd.list_on_calls()
    raw = pd.list_on_calls(include_metadata=False)
    first, second, _, _ = transport.requests
    assert first.url == f'{API}/oncalls'
    assert first.params == {
        'schedule_ids[]': ['PSC1'],
        'since': '2026-05-01',
        'until': '2026-05-02',
    }
    assert second.params == {}
    assert result['oncalls'][0] == {
        'oncall_ref': 'oncall_1',
        'user_name': 'Ann',
        'escalation_level': 1,
        'schedule_name': 'Primary',
        'start': 's',
        'end': 'e',
        'user_id': 'PU1',
        'schedule_id': 'PSC1',
    }
    assert result['oncalls'][1]['oncall_ref'] == 'oncall_3'
    assert result['oncalls'][1]['user_name'] == ''
    assert 'user_id' not in plain['oncalls'][0]
    assert empty == {'oncalls': []}
    assert raw == body
