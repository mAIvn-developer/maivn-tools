# pyright: strict
"""Characterization of the Fivetran tools: id coercion, listings, summaries, update bodies."""

from __future__ import annotations

import base64
from typing import Any

import pytest

from maivn_tools.connectors.fivetran import FivetranToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://api.fivetran.com'


def _ft() -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return FivetranToolSet(
        api_key='key-fake', api_secret='secret-fake', transport=transport
    ), transport


def _page(items: list[Any], cursor: str | None = None) -> dict[str, Any]:
    return {'data': {'items': items, 'next_cursor': cursor}}


# MARK: - Construction


def test_constructor_basic_auth_and_base_url() -> None:
    with pytest.raises(ValueError, match='api_key and api_secret are required'):
        FivetranToolSet(api_key='', api_secret='s')
    with pytest.raises(ValueError, match='api_key and api_secret are required'):
        FivetranToolSet(api_key='k', api_secret='')
    transport = MockTransport()
    transport.enqueue(json_response(_page([])))
    ft = FivetranToolSet(
        api_key='key-fake',
        api_secret='secret-fake',
        base_url='https://ft.example.test/',
        transport=transport,
    )
    ft.list_groups(raw=True)
    request = transport.requests[0]
    expected = base64.b64encode(b'key-fake:secret-fake').decode()
    assert request.headers['Authorization'] == f'Basic {expected}'
    assert request.url == 'https://ft.example.test/v1/groups'
    assert ft.client is ft.client


# MARK: - Id coercion


def test_id_shapes_are_resolved_from_nested_structures() -> None:
    ft, transport = _ft()
    for _ in range(7):
        transport.enqueue(json_response({'data': {}}))
    ft.get_connector('plain')
    ft.get_connector({'connector_id': 'a', 'id': 'ignored'})
    ft.get_connector({'id': 'b'})
    ft.get_connector({'connector': {'id': 'c'}})
    ft.get_connector({'junk': 5, 'nested': [{'id': 'd'}]})
    ft.get_connector([{'x': 1}, {'id': 'e'}])
    ft.get_connector(({'connector_id': 'f'},))
    assert [r.url.rsplit('/', 1)[1] for r in transport.requests] == [
        'plain',
        'a',
        'b',
        'c',
        'd',
        'e',
        'f',
    ]


_BAD_IDS: list[Any] = [{}, {'id': ''}, {'a': {'b': 'x'}}, [], [{}], 5, None, {'a': [{'z': 1}]}]


@pytest.mark.parametrize('candidate', _BAD_IDS)
def test_id_failures(candidate: Any) -> None:
    ft, transport = _ft()
    with pytest.raises(ValueError, match='could not extract an ID'):
        ft.get_connector(candidate)
    assert transport.requests == []


def test_empty_string_ids_are_rejected_by_each_tool() -> None:
    ft, transport = _ft()
    with pytest.raises(ValueError, match='group_id is required'):
        ft.list_connectors('')
    with pytest.raises(ValueError, match='connector_id is required'):
        ft.get_connector('')
    with pytest.raises(ValueError, match='connector_id is required'):
        ft.update_connector('', paused=True)
    with pytest.raises(ValueError, match='connector_id is required'):
        ft.trigger_sync('')
    with pytest.raises(ValueError, match='connector_id is required'):
        ft.resync_connector('')
    with pytest.raises(ValueError, match='connector_id is required'):
        ft.delete_connector('')
    with pytest.raises(ValueError, match='connector_id is required'):
        ft.get_connector_schemas('')
    with pytest.raises(ValueError, match='destination_id is required'):
        ft.get_destination('')
    assert transport.requests == []


# MARK: - Listings


