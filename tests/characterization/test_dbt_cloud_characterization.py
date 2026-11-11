# pyright: strict
"""Characterization tests for the dbt Cloud connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.dbt_cloud import DbtCloudToolSet
from maivn_tools.testing import MockTransport, json_response, text_response

BASE = 'https://cloud.getdbt.com/api/v2/accounts/42'


def _dbt(*responses: Any) -> tuple[DbtCloudToolSet, MockTransport]:
    transport = MockTransport()
    for response in responses:
        transport.enqueue(response)
    return DbtCloudToolSet(account_id=42, api_token='dbt-fake', transport=transport), transport


def _ok(body: Any) -> Any:
    return json_response(body)


def test_constructor_auth_host_and_validation() -> None:
    dbt, transport = _dbt(_ok({'data': []}))
    dbt.list_projects()
    request = transport.requests[0]
    assert request.url == f'{BASE}/projects/'
    assert request.headers['Authorization'] == 'Token dbt-fake'
    assert dbt.client.auth is not None
    custom_transport = MockTransport()
    custom_transport.enqueue(_ok({'data': []}))
    DbtCloudToolSet(
        account_id=1, api_token='t', host='emea.dbt.test', transport=custom_transport
    ).list_projects()
    assert custom_transport.requests[0].url == 'https://emea.dbt.test/api/v2/accounts/1/projects/'
    with pytest.raises(ValueError, match='account_id and api_token are required'):
        DbtCloudToolSet(account_id=0, api_token='t')
    with pytest.raises(ValueError, match='account_id and api_token are required'):
        DbtCloudToolSet(account_id=1, api_token='')


# MARK: - Projects and environments


def test_list_projects_summaries_and_raw() -> None:
    dbt, transport = _dbt(
        _ok(
            {
                'data': [
                    {'id': 7, 'name': 'Shop', 'state': 1, 'created_at': 'c'},
                    'junk',
                    {'id': 9},
                ],
                'extra': {'pagination': {'count': 3}},
            }
        ),
        _ok({'data': None}),
        _ok({'data': [], 'raw': True}),
    )
    result = dbt.list_projects(limit=2, offset=4, include_ids=True)
    assert transport.requests[0].params == {'limit': 2, 'offset': 4}
    assert result['extra'] == {'pagination': {'count': 3}}
    assert result['projects'][0] == {
        'project_ref': 'project_1',
        'name': 'Shop',
        'state': 1,
        'created_at': 'c',
        'project_id': 7,
    }
    assert result['projects'][1]['project_ref'] == 'project_3'
    plain = dbt.list_projects()
    assert plain == {'projects': [], 'extra': None}
    assert transport.requests[1].params == {'limit': 25, 'offset': 0}
    assert dbt.list_projects(raw=True) == {'data': [], 'raw': True}
    for bad in (0, 101):
        with pytest.raises(ValueError, match='limit must be between 1 and 100'):
            dbt.list_projects(limit=bad)


def test_summaries_omit_ids_by_default() -> None:
    dbt, _ = _dbt(
        _ok({'data': [{'id': 7}]}), _ok({'data': [{'id': 8}]}), _ok({'data': [{'id': 9}]})
    )
    assert 'project_id' not in dbt.list_projects()['projects'][0]
    assert 'environment_id' not in dbt.list_environments()['environments'][0]
    assert 'job_id' not in dbt.list_jobs()['jobs'][0]


def test_list_environments() -> None:
    dbt, transport = _dbt(
        _ok(
            {
                'data': [
                    {
                        'id': 3,
                        'project_id': 7,
                        'name': 'Prod',
                        'type': 'deployment',
                        'dbt_version': '1.8',
                        'deployment_type': 'production',
                    },
                    'junk',
                ],
                'extra': 1,
            }
        ),
        _ok({'data': []}),
        _ok({'data': [], 'raw': True}),
    )
    result = dbt.list_environments(project_id=7, limit=5, offset=1, include_ids=True)
    request = transport.requests[0]
    assert request.url == f'{BASE}/environments/'
    assert request.params == {'limit': 5, 'offset': 1, 'project_id': 7}
    assert result['environments'] == [
        {
            'environment_ref': 'environment_1',
            'name': 'Prod',
            'type': 'deployment',
            'dbt_version': '1.8',
            'deployment_type': 'production',
            'environment_id': 3,
            'project_id': 7,
        }
    ]
    dbt.list_environments()
    assert 'project_id' not in transport.requests[1].params
    assert dbt.list_environments(raw=True) == {'data': [], 'raw': True}
    for bad in (0, 101):
        with pytest.raises(ValueError, match='limit must be between 1 and 100'):
            dbt.list_environments(limit=bad)


def test_get_project_and_job_resolve_ids() -> None:
    dbt, transport = _dbt(_ok({}), _ok({}), _ok({}), _ok({}))
    dbt.get_project({'project_id': 7})
    dbt.get_project('8')
    dbt.get_job({'id': '9'})
    dbt.get_job(10)
    assert [r.url for r in transport.requests] == [
        f'{BASE}/projects/7/',
        f'{BASE}/projects/8/',
        f'{BASE}/jobs/9/',
        f'{BASE}/jobs/10/',
    ]
    for call in (lambda: dbt.get_project(0), lambda: dbt.get_job(0)):
        with pytest.raises(ValueError, match='is required'):
            call()


# MARK: - Jobs and runs


def test_list_jobs_summaries() -> None:
    dbt, transport = _dbt(
        _ok(
            {
                'data': [
                    {
                        'id': 11,
                        'project_id': 7,
                        'environment_id': 3,
                        'name': 'Nightly',
                        'schedule': {'cron': '0 2 * * *'},
                        'generate_docs': True,
                        'triggers': {'schedule': True},
                        'execute_steps': ['dbt run'],
                    },
                    'junk',
                    {'id': 12, 'schedule': 'bad'},
                ]
            }
        ),
        _ok({'data': [{'id': 13}]}),
        _ok({'data': [], 'raw': True}),
    )
    result = dbt.list_jobs(project_id=7, limit=3, offset=2, include_ids=True)
    assert transport.requests[0].url == f'{BASE}/jobs/'
    assert transport.requests[0].params == {'limit': 3, 'offset': 2, 'project_id': 7}
    assert result['jobs'][0] == {
        'job_ref': 'job_1',
        'name': 'Nightly',
        'environment': 3,
        'schedule': '0 2 * * *',
        'generate_docs': True,
        'triggers': {'schedule': True},
        'execute_steps': ['dbt run'],
        'job_id': 11,
        'project_id': 7,
        'environment_id': 3,
    }
    assert result['jobs'][1]['schedule'] == ''
    assert result['jobs'][1]['execute_steps'] == []
    plain = dbt.list_jobs()
    assert 'environment' not in plain['jobs'][0]
    assert 'project_id' not in transport.requests[1].params
    assert dbt.list_jobs(raw=True) == {'data': [], 'raw': True}
    for bad in (0, 101):
        with pytest.raises(ValueError, match='limit must be between 1 and 100'):
            dbt.list_jobs(limit=bad)


def test_trigger_job_run() -> None:
    dbt, transport = _dbt(_ok({'data': {'id': 1}}), _ok({'data': {'id': 2}}))
    dbt.trigger_job_run(
        {'job_id': 11},
        cause='agent run',
        git_branch='main',
        git_sha='abc123',
        schema_override='dbt_dev',
        steps_override=['dbt build'],
    )
    dbt.trigger_job_run(11, cause='bare')
    full, bare = transport.requests
    assert (full.method, full.url) == ('POST', f'{BASE}/jobs/11/run/')
    assert full.json_body == {
        'cause': 'agent run',
        'git_branch': 'main',
        'git_sha': 'abc123',
        'schema_override': 'dbt_dev',
        'steps_override': ['dbt build'],
    }
    assert bare.json_body == {'cause': 'bare'}
    with pytest.raises(ValueError, match='job_id and cause are required'):
        dbt.trigger_job_run(11, cause='')
    with pytest.raises(ValueError, match='job_id and cause are required'):
        dbt.trigger_job_run(0, cause='x')


def test_list_runs_status_names_and_ids() -> None:
    dbt, transport = _dbt(
        _ok(
            {
                'data': [
                    {
                        'id': 100,
                        'job_id': 11,
                        'project_id': 7,
                        'status': 10,
                        'status_message': 'ok',
                        'started_at': 's',
                        'finished_at': 'f',
                        'duration_humanized': '1 minute',
                        'duration': '00:01:00',
                        'trigger': {'cause': 'schedule'},
                    },
                    'junk',
                    {'id': 101, 'status': 99, 'trigger': 'bad'},
                    {'id': 102, 'status': 'Success', 'duration': '00:00:05'},
                    {'id': 103, 'status': 1},
                    {'id': 104, 'status': 20},
                    {'id': 105, 'status': 30},
                    {'id': 106, 'status': 2},
                    {'id': 107, 'status': 3},
                ],
                'extra': {'n': 1},
            }
        ),
        _ok({'data': [{'id': 1}]}),
        _ok({'data': [], 'raw': True}),
    )
    result = dbt.list_runs(
        job_definition_id=11, status=10, order_by='id', limit=9, offset=1, include_ids=True
    )
    request = transport.requests[0]
    assert request.url == f'{BASE}/runs/'
    assert request.params == {
        'order_by': 'id',
        'limit': 9,
        'offset': 1,
        'job_definition_id': 11,
        'status': 10,
    }
    runs = result['runs']
    assert runs[0] == {
        'run_ref': 'run_1',
        'status': 'success',
        'status_message': 'ok',
        'started_at': 's',
        'finished_at': 'f',
        'duration': '1 minute',
        'trigger_cause': 'schedule',
        'run_id': 100,
        'job_id': 11,
        'project_id': 7,
    }
    assert runs[1]['run_ref'] == 'run_3'
    assert runs[1]['status'] == 99
    assert runs[1]['trigger_cause'] == ''
    assert runs[2]['status'] == 'Success'
    assert runs[2]['duration'] == '00:00:05'
    assert [r['status'] for r in runs[3:]] == [
        'queued',
        'error',
        'cancelled',
        'starting',
        'running',
    ]
    plain = dbt.list_runs()
    assert transport.requests[1].params == {'order_by': '-id', 'limit': 25, 'offset': 0}
    assert 'run_id' not in plain['runs'][0]
    assert dbt.list_runs(raw=True) == {'data': [], 'raw': True}
    for bad in (0, 101):
        with pytest.raises(ValueError, match='limit must be between 1 and 100'):
            dbt.list_runs(limit=bad)


def test_get_cancel_and_artifacts() -> None:
    dbt, transport = _dbt(_ok({}), _ok({}), _ok({}), _ok({}), _ok({}))
    dbt.get_run({'run_id': 100}, include_related=['steps', 'trigger'])
    dbt.get_run('101')
    dbt.cancel_run(102)
    dbt.list_run_artifacts({'id': 103})
    result = dbt.get_run_artifact(run_id=104, path='manifest.json')
    assert result == {}
    get, get_bare, cancel, listing, artifact = transport.requests
    assert get.url == f'{BASE}/runs/100/'
    assert get.params == {'include_related': 'steps,trigger'}
    assert get_bare.params == {}
    assert (cancel.method, cancel.url) == ('POST', f'{BASE}/runs/102/cancel/')
    assert listing.url == f'{BASE}/runs/103/artifacts/'
    assert artifact.url == f'{BASE}/runs/104/artifacts/manifest.json'
    for call in (
        lambda: dbt.get_run(0),
        lambda: dbt.cancel_run(0),
        lambda: dbt.list_run_artifacts(0),
        lambda: dbt.get_run_artifact(run_id=0, path='x'),
        lambda: dbt.get_run_artifact(run_id=1, path=''),
    ):
        with pytest.raises(ValueError, match=r'is required|are required'):
            call()


def test_non_json_artifact_returns_status_and_text() -> None:
    dbt, _ = _dbt(text_response('select 1 as id', status=200))
    assert dbt.get_run_artifact(run_id=1, path='compiled/model.sql') == {
        'status': 200,
        'content': 'select 1 as id',
    }


_INT_ID_OK: list[tuple[Any, int]] = [
    (5, 5),
    ('6', 6),
    ({'run_id': 7}, 7),
    ({'run_id': '8'}, 8),
    ({'run_id': 'x', 'id': 9}, 9),
    ({'meta': {'run_id': 10}}, 10),
    ({'bad': {'x': 1}, 'good': {'run_id': 14}}, 14),
    ({'items': [{'id': 11}]}, 11),
    ([{'x': 1}, 12], 12),
    (({'id': '13'},), 13),
]


@pytest.mark.parametrize(('candidate', 'expected'), _INT_ID_OK)
def test_int_id_resolution(candidate: Any, expected: int) -> None:
    dbt, transport = _dbt(_ok({}))
    dbt.get_run(candidate)
    assert transport.requests[0].url == f'{BASE}/runs/{expected}/'


_INT_ID_BAD: list[tuple[Any, str]] = [
    ('abc', "could not coerce 'abc' to int"),
    ({'run_id': 'x'}, 'could not extract an int ID from dict'),
    ({}, 'could not extract an int ID from dict'),
    ([], 'could not extract an int ID from list'),
    (['x', {}], 'could not extract an int ID from list'),
    (None, 'could not extract an int ID from NoneType'),
    (1.5, 'could not extract an int ID from float'),
]


@pytest.mark.parametrize(('candidate', 'message'), _INT_ID_BAD)
def test_int_id_resolution_failures(candidate: Any, message: str) -> None:
    dbt, transport = _dbt()
    with pytest.raises(ValueError, match=message):
        dbt.get_run(candidate)
    assert transport.requests == []
