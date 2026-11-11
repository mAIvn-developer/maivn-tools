# pyright: strict
"""Characterization of the Datadog tools: auth headers, coercion, summaries, requests."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.datadog import DatadogToolSet
from maivn_tools.connectors.datadog.connector import (
    _DatadogAuth,  # pyright: ignore[reportPrivateUsage]
)
from maivn_tools.testing import MockTransport, json_response

API = 'https://api.datadoghq.com'


def _dd(app_key: str | None = 'app-fake') -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return DatadogToolSet(api_key='api-fake', app_key=app_key, transport=transport), transport


# MARK: - Auth and routing


def test_auth_headers_and_description() -> None:
    both = _DatadogAuth('api-fake', 'app-fake')
    only_api = _DatadogAuth('api-fake', None)
    assert both.apply({})['headers'] == {'DD-API-KEY': 'api-fake', 'DD-APPLICATION-KEY': 'app-fake'}
    assert only_api.apply({'headers': {'X': '1'}})['headers'] == {
        'X': '1',
        'DD-API-KEY': 'api-fake',
    }
    assert both.describe()['headers'] == ['DD-API-KEY', 'DD-APPLICATION-KEY']
    assert 'api-fake' not in str(both.describe())


def test_site_selects_api_and_log_intake_hosts() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({}))
    transport.enqueue(json_response({}))
    dd = DatadogToolSet(api_key='api-fake', site='datadoghq.eu', transport=transport)
    dd.get_dashboard('abc-123')
    dd.submit_logs([{'message': 'hello'}])
    assert transport.requests[0].url == 'https://api.datadoghq.eu/api/v1/dashboard/abc-123'
    assert 'DD-APPLICATION-KEY' not in transport.requests[0].headers
    assert transport.requests[1].url == 'https://http-intake.logs.datadoghq.eu/api/v2/logs'
    assert transport.requests[1].headers['DD-API-KEY'] == 'api-fake'
    assert dd.client is dd.client
    with pytest.raises(ValueError, match='api_key is required'):
        DatadogToolSet(api_key='')


# MARK: - Logs


def test_search_logs_body_and_summary() -> None:
    dd, transport = _dd()
    transport.enqueue(
        json_response(
            {
                'data': [
                    {
                        'id': 'AAA',
                        'attributes': {
                            'timestamp': '2026-05-01T00:00:00Z',
                            'service': 'api',
                            'status': 'error',
                            'host': 'web-1',
                            'tags': ['env:prod'],
                            'attributes': {'message': 'inner message'},
                        },
                    },
                    'junk',
                    {'id': 'BBB', 'attributes': 'bad'},
                    {'id': 'CCC', 'attributes': {'message': 'outer', 'attributes': 'bad'}},
                ],
                'meta': {'page': {'after': 'cursor-2'}},
            }
        )
    )
    transport.enqueue(json_response({'data': None, 'meta': 'bad'}))
    transport.enqueue(json_response({'data': [], 'meta': {'page': 'bad'}}))
    result = dd.search_logs(
        query='status:error',
        from_time='now-1h',
        to_time='now',
        limit=10,
        cursor='cursor-1',
        indexes=['main'],
        include_ids=True,
    )
    plain = dd.search_logs(query='*', from_time='a', to_time='b')
    raw = dd.search_logs(query='*', from_time='a', to_time='b', limit=1000, include_metadata=False)
    first, second, third = transport.requests
    assert first.url == f'{API}/api/v2/logs/events/search'
    assert first.json_body == {
        'filter': {'query': 'status:error', 'from': 'now-1h', 'to': 'now', 'indexes': ['main']},
        'page': {'limit': 10, 'cursor': 'cursor-1'},
    }
    assert second.json_body == {
        'filter': {'query': '*', 'from': 'a', 'to': 'b'},
        'page': {'limit': 25},
    }
    assert third.json_body['page'] == {'limit': 1000}
    full, odd, outer = result['logs']
    assert full == {
        'log_ref': 'log_1',
        'timestamp': '2026-05-01T00:00:00Z',
        'service': 'api',
        'status': 'error',
        'host': 'web-1',
        'message': 'inner message',
        'tags': ['env:prod'],
        'log_id': 'AAA',
    }
    assert odd['log_ref'] == 'log_3'
    assert outer['message'] == 'outer'
    assert result['next_cursor'] == 'cursor-2'
    assert plain == {'logs': [], 'next_cursor': None}
    assert raw == {'data': [], 'meta': {'page': 'bad'}}


def test_search_logs_validation() -> None:
    dd, transport = _dd()
    for bad in (0, 1001):
        with pytest.raises(ValueError, match='limit must be between 1 and 1000'):
            dd.search_logs(query='*', from_time='a', to_time='b', limit=bad)
    with pytest.raises(ValueError, match='query, from_time, and to_time are required'):
        dd.search_logs(query='', from_time='a', to_time='b')
    assert transport.requests == []


def test_submit_logs_requires_entries() -> None:
    dd, transport = _dd()
    with pytest.raises(ValueError, match='logs must be non-empty'):
        dd.submit_logs([])
    assert transport.requests == []


# MARK: - Metrics


def test_query_and_submit_metrics() -> None:
    dd, transport = _dd()
    transport.enqueue(json_response({'series': []}))
    transport.enqueue(json_response({}))
    transport.enqueue(json_response({}))
    dd.query_metrics(from_time=100, to_time=200, query='avg:cpu{*}')
    dd.submit_metrics(
        [
            {
                'metric': 'a',
                'points': [[100, 1.5], (101, 2.5), {'timestamp': 102, 'value': 3}, 'odd'],
            },
            {'metric': 'b', 'points': 'not-a-list'},
            {'metric': 'c'},
            {'metric': 'd', 'points': [[1, 2, 3]]},
        ]
    )
    query, submit = transport.requests[0], transport.requests[1]
    assert query.url == f'{API}/api/v1/query'
    assert query.params == {'from': 100, 'to': 200, 'query': 'avg:cpu{*}'}
    assert submit.url == f'{API}/api/v2/series'
    assert submit.json_body == {
        'series': [
            {
                'metric': 'a',
                'points': [
                    {'timestamp': 100, 'value': 1.5},
                    {'timestamp': 101, 'value': 2.5},
                    {'timestamp': 102, 'value': 3},
                    'odd',
                ],
            },
            {'metric': 'b', 'points': 'not-a-list'},
            {'metric': 'c'},
            {'metric': 'd', 'points': [[1, 2, 3]]},
        ]
    }
    with pytest.raises(ValueError, match='series must be non-empty'):
        dd.submit_metrics([])
    with pytest.raises(ValueError, match='query, from_time, and to_time are required'):
        dd.query_metrics(from_time=0, to_time=200, query='x')
    with pytest.raises(ValueError, match='query, from_time, and to_time are required'):
        dd.query_metrics(from_time=100, to_time=200, query='')


# MARK: - Monitors


def test_monitor_listing_shapes() -> None:
    dd, transport = _dd()
    monitors: list[Any] = [
        {'id': 7, 'name': 'CPU', 'type': 'metric alert', 'overall_state': 'Alert', 'tags': ['a']},
        'junk',
        {'id': 8, 'state': 'OK', 'message': 'm'},
    ]
    transport.enqueue(json_response(monitors))
    transport.enqueue(json_response({'monitors': monitors}))
    transport.enqueue(json_response({}))
    transport.enqueue(json_response(monitors))
    result = dd.list_monitors(
        name='CPU', tags=['env:prod', 'team:a'], page=2, page_size=10, include_ids=True
    )
    wrapped = dd.list_monitors()
    empty = dd.list_monitors()
    raw = dd.list_monitors(include_metadata=False, page_size=1000)
    first, second, _, fourth = transport.requests
    assert first.url == f'{API}/api/v1/monitor'
    assert first.params == {'page': 2, 'page_size': 10, 'name': 'CPU', 'tags': 'env:prod,team:a'}
    assert second.params == {'page': 0, 'page_size': 25}
    assert fourth.params['page_size'] == 1000
    assert result['monitors'][0] == {
        'monitor_ref': 'monitor_1',
        'name': 'CPU',
        'type': 'metric alert',
        'state': 'Alert',
        'message': '',
        'tags': ['a'],
        'monitor_id': 7,
    }
    assert result['monitors'][1]['state'] == 'OK'
    assert result['monitors'][1]['monitor_ref'] == 'monitor_3'
    assert len(wrapped['monitors']) == 2
    assert 'monitor_id' not in wrapped['monitors'][0]
    assert empty == {'monitors': []}
    assert raw == monitors
    for bad in (0, 1001):
        with pytest.raises(ValueError, match='page_size must be between 1 and 1000'):
            dd.list_monitors(page_size=bad)


def test_monitor_id_coercion() -> None:
    dd, transport = _dd()
    for _ in range(8):
        transport.enqueue(json_response({}))
    dd.get_monitor(7)
    dd.get_monitor('8')
    dd.get_monitor({'monitor_id': 9, 'id': 1})
    dd.get_monitor({'monitor_id': True, 'id': '10'})
    dd.get_monitor({'monitor_id': 0, 'id': 11})
    dd.get_monitor([{'id': 12}])
    dd.delete_monitor(13)
    dd.mute_monitor(14)
    assert [r.url.rsplit('/', 1)[-1] for r in transport.requests[:7]] == [
        '7',
        '8',
        '9',
        '10',
        '11',
        '12',
        '13',
    ]
    assert transport.requests[6].method == 'DELETE'
    assert transport.requests[7].url.endswith('/api/v1/monitor/14/mute')


_BAD_MONITORS: list[Any] = [
    True,
    0,
    '0',
    'abc',
    '',
    {},
    {'id': 0},
    {'id': True},
    {'id': 'x'},
    [],
    1.5,
    None,
]


@pytest.mark.parametrize('candidate', _BAD_MONITORS)
def test_monitor_id_failures(candidate: Any) -> None:
    dd, transport = _dd()
    with pytest.raises(ValueError, match='monitor_id'):
        dd.get_monitor(candidate)
    assert transport.requests == []


def test_monitor_mutations() -> None:
    dd, transport = _dd()
    for _ in range(5):
        transport.enqueue(json_response({'id': 1}))
    dd.create_monitor(
        type='metric alert', query='avg(last_5m):avg:cpu{*} > 90', name='CPU', message='m'
    )
    dd.create_monitor(
        type='log alert',
        query='q',
        name='n',
        message='m',
        tags=['a'],
        options={'thresholds': {'critical': 1}},
    )
    dd.mute_monitor(7, scope='env:prod', end=1_800_000_000)
    dd.mute_monitor(7)
    dd.post_event(title='Deploy', text='done', priority='low', tags=['a'], alert_type='info')
    minimal, full, muted, bare_mute, event = transport.requests
    assert minimal.json_body == {
        'type': 'metric alert',
        'query': 'avg(last_5m):avg:cpu{*} > 90',
        'name': 'CPU',
        'message': 'm',
    }
    assert full.json_body['tags'] == ['a']
    assert full.json_body['options'] == {'thresholds': {'critical': 1}}
    assert muted.json_body == {'scope': 'env:prod', 'end': 1_800_000_000}
    assert bare_mute.json_body is None
    assert event.url == f'{API}/api/v1/events'
    assert event.json_body == {
        'title': 'Deploy',
        'text': 'done',
        'priority': 'low',
        'tags': ['a'],
        'alert_type': 'info',
    }
    with pytest.raises(ValueError, match='type, query, name, and message are required'):
        dd.create_monitor(type='', query='q', name='n', message='m')
    with pytest.raises(ValueError, match='title and text are required'):
        dd.post_event(title='', text='x')


# MARK: - Dashboards


def test_dashboard_listing() -> None:
    dd, transport = _dd()
    body = {
        'dashboards': [
            {'id': 'abc', 'title': 'Overview', 'layout_type': 'ordered', 'url': '/dash/abc'},
            'junk',
            {'title': 'No Id'},
        ]
    }
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response({}))
    result = dd.list_dashboards(include_ids=True)
    plain = dd.list_dashboards()
    raw = dd.list_dashboards(include_metadata=False)
    empty = dd.list_dashboards()
    assert result['dashboards'][0] == {
        'dashboard_ref': 'dashboard_1',
        'title': 'Overview',
        'description': '',
        'layout_type': 'ordered',
        'url': '/dash/abc',
        'dashboard_id': 'abc',
    }
    assert result['dashboards'][1]['dashboard_id'] == ''
    assert 'dashboard_id' not in plain['dashboards'][0]
    assert raw == body
    assert empty == {'dashboards': []}
    with pytest.raises(ValueError, match='dashboard_id is required'):
        dd.get_dashboard('')
