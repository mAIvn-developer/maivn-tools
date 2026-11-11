# pyright: strict
"""Characterization tests for the BigQuery connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.bigquery import BigQueryToolSet
from maivn_tools.testing import MockTransport, json_response

PROJECT = 'my-project-1'
BASE = f'https://bigquery.googleapis.com/bigquery/v2/projects/{PROJECT}'


def _bq(*bodies: Any) -> tuple[BigQueryToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return BigQueryToolSet(token='bq-token', project_id=PROJECT, transport=transport), transport


def test_constructor_auth_and_project_validation() -> None:
    bq, transport = _bq({'datasets': []})
    bq.list_datasets()
    assert transport.requests[0].headers['Authorization'] == 'Bearer bq-token'
    assert bq.client.auth is not None
    with pytest.raises(ValueError, match='project_id must be a non-empty string'):
        BigQueryToolSet(token='t', project_id='')
    for bad in ('proj/../other', 'proj id', 'p;q', '1proj', 'a.b'):
        with pytest.raises(ValueError, match='project_id must match'):
            BigQueryToolSet(token='t', project_id=bad)


# MARK: - Read-only guard

_ACCEPTED: list[str] = [
    'SELECT 1',
    'select * from `p.d.t` limit 5;',
    'WITH x AS (SELECT 1) SELECT * FROM x',
    'EXPLAIN SELECT 1',
]


@pytest.mark.parametrize('sql', _ACCEPTED)
def test_read_queries_are_submitted(sql: str) -> None:
    bq, transport = _bq({'jobComplete': True})
    bq.run_query(sql)
    assert transport.requests[0].json_body['query'] == sql


_REJECTED: list[tuple[Any, str]] = [
    ('', 'sql must be a non-empty string'),
    ('  \n ', 'sql must be a non-empty string'),
    (None, 'sql must be a non-empty string'),
    (42, 'sql must be a non-empty string'),
    ('SELECT 1; SELECT 2', 'Compound statements are not allowed'),
    ('SELECT 1; DROP TABLE d.t', 'Compound statements are not allowed'),
    ('DELETE FROM d.t WHERE TRUE', 'Only SELECT, WITH, and EXPLAIN'),
    ('CALL d.proc()', 'Only SELECT, WITH, and EXPLAIN'),
    ('EXPORT DATA OPTIONS(uri="gs://b/x") AS SELECT 1', 'Only SELECT, WITH, and EXPLAIN'),
    ('/* c */ DROP TABLE d.t', 'Only SELECT, WITH, and EXPLAIN'),
    ('WITH x AS (SELECT 1) INSERT INTO d.t SELECT * FROM x', 'forbidden mutation keyword'),
    ('SELECT 1 UPDATE', 'forbidden mutation keyword'),
    ('SELECT 1 -- drop', 'forbidden mutation keyword'),
    ('select 1 truncate', 'forbidden mutation keyword'),
    ('select 1 alter', 'forbidden mutation keyword'),
    ('select 1 CREATE', 'forbidden mutation keyword'),
    ('select 1 grant', 'forbidden mutation keyword'),
    ('select 1 revoke', 'forbidden mutation keyword'),
    ('select 1 merge', 'forbidden mutation keyword'),
    ('select 1 delete', 'forbidden mutation keyword'),
]


@pytest.mark.parametrize(('sql', 'message'), _REJECTED)
def test_mutating_or_malformed_sql_is_refused_before_any_request(sql: Any, message: str) -> None:
    bq, transport = _bq()
    with pytest.raises(ValueError, match=message):
        bq.run_query(sql)
    assert transport.requests == []


def test_column_names_containing_keywords_are_allowed() -> None:
    bq, transport = _bq({})
    bq.run_query('SELECT updated_at, created_by, deleted FROM `p.d.t`')
    assert len(transport.requests) == 1


# MARK: - run_query and jobs


def test_run_query_body_options() -> None:
    bq, transport = _bq({'jobComplete': True}, {'jobComplete': True})
    parameters = [
        {'name': 'x', 'parameterType': {'type': 'INT64'}, 'parameterValue': {'value': '1'}}
    ]
    bq.run_query(
        'SELECT @x',
        location='EU',
        max_results=10,
        timeout_ms=5000,
        use_legacy_sql=True,
        dry_run=True,
        parameters=parameters,
    )
    bq.run_query('SELECT 1')
    full, bare = transport.requests
    assert (full.method, full.url) == ('POST', f'{BASE}/queries')
    assert full.json_body == {
        'query': 'SELECT @x',
        'useLegacySql': True,
        'timeoutMs': 5000,
        'maxResults': 10,
        'location': 'EU',
        'dryRun': True,
        'queryParameters': parameters,
        'maximumBytesBilled': '10737418240',
    }
    assert bare.json_body == {
        'query': 'SELECT 1',
        'useLegacySql': False,
        'timeoutMs': 60000,
        'maxResults': 100,
        'maximumBytesBilled': '10737418240',
    }
    with pytest.raises(ValueError, match='max_results must be at least 1'):
        bq.run_query('SELECT 1', max_results=0)


def test_job_requests() -> None:
    bq, transport = _bq({}, {}, {}, {}, {}, {})
    bq.get_query_results('job1', location='US', page_token='pt', max_results=5, timeout_ms=100)
    bq.get_query_results('job1')
    bq.get_job('job1', location='US')
    bq.get_job('job1')
    bq.cancel_job('job1', location='US')
    bq.cancel_job('job1')
    results, results_bare, job, job_bare, cancel, cancel_bare = transport.requests
    assert results.url == f'{BASE}/queries/job1'
    assert results.params == {
        'maxResults': 5,
        'timeoutMs': 100,
        'location': 'US',
        'pageToken': 'pt',
    }
    assert results_bare.params == {'maxResults': 100, 'timeoutMs': 0}
    assert (job.method, job.url, job.params) == ('GET', f'{BASE}/jobs/job1', {'location': 'US'})
    assert job_bare.params == {}
    assert (cancel.method, cancel.url, cancel.params) == (
        'POST',
        f'{BASE}/jobs/job1/cancel',
        {'location': 'US'},
    )
    assert cancel_bare.params == {}
    for call in (
        lambda: bq.get_query_results(''),
        lambda: bq.get_job(''),
        lambda: bq.cancel_job(''),
    ):
        with pytest.raises(ValueError, match='job_id must be a non-empty string'):
            call()


def test_list_jobs_params() -> None:
    bq, transport = _bq({'jobs': []}, {'jobs': []})
    bq.list_jobs(
        max_results=5,
        all_users=True,
        projection='full',
        state_filter=['running', 'pending'],
        page_token='pt',
    )
    bq.list_jobs()
    full, bare = transport.requests
    assert full.url == f'{BASE}/jobs'
    assert full.params == {
        'maxResults': 5,
        'allUsers': 'true',
        'projection': 'full',
        'stateFilter': 'running,pending',
        'pageToken': 'pt',
    }
    assert bare.params == {'maxResults': 25}
    with pytest.raises(ValueError, match='max_results must be at least 1'):
        bq.list_jobs(max_results=0)


# MARK: - Datasets and tables


def test_list_datasets_summaries() -> None:
    bq, transport = _bq(
        {
            'datasets': [
                {
                    'datasetReference': {'datasetId': 'sales', 'projectId': PROJECT},
                    'location': 'US',
                    'friendlyName': 'Sales',
                    'labels': {'env': 'prod'},
                },
                'junk',
                {'datasetReference': 'bad'},
            ],
            'nextPageToken': 'np',
        },
        {'datasets': 'bad'},
        {'datasets': [], 'raw': True},
    )
    result = bq.list_datasets(
        all_datasets=True, max_results=7, page_token='pt', filter='labels.env:prod'
    )
    request = transport.requests[0]
    assert request.url == f'{BASE}/datasets'
    assert request.params == {
        'maxResults': 7,
        'all': 'true',
        'pageToken': 'pt',
        'filter': 'labels.env:prod',
    }
    assert result == {
        'datasets': [
            {
                'dataset_ref': 'dataset_1',
                'dataset_id': 'sales',
                'project_id': PROJECT,
                'location': 'US',
                'friendly_name': 'Sales',
                'labels': {'env': 'prod'},
            },
            {
                'dataset_ref': 'dataset_3',
                'dataset_id': '',
                'project_id': '',
                'location': '',
                'friendly_name': '',
                'labels': {},
            },
        ],
        'nextPageToken': 'np',
    }
    assert bq.list_datasets() == {'datasets': []}
    assert transport.requests[1].params == {'maxResults': 25}
    assert bq.list_datasets(include_metadata=False) == {'datasets': [], 'raw': True}
    with pytest.raises(ValueError, match='max_results must be at least 1'):
        bq.list_datasets(max_results=0)


def test_list_tables_summaries() -> None:
    bq, transport = _bq(
        {
            'tables': [
                {
                    'tableReference': {
                        'tableId': 'orders',
                        'datasetId': 'sales',
                        'projectId': PROJECT,
                    },
                    'type': 'TABLE',
                    'friendlyName': 'Orders',
                    'labels': {'a': 'b'},
                },
                'junk',
                {'tableReference': None},
            ],
            'nextPageToken': 'np',
        },
        {'tables': []},
        {'tables': [], 'raw': True},
    )
    result = bq.list_tables('sales', max_results=3, page_token='pt')
    request = transport.requests[0]
    assert request.url == f'{BASE}/datasets/sales/tables'
    assert request.params == {'maxResults': 3, 'pageToken': 'pt'}
    assert result['nextPageToken'] == 'np'
    assert result['tables'][0] == {
        'table_ref': 'table_1',
        'table_id': 'orders',
        'dataset_id': 'sales',
        'project_id': PROJECT,
        'type': 'TABLE',
        'friendly_name': 'Orders',
        'labels': {'a': 'b'},
    }
    assert result['tables'][1]['table_ref'] == 'table_3'
    assert result['tables'][1]['table_id'] == ''
    assert bq.list_tables('sales') == {'tables': []}
    assert transport.requests[1].params == {'maxResults': 25}
    assert bq.list_tables('sales', include_metadata=False) == {'tables': [], 'raw': True}
    with pytest.raises(ValueError, match='max_results must be at least 1'):
        bq.list_tables('sales', max_results=0)


def test_dataset_table_and_data_requests() -> None:
    bq, transport = _bq({}, {}, {}, {})
    bq.get_dataset('sales')
    bq.get_table('sales', 'orders')
    bq.get_table_data(
        'sales',
        'orders',
        max_results=3,
        start_index='10',
        page_token='pt',
        selected_fields=['a', 'b'],
    )
    bq.get_table_data('sales', 'orders')
    dataset, table, data, data_bare = transport.requests
    assert dataset.url == f'{BASE}/datasets/sales'
    assert table.url == f'{BASE}/datasets/sales/tables/orders'
    assert data.url == f'{BASE}/datasets/sales/tables/orders/data'
    assert data.params == {
        'maxResults': 3,
        'startIndex': '10',
        'pageToken': 'pt',
        'selectedFields': 'a,b',
    }
    assert data_bare.params == {'maxResults': 5}
    with pytest.raises(ValueError, match='max_results must be at least 1'):
        bq.get_table_data('sales', 'orders', max_results=0)


def test_routines_and_models() -> None:
    bq, transport = _bq({'routines': []}, {'routines': []}, {'models': []}, {'models': []})
    bq.list_routines('sales', max_results=4, page_token='pt')
    bq.list_routines('sales')
    bq.list_models('sales', max_results=4, page_token='pt')
    bq.list_models('sales')
    routines, routines_bare, models, models_bare = transport.requests
    assert routines.url == f'{BASE}/datasets/sales/routines'
    assert routines.params == {'maxResults': 4, 'pageToken': 'pt'}
    assert routines_bare.params == {'maxResults': 25}
    assert models.url == f'{BASE}/datasets/sales/models'
    assert models.params == {'maxResults': 4, 'pageToken': 'pt'}
    assert models_bare.params == {'maxResults': 25}
    with pytest.raises(ValueError, match='max_results must be at least 1'):
        bq.list_routines('sales', max_results=0)
    with pytest.raises(ValueError, match='max_results must be at least 1'):
        bq.list_models('sales', max_results=0)


_BAD_IDS: list[str] = ['', 'a/b', '../x', 'a b', 'a;b', 'a.b', '1a', 'a?x=1', 'a#b']


@pytest.mark.parametrize('identifier', _BAD_IDS)
def test_dataset_and_table_ids_are_validated_before_any_request(identifier: str) -> None:
    bq, transport = _bq()
    calls = (
        lambda: bq.get_dataset(identifier),
        lambda: bq.list_tables(identifier),
        lambda: bq.get_table(identifier, 'orders'),
        lambda: bq.get_table('sales', identifier),
        lambda: bq.get_table_data(identifier, 'orders'),
        lambda: bq.get_table_data('sales', identifier),
        lambda: bq.list_routines(identifier),
        lambda: bq.list_models(identifier),
    )
    for call in calls:
        with pytest.raises(ValueError, match='must'):
            call()
    assert transport.requests == []
