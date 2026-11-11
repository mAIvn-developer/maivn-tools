# pyright: strict
"""Characterization of the Statuspage tools: page scoping, id coercion, summaries."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.statuspage import StatuspageToolSet
from maivn_tools.testing import MockTransport, json_response

PAGE = 'https://api.statuspage.io/v1/pages/pg1'


def _sp() -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return StatuspageToolSet(api_key='sp-fake', page_id='pg1', transport=transport), transport


# MARK: - Construction


def test_constructor_auth_and_page_scoping() -> None:
    with pytest.raises(ValueError, match='api_key and page_id are required'):
        StatuspageToolSet(api_key='', page_id='pg1')
    with pytest.raises(ValueError, match='api_key and page_id are required'):
        StatuspageToolSet(api_key='k', page_id='')
    sp, transport = _sp()
    transport.enqueue(json_response({'id': 'pg1'}))
    sp.get_page()
    request = transport.requests[0]
    assert request.url == PAGE
    assert request.headers['Authorization'] == 'OAuth sp-fake'
    custom_transport = MockTransport()
    custom_transport.enqueue(json_response({}))
    StatuspageToolSet(
        api_key='k', page_id='p', base_url='https://sp.example.test/', transport=custom_transport
    ).get_page()
    assert custom_transport.requests[0].url == 'https://sp.example.test/v1/pages/p'
    assert sp.client is sp.client


# MARK: - Components


def test_component_listing() -> None:
    sp, transport = _sp()
    body = [
        {'id': 'c1', 'name': 'API', 'status': 'operational', 'group_id': 'g1'},
        'junk',
        {},
    ]
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response({'unexpected': True}))
    result = sp.list_components(include_ids=True)
    plain = sp.list_components()
    raw = sp.list_components(include_metadata=False)
    odd = sp.list_components()
    assert transport.requests[0].url == f'{PAGE}/components'
    assert result['components'][0] == {
        'component_ref': 'component_1',
        'name': 'API',
        'status': 'operational',
        'description': '',
        'group_id': 'g1',
        'component_id': 'c1',
    }
    assert result['components'][1]['component_ref'] == 'component_3'
    assert 'component_id' not in plain['components'][0]
    assert raw == body
    assert odd == {'components': []}


def test_component_listing_caps_summaries() -> None:
    sp, transport = _sp()
    transport.enqueue(json_response([{'id': f'c{i}'} for i in range(40)]))
    assert len(sp.list_components()['components']) == 25


def test_component_updates() -> None:
    sp, transport = _sp()
    for _ in range(3):
        transport.enqueue(json_response({'id': 'c1'}))
    sp.update_component('c1', status='major_outage')
    sp.update_component({'component_id': 'c1'}, name='New', description='Desc')
    sp.update_component([{'id': 'c2'}], status='operational')
    status, named, listed = transport.requests
    assert (status.method, status.url) == ('PATCH', f'{PAGE}/components/c1')
    assert status.json_body == {'component': {'status': 'major_outage'}}
    assert named.json_body == {'component': {'name': 'New', 'description': 'Desc'}}
    assert listed.url == f'{PAGE}/components/c2'
    for status_value in (
        'operational',
        'under_maintenance',
        'degraded_performance',
        'partial_outage',
    ):
        transport.enqueue(json_response({}))
        sp.update_component('c1', status=status_value)
        assert transport.requests[-1].json_body == {'component': {'status': status_value}}
    with pytest.raises(ValueError, match='status must be one of'):
        sp.update_component('c1', status='broken')
    with pytest.raises(ValueError, match='at least one update field is required'):
        sp.update_component('c1')


# MARK: - Incidents


def test_incident_listing() -> None:
    sp, transport = _sp()
    body = [
        {
            'id': 'i1',
            'name': 'Outage',
            'status': 'resolved',
            'impact': 'major',
            'shortlink': 'https://stspg.io/abc',
        },
        'junk',
        {},
    ]
    for _ in range(4):
        transport.enqueue(json_response(body))
    transport.enqueue(json_response({'unexpected': True}))
    result = sp.list_incidents(q='outage', page=2, per_page=10, include_ids=True)
    plain = sp.list_incidents()
    capped = sp.list_incidents(per_page=100)
    raw = sp.list_incidents(include_metadata=False, per_page=100)
    odd = sp.list_incidents()
    first, second, third, fourth, _ = transport.requests
    assert first.url == f'{PAGE}/incidents'
    assert first.params == {'page': 2, 'per_page': 10, 'q': 'outage'}
    assert second.params == {'page': 1, 'per_page': 25}
    assert third.params['per_page'] == 25
    assert fourth.params['per_page'] == 100
    assert result['incidents'][0]['incident_id'] == 'i1'
    assert result['incidents'][0]['shortlink'] == 'https://stspg.io/abc'
    assert result['incidents'][1]['incident_ref'] == 'incident_3'
    assert 'incident_id' not in plain['incidents'][0]
    assert len(capped['incidents']) == 2
    assert raw == body
    assert odd == {'incidents': []}
    for bad in (0, 101):
        with pytest.raises(ValueError, match='per_page must be between 1 and 100'):
            sp.list_incidents(per_page=bad)


def test_incident_creation_updates_and_deletion() -> None:
    sp, transport = _sp()
    for _ in range(5):
        transport.enqueue(json_response({'id': 'i1'}))
    transport.enqueue(json_response({}, status=204))
    sp.create_incident(name='Outage')
    sp.create_incident(
        name='Degraded',
        status='identified',
        impact_override='minor',
        body='Looking into it',
        component_ids=['c1'],
    )
    sp.update_incident('i1', status='resolved')
    sp.update_incident({'incident_id': 'i1'}, body='Fixed', impact_override='none')
    sp.schedule_maintenance(name='Upgrade', scheduled_for='t1', scheduled_until='t2')
    deleted = sp.delete_incident({'id': 'i1'})
    minimal, full, resolved, body_update, maintenance, delete = transport.requests
    assert minimal.url == f'{PAGE}/incidents'
    assert minimal.json_body == {'incident': {'name': 'Outage', 'status': 'investigating'}}
    assert full.json_body == {
        'incident': {
            'name': 'Degraded',
            'status': 'identified',
            'impact_override': 'minor',
            'body': 'Looking into it',
            'component_ids': ['c1'],
        }
    }
    assert (resolved.method, resolved.url) == ('PATCH', f'{PAGE}/incidents/i1')
    assert resolved.json_body == {'incident': {'status': 'resolved'}}
    assert body_update.json_body == {'incident': {'body': 'Fixed', 'impact_override': 'none'}}
    assert maintenance.json_body == {
        'incident': {
            'name': 'Upgrade',
            'status': 'scheduled',
            'scheduled_for': 't1',
            'scheduled_until': 't2',
            'scheduled_auto_in_progress': True,
            'scheduled_auto_completed': True,
        }
    }
    assert (delete.method, delete.url) == ('DELETE', f'{PAGE}/incidents/i1')
    assert deleted == {'incident_id': 'i1', 'deleted': True, 'status': 204}
    with pytest.raises(ValueError, match='name is required'):
        sp.create_incident(name='')
    with pytest.raises(ValueError, match='invalid status'):
        sp.create_incident(name='x', status='open')
    with pytest.raises(ValueError, match='at least one update field is required'):
        sp.update_incident('i1')


def test_maintenance_options() -> None:
    sp, transport = _sp()
    transport.enqueue(json_response({'id': 'i2'}))
    sp.schedule_maintenance(
        name='Upgrade',
        scheduled_for='t1',
        scheduled_until='t2',
        body='Details',
        component_ids=['c1'],
        auto_in_progress=False,
        auto_completed=False,
    )
    incident = transport.requests[0].json_body['incident']
    assert incident['scheduled_auto_in_progress'] is False
    assert incident['scheduled_auto_completed'] is False
    assert incident['body'] == 'Details'
    assert incident['component_ids'] == ['c1']
    with pytest.raises(ValueError, match='name, scheduled_for, and scheduled_until are required'):
        sp.schedule_maintenance(name='x', scheduled_for='', scheduled_until='t2')


_BAD_IDS: list[Any] = ['', {}, {'id': ''}, [], 5, None]


@pytest.mark.parametrize('candidate', _BAD_IDS)
def test_incident_id_failures(candidate: Any) -> None:
    sp, transport = _sp()
    with pytest.raises(ValueError, match='incident_id'):
        sp.delete_incident(candidate)
    assert transport.requests == []


# MARK: - Subscribers


def test_subscriber_listing_maps_per_page_to_limit() -> None:
    sp, transport = _sp()
    body = [
        {'id': 's1', 'mode': 'email', 'email': 'a@example.test'},
        'junk',
        {},
    ]
    for _ in range(4):
        transport.enqueue(json_response(body))
    transport.enqueue(json_response({'unexpected': True}))
    result = sp.list_subscribers(type='confirmed', page=2, per_page=10, include_ids=True)
    plain = sp.list_subscribers()
    capped = sp.list_subscribers(per_page=100)
    raw = sp.list_subscribers(include_metadata=False, per_page=100)
    odd = sp.list_subscribers()
    first, second, third, fourth, _ = transport.requests
    assert first.url == f'{PAGE}/subscribers'
    assert first.params == {'page': 2, 'limit': 10, 'type': 'confirmed'}
    assert second.params == {'page': 1, 'limit': 25}
    assert third.params['limit'] == 25
    assert fourth.params['limit'] == 100
    assert result['subscribers'][0] == {
        'subscriber_ref': 'subscriber_1',
        'mode': 'email',
        'email': 'a@example.test',
        'phone_number': '',
        'endpoint': '',
        'quarantined_at': '',
        'subscriber_id': 's1',
    }
    assert result['subscribers'][1]['subscriber_ref'] == 'subscriber_3'
    assert 'subscriber_id' not in plain['subscribers'][0]
    assert len(capped['subscribers']) == 2
    assert raw == body
    assert odd == {'subscribers': []}
    for bad in (0, 101):
        with pytest.raises(ValueError, match='per_page must be between 1 and 100'):
            sp.list_subscribers(per_page=bad)


@pytest.mark.parametrize(
    'status', ['investigating', 'identified', 'monitoring', 'resolved', 'scheduled']
)
def test_every_documented_incident_status_is_accepted(status: str) -> None:
    sp, transport = _sp()
    transport.enqueue(json_response({'incident': {}}))
    sp.create_incident(name='Outage', status=status)
    assert transport.requests[0].json_body['incident']['status'] == status