def test_group_listing() -> None:
    ft, transport = _ft()
    transport.enqueue(
        json_response(_page([{'id': 'g1', 'name': 'Prod', 'created_at': 't'}, 'junk', {}], 'cur-2'))
    )
    transport.enqueue(json_response(_page([{'id': 'g1'}])))
    transport.enqueue(json_response(_page([])))
    transport.enqueue(json_response({'data': None}))
    result = ft.list_groups(limit=5, cursor='cur-1', include_ids=True)
    plain = ft.list_groups()
    raw = ft.list_groups(raw=True)
    empty = ft.list_groups()
    first = transport.requests[0]
    assert first.url == f'{BASE}/v1/groups'
    assert first.params == {'limit': 5, 'cursor': 'cur-1'}
    assert transport.requests[1].params == {'limit': 25}
    assert result['groups'][0] == {
        'group_ref': 'group_1',
        'name': 'Prod',
        'created_at': 't',
        'group_id': 'g1',
    }
    assert result['groups'][1]['group_ref'] == 'group_3'
    assert result['next_cursor'] == 'cur-2'
    assert 'group_id' not in plain['groups'][0]
    assert raw == _page([])
    assert empty == {'groups': [], 'next_cursor': None}
    for bad in (0, 1001):
        with pytest.raises(ValueError, match='limit must be between 1 and 1000'):
            ft.list_groups(limit=bad)


def test_connector_listing_and_summary() -> None:
    ft, transport = _ft()
    connectors = [
        {
            'id': 'c1',
            'schema': 'stripe_prod',
            'service': 'stripe',
            'group_id': 'g1',
            'paused': False,
            'status': {'setup_state': 'connected', 'sync_state': 'scheduled'},
        },
        'junk',
        {'name': 'named', 'status': 'bad'},
    ]
    transport.enqueue(json_response(_page(connectors, 'next')))
    transport.enqueue(json_response(_page(connectors)))
    transport.enqueue(json_response(_page(connectors)))
    result = ft.list_connectors({'group_id': 'g1'}, limit=3, cursor='cur', include_ids=True)
    plain = ft.list_connectors('g1')
    raw = ft.list_connectors('g1', raw=True)
    first = transport.requests[0]
    assert first.url == f'{BASE}/v1/groups/g1/connectors'
    assert first.params == {'limit': 3, 'cursor': 'cur'}
    assert result['connectors'][0] == {
        'connector_ref': 'connector_1',
        'name': 'stripe_prod',
        'service': 'stripe',
        'destination_group': 'g1',
        'schedule_type': '',
        'sync_frequency': None,
        'paused': False,
        'setup_state': 'connected',
        'sync_state': 'scheduled',
        'succeeded_at': '',
        'failed_at': '',
        'connector_id': 'c1',
    }
    assert result['connectors'][1]['connector_ref'] == 'connector_3'
    assert result['connectors'][1]['name'] == 'named'
    assert result['connectors'][1]['setup_state'] is None
    assert result['next_cursor'] == 'next'
    assert 'connector_id' not in plain['connectors'][0]
    assert raw == _page(connectors)
    for bad in (0, 1001):
        with pytest.raises(ValueError, match='limit must be between 1 and 1000'):
            ft.list_connectors('g1', limit=bad)


