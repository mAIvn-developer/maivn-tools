# pyright: strict
"""Characterization of the ServiceNow Table API tools: request shapes and validation."""

from __future__ import annotations

import base64
from typing import Any

import pytest

from maivn_tools.connectors.servicenow import ServiceNowToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://acme.service-now.example'
SYS_ID = 'a' * 32


def _now() -> tuple[ServiceNowToolSet, MockTransport]:
    transport = MockTransport()
    return (
        ServiceNowToolSet(
            instance_url=f'{BASE}/', username='svc-user', password='fake-pass', transport=transport
        ),
        transport,
    )


# MARK: - Construction


def test_constructor_requires_credentials_and_uses_basic_auth() -> None:
    with pytest.raises(ValueError, match='instance_url is required'):
        ServiceNowToolSet(instance_url='', username='u', password='p')
    with pytest.raises(ValueError, match='username and password are required'):
        ServiceNowToolSet(instance_url=BASE, username='', password='p')
    with pytest.raises(ValueError, match='username and password are required'):
        ServiceNowToolSet(instance_url=BASE, username='u', password='')
    now, transport = _now()
    transport.enqueue(json_response({'result': []}))
    now.list_records('incident', include_metadata=False)
    request = transport.requests[0]
    expected = base64.b64encode(b'svc-user:fake-pass').decode()
    assert request.headers['Authorization'] == f'Basic {expected}'
    assert request.headers['Accept'] == 'application/json'
    assert request.url == f'{BASE}/api/now/table/incident'
    assert now.client is now.client


# MARK: - list_records


def test_list_records_query_parameters() -> None:
    now, transport = _now()
    for _ in range(4):
        transport.enqueue(json_response({'result': []}))
    now.list_records('incident')
    now.list_records(
        'incident',
        query='active=true',
        fields=['number', 'state'],
        limit=5,
        offset=10,
        order_by='number',
        display_value='all',
    )
    now.list_records('incident', order_by='priority')
    now.list_records('incident', display_value='false')
    plain, full, ordered_only, display = transport.requests
    assert plain.params == {'sysparm_limit': 25, 'sysparm_offset': 0}
    assert full.params == {
        'sysparm_limit': 5,
        'sysparm_offset': 10,
        'sysparm_query': 'active=true^ORDERBYnumber',
        'sysparm_fields': 'number,state',
        'sysparm_display_value': 'all',
    }
    assert ordered_only.params['sysparm_query'] == 'ORDERBYpriority'
    assert display.params['sysparm_display_value'] == 'false'


def test_list_records_validation_happens_before_any_request() -> None:
    now, transport = _now()
    for table in ('', '1bad', 'bad-name', 'a/b', '../etc', 'with space'):
        with pytest.raises(ValueError, match='table must'):
            now.list_records(table)
    for limit in (0, 1001):
        with pytest.raises(ValueError, match='limit must be between 1 and 1000'):
            now.list_records('incident', limit=limit)
    with pytest.raises(ValueError, match='display_value must be true/false/all'):
        now.list_records('incident', display_value='maybe')
    assert transport.requests == []


def test_list_records_summaries_and_raw_passthrough() -> None:
    now, transport = _now()
    payload: dict[str, Any] = {
        'result': [
            {
                'sys_id': 'abc',
                'number': 'INC001',
                'short_description': 'Printer down',
                'state': '2',
                'priority': '1',
                'secret_field': 'not summarized',
            },
            'junk',
            {'number': 'INC002'},
        ]
    }
    transport.enqueue(json_response(payload))
    transport.enqueue(json_response(payload))
    transport.enqueue(json_response({'result': {'not': 'a list'}}))
    summarized = now.list_records('incident')
    assert summarized == {
        'records': [
            {
                'record_ref': 'record_1',
                'table': 'incident',
                'number': 'INC001',
                'short_description': 'Printer down',
                'state': '2',
                'priority': '1',
            },
            {'record_ref': 'record_3', 'table': 'incident', 'number': 'INC002'},
        ]
    }
    with_ids = now.list_records('incident', include_ids=True)
    assert with_ids['records'][0]['sys_id'] == 'abc'
    assert with_ids['records'][1]['sys_id'] == ''
    assert now.list_records('incident') == {'result': {'not': 'a list'}}


def test_list_incidents_is_list_records_on_the_incident_table() -> None:
    now, transport = _now()
    transport.enqueue(json_response({'result': []}))
    now.list_incidents(query='priority=1', limit=3, offset=2, fields=['number'])
    request = transport.requests[0]
    assert request.url == f'{BASE}/api/now/table/incident'
    assert request.params == {
        'sysparm_limit': 3,
        'sysparm_offset': 2,
        'sysparm_query': 'priority=1',
        'sysparm_fields': 'number',
    }


