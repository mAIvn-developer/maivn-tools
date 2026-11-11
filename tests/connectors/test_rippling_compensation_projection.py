# pyright: strict
"""Rippling list_compensations returns compensation only, not the employee record (U06-D11)."""

from __future__ import annotations

from maivn_tools.connectors.rippling import RipplingToolSet
from maivn_tools.testing import MockTransport, json_response

EMPLOYEE = {
    'id': 'e1',
    'name': 'Ada Lovelace',
    'personalEmail': 'ada@example.test',
    'phone': '+15550100',
    'manager': 'e0',
    'ssnLast4': '1234',
    'compensation': {'annualSalary': 120000, 'currency': 'USD'},
    'hourlyWage': None,
    'targetAnnualBonus': 10000,
    'salaryEffectiveDate': '2026-01-01',
}


def test_only_compensation_fields_reach_the_model() -> None:
    transport = MockTransport()
    transport.enqueue(json_response(EMPLOYEE))
    rippling = RipplingToolSet(access_token='rk', transport=transport)

    result = rippling.list_compensations('e1')

    assert result == {
        'employee_id': 'e1',
        'compensation': {
            'compensation': {'annualSalary': 120000, 'currency': 'USD'},
            'hourlyWage': None,
            'targetAnnualBonus': 10000,
            'salaryEffectiveDate': '2026-01-01',
        },
    }


def test_a_record_without_compensation_fields_gives_an_empty_projection() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({'id': 'e1', 'name': 'Ada'}))
    rippling = RipplingToolSet(access_token='rk', transport=transport)

    assert rippling.list_compensations('e1') == {'employee_id': 'e1', 'compensation': {}}