def test_destination_and_user_listings() -> None:
    ft, transport = _ft()
    destinations = [
        {
            'id': 'd1',
            'group_id': 'g1',
            'service': 'snowflake',
            'region': 'US',
            'setup_status': 'connected',
        },
        'junk',
        {'group_id': 'g2'},
    ]
    users = [
        {
            'id': 'u1',
            'email': 'a@example.test',
            'given_name': 'Ann',
            'role': 'Admin',
            'verified': True,
        },
        'junk',
        {},
    ]
    transport.enqueue(json_response(_page(destinations, 'dn')))
    transport.enqueue(json_response(_page(users, 'un')))
    transport.enqueue(json_response(_page(destinations)))
    transport.enqueue(json_response(_page(users)))
    transport.enqueue(json_response(_page(destinations)))
    transport.enqueue(json_response(_page(users)))
    dest = ft.list_destinations(limit=7, cursor='c1', include_ids=True)
    usr = ft.list_users(limit=8, cursor='c2', include_ids=True)
    dest_plain = ft.list_destinations()
    usr_plain = ft.list_users()
    dest_raw = ft.list_destinations(raw=True)
    usr_raw = ft.list_users(raw=True)
    requests = transport.requests
    assert requests[0].url == f'{BASE}/v1/destinations'
    assert requests[0].params == {'limit': 7, 'cursor': 'c1'}
    assert requests[1].url == f'{BASE}/v1/users'
    assert requests[1].params == {'limit': 8, 'cursor': 'c2'}
    assert requests[2].params == {'limit': 25}
    assert dest['destinations'][0] == {
        'destination_ref': 'destination_1',
        'name': 'g1',
        'service': 'snowflake',
        'region': 'US',
        'setup_status': 'connected',
        'destination_id': 'd1',
        'group_id': 'g1',
    }
    assert dest['destinations'][1]['destination_ref'] == 'destination_3'
    assert dest['destinations'][1]['name'] == 'g2'
    assert dest['next_cursor'] == 'dn'
    assert usr['users'][0] == {
        'user_ref': 'user_1',
        'email': 'a@example.test',
        'given_name': 'Ann',
        'family_name': '',
        'role': 'Admin',
        'verified': True,
        'user_id': 'u1',
    }
    assert usr['users'][1]['user_ref'] == 'user_3'
    assert usr['next_cursor'] == 'un'
    assert 'destination_id' not in dest_plain['destinations'][0]
    assert 'user_id' not in usr_plain['users'][0]
    assert dest_raw == _page(destinations)
    assert usr_raw == _page(users)
    for bad in (0, 1001):
        with pytest.raises(ValueError, match='limit must be between 1 and 1000'):
            ft.list_destinations(limit=bad)
        with pytest.raises(ValueError, match='limit must be between 1 and 1000'):
            ft.list_users(limit=bad)


# MARK: - Connector actions


def test_connector_updates_and_actions() -> None:
    ft, transport = _ft()
    for _ in range(8):
        transport.enqueue(json_response({'code': 'Success'}))
    ft.update_connector('c1', paused=True)
    ft.update_connector(
        'c1', paused=False, sync_frequency=60, schedule_type='auto', config={'schema': 's'}
    )
    ft.trigger_sync('c1')
    ft.trigger_sync({'id': 'c1'}, force=True)
    ft.resync_connector('c1')
    ft.resync_connector('c1', scope={'public': ['users']})
    ft.get_connector_schemas('c1')
    ft.delete_connector('c1')
    paused, full, sync, forced, resync, scoped, schemas, deleted = transport.requests
    assert (paused.method, paused.url, paused.json_body) == (
        'PATCH',
        f'{BASE}/v1/connectors/c1',
        {'paused': True},
    )
    assert full.json_body == {
        'paused': False,
        'sync_frequency': 60,
        'schedule_type': 'auto',
        'config': {'schema': 's'},
    }
    assert sync.url == f'{BASE}/v1/connectors/c1/sync'
    assert sync.json_body == {'force': False}
    assert forced.json_body == {'force': True}
    assert resync.url == f'{BASE}/v1/connectors/c1/resync'
    assert resync.json_body is None
    assert scoped.json_body == {'scope': {'public': ['users']}}
    assert schemas.url == f'{BASE}/v1/connectors/c1/schemas'
    assert (deleted.method, deleted.url) == ('DELETE', f'{BASE}/v1/connectors/c1')
    with pytest.raises(ValueError, match='at least one update field is required'):
        ft.update_connector('c1')


def test_get_destination() -> None:
    ft, transport = _ft()
    transport.enqueue(json_response({'data': {}}))
    ft.get_destination({'destination_id': 'd1'})
    assert transport.requests[0].url == f'{BASE}/v1/destinations/d1'