# MARK: - Single records


def test_get_update_delete_resolve_sys_ids_from_many_shapes() -> None:
    now, transport = _now()
    for _ in range(2):
        transport.enqueue(json_response({'result': {}}))
    transport.enqueue(json_response({'result': {}}))
    transport.enqueue(json_response({}, status=204))
    now.get_record('incident', SYS_ID)
    now.get_record('incident', {'id': 'b' * 32}, fields=['number', 'state'], display_value='true')
    now.update_record('incident', [{}, {'sys_id': 'c' * 32}], {'state': '6'})
    deleted = now.delete_record('incident', ({'sys_id': 'd' * 32},))
    plain, with_params, updated, delete = transport.requests
    assert plain.url == f'{BASE}/api/now/table/incident/{SYS_ID}'
    assert plain.params == {}
    assert with_params.url.endswith(f'/incident/{"b" * 32}')
    assert with_params.params == {'sysparm_fields': 'number,state', 'sysparm_display_value': 'true'}
    assert (updated.method, updated.json_body) == ('PATCH', {'state': '6'})
    assert updated.url.endswith(f'/incident/{"c" * 32}')
    assert delete.method == 'DELETE'
    assert deleted == {'sys_id': 'd' * 32, 'deleted': True}


_BAD_SYS_IDS: list[tuple[Any, str]] = [
    ('', 'sys_id must be a non-empty string'),
    ({'sys_id': ''}, 'could not extract ServiceNow sys_id'),
    ({'other': 'x'}, 'could not extract ServiceNow sys_id'),
    ([], 'could not extract ServiceNow sys_id'),
    ([{}, ''], 'could not extract ServiceNow sys_id'),
    (42, 'could not extract ServiceNow sys_id'),
]


@pytest.mark.parametrize(('candidate', 'message'), _BAD_SYS_IDS)
def test_sys_id_resolution_errors(candidate: Any, message: str) -> None:
    now, transport = _now()
    with pytest.raises(ValueError, match=message):
        now.get_record('incident', candidate)
    assert transport.requests == []


def test_record_mutations_validate_their_inputs() -> None:
    now, transport = _now()
    with pytest.raises(ValueError, match='fields must be a non-empty dict'):
        now.create_record('incident', {})
    with pytest.raises(ValueError, match='fields must be a non-empty dict'):
        now.update_record('incident', SYS_ID, {})
    with pytest.raises(ValueError, match='table must'):
        now.create_record('bad table', {'a': 1})
    with pytest.raises(ValueError, match='table must'):
        now.get_record('bad table', SYS_ID)
    with pytest.raises(ValueError, match='table must'):
        now.update_record('bad table', SYS_ID, {'a': 1})
    with pytest.raises(ValueError, match='table must'):
        now.delete_record('bad table', SYS_ID)
    assert transport.requests == []


def test_create_record_posts_fields() -> None:
    now, transport = _now()
    transport.enqueue(json_response({'result': {'sys_id': SYS_ID}}))
    assert now.create_record('problem', {'short_description': 'x'}) == {
        'result': {'sys_id': SYS_ID}
    }
    request = transport.requests[0]
    assert (request.method, request.url) == ('POST', f'{BASE}/api/now/table/problem')
    assert request.json_body == {'short_description': 'x'}


# MARK: - Shortcuts


def test_create_incident_includes_only_supplied_fields() -> None:
    now, transport = _now()
    transport.enqueue(json_response({'result': {}}))
    transport.enqueue(json_response({'result': {}}))
    now.create_incident(short_description='Down')
    now.create_incident(
        short_description='Down',
        description='Details',
        category='network',
        urgency='1',
        impact='2',
        caller_id='u1',
        extra_fields={'location': 'HQ', 'urgency': '3'},
    )
    minimal, full = transport.requests
    assert minimal.json_body == {'short_description': 'Down'}
    assert full.json_body == {
        'short_description': 'Down',
        'description': 'Details',
        'category': 'network',
        'urgency': '3',
        'impact': '2',
        'caller_id': 'u1',
        'location': 'HQ',
    }
    with pytest.raises(ValueError, match='short_description must be a non-empty string'):
        now.create_incident(short_description='')


