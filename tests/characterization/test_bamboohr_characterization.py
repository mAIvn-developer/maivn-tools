# pyright: strict
"""Characterization of the BambooHR tools: employee id parsing, directory limits, reports."""

from __future__ import annotations

import base64
from typing import Any

import pytest

from maivn_tools.connectors.bamboohr import BambooHRToolSet
from maivn_tools.runtime.http import HttpResponse
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://api.bamboohr.com/api/gateway.php/acme'


def _hr() -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return BambooHRToolSet(subdomain='acme', api_key='bhr-fake', transport=transport), transport


# MARK: - Construction


def test_constructor_basic_auth_and_subdomain() -> None:
    with pytest.raises(ValueError, match='subdomain and api_key are required'):
        BambooHRToolSet(subdomain='', api_key='k')
    with pytest.raises(ValueError, match='subdomain and api_key are required'):
        BambooHRToolSet(subdomain='acme', api_key='')
    hr, transport = _hr()
    transport.enqueue(json_response({'fields': []}))
    hr.list_meta_fields()
    request = transport.requests[0]
    expected = base64.b64encode(b'bhr-fake:x').decode()
    assert request.url == f'{BASE}/v1/meta/fields/'
    assert request.headers['Authorization'] == f'Basic {expected}'
    assert hr.client is hr.client


# MARK: - Employees


def test_directory_listing_limits_and_summaries() -> None:
    hr, transport = _hr()
    body = {
        'fields': [{'id': 'displayName'}],
        'employees': [
            {
                'id': '1',
                'displayName': 'Ann Lee',
                'workEmail': 'ann@example.test',
                'jobTitle': 'Engineer',
                'department': 'Platform',
                'hireDate': '2024-01-01',
            },
            {'id': '2', 'preferredName': 'Bo', 'bestEmail': 'bo@example.test'},
            'junk',
            {'id': '4', 'firstName': 'Cy', 'lastName': 'Ray'},
        ],
    }
    for _ in range(4):
        transport.enqueue(json_response(body))
    transport.enqueue(json_response({'message': 'no employees'}))
    transport.enqueue(json_response(['not', 'a', 'dict']))
    everyone = hr.list_employees(limit=25, include_ids=True)
    limited = hr.list_employees(limit=2)
    unlimited = hr.list_employees(limit=0)
    default = hr.list_employees()
    odd_dict = hr.list_employees()
    odd_list = hr.list_employees()
    assert transport.requests[0].url == f'{BASE}/v1/employees/directory'
    assert everyone['totalAvailable'] == 4
    assert everyone['fields'] == [{'id': 'displayName'}]
    ann, bo, cy = everyone['employees']
    assert ann == {
        'employee_ref': 'employee_1',
        'name': 'Ann Lee',
        'email': 'ann@example.test',
        'title': 'Engineer',
        'department': 'Platform',
        'hire_date': '2024-01-01',
        'status': '',
        'employee_id': '1',
    }
    assert (bo['name'], bo['email']) == ('Bo', 'bo@example.test')
    assert cy['name'] == 'Cy Ray'
    assert cy['employee_ref'] == 'employee_4'
    assert [e['employee_ref'] for e in limited['employees']] == ['employee_1', 'employee_2']
    assert limited['totalAvailable'] == 4
    assert len(unlimited['employees']) == 3
    assert 'employee_id' not in default['employees'][0]
    assert odd_dict == {'message': 'no employees'}
    assert odd_list == ['not', 'a', 'dict']


def test_employee_reads_and_writes() -> None:
    hr, transport = _hr()
    for _ in range(3):
        transport.enqueue(json_response({'id': '1'}))
    hr.get_employee(1, fields=['firstName', 'lastName'])
    hr.create_employee({'firstName': 'Ann', 'lastName': 'Lee'})
    hr.update_employee(1, fields={'jobTitle': 'Lead'})
    got, created, updated = transport.requests
    assert got.url == f'{BASE}/v1/employees/1'
    assert got.params == {'fields': 'firstName,lastName'}
    assert (created.method, created.url, created.json_body) == (
        'POST',
        f'{BASE}/v1/employees',
        {'firstName': 'Ann', 'lastName': 'Lee'},
    )
    assert (updated.method, updated.url, updated.json_body) == (
        'POST',
        f'{BASE}/v1/employees/1',
        {'jobTitle': 'Lead'},
    )
    with pytest.raises(ValueError, match='employee_id and fields are required'):
        hr.get_employee(0, fields=['firstName'])
    with pytest.raises(ValueError, match='employee_id and fields are required'):
        hr.get_employee(1, fields=[])
    with pytest.raises(ValueError, match='fields must be non-empty'):
        hr.create_employee({})
    with pytest.raises(ValueError, match='fields must be non-empty'):
        hr.update_employee(1, fields={})


