# pyright: strict
"""Characterization tests for the Hightouch connector (U06 child B)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from maivn_tools.connectors.hightouch import HightouchToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://api.hightouch.com/api/v1'


def _ht(*bodies: Any) -> tuple[HightouchToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return HightouchToolSet(api_key='ht-fake', transport=transport), transport


def test_constructor_auth_and_validation() -> None:
    ht, transport = _ht({'data': []})
    ht.list_sources()
    assert transport.requests[0].url == f'{BASE}/sources'
    assert transport.requests[0].headers['Authorization'] == 'Bearer ht-fake'
    assert ht.client.auth is not None
    with pytest.raises(ValueError, match='api_key is required'):
        HightouchToolSet(api_key='')
    custom = MockTransport()
    custom.enqueue(json_response({'data': []}))
    HightouchToolSet(api_key='k', base_url='https://ht.test/api/', transport=custom).list_models()
    assert custom.requests[0].url == 'https://ht.test/api/models'


# MARK: - Listings


def test_list_sources_and_destinations() -> None:
    ht, transport = _ht(
        {
            'data': [
                {'id': 7, 'name': 'Warehouse', 'type': 'snowflake', 'createdAt': 'c'},
                'junk',
                {'id': 8, 'slug': 'by-slug'},
            ],
            'nextPage': 2,
        },
        {
            'data': [
                {'id': 1, 'name': 'CRM', 'type': 'hubspot', 'createdAt': 'c'},
                'junk',
                {'slug': 's'},
            ]
        },
        {'data': None},
        {'data': []},
    )
    sources = ht.list_sources(page=1, per_page=10, include_ids=True)
    assert transport.requests[0].params == {'page': 1, 'perPage': 10}
    assert sources['next_page'] == 2
    assert sources['sources'][0] == {
        'source_ref': 'source_1',
        'name': 'Warehouse',
        'type': 'snowflake',
        'created_at': 'c',
        'source_id': 7,
    }
    assert sources['sources'][1]['source_ref'] == 'source_3'
    assert sources['sources'][1]['name'] == 'by-slug'
    destinations = ht.list_destinations(include_ids=True)
    assert transport.requests[1].url == f'{BASE}/destinations'
    assert transport.requests[1].params == {'page': 0, 'perPage': 25}
    assert destinations['destinations'][0] == {
        'destination_ref': 'destination_1',
        'name': 'CRM',
        'type': 'hubspot',
        'created_at': 'c',
        'destination_id': 1,
    }
    assert destinations['destinations'][1]['destination_ref'] == 'destination_3'
    assert destinations['destinations'][1]['name'] == 's'


def test_list_without_ids_and_raw_modes() -> None:
    ht, _ = _ht(
        {'data': [{'id': 1}]},
        {'data': [{'id': 1}]},
        {'data': [{'id': 1}]},
        {'data': [{'id': 1}]},
        {'data': [], 'raw': 1},
        {'data': [], 'raw': 2},
        {'data': [], 'raw': 3},
        {'data': [], 'raw': 4},
    )
    assert 'source_id' not in ht.list_sources()['sources'][0]
    assert 'destination_id' not in ht.list_destinations()['destinations'][0]
    assert 'model_id' not in ht.list_models()['models'][0]
    assert 'sync_id' not in ht.list_syncs()['syncs'][0]
    assert ht.list_sources(raw=True) == {'data': [], 'raw': 1}
    assert ht.list_destinations(raw=True) == {'data': [], 'raw': 2}
    assert ht.list_models(raw=True) == {'data': [], 'raw': 3}
    assert ht.list_syncs(raw=True) == {'data': [], 'raw': 4}


def test_list_models_and_syncs() -> None:
    ht, transport = _ht(
        {
            'data': [
                {'id': 3, 'name': 'Users', 'sourceName': 'WH', 'sourceId': 7, 'createdAt': 'c'},
                'junk',
                {'id': 4, 'slug': 'by-slug', 'sourceId': 9},
            ],
            'nextPage': 5,
        },
        {
            'data': [
                {
                    'id': 11,
                    'name': 'Sync A',
                    'destinationName': 'CRM',
                    'destinationId': 1,
                    'modelName': 'Users',
                    'modelId': 3,
                    'schedule': {'type': 'interval'},
                    'disabled': False,
                    'status': 'success',
                },
                'junk',
                {
                    'id': 12,
                    'slug': 's',
                    'destinationId': 2,
                    'modelId': 4,
                    'schedule': 'bad',
                    'lastRunStatus': 'failed',
                },
            ],
            'nextPage': None,
        },
    )
    models = ht.list_models(include_ids=True)
    assert transport.requests[0].url == f'{BASE}/models'
    assert models['models'][0] == {
        'model_ref': 'model_1',
        'name': 'Users',
        'source': 'WH',
        'created_at': 'c',
        'model_id': 3,
        'source_id': 7,
    }
    assert models['models'][1]['model_ref'] == 'model_3'
    assert models['models'][1]['source'] == 9
    assert models['next_page'] == 5
    syncs = ht.list_syncs(include_ids=True)
    assert transport.requests[1].url == f'{BASE}/syncs'
    assert syncs['syncs'][0] == {
        'sync_ref': 'sync_1',
        'name': 'Sync A',
        'destination': 'CRM',
        'model': 'Users',
        'schedule': 'interval',
        'disabled': False,
        'last_run_status': 'success',
        'sync_id': 11,
        'destination_id': 1,
        'model_id': 3,
    }
    assert syncs['syncs'][1]['sync_ref'] == 'sync_3'
    assert syncs['syncs'][1]['name'] == 's'
    assert syncs['syncs'][1]['destination'] == 2
    assert syncs['syncs'][1]['schedule'] == ''
    assert syncs['syncs'][1]['last_run_status'] == 'failed'


def test_page_size_validation() -> None:
    ht, transport = _ht()
    calls: list[Callable[[int], object]] = [
        lambda bad: ht.list_sources(per_page=bad),
        lambda bad: ht.list_destinations(per_page=bad),
        lambda bad: ht.list_models(per_page=bad),
        lambda bad: ht.list_syncs(per_page=bad),
        lambda bad: ht.list_sync_runs('s1', per_page=bad),
    ]
    for call in calls:
        for bad in (0, 101):
            with pytest.raises(ValueError, match='per_page must be between 1 and 100'):
                call(bad)
    assert transport.requests == []


# MARK: - Single resources and syncs


def test_get_resources_and_trigger() -> None:
    ht, transport = _ht({}, {}, {}, {})
    ht.get_source({'source_id': 7})
    ht.get_model('m1')
    ht.get_sync({'id': 11})
    ht.trigger_sync(11, full_resync=True)
    assert [r.url for r in transport.requests] == [
        f'{BASE}/sources/7',
        f'{BASE}/models/m1',
        f'{BASE}/syncs/11',
        f'{BASE}/syncs/11/trigger',
    ]
    assert transport.requests[3].method == 'POST'
    assert transport.requests[3].json_body == {'fullResync': True}


def test_trigger_sync_defaults_to_incremental() -> None:
    ht, transport = _ht({})
    ht.trigger_sync('s1')
    assert transport.requests[0].json_body == {'fullResync': False}


def test_empty_ids_are_refused() -> None:
    ht, transport = _ht()
    for call, message in (
        (lambda: ht.get_source(''), 'source_id is required'),
        (lambda: ht.get_model(''), 'model_id is required'),
        (lambda: ht.get_sync(''), 'sync_id is required'),
        (lambda: ht.trigger_sync(''), 'sync_id is required'),
        (lambda: ht.list_sync_runs(''), 'sync_id is required'),
        (lambda: ht.get_sync_run(sync_id='', run_id='r'), 'sync_id and run_id are required'),
        (lambda: ht.get_sync_run(sync_id='s', run_id=''), 'sync_id and run_id are required'),
    ):
        with pytest.raises(ValueError, match=message):
            call()
    assert transport.requests == []


_ID_OK: list[tuple[Any, str]] = [
    ('abc', 'abc'),
    (42, '42'),
    ({'sync_id': 'x1'}, 'x1'),
    ({'id': 5}, '5'),
    ({'sync_id': '', 'id': 'fallback'}, 'fallback'),
    ({'wrapper': {'id': 'nested'}}, 'nested'),
    ({'wrapper': [{'x': 1}, {'id': 6}]}, '6'),
    ([{}, {'id': 'listed'}], 'listed'),
    (({'id': 7},), '7'),
]


@pytest.mark.parametrize(('candidate', 'expected'), _ID_OK)
def test_id_resolution(candidate: Any, expected: str) -> None:
    ht, transport = _ht({})
    ht.get_sync(candidate)
    assert transport.requests[0].url == f'{BASE}/syncs/{expected}'


_ID_BAD: list[tuple[Any, str]] = [
    ({}, 'dict'),
    ({'id': None}, 'dict'),
    ({'wrapper': {'x': 1}}, 'dict'),
    ([], 'list'),
    ([{}, []], 'list'),
    (None, 'NoneType'),
    (1.5, 'float'),
]


@pytest.mark.parametrize(('candidate', 'type_name'), _ID_BAD)
def test_id_resolution_failures(candidate: Any, type_name: str) -> None:
    ht, transport = _ht()
    with pytest.raises(ValueError, match=f'could not extract an ID from {type_name}'):
        ht.get_sync(candidate)
    assert transport.requests == []


# MARK: - Runs


def test_list_sync_runs() -> None:
    ht, transport = _ht(
        {
            'data': [
                {
                    'id': 100,
                    'syncId': 11,
                    'status': 'success',
                    'startedAt': 's',
                    'finishedAt': 'f',
                    'successfulRows': 10,
                    'failedRows': 1,
                    'querySize': 11,
                    'error': 'none',
                },
                'junk',
                {'id': 101, 'createdAt': 'created'},
            ],
            'nextPage': 3,
        },
        {'data': [{'id': 1}]},
        {'data': [], 'raw': True},
    )
    result = ht.list_sync_runs({'sync_id': 11}, page=2, per_page=5, include_ids=True)
    request = transport.requests[0]
    assert request.url == f'{BASE}/syncs/11/runs'
    assert request.params == {'page': 2, 'perPage': 5}
    assert result['next_page'] == 3
    assert result['runs'][0] == {
        'run_ref': 'run_1',
        'status': 'success',
        'started_at': 's',
        'finished_at': 'f',
        'successful_rows': 10,
        'failed_rows': 1,
        'query_size': 11,
        'error': 'none',
        'run_id': 100,
        'sync_id': 11,
    }
    assert result['runs'][1]['run_ref'] == 'run_3'
    assert result['runs'][1]['started_at'] == 'created'
    assert 'run_id' not in ht.list_sync_runs('11')['runs'][0]
    assert ht.list_sync_runs('11', raw=True) == {'data': [], 'raw': True}


def test_get_sync_run_finds_the_matching_run() -> None:
    ht, transport = _ht(
        {'data': ['junk', {'id': 5}, {'id': 9, 'status': 'success'}]},
        {'data': [{'id': 1}]},
        {'data': None},
    )
    assert ht.get_sync_run(sync_id={'sync_id': 11}, run_id={'run_id': 9}) == {
        'id': 9,
        'status': 'success',
    }
    request = transport.requests[0]
    assert request.url == f'{BASE}/syncs/11/runs'
    assert request.params == {'runId': '9'}
    with pytest.raises(ValueError, match='sync run 2 not found for sync 11'):
        ht.get_sync_run(sync_id=11, run_id=2)
    with pytest.raises(ValueError, match='sync run 2 not found for sync 11'):
        ht.get_sync_run(sync_id=11, run_id=2)
