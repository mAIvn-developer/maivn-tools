# pyright: strict
"""Characterization tests for the Workday connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.workday import WorkdayToolSet
from maivn_tools.testing import MockTransport, json_response

ROOT = 'https://wd2.example.test/ccx'
TENANT = 'acme_corp'


def _wd(*bodies: Any) -> tuple[WorkdayToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return (
        WorkdayToolSet(
            tenant_url=f'{ROOT}/', tenant=TENANT, access_token='wd-fake', transport=transport
        ),
        transport,
    )


def test_constructor_auth_and_validation() -> None:
    wd, transport = _wd({'data': []})
    wd.list_positions()
    assert transport.requests[0].headers['Authorization'] == 'Bearer wd-fake'
    assert wd.client.auth is not None
    for kwargs in (
        {'tenant_url': '', 'tenant': 't', 'access_token': 'a'},
        {'tenant_url': 'u', 'tenant': '', 'access_token': 'a'},
        {'tenant_url': 'u', 'tenant': 't', 'access_token': ''},
    ):
        with pytest.raises(ValueError, match='tenant_url, tenant, and access_token are required'):
            WorkdayToolSet(
                tenant_url=kwargs['tenant_url'],
                tenant=kwargs['tenant'],
                access_token=kwargs['access_token'],
            )


def test_each_service_uses_its_own_api_version() -> None:
    wd, transport = _wd({}, {}, {}, {}, {}, {})
    wd.list_workers()
    wd.list_organizations()
    wd.list_time_off_balances('w1')
    wd.list_job_postings()
    wd.list_candidates()
    wd.list_positions()
    assert [r.url for r in transport.requests] == [
        f'{ROOT}/api/staffing/v6/{TENANT}/workers',
        f'{ROOT}/api/common/v1/{TENANT}/organizations',
        f'{ROOT}/api/absenceManagement/v1/{TENANT}/workers/w1/timeOffBalances',
        f'{ROOT}/api/recruiting/v4/{TENANT}/jobPostings',
        f'{ROOT}/api/recruiting/v4/{TENANT}/candidates',
        f'{ROOT}/api/staffing/v6/{TENANT}/positions',
    ]


# MARK: - Workers


def test_list_workers_summaries() -> None:
    wd, transport = _wd(
        {
            'total': 3,
            'data': [
                {
                    'id': 'w1',
                    'descriptor': 'Ann Lee',
                    'primaryWorkEmail': 'ann@example.test',
                    'primaryJob': {'descriptor': 'Engineer'},
                    'hireDate': '2024-01-01',
                    'active': False,
                },
                'junk',
                {
                    'id': 'w3',
                    'name': 'Bob',
                    'workEmail': 'bob@example.test',
                    'originalHireDate': 'o',
                    'primaryJob': 'bad',
                },
            ],
        },
        {'total': 0, 'data': 'bad'},
    )
    result = wd.list_workers(limit=5, offset=10, search='ann', include_ids=True)
    request = transport.requests[0]
    assert request.params == {'limit': 5, 'offset': 10, 'search': 'ann'}
    assert result['total'] == 3
    assert result['workers'][0] == {
        'worker_ref': 'worker_1',
        'name': 'Ann Lee',
        'email': 'ann@example.test',
        'title': 'Engineer',
        'hire_date': '2024-01-01',
        'is_active': False,
        'worker_id': 'w1',
    }
    assert result['workers'][1] == {
        'worker_ref': 'worker_3',
        'name': 'Bob',
        'email': 'bob@example.test',
        'title': '',
        'hire_date': 'o',
        'is_active': True,
        'worker_id': 'w3',
    }
    assert wd.list_workers() == {'total': 0, 'data': 'bad'}
    assert transport.requests[1].params == {'limit': 25, 'offset': 0}


def test_worker_summaries_hide_ids_by_default() -> None:
    wd, _ = _wd({'data': [{'id': 'w1', 'descriptor': 'A'}]})
    assert 'worker_id' not in wd.list_workers()['workers'][0]


def test_worker_detail_requests() -> None:
    wd, transport = _wd({}, {}, {}, {'ok': 1})
    wd.get_worker('w1')
    wd.list_organizations(limit=5, offset=2)
    wd.list_job_changes(worker_id='w1', limit=3, offset=1)
    wd.submit_time_off('w1', entries=[{'date': '2026-05-01', 'dailyQuantity': 8}])
    get, orgs, changes, submit = transport.requests
    assert get.url == f'{ROOT}/api/staffing/v6/{TENANT}/workers/w1'
    assert orgs.params == {'limit': 5, 'offset': 2}
    assert changes.url == f'{ROOT}/api/staffing/v6/{TENANT}/workers/w1/jobChanges'
    assert changes.params == {'limit': 3, 'offset': 1}
    assert (submit.method, submit.url) == (
        'POST',
        f'{ROOT}/api/absenceManagement/v1/{TENANT}/workers/w1/requestTimeOff',
    )
    assert submit.json_body == {'entries': [{'date': '2026-05-01', 'dailyQuantity': 8}]}
    with pytest.raises(ValueError, match='worker_id is required'):
        wd.get_worker('')
    with pytest.raises(ValueError, match='worker_id is required'):
        wd.list_job_changes(worker_id='')
    with pytest.raises(ValueError, match='worker_id is required'):
        wd.list_time_off_balances('')
    with pytest.raises(ValueError, match='worker_id and entries are required'):
        wd.submit_time_off('w1', entries=[])
    with pytest.raises(ValueError, match='worker_id and entries are required'):
        wd.submit_time_off('', entries=[{'a': 1}])


# MARK: - Recruiting


def test_job_postings_and_candidates() -> None:
    wd, transport = _wd(
        {
            'total': 2,
            'data': [
                {
                    'id': 'j1',
                    'descriptor': 'Staff Engineer',
                    'location': 'Remote',
                    'postingDate': '2026-01-01',
                    'status': 'Open',
                },
                'junk',
                {'id': 'j3', 'title': 'Designer', 'location': None},
            ],
        },
        {'data': 'bad', 'x': 1},
        {
            'total': 2,
            'data': [
                {
                    'id': 'c1',
                    'descriptor': 'Dana',
                    'email': 'dana@example.test',
                    'status': 'Screen',
                    'applicationDate': '2026-02-01',
                },
                'junk',
                {'id': 'c3', 'name': 'Eli', 'status': None},
            ],
        },
        {'data': 'bad', 'y': 1},
    )
    jobs = wd.list_job_postings(limit=5, offset=1, include_ids=True)
    assert transport.requests[0].params == {'limit': 5, 'offset': 1}
    assert jobs['total'] == 2
    assert jobs['jobs'][0] == {
        'job_ref': 'job_1',
        'title': 'Staff Engineer',
        'location': 'Remote',
        'posted_at': '2026-01-01',
        'status': 'Open',
        'job_id': 'j1',
    }
    assert jobs['jobs'][1]['job_ref'] == 'job_3'
    assert jobs['jobs'][1]['title'] == 'Designer'
    assert jobs['jobs'][1]['location'] == ''
    assert wd.list_job_postings() == {'data': 'bad', 'x': 1}
    candidates = wd.list_candidates(limit=5, offset=1, include_ids=True)
    assert candidates['candidates'][0] == {
        'candidate_ref': 'candidate_1',
        'name': 'Dana',
        'email': 'dana@example.test',
        'status': 'Screen',
        'application_date': '2026-02-01',
        'candidate_id': 'c1',
    }
    assert candidates['candidates'][1]['candidate_ref'] == 'candidate_3'
    assert candidates['candidates'][1]['name'] == 'Eli'
    assert candidates['candidates'][1]['status'] == ''
    assert wd.list_candidates() == {'data': 'bad', 'y': 1}


def test_recruiting_summaries_hide_ids_by_default() -> None:
    wd, _ = _wd({'data': [{'id': 'j1'}]}, {'data': [{'id': 'c1'}]})
    assert 'job_id' not in wd.list_job_postings()['jobs'][0]
    assert 'candidate_id' not in wd.list_candidates()['candidates'][0]
