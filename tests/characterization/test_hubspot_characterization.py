# pyright: strict
"""Characterization tests for the HubSpot connector (U06 child B)."""

from __future__ import annotations

import time
from typing import Any

import pytest

from maivn_tools.connectors.hubspot import HubSpotToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://api.hubapi.com'


def _hub(*bodies: Any) -> tuple[HubSpotToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return HubSpotToolSet(token='pat-fake', transport=transport), transport


# MARK: - Construction


def test_constructor_auth_and_validation() -> None:
    hub, transport = _hub({})
    hub.list_owners()
    assert transport.requests[0].headers['Authorization'] == 'Bearer pat-fake'
    assert hub.client.auth is not None
    with pytest.raises(ValueError, match='token must be a non-empty string'):
        HubSpotToolSet(token='')


# MARK: - Objects


def test_list_objects_params_and_summaries() -> None:
    hub, transport = _hub(
        {
            'results': [
                {
                    'id': '1',
                    'updatedAt': 'u1',
                    'properties': {'email': 'a@example.test', 'firstname': 'Ann'},
                },
                'junk',
                {'id': '3', 'properties': None},
            ],
            'paging': {'next': {'after': 'n'}},
        },
        {'results': [{'id': '9'}]},
        {'results': None},
        {'results': [], 'extra': 1},
    )
    result = hub.list_objects(
        'contacts', limit=2, after='cursor', properties=['email', 'firstname'], include_ids=True
    )
    request = transport.requests[0]
    assert request.url == f'{BASE}/crm/v3/objects/contacts'
    assert request.params == {'limit': 2, 'after': 'cursor', 'properties': 'email,firstname'}
    assert result['paging'] == {'next': {'after': 'n'}}
    assert result['objects'][0] == {
        'object_ref': 'object_1',
        'object_type': 'contacts',
        'updated_at': 'u1',
        'email': 'a@example.test',
        'firstname': 'Ann',
        'lastname': '',
        'company': '',
        'lifecyclestage': '',
        'object_id': '1',
    }
    assert result['objects'][1]['object_ref'] == 'object_3'
    assert result['objects'][1]['email'] == ''
    plain = hub.list_objects('deals')
    assert transport.requests[1].params == {'limit': 25}
    assert 'object_id' not in plain['objects'][0]
    assert 'paging' not in plain
    assert plain['objects'][0]['dealname'] == ''
    assert hub.list_objects('tickets') == {'objects': []}
    assert hub.list_objects('companies', include_metadata=False) == {'results': [], 'extra': 1}


def test_list_objects_validation() -> None:
    hub, transport = _hub()
    with pytest.raises(ValueError, match='object_type must be one of'):
        hub.list_objects('leads')
    for bad in (0, 101):
        with pytest.raises(ValueError, match='between 1 and 100'):
            hub.list_objects('contacts', limit=bad)
    assert transport.requests == []


def test_get_object_resolves_ids() -> None:
    hub, transport = _hub({}, {}, {}, {}, {})
    hub.get_object('contacts', '101', properties=['email'])
    hub.get_object('contacts', 102)
    hub.get_object('contacts', {'object_id': 103})
    hub.get_object('contacts', {'id': '104'})
    hub.get_object('contacts', [{'x': 1}, '', 105])
    urls = [r.url for r in transport.requests]
    assert urls == [f'{BASE}/crm/v3/objects/contacts/{n}' for n in range(101, 106)]
    assert transport.requests[0].params == {'properties': 'email'}
    assert transport.requests[1].params == {}


_BAD_IDS: list[tuple[Any, str]] = [
    ('', 'object_id must be a non-empty string'),
    (True, 'could not extract HubSpot object id'),
    (1.5, 'could not extract HubSpot object id'),
    ({'id': ''}, 'could not extract HubSpot object id'),
    ({}, 'could not extract HubSpot object id'),
    ([], 'could not extract HubSpot object id'),
    (['', {}], 'could not extract HubSpot object id'),
]


@pytest.mark.parametrize(('candidate', 'message'), _BAD_IDS)
def test_object_id_extraction_failures(candidate: Any, message: str) -> None:
    hub, transport = _hub()
    with pytest.raises(ValueError, match=message):
        hub.get_object('contacts', candidate)
    assert transport.requests == []


def test_get_object_checks_type_first() -> None:
    hub, transport = _hub()
    with pytest.raises(ValueError, match='object_type must be one of'):
        hub.get_object('leads', '1')
    assert transport.requests == []


def test_search_objects_body_and_summaries() -> None:
    hub, transport = _hub(
        {'results': [{'id': '7', 'properties': {'dealname': 'Big'}}], 'paging': {'next': 'x'}},
        {'results': []},
        {'results': [], 'raw': True},
    )
    groups = [{'filters': [{'propertyName': 'email', 'operator': 'EQ', 'value': 'a@example.test'}]}]
    result = hub.search_objects(
        'deals',
        filter_groups=groups,
        query='big',
        sorts=[{'propertyName': 'amount', 'direction': 'DESCENDING'}],
        limit=5,
        after='5',
        properties=['dealname'],
        include_ids=True,
    )
    hub.search_objects('deals')
    assert hub.search_objects('deals', include_metadata=False) == {'results': [], 'raw': True}
    full, bare, _ = transport.requests
    assert (full.method, full.url) == ('POST', f'{BASE}/crm/v3/objects/deals/search')
    assert full.json_body == {
        'limit': 5,
        'filterGroups': groups,
        'query': 'big',
        'sorts': [{'propertyName': 'amount', 'direction': 'DESCENDING'}],
        'after': '5',
        'properties': ['dealname'],
    }
    assert bare.json_body == {'limit': 25}
    assert result['objects'][0]['dealname'] == 'Big'
    assert result['objects'][0]['object_id'] == '7'
    assert result['paging'] == {'next': 'x'}
    for bad in (0, 101):
        with pytest.raises(ValueError, match='between 1 and 100'):
            hub.search_objects('deals', limit=bad)
    with pytest.raises(ValueError, match='object_type must be one of'):
        hub.search_objects('nope')


def test_create_update_archive_object() -> None:
    hub, transport = _hub({'id': '1'}, {'id': '1'}, {})
    hub.create_object('contacts', {'email': 'a@example.test'})
    hub.update_object('contacts', {'id': '1'}, {'firstname': 'Ann'})
    assert hub.archive_object('contacts', 1) == {'archived': True, 'id': '1', 'status': 200}
    create, update, archive = transport.requests
    assert (create.method, create.url, create.json_body) == (
        'POST',
        f'{BASE}/crm/v3/objects/contacts',
        {'properties': {'email': 'a@example.test'}},
    )
    assert (update.method, update.url, update.json_body) == (
        'PATCH',
        f'{BASE}/crm/v3/objects/contacts/1',
        {'properties': {'firstname': 'Ann'}},
    )
    assert (archive.method, archive.url) == ('DELETE', f'{BASE}/crm/v3/objects/contacts/1')
    with pytest.raises(ValueError, match='properties must be a non-empty dict'):
        hub.create_object('contacts', {})
    with pytest.raises(ValueError, match='properties must be a non-empty dict'):
        hub.update_object('contacts', '1', {})


# MARK: - Engagements


def test_create_note_timestamps_and_associations() -> None:
    hub, transport = _hub({'id': 'n1'}, {'id': 'n2'})
    associations: list[dict[str, Any]] = [{'to': {'id': '1'}, 'types': []}]
    before = int(time.time() * 1000)
    hub.create_note('hello', associations=associations)
    hub.create_note('bare')
    after = int(time.time() * 1000)
    with_assoc, bare = transport.requests
    assert (with_assoc.method, with_assoc.url) == ('POST', f'{BASE}/crm/v3/objects/notes')
    assert with_assoc.json_body['associations'] == associations
    assert with_assoc.json_body['properties']['hs_note_body'] == 'hello'
    assert before <= with_assoc.json_body['properties']['hs_timestamp'] <= after
    assert set(bare.json_body) == {'properties'}
    with pytest.raises(ValueError, match='body must be a non-empty string'):
        hub.create_note('')


def test_list_engagements() -> None:
    hub, transport = _hub({}, {})
    hub.list_engagements('calls', limit=3, after='9')
    hub.list_engagements('tasks')
    assert transport.requests[0].url == f'{BASE}/crm/v3/objects/calls'
    assert transport.requests[0].params == {'limit': 3, 'after': '9'}
    assert transport.requests[1].params == {'limit': 25}
    with pytest.raises(ValueError, match='engagement_type must be one of'):
        hub.list_engagements('faxes')
    for bad in (0, 101):
        with pytest.raises(ValueError, match='between 1 and 100'):
            hub.list_engagements('notes', limit=bad)


def test_create_task_properties() -> None:
    hub, transport = _hub({}, {})
    associations = [{'to': {'id': '1'}}]
    hub.create_task(
        'Call back',
        body='details',
        priority='HIGH',
        status='WAITING',
        due_timestamp_ms=1234,
        associations=associations,
    )
    hub.create_task('Minimal')
    full, bare = transport.requests
    assert (full.method, full.url) == ('POST', f'{BASE}/crm/v3/objects/tasks')
    properties = full.json_body['properties']
    assert properties['hs_task_subject'] == 'Call back'
    assert properties['hs_task_priority'] == 'HIGH'
    assert properties['hs_task_status'] == 'WAITING'
    assert properties['hs_task_body'] == 'details'
    assert properties['hs_task_completion_date'] == 1234
    assert full.json_body['associations'] == associations
    bare_properties = bare.json_body['properties']
    assert bare_properties['hs_task_priority'] == 'NONE'
    assert bare_properties['hs_task_status'] == 'NOT_STARTED'
    assert 'hs_task_body' not in bare_properties
    assert 'associations' not in bare.json_body


def test_create_task_validation() -> None:
    hub, transport = _hub()
    with pytest.raises(ValueError, match='subject must be a non-empty string'):
        hub.create_task('')
    with pytest.raises(ValueError, match='priority must be'):
        hub.create_task('x', priority='URGENT')
    with pytest.raises(ValueError, match='status must be'):
        hub.create_task('x', status='DONE')
    assert transport.requests == []


def test_create_email_engagement() -> None:
    hub, transport = _hub({}, {})
    hub.create_email_engagement(
        subject='Hi',
        text='Body',
        direction='INCOMING_EMAIL',
        timestamp_ms=99,
        associations=[{'to': {'id': '1'}}],
    )
    before = int(time.time() * 1000)
    hub.create_email_engagement(subject='Hi', text='Body')
    full, bare = transport.requests
    assert (full.method, full.url) == ('POST', f'{BASE}/crm/v3/objects/emails')
    assert full.json_body['properties'] == {
        'hs_email_subject': 'Hi',
        'hs_email_text': 'Body',
        'hs_email_direction': 'INCOMING_EMAIL',
        'hs_timestamp': 99,
    }
    assert full.json_body['associations'] == [{'to': {'id': '1'}}]
    assert bare.json_body['properties']['hs_email_direction'] == 'EMAIL'
    assert bare.json_body['properties']['hs_timestamp'] >= before
    assert 'associations' not in bare.json_body
    with pytest.raises(ValueError, match='subject and text must be non-empty'):
        hub.create_email_engagement(subject='', text='x')
    with pytest.raises(ValueError, match='subject and text must be non-empty'):
        hub.create_email_engagement(subject='x', text='')
    with pytest.raises(ValueError, match='direction must be'):
        hub.create_email_engagement(subject='x', text='y', direction='SMS')


# MARK: - Pipelines, owners, properties


def test_pipelines_owners_and_properties() -> None:
    hub, transport = _hub({}, {}, {}, {}, {}, {}, {})
    hub.list_pipelines('deals')
    hub.get_pipeline('deals', 'default')
    hub.list_owners(email='o@example.test', limit=10, after='7')
    hub.list_owners()
    hub.get_owner('55')
    hub.list_properties('contacts')
    hub.get_property('contacts', 'email')
    urls = [(r.url, r.params) for r in transport.requests]
    assert urls == [
        (f'{BASE}/crm/v3/pipelines/deals', {}),
        (f'{BASE}/crm/v3/pipelines/deals/default', {}),
        (f'{BASE}/crm/v3/owners', {'limit': 10, 'email': 'o@example.test', 'after': '7'}),
        (f'{BASE}/crm/v3/owners', {'limit': 100}),
        (f'{BASE}/crm/v3/owners/55', {}),
        (f'{BASE}/crm/v3/properties/contacts', {}),
        (f'{BASE}/crm/v3/properties/contacts/email', {}),
    ]


def test_pipeline_owner_property_validation() -> None:
    hub, transport = _hub()
    with pytest.raises(ValueError, match='pipeline_id'):
        hub.get_pipeline('deals', '')
    with pytest.raises(ValueError, match='owner_id'):
        hub.get_owner('')
    with pytest.raises(ValueError, match='property_name'):
        hub.get_property('contacts', '')
    for bad in (0, 501):
        with pytest.raises(ValueError, match='between 1 and 500'):
            hub.list_owners(limit=bad)
    with pytest.raises(ValueError, match='object_type'):
        hub.list_pipelines('x')
    with pytest.raises(ValueError, match='object_type'):
        hub.list_properties('x')
    assert transport.requests == []


# MARK: - Associations and batch


def test_associate_objects_default_and_typed() -> None:
    hub, transport = _hub({}, {})
    hub.associate_objects(
        from_object_type='contacts',
        from_object_id='1',
        to_object_type='companies',
        to_object_id='2',
    )
    hub.associate_objects(
        from_object_type='contacts',
        from_object_id='1',
        to_object_type='companies',
        to_object_id='2',
        association_type_id=279,
        association_category='USER_DEFINED',
    )
    default, typed = transport.requests
    assert (default.method, default.url) == (
        'PUT',
        f'{BASE}/crm/v4/objects/contacts/1/associations/default/companies/2',
    )
    assert default.json_body is None
    assert typed.url == f'{BASE}/crm/v4/objects/contacts/1/associations/companies/2'
    assert typed.json_body == [{'associationCategory': 'USER_DEFINED', 'associationTypeId': 279}]


def test_associate_validation_and_removal() -> None:
    hub, transport = _hub({})
    with pytest.raises(ValueError, match='from_object_id and to_object_id'):
        hub.associate_objects(
            from_object_type='contacts', from_object_id='', to_object_type='deals', to_object_id='2'
        )
    with pytest.raises(ValueError, match='association_category'):
        hub.associate_objects(
            from_object_type='contacts',
            from_object_id='1',
            to_object_type='deals',
            to_object_id='2',
            association_type_id=1,
            association_category='OTHER',
        )
    with pytest.raises(ValueError, match='object_type'):
        hub.associate_objects(
            from_object_type='x', from_object_id='1', to_object_type='deals', to_object_id='2'
        )
    with pytest.raises(ValueError, match='from_object_id and to_object_id'):
        hub.remove_association(
            from_object_type='contacts', from_object_id='1', to_object_type='deals', to_object_id=''
        )
    assert transport.requests == []
    assert hub.remove_association(
        from_object_type='contacts', from_object_id='1', to_object_type='deals', to_object_id='2'
    ) == {'removed': True}
    assert (transport.requests[0].method, transport.requests[0].url) == (
        'DELETE',
        f'{BASE}/crm/v4/objects/contacts/1/associations/deals/2',
    )


def test_batch_operations() -> None:
    hub, transport = _hub({'results': []}, {'results': []}, {}, {}, {})
    hub.batch_read_objects('contacts', ['1', {'id': 2}], properties=['email'])
    hub.batch_read_objects('contacts', [3])
    hub.batch_create_objects('contacts', [{'properties': {'email': 'a@example.test'}}])
    hub.batch_update_objects('contacts', [{'id': '1', 'properties': {'firstname': 'A'}}])
    assert hub.batch_archive_objects('contacts', ['1', 2]) == {'archived': 2, 'status': 200}
    read, read_bare, create, update, archive = transport.requests
    assert read.url == f'{BASE}/crm/v3/objects/contacts/batch/read'
    assert read.json_body == {'inputs': [{'id': '1'}, {'id': '2'}], 'properties': ['email']}
    assert read_bare.json_body == {'inputs': [{'id': '3'}]}
    assert create.url == f'{BASE}/crm/v3/objects/contacts/batch/create'
    assert create.json_body == {'inputs': [{'properties': {'email': 'a@example.test'}}]}
    assert update.url == f'{BASE}/crm/v3/objects/contacts/batch/update'
    assert archive.url == f'{BASE}/crm/v3/objects/contacts/batch/archive'
    assert archive.json_body == {'inputs': [{'id': '1'}, {'id': '2'}]}
    for call in (
        lambda: hub.batch_read_objects('contacts', []),
        lambda: hub.batch_create_objects('contacts', []),
        lambda: hub.batch_update_objects('contacts', []),
        lambda: hub.batch_archive_objects('contacts', []),
    ):
        with pytest.raises(ValueError, match='at least one'):
            call()
