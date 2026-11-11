# pyright: strict
"""Characterization tests for the Census reverse-ETL connector."""

from __future__ import annotations

import base64
from typing import Any

import pytest

from maivn_tools.connectors.census import CensusToolSet
from maivn_tools.testing import MockTransport, json_response

_BASE = 'https://census.example.test'


def _census(*bodies: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return CensusToolSet(
        secret_token='census-secret', base_url=_BASE + '/', transport=transport
    ), transport


def _vals(*values: Any) -> list[Any]:
    return list(values)


def test_constructor_and_basic_auth_with_empty_username() -> None:
    with pytest.raises(ValueError, match='secret_token is required'):
        CensusToolSet(secret_token='')
    tool, transport = _census({'data': []})
    tool.list_sources()
    request = transport.requests[0]
    assert request.url == f'{_BASE}/api/v1/sources'
    auth = request.headers['Authorization']
    assert auth.startswith('Basic ')
    assert base64.b64decode(auth.removeprefix('Basic ')).decode() == 'bearer:census-secret'
    assert request.headers['Accept'] == 'application/json'
    assert tool.client is tool.client
    default = MockTransport()
    default.enqueue(json_response({'data': []}))
    CensusToolSet(secret_token='t', transport=default).list_sources()
    assert default.requests[0].url == 'https://app.getcensus.com/api/v1/sources'


_ITEMS: list[tuple[str, str, str, dict[str, Any], dict[str, Any], dict[str, Any]]] = [
    (
        'list_sources',
        '/api/v1/sources',
        'sources',
        {'id': 1, 'name': 'Warehouse', 'type': 'snowflake', 'created_at': 'c'},
        {'source_ref': 'source_1', 'name': 'Warehouse', 'type': 'snowflake', 'created_at': 'c'},
        {'source_id': 1},
    ),
    (
        'list_destinations',
        '/api/v1/destinations',
        'destinations',
        {'id': 2, 'label': 'Hubspot', 'type': 'hubspot', 'created_at': 'c'},
        {
            'destination_ref': 'destination_1',
            'name': 'Hubspot',
            'type': 'hubspot',
            'created_at': 'c',
        },
        {'destination_id': 2},
    ),
    (
        'list_models',
        '/api/v1/models',
        'models',
        {'id': 3, 'name': 'Users', 'source_id': 1, 'created_at': 'c'},
        {'model_ref': 'model_1', 'name': 'Users', 'created_at': 'c'},
        {'model_id': 3, 'source_id': 1, 'source': 1},
    ),
    (
        'list_syncs',
        '/api/v1/syncs',
        'syncs',
        {
            'id': 4,
            'label': 'Users to Hubspot',
            'destination_attributes': {'connection_id': 2},
            'operation': 'upsert',
            'schedule': {'frequency': 'daily'},
            'paused': False,
            'last_sync_run': {'status': 'completed'},
        },
        {
            'sync_ref': 'sync_1',
            'name': 'Users to Hubspot',
            'destination': 2,
            'operation': 'upsert',
            'schedule': 'daily',
            'paused': False,
            'last_sync_status': 'completed',
        },
        {'sync_id': 4},
    ),
]


@pytest.mark.parametrize(('method', 'path', 'key', 'item', 'base', 'ids'), _ITEMS)
def test_list_tools_summaries_ids_and_raw(  # noqa: PLR0913
    method: str,
    path: str,
    key: str,
    item: dict[str, Any],
    base: dict[str, Any],
    ids: dict[str, Any],
) -> None:
    tool, transport = _census(
        {'data': [item, 'junk']}, {'data': [item]}, {'data': None}, {'raw': True}
    )
    plain = getattr(tool, method)()
    with_ids = getattr(tool, method)(include_ids=True)
    assert transport.requests[0].url == _BASE + path
    assert plain == {key: [base]}
    assert with_ids == {key: [{**base, **ids}]}
    assert getattr(tool, method)() == {key: []}
    assert getattr(tool, method)(raw=True) == {'raw': True}


@pytest.mark.parametrize('method', ['list_models', 'list_syncs'])
def test_paged_list_tools_params_and_validation(method: str) -> None:
    tool, transport = _census({'data': []}, {'data': []}, {'data': []})
    getattr(tool, method)()
    getattr(tool, method)(order='-id', page=3, per_page=100)
    getattr(tool, method)(order='desc', per_page=1)
    assert [r.params for r in transport.requests] == [
        {'order': 'asc', 'page': 1, 'per_page': 25},
        {'order': 'desc', 'page': 3, 'per_page': 100},
        {'order': 'desc', 'page': 1, 'per_page': 1},
    ]
    for bad in (0, 101):
        with pytest.raises(ValueError, match='per_page must be between 1 and 100'):
            getattr(tool, method)(per_page=bad)
    with pytest.raises(ValueError, match="order must be one of 'asc' or 'desc'"):
        getattr(tool, method)(order='newest')
    assert len(transport.requests) == 3


def test_order_aliases_are_normalized() -> None:
    tool, transport = _census({'data': []}, {'data': []})
    tool.list_models(order='id')
    tool.list_models(order='asc')
    assert [r.params['order'] for r in transport.requests] == ['asc', 'asc']


def test_sync_summary_tolerates_odd_shapes() -> None:
    odd = {
        'id': 9,
        'name': 'Legacy',
        'schedule': 'weekly',
        'destination_attributes': 'x',
        'last_sync_run': None,
    }
    tool, _ = _census({'data': [odd]}, {'data': [{'id': 10, 'schedule': None}]})
    summary = tool.list_syncs()['syncs'][0]
    assert summary['name'] == 'Legacy'
    assert summary['schedule'] == ''
    assert summary['destination'] == ''
    assert summary['last_sync_status'] == ''
    assert summary['paused'] is None
    assert tool.list_syncs()['syncs'][0]['name'] == ''


def test_sync_run_listing() -> None:
    run = {
        'id': 77,
        'sync_id': 4,
        'status': 'completed',
        'created_at': 'c',
        'completed_at': 'e',
        'records_processed': 10,
        'records_updated': 8,
        'records_failed': 2,
        'error_message': 'boom',
    }
    scheduled = {'scheduled_execution_time': 's', 'error': 'legacy'}
    tool, transport = _census({'data': [run, scheduled, 'junk']}, {'data': [run]}, {'raw': 1}, {})
    result = tool.list_sync_runs({'sync_id': 4}, per_page=5, page=2, order='asc', include_ids=True)
    request = transport.requests[0]
    assert request.url == f'{_BASE}/api/v1/syncs/4/sync_runs'
    assert request.params == {'order': 'asc', 'page': 2, 'per_page': 5}
    assert result['runs'][0] == {
        'run_ref': 'run_1',
        'status': 'completed',
        'started_at': 'c',
        'finished_at': 'e',
        'records_processed': 10,
        'records_updated': 8,
        'records_failed': 2,
        'error': 'boom',
        'run_id': 77,
        'sync_id': 4,
    }
    assert result['runs'][1]['started_at'] == 's'
    assert result['runs'][1]['error'] == 'legacy'
    plain = tool.list_sync_runs(4)
    assert transport.requests[1].params == {'order': 'desc', 'page': 1, 'per_page': 25}
    assert 'run_id' not in plain['runs'][0]
    assert tool.list_sync_runs(4, raw=True) == {'raw': 1}
    assert tool.list_sync_runs(4) == {'runs': []}


def test_sync_run_listing_validation() -> None:
    tool, transport = _census()
    for bad in (0, 101):
        with pytest.raises(ValueError, match='per_page'):
            tool.list_sync_runs(4, per_page=bad)
    with pytest.raises(ValueError, match='sync_id is required'):
        tool.list_sync_runs(0)
    with pytest.raises(ValueError, match='order must be one of'):
        tool.list_sync_runs(4, order='bogus')
    assert transport.requests == []


# (method, args, http method, path, params, json body)
_GETS: list[tuple[str, tuple[Any, ...], str, str, dict[str, Any], Any]] = [
    ('get_source', (5,), 'GET', '/api/v1/sources/5', {}, None),
    ('get_source', ('6',), 'GET', '/api/v1/sources/6', {}, None),
    ('get_source', ({'source_id': 7},), 'GET', '/api/v1/sources/7', {}, None),
    ('get_source', ({'id': '8'},), 'GET', '/api/v1/sources/8', {}, None),
    ('get_source', ({'source_id': 'x', 'id': 9},), 'GET', '/api/v1/sources/9', {}, None),
    ('get_source', ({'wrap': {'id': 10}},), 'GET', '/api/v1/sources/10', {}, None),
    (
        'get_source',
        ({'wrap': {'zzz': 1}, 'also': {'id': 11}},),
        'GET',
        '/api/v1/sources/11',
        {},
        None,
    ),
    ('get_source', ([{'junk': 1}, 12],), 'GET', '/api/v1/sources/12', {}, None),
    ('get_source', (({'id': 13},),), 'GET', '/api/v1/sources/13', {}, None),
    ('get_model', ({'model_id': 3},), 'GET', '/api/v1/models/3', {}, None),
    ('get_sync', ({'sync_id': 4},), 'GET', '/api/v1/syncs/4', {}, None),
    ('get_sync_run', ({'run_id': 77},), 'GET', '/api/v1/sync_runs/77', {}, None),
    ('get_sync_run', ({'sync_run_id': 78},), 'GET', '/api/v1/sync_runs/78', {}, None),
    ('trigger_sync', (4,), 'POST', '/api/v1/syncs/4/trigger', {'force_full_sync': False}, None),
]


@pytest.mark.parametrize(('method', 'args', 'verb', 'path', 'params', 'body'), _GETS)
def test_id_lookup_and_trigger_request_shapes(  # noqa: PLR0913
    method: str, args: tuple[Any, ...], verb: str, path: str, params: dict[str, Any], body: Any
) -> None:
    tool, transport = _census({'ok': True})
    assert getattr(tool, method)(*args) == {'ok': True}
    request = transport.requests[0]
    assert (request.method, request.url, request.params, request.json_body) == (
        verb,
        _BASE + path,
        params,
        body,
    )


def test_trigger_sync_force_full() -> None:
    tool, transport = _census({'id': 1})
    tool.trigger_sync({'sync_id': 4}, force_full_sync=True)
    assert transport.requests[0].params == {'force_full_sync': True}


def test_id_validation() -> None:
    tool, transport = _census()
    for method in ('get_source', 'get_model', 'get_sync', 'get_sync_run', 'trigger_sync'):
        for bad in _vals('abc', {'x': 1}, None, [], 1.5):
            with pytest.raises(ValueError):
                getattr(tool, method)(bad)
        for zero in _vals(0, '0'):
            with pytest.raises(ValueError, match='is required'):
                getattr(tool, method)(zero)
    assert transport.requests == []


def test_primary_fields_win_over_legacy_fallbacks() -> None:
    both_run = {
        'created_at': 'primary-start',
        'scheduled_execution_time': 'fallback-start',
        'error_message': 'primary-error',
        'error': 'fallback-error',
    }
    tool, _ = _census({'data': [both_run]}, {'data': [{'label': 'Label', 'name': 'Name'}]})
    run = tool.list_sync_runs(4)['runs'][0]
    assert (run['started_at'], run['error']) == ('primary-start', 'primary-error')
    assert tool.list_syncs()['syncs'][0]['name'] == 'Label'