def test_create_change_request() -> None:
    now, transport = _now()
    transport.enqueue(json_response({'result': {}}))
    transport.enqueue(json_response({'result': {}}))
    now.create_change_request(short_description='Patch')
    now.create_change_request(
        short_description='Patch', type='emergency', description='Why', extra_fields={'risk': '2'}
    )
    plain, full = transport.requests
    assert plain.url == f'{BASE}/api/now/table/change_request'
    assert plain.json_body == {'short_description': 'Patch', 'type': 'normal'}
    assert full.json_body == {
        'short_description': 'Patch',
        'type': 'emergency',
        'description': 'Why',
        'risk': '2',
    }
    with pytest.raises(ValueError, match='short_description must be a non-empty string'):
        now.create_change_request(short_description='')


# MARK: - Aggregation


def test_aggregate_parameters() -> None:
    now, transport = _now()
    transport.enqueue(json_response({'result': {}}))
    transport.enqueue(json_response({'result': {}}))
    now.aggregate('incident', count=False)
    now.aggregate(
        'incident',
        query='active=true',
        group_by=['priority', 'state'],
        avg_fields=['reassignment_count'],
        sum_fields=['business_duration'],
        min_fields=['opened_at'],
        max_fields=['closed_at'],
    )
    bare, full = transport.requests
    assert bare.url == f'{BASE}/api/now/stats/incident'
    assert bare.params == {}
    assert full.params == {
        'sysparm_query': 'active=true',
        'sysparm_group_by': 'priority,state',
        'sysparm_count': 'true',
        'sysparm_avg_fields': 'reassignment_count',
        'sysparm_sum_fields': 'business_duration',
        'sysparm_min_fields': 'opened_at',
        'sysparm_max_fields': 'closed_at',
    }
    with pytest.raises(ValueError, match='table must'):
        now.aggregate('bad table')


# MARK: - Attachments and users


def test_list_attachments_filters() -> None:
    now, transport = _now()
    for _ in range(3):
        transport.enqueue(json_response({'result': []}))
    now.list_attachments()
    now.list_attachments(table='incident', sys_id=SYS_ID, query='file_nameLIKEpdf', limit=5)
    now.list_attachments(sys_id=SYS_ID)
    bare, full, only_id = transport.requests
    assert bare.url == f'{BASE}/api/now/attachment'
    assert bare.params == {'sysparm_limit': 100}
    assert full.params == {
        'sysparm_limit': 5,
        'sysparm_query': f'table_name=incident^table_sys_id={SYS_ID}^file_nameLIKEpdf',
    }
    assert only_id.params['sysparm_query'] == f'table_sys_id={SYS_ID}'
    with pytest.raises(ValueError, match='table must'):
        now.list_attachments(table='bad table')


def test_delete_attachment() -> None:
    now, transport = _now()
    transport.enqueue(json_response({}, status=204))
    assert now.delete_attachment(SYS_ID) == {'sys_id': SYS_ID, 'deleted': True}
    assert transport.requests[0].method == 'DELETE'
    assert transport.requests[0].url == f'{BASE}/api/now/attachment/{SYS_ID}'
    with pytest.raises(ValueError, match='attachment_sys_id must be a non-empty string'):
        now.delete_attachment('')


def test_find_user_builds_an_encoded_query_over_sys_user() -> None:
    now, transport = _now()
    for _ in range(3):
        transport.enqueue(json_response({'result': [{'sys_id': 'u1', 'number': 'USR1'}]}))
    now.find_user(email='alice@example.test')
    now.find_user(user_name='alice')
    result = now.find_user(email='alice@example.test', user_name='alice')
    by_email, by_name, both = transport.requests
    assert by_email.url == f'{BASE}/api/now/table/sys_user'
    assert by_email.params['sysparm_query'] == 'email=alice@example.test'
    assert by_email.params['sysparm_limit'] == 10
    assert by_name.params['sysparm_query'] == 'user_name=alice'
    assert both.params['sysparm_query'] == 'email=alice@example.test^user_name=alice'
    assert result['records'][0]['table'] == 'sys_user'
    with pytest.raises(ValueError, match='email or user_name must be provided'):
        now.find_user()
    with pytest.raises(ValueError, match='email or user_name must be provided'):
        now.find_user(email='')


def test_limit_bounds_are_inclusive() -> None:
    now, transport = _now()
    transport.enqueue(json_response({'result': []}))
    transport.enqueue(json_response({'result': []}))
    now.list_records('incident', limit=1)
    now.list_records('incident', limit=1000)
    assert [r.params['sysparm_limit'] for r in transport.requests] == [1, 1000]
