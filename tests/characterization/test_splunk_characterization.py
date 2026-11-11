# pyright: strict
"""Characterization tests for the Splunk connector."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.splunk import SplunkToolSet
from maivn_tools.testing import MockTransport, json_response

_BASE = 'https://splunk.example.test:8089'


def _sp(*bodies: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return SplunkToolSet(
        token='splunk-secret', base_url=_BASE + '/', transport=transport
    ), transport


def test_constructor_and_headers() -> None:
    with pytest.raises(ValueError, match='token and base_url are required'):
        SplunkToolSet(token='', base_url=_BASE)
    with pytest.raises(ValueError, match='token and base_url are required'):
        SplunkToolSet(token='t', base_url='')
    tool, transport = _sp({'entry': []})
    tool.list_indexes()
    request = transport.requests[0]
    assert request.url == f'{_BASE}/services/data/indexes'
    assert request.headers['Authorization'] == 'Bearer splunk-secret'
    assert tool.client is tool.client


def test_search_job_lifecycle_requests() -> None:
    tool, transport = _sp(
        {'sid': 's1'}, {'sid': 's2'}, {'entry': []}, {'results': []}, {'results': []}, {}
    )
    tool.create_search_job(search='search index=main | head 5')
    tool.create_search_job(
        search='search index=main',
        earliest_time='-24h',
        latest_time='now',
        exec_mode='blocking',
    )
    tool.get_search_job('s1')
    tool.get_search_results('s1')
    tool.get_search_results('s1', count=10, offset=20)
    tool.cancel_search_job('s1')
    got = [(r.method, r.url.removeprefix(_BASE), r.params) for r in transport.requests]
    assert got == [
        (
            'POST',
            '/services/search/jobs',
            {'search': 'search index=main | head 5', 'exec_mode': 'normal', 'output_mode': 'json'},
        ),
        (
            'POST',
            '/services/search/jobs',
            {
                'search': 'search index=main',
                'exec_mode': 'blocking',
                'output_mode': 'json',
                'earliest_time': '-24h',
                'latest_time': 'now',
            },
        ),
        ('GET', '/services/search/jobs/s1', {'output_mode': 'json'}),
        (
            'GET',
            '/services/search/v2/jobs/s1/results',
            {'output_mode': 'json', 'count': 100, 'offset': 0},
        ),
        (
            'GET',
            '/services/search/v2/jobs/s1/results',
            {'output_mode': 'json', 'count': 10, 'offset': 20},
        ),
        ('POST', '/services/search/jobs/s1/control', {'action': 'cancel'}),
    ]


def test_exec_modes_and_validation() -> None:
    tool, transport = _sp({}, {}, {})
    for mode in ('normal', 'blocking', 'oneshot'):
        tool.create_search_job(search='x', exec_mode=mode)
    assert [r.params['exec_mode'] for r in transport.requests] == ['normal', 'blocking', 'oneshot']
    calls = [
        (lambda: tool.create_search_job(search=''), 'search is required'),
        (
            lambda: tool.create_search_job(search='x', exec_mode='async'),
            'exec_mode must be normal/blocking/oneshot',
        ),
        (lambda: tool.get_search_job(''), 'sid is required'),
        (lambda: tool.get_search_results(''), 'sid is required'),
        (lambda: tool.cancel_search_job(''), 'sid is required'),
        (lambda: tool.create_saved_search(name='', search='x'), 'name and search are required'),
        (lambda: tool.create_saved_search(name='n', search=''), 'name and search are required'),
        (lambda: tool.update_saved_search(name=''), 'name is required'),
        (lambda: tool.update_saved_search(name='n'), 'at least one update field is required'),
    ]
    for call, match in calls:
        with pytest.raises(ValueError, match=match):
            call()
    assert len(transport.requests) == 3


def test_list_indexes_summary_cap_and_raw() -> None:
    entry = {
        'name': 'main',
        'content': {'totalEventCount': 1234, 'currentDBSizeMB': 56, 'disabled': True},
    }
    many = [{'name': f'idx{i}'} for i in range(30)]
    tool, transport = _sp(
        {'entry': [entry, 'junk', {'name': 'bare'}, {'name': 'null-content', 'content': None}]},
        {'entry': many},
        {'raw': True},
        {'entry': None},
    )
    result = tool.list_indexes()
    assert transport.requests[0].params == {'output_mode': 'json'}
    assert result['indexes'][0] == {
        'index_ref': 'index_1',
        'name': 'main',
        'total_event_count': 1234,
        'current_db_size_mb': 56,
        'disabled': True,
    }
    assert result['indexes'][1] == {
        'index_ref': 'index_3',
        'name': 'bare',
        'total_event_count': 0,
        'current_db_size_mb': 0,
        'disabled': False,
    }
    assert result['indexes'][2]['name'] == 'null-content'
    assert len(tool.list_indexes()['indexes']) == 25
    assert tool.list_indexes(include_metadata=False) == {'raw': True}
    assert tool.list_indexes() == {'indexes': []}


def test_list_saved_searches_summary_cap_and_raw() -> None:
    entry = {
        'name': 'Errors',
        'content': {
            'search': 'index=main error',
            'is_scheduled': True,
            'cron_schedule': '*/5 * * * *',
        },
    }
    many = [{'name': f's{i}'} for i in range(30)]
    tool, transport = _sp({'entry': [entry, 'junk', {}]}, {'entry': many}, {'raw': 1}, {})
    result = tool.list_saved_searches()
    assert transport.requests[0].url == f'{_BASE}/services/saved/searches'
    assert result['saved_searches'][0] == {
        'search_ref': 'search_1',
        'name': 'Errors',
        'search': 'index=main error',
        'is_scheduled': True,
        'cron_schedule': '*/5 * * * *',
    }
    assert result['saved_searches'][1] == {
        'search_ref': 'search_3',
        'name': '',
        'search': '',
        'is_scheduled': False,
        'cron_schedule': '',
    }
    assert len(tool.list_saved_searches()['saved_searches']) == 25
    assert tool.list_saved_searches(include_metadata=False) == {'raw': 1}
    assert tool.list_saved_searches() == {'saved_searches': []}


def test_create_and_update_saved_search_params() -> None:
    tool, transport = _sp({}, {}, {}, {}, {})
    tool.create_saved_search(name='Errors', search='index=main error')
    tool.create_saved_search(
        name='Errors', search='index=main error', is_scheduled=True, cron_schedule='0 * * * *'
    )
    tool.update_saved_search(name='Errors/Prod', search='index=main warn')
    tool.update_saved_search(name='Errors', is_scheduled=False)
    tool.update_saved_search(name='Errors', cron_schedule='*/10 * * * *', is_scheduled=True)
    got = [(r.method, r.url.removeprefix(_BASE), r.params) for r in transport.requests]
    assert got == [
        (
            'POST',
            '/services/saved/searches',
            {
                'name': 'Errors',
                'search': 'index=main error',
                'is_scheduled': '0',
                'output_mode': 'json',
            },
        ),
        (
            'POST',
            '/services/saved/searches',
            {
                'name': 'Errors',
                'search': 'index=main error',
                'is_scheduled': '1',
                'output_mode': 'json',
                'cron_schedule': '0 * * * *',
            },
        ),
        (
            'POST',
            '/services/saved/searches/Errors%2FProd',
            {'output_mode': 'json', 'search': 'index=main warn'},
        ),
        ('POST', '/services/saved/searches/Errors', {'output_mode': 'json', 'is_scheduled': '0'}),
        (
            'POST',
            '/services/saved/searches/Errors',
            {'output_mode': 'json', 'cron_schedule': '*/10 * * * *', 'is_scheduled': '1'},
        ),
    ]
