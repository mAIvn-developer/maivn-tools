# pyright: strict
"""Characterization tests for the Airbyte connector."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.airbyte import AirbyteToolSet
from maivn_tools.testing import MockTransport, json_response

_BASE = 'https://api.airbyte.test'


def _ab(*bodies: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return AirbyteToolSet(
        access_token='ab-token', base_url=_BASE + '/', transport=transport
    ), transport


def test_constructor_and_headers() -> None:
    with pytest.raises(ValueError, match='access_token is required'):
        AirbyteToolSet(access_token='')
    tool, transport = _ab({'data': []})
    tool.list_workspaces()
    request = transport.requests[0]
    assert request.url == f'{_BASE}/v1/workspaces'
    assert request.headers['Authorization'] == 'Bearer ab-token'
    assert tool.client is tool.client
    default = MockTransport()
    default.enqueue(json_response({'data': []}))
    AirbyteToolSet(access_token='t', transport=default).list_workspaces()
    assert default.requests[0].url == 'https://api.airbyte.com/v1/workspaces'


_LISTS: list[tuple[str, str, str, dict[str, Any], dict[str, Any]]] = [
    (
        'list_workspaces',
        '/v1/workspaces',
        'workspaces',
        {'workspaceId': 'w-1', 'name': 'Prod', 'dataResidency': 'auto'},
        {
            'workspace_ref': 'workspace_1',
            'name': 'Prod',
            'data_residency': 'auto',
            'workspace_id': 'w-1',
        },
    ),
    (
        'list_sources',
        '/v1/sources',
        'sources',
        {'sourceId': 's-1', 'workspaceId': 'w-1', 'name': 'Pg', 'sourceType': 'postgres'},
        {
            'source_ref': 'source_1',
            'name': 'Pg',
            'source_type': 'postgres',
            'source_id': 's-1',
            'workspace_id': 'w-1',
        },
    ),
    (
        'list_destinations',
        '/v1/destinations',
        'destinations',
        {'destinationId': 'd-1', 'workspaceId': 'w-1', 'name': 'BQ', 'destinationName': 'bigquery'},
        {
            'destination_ref': 'destination_1',
            'name': 'BQ',
            'destination_type': 'bigquery',
            'destination_id': 'd-1',
            'workspace_id': 'w-1',
        },
    ),
    (
        'list_connections',
        '/v1/connections',
        'connections',
        {
            'connectionId': 'c-1',
            'name': 'Nightly',
            'sourceId': 's-1',
            'destinationId': 'd-1',
            'schedule': {'scheduleType': 'cron'},
            'status': 'active',
        },
        {
            'connection_ref': 'connection_1',
            'name': 'Nightly',
            'source': 's-1',
            'destination': 'd-1',
            'schedule': 'cron',
            'status': 'active',
            'connection_id': 'c-1',
            'source_id': 's-1',
            'destination_id': 'd-1',
        },
    ),
    (
        'list_jobs',
        '/v1/jobs',
        'jobs',
        {
            'jobId': 12,
            'connectionId': 'c-1',
            'jobType': 'sync',
            'status': 'succeeded',
            'startTime': 't0',
            'endTime': 't1',
            'rowsSynced': 10,
            'bytesSynced': 99,
        },
        {
            'job_ref': 'job_1',
            'job_type': 'sync',
            'status': 'succeeded',
            'started_at': 't0',
            'ended_at': 't1',
            'rows_synced': 10,
            'bytes_synced': 99,
            'job_id': 12,
            'connection_id': 'c-1',
        },
    ),
]


@pytest.mark.parametrize(('method', 'path', 'key', 'item', 'expected'), _LISTS)
def test_list_tools_summaries_raw_ids_and_pagination(
    method: str, path: str, key: str, item: dict[str, Any], expected: dict[str, Any]
) -> None:
    tool, transport = _ab(
        {'data': [item, 'junk'], 'next': 'cursor-2'},
        {'data': [item]},
        {'data': None},
        {'raw': True},
    )
    full = getattr(tool, method)(limit=5, offset=10, include_ids=True)
    assert transport.requests[0].url == _BASE + path
    assert transport.requests[0].params == {'limit': 5, 'offset': 10}
    assert full == {key: [expected], 'next': 'cursor-2'}
    plain = getattr(tool, method)()
    assert transport.requests[1].params == {
        'limit': 20 if method == 'list_workspaces' else 25,
        'offset': 0,
    }
    id_keys = {k for k in expected if k.endswith('_id')}
    assert not (id_keys & set(plain[key][0]))
    assert getattr(tool, method)() == {key: [], 'next': None}
    assert getattr(tool, method)(raw=True) == {'raw': True}


@pytest.mark.parametrize(
    'method',
    ['list_workspaces', 'list_sources', 'list_destinations', 'list_connections', 'list_jobs'],
)
def test_list_tools_limit_boundaries(method: str) -> None:
    tool, transport = _ab({'data': []}, {'data': []})
    for bad in (0, 101):
        with pytest.raises(ValueError, match='limit must be between 1 and 100'):
            getattr(tool, method)(limit=bad)
    assert transport.requests == []
    getattr(tool, method)(limit=1)
    getattr(tool, method)(limit=100)
    assert [r.params['limit'] for r in transport.requests] == [1, 100]


@pytest.mark.parametrize(
    ('method', 'path'),
    [
        ('list_sources', '/v1/sources'),
        ('list_destinations', '/v1/destinations'),
        ('list_connections', '/v1/connections'),
    ],
)
def test_workspace_filter_is_sent_when_given(method: str, path: str) -> None:
    tool, transport = _ab({'data': []})
    getattr(tool, method)(workspace_ids=['w-1', 'w-2'])
    assert transport.requests[0].url == _BASE + path
    assert transport.requests[0].params == {
        'limit': 25,
        'offset': 0,
        'workspaceIds': ['w-1', 'w-2'],
    }


def test_list_jobs_filters() -> None:
    tool, transport = _ab({'data': []})
    tool.list_jobs(connection_id='c-1', status='running')
    assert transport.requests[0].params == {
        'limit': 25,
        'offset': 0,
        'connectionId': 'c-1',
        'status': 'running',
    }


def test_summary_fallbacks_for_alternate_api_field_names() -> None:
    tool, _ = _ab(
        {'data': [{'id': 'w'}]},
        {'data': [{'id': 's', 'sourceName': 'pg'}]},
        {'data': [{'id': 'd'}]},
        {
            'data': [
                {
                    'id': 'c',
                    'sourceName': 'Pg',
                    'destinationName': 'BQ',
                    'scheduleType': 'manual',
                    'schedule': 'odd',
                }
            ]
        },
        {'data': [{'id': 9, 'createdAt': 'ca', 'updatedAt': 'ua', 'recordsSynced': 4}]},
    )
    assert tool.list_workspaces(include_ids=True)['workspaces'][0]['workspace_id'] == 'w'
    source = tool.list_sources(include_ids=True)['sources'][0]
    assert (source['source_id'], source['source_type'], source['workspace_id']) == ('s', 'pg', '')
    assert tool.list_destinations(include_ids=True)['destinations'][0]['destination_id'] == 'd'
    connection = tool.list_connections(include_ids=True)['connections'][0]
    assert connection['connection_id'] == 'c'
    assert (connection['source'], connection['destination'], connection['schedule']) == (
        'Pg',
        'BQ',
        'manual',
    )
    job = tool.list_jobs(include_ids=True)['jobs'][0]
    assert (job['job_id'], job['started_at'], job['ended_at'], job['rows_synced']) == (
        9,
        'ca',
        'ua',
        4,
    )


# (method, args, kwargs, http method, path, params, json body)
_CASES: list[tuple[str, tuple[Any, ...], dict[str, Any], str, str, dict[str, Any], Any]] = [
    ('get_source', ('s-1',), {}, 'GET', '/v1/sources/s-1', {}, None),
    ('get_source', ({'sourceId': 's-2'},), {}, 'GET', '/v1/sources/s-2', {}, None),
    ('get_source', ({'source_id': 3},), {}, 'GET', '/v1/sources/3', {}, None),
    ('get_source', (7,), {}, 'GET', '/v1/sources/7', {}, None),
    ('get_source', ([{'junk': 1}, {'id': 's-4'}],), {}, 'GET', '/v1/sources/s-4', {}, None),
    ('get_source', ({'wrap': {'id': 's-5'}},), {}, 'GET', '/v1/sources/s-5', {}, None),
    (
        'create_source',
        (),
        {
            'workspace_id': 'w',
            'name': 'Pg',
            'source_type': 'postgres',
            'configuration': {'host': 'h'},
        },
        'POST',
        '/v1/sources',
        {},
        {
            'workspaceId': 'w',
            'name': 'Pg',
            'sourceType': 'postgres',
            'configuration': {'host': 'h'},
        },
    ),
    ('delete_source', ('s-1',), {}, 'DELETE', '/v1/sources/s-1', {}, None),
    ('get_connection', ({'connectionId': 'c-1'},), {}, 'GET', '/v1/connections/c-1', {}, None),
    (
        'create_connection',
        (),
        {'source_id': 's', 'destination_id': 'd', 'name': 'N'},
        'POST',
        '/v1/connections',
        {},
        {'sourceId': 's', 'destinationId': 'd', 'name': 'N'},
    ),
    (
        'create_connection',
        (),
        {
            'source_id': 's',
            'destination_id': 'd',
            'name': 'N',
            'configurations': {'streams': []},
            'schedule': {'scheduleType': 'manual'},
        },
        'POST',
        '/v1/connections',
        {},
        {
            'sourceId': 's',
            'destinationId': 'd',
            'name': 'N',
            'configurations': {'streams': []},
            'schedule': {'scheduleType': 'manual'},
        },
    ),
    (
        'trigger_sync',
        ('c-1',),
        {},
        'POST',
        '/v1/jobs',
        {},
        {'connectionId': 'c-1', 'jobType': 'sync'},
    ),
    (
        'trigger_reset',
        ({'id': 'c-1'},),
        {},
        'POST',
        '/v1/jobs',
        {},
        {'connectionId': 'c-1', 'jobType': 'reset'},
    ),
    ('get_job', (42,), {}, 'GET', '/v1/jobs/42', {}, None),
    ('get_job', ('43',), {}, 'GET', '/v1/jobs/43', {}, None),
    ('get_job', ({'jobId': 44},), {}, 'GET', '/v1/jobs/44', {}, None),
    ('cancel_job', ({'job_id': '45'},), {}, 'DELETE', '/v1/jobs/45', {}, None),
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
    tool, transport = _ab({'ok': True})
    getattr(tool, method)(*args, **kwargs)
    request = transport.requests[0]
    assert (request.method, request.url, request.params, request.json_body) == (
        verb,
        _BASE + path,
        params,
        body,
    )


def test_delete_source_reports_status() -> None:
    tool, _ = _ab({})
    assert tool.delete_source({'sourceId': 's-9'}) == {
        'source_id': 's-9',
        'deleted': True,
        'status': 200,
    }


_VALIDATION: list[tuple[str, tuple[Any, ...], dict[str, Any], str]] = [
    ('get_source', ('',), {}, 'source_id is required'),
    ('get_source', (None,), {}, 'could not extract an ID'),
    ('get_source', ({'x': 1},), {}, 'could not extract an ID'),
    ('get_source', ({'x': {'y': 1}},), {}, 'could not extract an ID'),
    ('get_source', ([],), {}, 'could not extract an ID'),
    ('delete_source', ('',), {}, 'source_id is required'),
    ('get_connection', ('',), {}, 'connection_id is required'),
    ('trigger_sync', ('',), {}, 'connection_id is required'),
    ('trigger_reset', ('',), {}, 'connection_id is required'),
    ('get_job', ('abc',), {}, "could not coerce 'abc' to int"),
    ('get_job', (0,), {}, 'job_id is required'),
    ('get_job', ('0',), {}, 'job_id is required'),
    ('cancel_job', (0,), {}, 'job_id is required'),
    ('cancel_job', ({'jobId': 'zzz'},), {}, 'could not coerce'),
    (
        'create_source',
        (),
        {'workspace_id': '', 'name': 'n', 'source_type': 't', 'configuration': {}},
        'workspace_id, name, and source_type are required',
    ),
    (
        'create_source',
        (),
        {'workspace_id': 'w', 'name': '', 'source_type': 't', 'configuration': {}},
        'are required',
    ),
    (
        'create_source',
        (),
        {'workspace_id': 'w', 'name': 'n', 'source_type': '', 'configuration': {}},
        'are required',
    ),
    (
        'create_connection',
        (),
        {'source_id': '', 'destination_id': 'd', 'name': 'n'},
        'source_id, destination_id, and name are required',
    ),
    (
        'create_connection',
        (),
        {'source_id': 's', 'destination_id': '', 'name': 'n'},
        'are required',
    ),
    (
        'create_connection',
        (),
        {'source_id': 's', 'destination_id': 'd', 'name': ''},
        'are required',
    ),
]


@pytest.mark.parametrize(('method', 'args', 'kwargs', 'match'), _VALIDATION)
def test_validation_errors_are_raised_before_any_request(
    method: str, args: tuple[Any, ...], kwargs: dict[str, Any], match: str
) -> None:
    tool, transport = _ab()
    with pytest.raises(ValueError, match=match):
        getattr(tool, method)(*args, **kwargs)
    assert transport.requests == []


def test_job_ids_accept_nested_and_listed_shapes() -> None:
    tool, transport = _ab({}, {}, {})
    tool.get_job({'wrap': {'jobId': 7}})
    tool.get_job([{'x': 'y'}, {'id': '8'}])
    tool.cancel_job(({'job_id': 9},))
    assert [r.url.rsplit('/', 1)[1] for r in transport.requests] == ['7', '8', '9']


def test_primary_api_fields_win_over_fallbacks() -> None:
    tool, _ = _ab(
        {
            'data': [
                {
                    'connectionId': 'primary-c',
                    'id': 'fallback-c',
                    'sourceName': 'Pg',
                    'sourceId': 's-id',
                    'destinationName': 'BQ',
                    'destinationId': 'd-id',
                    'schedule': {'scheduleType': 'cron'},
                    'scheduleType': 'manual',
                }
            ]
        },
        {
            'data': [
                {
                    'jobId': 1,
                    'id': 2,
                    'startTime': 'start',
                    'createdAt': 'created',
                    'endTime': 'end',
                    'updatedAt': 'updated',
                    'rowsSynced': 3,
                    'recordsSynced': 4,
                }
            ]
        },
    )
    connection = tool.list_connections(include_ids=True)['connections'][0]
    assert (connection['connection_id'], connection['source'], connection['destination']) == (
        'primary-c',
        'Pg',
        'BQ',
    )
    assert connection['schedule'] == 'cron'
    job = tool.list_jobs(include_ids=True)['jobs'][0]
    assert (job['job_id'], job['started_at'], job['ended_at'], job['rows_synced']) == (
        1,
        'start',
        'end',
        3,
    )
