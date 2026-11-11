# pyright: strict
"""Characterization of the Deel tools: people and contract summaries, adjustments, time off."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.deel import DeelToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://api.letsdeel.com/rest/v2'


def _deel() -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return DeelToolSet(api_token='deel-fake', transport=transport), transport


# MARK: - Construction


def test_constructor_bearer_auth_and_base_url() -> None:
    with pytest.raises(ValueError, match='api_token is required'):
        DeelToolSet(api_token='')
    deel, transport = _deel()
    transport.enqueue(json_response({'data': []}))
    deel.list_legal_entities()
    assert transport.requests[0].url == f'{BASE}/legal-entities'
    assert transport.requests[0].headers['Authorization'] == 'Bearer deel-fake'
    custom_transport = MockTransport()
    custom_transport.enqueue(json_response({}))
    DeelToolSet(
        api_token='t', base_url='https://deel.example.test/', transport=custom_transport
    ).list_legal_entities()
    assert custom_transport.requests[0].url == 'https://deel.example.test/rest/v2/legal-entities'
    assert deel.client is deel.client


# MARK: - People


def test_people_listing_summaries() -> None:
    deel, transport = _deel()
    people: list[Any] = [
        {
            'id': 'p1',
            'full_name': 'Ann Lee',
            'emails': [{'value': 'ann@example.test'}],
            'job_title': 'Engineer',
            'department': 'Platform',
            'hiring_status': 'active',
            'hiring_type': 'employee',
            'start_date': '2024-01-01',
        },
        'junk',
        {'id': 'p3', 'first_name': 'Bo', 'last_name': 'Ray', 'emails': ['bo@example.test']},
        {'email': 'c@example.test', 'title': 'Lead', 'hire_date': '2023-01-01', 'emails': 'bad'},
        {'work_email': 'w@example.test', 'emails': [{'value': 5}], 'department': None},
        {'emails': [5]},
    ]
    body = {'data': people, 'page': {'total': 6}}
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response({'data': 'bad'}))
    transport.enqueue(json_response(['not', 'a', 'dict']))
    full = deel.list_people(
        limit=5, offset=10, hiring_types=['employee', 'contractor'], include_ids=True
    )
    plain = deel.list_people()
    odd_data = deel.list_people()
    odd_raw = deel.list_people()
    first, second = transport.requests[:2]
    assert first.url == f'{BASE}/people'
    assert first.params == {'limit': 5, 'offset': 10, 'hiring_types': 'employee,contractor'}
    assert second.params == {'limit': 25, 'offset': 0}
    assert full['page'] == {'total': 6}
    assert full['employees'][0] == {
        'employee_ref': 'employee_1',
        'name': 'Ann Lee',
        'email': 'ann@example.test',
        'title': 'Engineer',
        'department': 'Platform',
        'hiring_status': 'active',
        'hiring_type': 'employee',
        'start_date': '2024-01-01',
        'person_id': 'p1',
    }
    _, bo, cy, wen, empty = full['employees']
    assert (bo['employee_ref'], bo['name'], bo['email']) == (
        'employee_3',
        'Bo Ray',
        'bo@example.test',
    )
    assert (cy['email'], cy['title'], cy['start_date']) == ('c@example.test', 'Lead', '2023-01-01')
    assert (wen['email'], wen['department']) == ('w@example.test', '')
    assert empty['email'] == ''
    assert 'person_id' not in plain['employees'][0]
    assert odd_data == {'data': 'bad'}
    assert odd_raw == ['not', 'a', 'dict']


def test_person_lookup() -> None:
    deel, transport = _deel()
    transport.enqueue(json_response({'data': {}}))
    deel.get_person('p1')
    assert transport.requests[0].url == f'{BASE}/people/p1'
    with pytest.raises(ValueError, match='person_id is required'):
        deel.get_person('')


# MARK: - Contracts


def test_contract_listing_summaries() -> None:
    deel, transport = _deel()
    contracts: list[Any] = [
        {
            'id': 'c1',
            'title': 'Dev',
            'type': 'ongoing_time_based',
            'status': 'in_progress',
            'worker': {'full_name': 'Ann Lee'},
            'country': 'US',
            'start_date': '2024-01-01',
        },
        'junk',
        {
            'id': 'c3',
            'job_title': 'Ops',
            'contract_type': 'fixed',
            'worker': 'bad',
            'country_code': 'GB',
        },
    ]
    body = {'data': contracts, 'page': {'total': 3}}
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response({'data': None}))
    full = deel.list_contracts(
        types=['fixed', 'pay_as_you_go'], statuses=['signed'], limit=5, offset=2, include_ids=True
    )
    plain = deel.list_contracts()
    odd = deel.list_contracts()
    first, second = transport.requests[:2]
    assert first.url == f'{BASE}/contracts'
    assert first.params == {
        'limit': 5,
        'offset': 2,
        'types': 'fixed,pay_as_you_go',
        'statuses': 'signed',
    }
    assert second.params == {'limit': 25, 'offset': 0}
    assert full['contracts'][0] == {
        'contract_ref': 'contract_1',
        'title': 'Dev',
        'type': 'ongoing_time_based',
        'status': 'in_progress',
        'worker_name': 'Ann Lee',
        'country': 'US',
        'start_date': '2024-01-01',
        'contract_id': 'c1',
    }
    fallback = full['contracts'][1]
    assert fallback['contract_ref'] == 'contract_3'
    assert (fallback['title'], fallback['type'], fallback['country']) == ('Ops', 'fixed', 'GB')
    assert fallback['worker_name'] == ''
    assert 'contract_id' not in plain['contracts'][0]
    assert odd == {'data': None}


def test_contract_lookup() -> None:
    deel, transport = _deel()
    transport.enqueue(json_response({'data': {}}))
    deel.get_contract('c1')
    assert transport.requests[0].url == f'{BASE}/contracts/c1'
    with pytest.raises(ValueError, match='contract_id is required'):
        deel.get_contract('')


# MARK: - Adjustments, time off, payroll


def test_invoice_adjustments() -> None:
    deel, transport = _deel()
    for _ in range(3):
        transport.enqueue(json_response({'data': {}}))
    deel.create_invoice_adjustment(
        'c1', amount=50.0, date_submission='2026-05-01', description='Bonus'
    )
    deel.create_invoice_adjustment(
        'c1',
        amount=10.0,
        date_submission='2026-05-01',
        description='Expense',
        adjustment_type='expense',
    )
    deel.list_invoice_adjustments()
    default, typed, listed = transport.requests
    assert (default.method, default.url) == ('POST', f'{BASE}/invoice-adjustments')
    assert default.json_body == {
        'contract_id': 'c1',
        'amount': 50.0,
        'date_submission': '2026-05-01',
        'description': 'Bonus',
        'type': 'bonus',
    }
    assert typed.json_body['type'] == 'expense'
    assert listed.params == {'limit': 25, 'offset': 0}
    transport.enqueue(json_response({}))
    deel.list_invoice_adjustments(contract_id='c1', limit=5, offset=1)
    assert transport.requests[-1].params == {'limit': 5, 'offset': 1, 'contract_id': 'c1'}
    with pytest.raises(ValueError, match='contract_id, amount, date_submission, and description'):
        deel.create_invoice_adjustment(
            'c1', amount=0, date_submission='2026-05-01', description='Bonus'
        )
    assert len(transport.requests) == 4


def test_time_off_and_payroll() -> None:
    deel, transport = _deel()
    for _ in range(5):
        transport.enqueue(json_response({'data': []}))
    deel.list_time_off('h1', limit=5, offset=2)
    deel.review_time_off('t1', approve=True)
    deel.review_time_off('t1', approve=False)
    deel.list_payroll_events('le1', limit=5, offset=2)
    deel.list_payroll_events('le1')
    listed, approved, rejected, events, default_events = transport.requests
    assert listed.url == f'{BASE}/time_offs/profile/h1'
    assert listed.params == {'limit': 5, 'offset': 2}
    assert approved.url == f'{BASE}/time_offs/review'
    assert approved.json_body == {'data': {'ids': ['t1'], 'status': 'APPROVED'}}
    assert rejected.json_body == {'data': {'ids': ['t1'], 'status': 'REJECTED'}}
    assert events.url == f'{BASE}/gp/legal-entities/le1/reports'
    assert events.params == {'limit': 5, 'offset': 2}
    assert default_events.params == {'limit': 25, 'offset': 0}
    with pytest.raises(ValueError, match='hris_profile_id is required'):
        deel.list_time_off('')
    with pytest.raises(ValueError, match='time_off_id is required'):
        deel.review_time_off('', approve=True)
    with pytest.raises(ValueError, match='legal_entity_id is required'):
        deel.list_payroll_events('')
