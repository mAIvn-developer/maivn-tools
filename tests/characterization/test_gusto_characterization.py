# pyright: strict
"""Characterization tests for the Gusto connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.gusto import GustoToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://api.gusto.com/v1'


def _gusto(*bodies: Any) -> tuple[GustoToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return GustoToolSet(access_token='gusto-fake', transport=transport), transport


def test_constructor_headers_and_validation() -> None:
    gusto, transport = _gusto({'roles': {}})
    gusto.list_companies()
    request = transport.requests[0]
    assert request.url == f'{BASE}/me'
    assert request.headers['Authorization'] == 'Bearer gusto-fake'
    assert request.headers['X-Gusto-API-Version'] == '2026-02-01'
    assert gusto.client.auth is not None
    with pytest.raises(ValueError, match='access_token is required'):
        GustoToolSet(access_token='')
    custom = MockTransport()
    custom.enqueue(json_response({}))
    GustoToolSet(
        access_token='t', api_version='2024-01-01', base_url='https://gusto.test/', transport=custom
    ).list_companies()
    assert custom.requests[0].url == 'https://gusto.test/v1/me'
    assert custom.requests[0].headers['X-Gusto-API-Version'] == '2024-01-01'


# MARK: - Companies


def test_list_companies_deduplicates_across_roles() -> None:
    gusto, _ = _gusto(
        {
            'roles': {
                'payroll_admin': {
                    'companies': [
                        {'uuid': 'c1', 'name': 'Acme'},
                        'junk',
                        {'uuid': 'c2', 'name': 'Beta'},
                        {'name': 'no-uuid-1'},
                    ]
                },
                'other_admin': {
                    'companies': [
                        {'uuid': 'c1', 'name': 'Acme again'},
                        {'name': 'no-uuid-2'},
                    ]
                },
                'bad_role': 'junk',
                'bad_companies': {'companies': 'junk'},
            }
        },
        {'roles': 'bad'},
        'oops',
    )
    result = gusto.list_companies()
    assert [c['name'] for c in result['companies']] == ['Acme', 'Beta', 'no-uuid-1', 'no-uuid-2']
    assert gusto.list_companies() == {'companies': []}
    assert gusto.list_companies() == {'companies': []}


def test_get_company() -> None:
    gusto, transport = _gusto({'uuid': 'c1'})
    gusto.get_company('c1')
    assert transport.requests[0].url == f'{BASE}/companies/c1'
    with pytest.raises(ValueError, match='company_uuid is required'):
        gusto.get_company('')


# MARK: - Employees


def test_list_employees_summaries() -> None:
    gusto, transport = _gusto(
        [
            {
                'uuid': 'e1',
                'first_name': 'Ann',
                'last_name': 'Lee',
                'preferred_first_name': 'Annie',
                'email': 'ann@example.test',
                'department': 'Eng',
                'current_employment_status_date': '2024-01-01',
                'terminated': True,
                'jobs': [{'title': 'Engineer'}, {'title': 'Other'}],
            },
            'junk',
            {
                'id': 'legacy',
                'first_name': 'Bob',
                'last_name': 'Ray',
                'jobs': ['bad'],
                'department': None,
            },
            {'uuid': 'e4', 'first_name': 'Cy', 'jobs': 'bad'},
        ],
        {'error': 'not a list'},
        [],
    )
    result = gusto.list_employees('c1', terminated=True, page=2, per=10, include_ids=True)
    request = transport.requests[0]
    assert request.url == f'{BASE}/companies/c1/employees'
    assert request.params == {'terminated': 'true', 'page': 2, 'per': 10}
    assert result['employees'][0] == {
        'employee_ref': 'employee_1',
        'name': 'Annie',
        'email': 'ann@example.test',
        'title': 'Engineer',
        'department': 'Eng',
        'hire_date': '2024-01-01',
        'is_terminated': True,
        'employee_id': 'e1',
    }
    assert result['employees'][1] == {
        'employee_ref': 'employee_3',
        'name': 'Bob Ray',
        'email': '',
        'title': '',
        'department': '',
        'hire_date': '',
        'is_terminated': False,
        'employee_id': 'legacy',
    }
    assert result['employees'][2]['name'] == 'Cy'
    assert gusto.list_employees('c1') == {'error': 'not a list'}
    assert transport.requests[1].params == {'terminated': 'false', 'page': 1, 'per': 25}
    assert gusto.list_employees('c1') == {'employees': []}
    with pytest.raises(ValueError, match='company_uuid is required'):
        gusto.list_employees('')


def test_employee_summaries_hide_ids_by_default() -> None:
    gusto, _ = _gusto([{'uuid': 'e1', 'first_name': 'A'}])
    assert 'employee_id' not in gusto.list_employees('c1')['employees'][0]


def test_get_and_create_employee() -> None:
    gusto, transport = _gusto({'uuid': 'e1'}, {'uuid': 'e2'}, [])
    gusto.get_employee('e1')
    gusto.create_employee('c1', first_name='Ann', last_name='Lee', email='ann@example.test')
    gusto.list_jobs('e1')
    get, create, jobs = transport.requests
    assert get.url == f'{BASE}/employees/e1'
    assert (create.method, create.url, create.json_body) == (
        'POST',
        f'{BASE}/companies/c1/employees',
        {'first_name': 'Ann', 'last_name': 'Lee', 'email': 'ann@example.test'},
    )
    assert jobs.url == f'{BASE}/employees/e1/jobs'
    with pytest.raises(ValueError, match='employee_uuid is required'):
        gusto.get_employee('')
    with pytest.raises(ValueError, match='employee_uuid is required'):
        gusto.list_jobs('')
    for kwargs in (
        {'company_uuid': '', 'first_name': 'A', 'last_name': 'B', 'email': 'e'},
        {'company_uuid': 'c', 'first_name': '', 'last_name': 'B', 'email': 'e'},
        {'company_uuid': 'c', 'first_name': 'A', 'last_name': '', 'email': 'e'},
        {'company_uuid': 'c', 'first_name': 'A', 'last_name': 'B', 'email': ''},
    ):
        with pytest.raises(ValueError, match='are required'):
            gusto.create_employee(
                kwargs['company_uuid'],
                first_name=kwargs['first_name'],
                last_name=kwargs['last_name'],
                email=kwargs['email'],
            )


# MARK: - Payroll and time off


def test_payroll_pay_schedule_and_time_off() -> None:
    gusto, transport = _gusto({}, {}, {}, {}, {}, {})
    gusto.list_payrolls('c1', processing_statuses=['processed', 'unprocessed'], page=2, per=5)
    gusto.list_payrolls('c1')
    gusto.get_payroll(company_uuid='c1', payroll_uuid='p1')
    gusto.list_pay_schedules('c1')
    gusto.list_time_off_requests('c1', status='approved', page=3, per=7)
    gusto.list_time_off_requests('c1')
    payrolls, payrolls_bare, payroll, schedules, time_off, time_off_bare = transport.requests
    assert payrolls.url == f'{BASE}/companies/c1/payrolls'
    assert payrolls.params == {'page': 2, 'per': 5, 'processing_statuses': 'processed,unprocessed'}
    assert payrolls_bare.params == {'page': 1, 'per': 25}
    assert payroll.url == f'{BASE}/companies/c1/payrolls/p1'
    assert schedules.url == f'{BASE}/companies/c1/pay_schedules'
    assert time_off.url == f'{BASE}/companies/c1/time_off_requests'
    assert time_off.params == {'page': 3, 'per': 7, 'status': 'approved'}
    assert time_off_bare.params == {'page': 1, 'per': 25}
    with pytest.raises(ValueError, match='company_uuid is required'):
        gusto.list_payrolls('')
    with pytest.raises(ValueError, match='company_uuid and payroll_uuid are required'):
        gusto.get_payroll(company_uuid='c1', payroll_uuid='')
    with pytest.raises(ValueError, match='company_uuid is required'):
        gusto.list_pay_schedules('')
    with pytest.raises(ValueError, match='company_uuid is required'):
        gusto.list_time_off_requests('')