def test_employee_id_shapes() -> None:
    hr, transport = _hr()
    for _ in range(6):
        transport.enqueue(json_response({}))
    hr.update_employee(5, fields={'a': 1})
    hr.update_employee('6', fields={'a': 1})
    hr.update_employee({'employee_id': 7, 'id': 99}, fields={'a': 1})
    hr.update_employee({'id': '8'}, fields={'a': 1})
    hr.update_employee([-1, 'x', 9], fields={'a': 1})
    hr.update_employee(({'id': 10},), fields={'a': 1})
    assert [r.url.rsplit('/', 1)[1] for r in transport.requests] == ['5', '6', '7', '8', '9', '10']
    bad_ids: list[tuple[Any, str]] = [
        (True, 'employee_id must be a positive integer'),
        (0, 'employee_id must be a positive integer'),
        (-5, 'employee_id must be a positive integer'),
        ('abc', 'employee_id must be numeric'),
        ('0', 'employee_id must be a positive integer'),
        ('', 'employee_id is required'),
        ({}, 'employee_id is required'),
        ({'id': None}, 'employee_id is required'),
        ([], 'employee_id is required'),
        ([0, 'x'], 'employee_id is required'),
        (None, 'employee_id is required'),
    ]
    for bad, message in bad_ids:
        with pytest.raises(ValueError, match=message):
            hr.update_employee(bad, fields={'a': 1})
    assert len(transport.requests) == 6


# MARK: - Time off, reports, metadata


def test_time_off_requests() -> None:
    hr, transport = _hr()
    for _ in range(5):
        transport.enqueue(json_response([]))
    hr.get_who_is_out()
    hr.get_who_is_out(start='2026-05-01', end='2026-05-07')
    hr.list_time_off_requests()
    hr.list_time_off_requests(
        action='view', employee_id=5, start='2026-05-01', end='2026-05-07', status='approved'
    )
    hr.create_time_off_request(
        employee_id=5, time_off_type_id=2, start='2026-05-01', end='2026-05-02', amount=2.0
    )
    plain_out, ranged_out, plain_requests, filtered, created = transport.requests
    assert plain_out.url == f'{BASE}/v1/time_off/whos_out/'
    assert plain_out.params == {}
    assert ranged_out.params == {'start': '2026-05-01', 'end': '2026-05-07'}
    assert plain_requests.url == f'{BASE}/v1/time_off/requests/'
    assert plain_requests.params == {}
    assert filtered.params == {
        'action': 'view',
        'employeeId': 5,
        'start': '2026-05-01',
        'end': '2026-05-07',
        'status': 'approved',
    }
    assert (created.method, created.url) == ('PUT', f'{BASE}/v1/employees/5/time_off/request')
    assert created.json_body == {
        'timeOffTypeId': 2,
        'start': '2026-05-01',
        'end': '2026-05-02',
        'amount': 2.0,
    }
    with pytest.raises(ValueError, match='employee_id, time_off_type_id, start, and end'):
        hr.create_time_off_request(
            employee_id=0, time_off_type_id=2, start='a', end='b', amount=1.0
        )


def test_custom_reports_and_metadata() -> None:
    hr, transport = _hr()
    transport.enqueue(json_response({'employees': []}))
    transport.enqueue(
        HttpResponse(status=200, headers={}, body=b'a,b\n1,2\n', url='https://example.test/')
    )
    transport.enqueue(json_response({'timeOffTypes': []}))
    as_json = hr.get_custom_report(12)
    as_csv = hr.get_custom_report(12, format='CSV')
    hr.list_meta_time_off_types()
    json_request, csv_request, types_request = transport.requests
    assert json_request.url == f'{BASE}/v1/reports/12'
    assert json_request.params == {'format': 'JSON'}
    assert csv_request.params == {'format': 'CSV'}
    assert types_request.url == f'{BASE}/v1/meta/time_off/types/'
    assert as_json == {'employees': []}
    assert as_csv == {'status': 200, 'body': 'a,b\n1,2\n'}
    with pytest.raises(ValueError, match='invalid format'):
        hr.get_custom_report(12, format='HTML')
    with pytest.raises(ValueError, match='report_id is required'):
        hr.get_custom_report(0)


@pytest.mark.parametrize('report_format', ['CSV', 'JSON', 'PDF', 'XLS', 'XML'])
def test_every_documented_report_format_is_requested(report_format: str) -> None:
    hr, transport = _hr()
    transport.enqueue(json_response({'employees': []}))
    hr.get_custom_report(12, format=report_format)
    assert transport.requests[0].params == {'format': report_format}
