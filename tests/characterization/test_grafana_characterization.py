# pyright: strict
"""Characterization tests for the Grafana connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.grafana import GrafanaToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://grafana.example.test'


def _grafana(*bodies: Any) -> tuple[GrafanaToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return (
        GrafanaToolSet(api_key='glsa_fake', base_url=f'{BASE}/', transport=transport),
        transport,
    )


def test_constructor_auth_and_validation() -> None:
    grafana, transport = _grafana({'database': 'ok'})
    assert grafana.get_health() == {'database': 'ok'}
    assert transport.requests[0].url == f'{BASE}/api/health'
    assert transport.requests[0].headers['Authorization'] == 'Bearer glsa_fake'
    assert grafana.client.auth is not None
    with pytest.raises(ValueError, match='api_key and base_url are required'):
        GrafanaToolSet(api_key='', base_url=BASE)
    with pytest.raises(ValueError, match='api_key and base_url are required'):
        GrafanaToolSet(api_key='k', base_url='')


# MARK: - Dashboards


def test_search_dashboards_params_and_summaries() -> None:
    grafana, transport = _grafana(
        [
            {
                'uid': 'abc',
                'id': 4,
                'title': 'Latency',
                'type': 'dash-db',
                'url': '/d/abc',
                'folderTitle': 'Ops',
                'tags': ['prod'],
            },
            'junk',
            {'uid': 'def'},
        ],
        {'dashboards': [{'title': 'wrapped'}]},
        {'dashboards': None},
        [{'raw': True}],
    )
    result = grafana.search_dashboards(
        query='lat', tag=['prod', 'api'], type='dash-db', limit=500, page=2, include_ids=True
    )
    request = transport.requests[0]
    assert request.url == f'{BASE}/api/search'
    assert request.params == {
        'limit': 25,
        'page': 2,
        'query': 'lat',
        'tag': ['prod', 'api'],
        'type': 'dash-db',
    }
    assert result['dashboards'][0] == {
        'dashboard_ref': 'dashboard_1',
        'title': 'Latency',
        'type': 'dash-db',
        'url': '/d/abc',
        'folder_title': 'Ops',
        'tags': ['prod'],
        'dashboard_uid': 'abc',
        'dashboard_id': 4,
    }
    assert result['dashboards'][1]['dashboard_ref'] == 'dashboard_3'
    assert result['dashboards'][1]['tags'] == []
    wrapped = grafana.search_dashboards()
    assert transport.requests[1].params == {'limit': 25, 'page': 1}
    assert wrapped['dashboards'][0]['title'] == 'wrapped'
    assert 'dashboard_uid' not in wrapped['dashboards'][0]
    assert grafana.search_dashboards() == {'dashboards': []}
    raw = grafana.search_dashboards(include_metadata=False, limit=500)
    assert raw == [{'raw': True}]
    assert transport.requests[3].params == {'limit': 500, 'page': 1}
    for bad in (0, 5001):
        with pytest.raises(ValueError, match='limit must be between 1 and 5000'):
            grafana.search_dashboards(limit=bad)


_UIDS: list[tuple[Any, str]] = [
    ('abc', 'abc'),
    ({'uid': 'u1'}, 'u1'),
    ({'id': 'u2'}, 'u2'),
    ({'uid': '', 'id': 'u3'}, 'u3'),
    ([{'uid': 'u4'}, 'other'], 'u4'),
]


@pytest.mark.parametrize(('candidate', 'expected'), _UIDS)
def test_uid_resolution(candidate: Any, expected: str) -> None:
    grafana, transport = _grafana({}, {'message': 'deleted'})
    grafana.get_dashboard_by_uid(candidate)
    grafana.delete_dashboard_by_uid(candidate)
    get, delete = transport.requests
    assert get.url == f'{BASE}/api/dashboards/uid/{expected}'
    assert (delete.method, delete.url) == ('DELETE', f'{BASE}/api/dashboards/uid/{expected}')


_BAD_UIDS: list[tuple[Any, str]] = [
    ('', 'uid is required'),
    ({}, 'uid must be a non-empty string'),
    ({'uid': 5}, 'uid must be a non-empty string'),
    ([], 'uid must be a non-empty string'),
    (None, 'uid must be a non-empty string'),
]


@pytest.mark.parametrize(('candidate', 'message'), _BAD_UIDS)
def test_uid_failures_make_no_request(candidate: Any, message: str) -> None:
    grafana, transport = _grafana()
    with pytest.raises(ValueError, match=message):
        grafana.get_dashboard_by_uid(candidate)
    with pytest.raises(ValueError, match=message):
        grafana.delete_dashboard_by_uid(candidate)
    assert transport.requests == []


def test_create_or_update_dashboard() -> None:
    grafana, transport = _grafana({'status': 'success'}, {'status': 'success'})
    grafana.create_or_update_dashboard(
        dashboard={'title': 'New', 'panels': []},
        folder_uid='f1',
        message='created by agent',
        overwrite=True,
    )
    grafana.create_or_update_dashboard(dashboard={'title': 'New'})
    full, bare = transport.requests
    assert (full.method, full.url) == ('POST', f'{BASE}/api/dashboards/db')
    assert full.json_body == {
        'dashboard': {'title': 'New', 'panels': []},
        'overwrite': True,
        'folderUid': 'f1',
        'message': 'created by agent',
    }
    assert bare.json_body == {'dashboard': {'title': 'New'}, 'overwrite': False}
    with pytest.raises(ValueError, match='dashboard is required'):
        grafana.create_or_update_dashboard(dashboard={})


# MARK: - Folders, datasources, annotations, alerts


def test_list_folders() -> None:
    grafana, transport = _grafana(
        [{'uid': 'f1', 'id': 2, 'title': 'Ops', 'parentUid': 'root'}, 'junk', {'title': 'Bare'}],
        {'folders': [{'title': 'wrapped'}]},
        {'folders': None},
        [{'raw': True}],
    )
    result = grafana.list_folders(limit=500, include_ids=True)
    assert transport.requests[0].url == f'{BASE}/api/folders'
    assert transport.requests[0].params == {'limit': 25}
    assert result['folders'][0] == {
        'folder_ref': 'folder_1',
        'title': 'Ops',
        'parent_uid': 'root',
        'folder_uid': 'f1',
        'folder_id': 2,
    }
    assert result['folders'][1]['folder_ref'] == 'folder_3'
    assert result['folders'][1]['parent_uid'] == ''
    wrapped = grafana.list_folders()
    assert wrapped['folders'][0]['title'] == 'wrapped'
    assert 'folder_uid' not in wrapped['folders'][0]
    assert grafana.list_folders() == {'folders': []}
    assert grafana.list_folders(include_metadata=False, limit=500) == [{'raw': True}]
    assert transport.requests[3].params == {'limit': 500}
    for bad in (0, 5001):
        with pytest.raises(ValueError, match='limit must be between 1 and 5000'):
            grafana.list_folders(limit=bad)


def test_create_folder_and_list_datasources() -> None:
    grafana, transport = _grafana({'uid': 'f1'}, {'uid': 'f2'}, [])
    grafana.create_folder(title='Ops', uid='ops', parent_uid='root')
    grafana.create_folder(title='Bare')
    grafana.list_datasources()
    full, bare, datasources = transport.requests
    assert (full.method, full.url) == ('POST', f'{BASE}/api/folders')
    assert full.json_body == {'title': 'Ops', 'uid': 'ops', 'parentUid': 'root'}
    assert bare.json_body == {'title': 'Bare'}
    assert datasources.url == f'{BASE}/api/datasources'
    with pytest.raises(ValueError, match='title is required'):
        grafana.create_folder(title='')


def test_create_annotation() -> None:
    grafana, transport = _grafana({'id': 1}, {'id': 2})
    grafana.create_annotation(
        text='Deploy',
        time=1_700_000_000_000,
        time_end=1_700_000_060_000,
        tags=['deploy'],
        dashboard_uid='abc',
        panel_id=3,
    )
    grafana.create_annotation(text='Plain', time=1)
    full, bare = transport.requests
    assert (full.method, full.url) == ('POST', f'{BASE}/api/annotations')
    assert full.json_body == {
        'text': 'Deploy',
        'time': 1_700_000_000_000,
        'timeEnd': 1_700_000_060_000,
        'tags': ['deploy'],
        'dashboardUID': 'abc',
        'panelId': 3,
    }
    assert bare.json_body == {'text': 'Plain', 'time': 1}
    with pytest.raises(ValueError, match='text and time are required'):
        grafana.create_annotation(text='', time=1)
    with pytest.raises(ValueError, match='text and time are required'):
        grafana.create_annotation(text='x', time=0)


def test_list_alert_rules() -> None:
    grafana, transport = _grafana(
        [
            {
                'uid': 'r1',
                'title': 'High latency',
                'folderUID': 'f1',
                'ruleGroup': 'g',
                'condition': 'C',
                'noDataState': 'NoData',
                'execErrState': 'Error',
            },
            'junk',
            {'uid': 'r3'},
        ],
        {'alerts': [{'title': 'wrapped'}]},
        {'alerts': None},
        [{'raw': True}],
    )
    result = grafana.list_alert_rules(include_ids=True)
    assert transport.requests[0].url == f'{BASE}/api/v1/provisioning/alert-rules'
    assert result['alerts'][0] == {
        'alert_ref': 'alert_1',
        'title': 'High latency',
        'folder_uid': 'f1',
        'rule_group': 'g',
        'condition': 'C',
        'no_data_state': 'NoData',
        'exec_err_state': 'Error',
        'alert_uid': 'r1',
    }
    assert result['alerts'][1]['alert_ref'] == 'alert_3'
    assert result['alerts'][1]['title'] == ''
    wrapped = grafana.list_alert_rules()
    assert wrapped['alerts'][0]['title'] == 'wrapped'
    assert 'alert_uid' not in wrapped['alerts'][0]
    assert grafana.list_alert_rules() == {'alerts': []}
    assert grafana.list_alert_rules(include_metadata=False) == [{'raw': True}]
