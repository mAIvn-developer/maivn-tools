# pyright: strict
"""Characterization tests for the Rippling connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.rippling import RipplingToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://api.rippling.com/platform/api'


def _rip(*bodies: Any) -> tuple[RipplingToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return RipplingToolSet(access_token='rip-fake', transport=transport), transport


def test_constructor_auth_and_validation() -> None:
    rip, transport = _rip({'id': 'co1'})
    rip.get_current_company()
    assert transport.requests[0].url == f'{BASE}/companies/current'
    assert transport.requests[0].headers['Authorization'] == 'Bearer rip-fake'
    assert rip.client.auth is not None
    with pytest.raises(ValueError, match='access_token is required'):
        RipplingToolSet(access_token='')


# MARK: - Employees


def _employee_list() -> list[Any]:
    return [
        {
            'id': 'e1',
            'firstName': 'Ann',
            'lastName': 'Lee',
            'preferredFirstName': 'Annie',
            'workEmail': 'ann@work.test',
            'personalEmail': 'ann@home.test',
            'title': 'Engineer',
            'department': {'name': 'Eng'},
            'startDate': '2024-01-01',
            'status': 'ACTIVE',
        },
        'junk',
        {
            'roleId': 'r3',
            'firstName': 'Bob',
            'lastName': 'Ray',
            'personalEmail': 'bob@home.test',
            'jobTitle': 'Analyst',
            'department': 'bad',
            'hireDate': 'h',
            'employmentStatus': 'LEAVE',
        },
        {'displayName': 'Display Only'},
    ]


def test_list_employees_summaries_from_a_bare_list() -> None:
    rip, transport = _rip(_employee_list())
    result = rip.list_employees(
        limit=5, offset=2, status='ACTIVE', employment_type='FTE', include_ids=True
    )
    request = transport.requests[0]
    assert request.url == f'{BASE}/employees'
    assert request.params == {'limit': 5, 'offset': 2, 'status': 'ACTIVE', 'employmentType': 'FTE'}
    assert result['totalAvailable'] == 4
    first, second, third = result['employees']
    assert first == {
        'employee_ref': 'employee_1',
        'name': 'Annie',
        'email': 'ann@work.test',
        'title': 'Engineer',
        'department': 'Eng',
        'hire_date': '2024-01-01',
        'status': 'ACTIVE',
        'employee_id': 'e1',
    }
    assert second == {
        'employee_ref': 'employee_3',
        'name': 'Bob Ray',
        'email': 'bob@home.test',
        'title': 'Analyst',
        'department': '',
        'hire_date': 'h',
        'status': 'LEAVE',
        'employee_id': 'r3',
    }
    assert third['employee_ref'] == 'employee_4'
    assert third['name'] == 'Display Only'
    assert third['employee_id'] == ''


@pytest.mark.parametrize('key', ['employees', 'data', 'results'])
def test_list_employees_unwraps_common_envelopes(key: str) -> None:
    rip, transport = _rip({key: [{'id': 'e1', 'firstName': 'Ann'}]})
    result = rip.list_employees()
    assert transport.requests[0].params == {'limit': 25, 'offset': 0}
    assert result['employees'][0]['name'] == 'Ann'
    assert 'employee_id' not in result['employees'][0]
    assert result['totalAvailable'] == 1


def test_list_employees_passes_unknown_shapes_through() -> None:
    rip, _ = _rip({'unexpected': 1}, {'employees': 'bad', 'data': [{'id': 'e2'}]}, 'plain-string')
    assert rip.list_employees() == {'unexpected': 1}
    assert rip.list_employees()['totalAvailable'] == 1
    assert rip.list_employees() == {'items': 'plain-string'}


# MARK: - Other tools


def test_employee_and_compensation_lookups() -> None:
    rip, transport = _rip({'id': 'e1'}, {'id': 'e1'})
    rip.get_employee('e1')
    rip.list_compensations('e1')
    assert [r.url for r in transport.requests] == [f'{BASE}/employees/e1', f'{BASE}/employees/e1']
    with pytest.raises(ValueError, match='employee_id is required'):
        rip.get_employee('')
    with pytest.raises(ValueError, match='employee_id is required'):
        rip.list_compensations('')


def test_paged_lists_and_leave_requests() -> None:
    rip, transport = _rip({}, {}, {}, {}, {}, {}, {})
    rip.list_departments(limit=5, offset=1)
    rip.list_work_locations(limit=5, offset=1)
    rip.list_groups(limit=5, offset=1)
    rip.list_teams(limit=5, offset=1)
    rip.list_leave_requests(employee_id='e1', status='APPROVED', limit=5, offset=1)
    rip.list_leave_requests()
    rip.list_departments()
    departments, locations, groups, teams, leave, leave_bare, departments_default = (
        transport.requests
    )
    assert departments.url == f'{BASE}/departments'
    assert locations.url == f'{BASE}/work_locations'
    assert groups.url == f'{BASE}/groups'
    assert teams.url == f'{BASE}/teams'
    for request in (departments, locations, groups, teams):
        assert request.params == {'limit': 5, 'offset': 1}
    assert leave.url == f'{BASE}/leave_requests'
    assert leave.params == {'limit': 5, 'offset': 1, 'role': 'e1', 'status': 'APPROVED'}
    assert leave_bare.params == {'limit': 25, 'offset': 0}
    assert departments_default.params == {'limit': 25, 'offset': 0}
