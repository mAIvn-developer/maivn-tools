# pyright: strict
"""Characterization tests for the Greenhouse Harvest connector."""

from __future__ import annotations

import base64
from typing import Any

import pytest

from maivn_tools.connectors.greenhouse import GreenhouseToolSet
from maivn_tools.testing import MockTransport, json_response

_BASE = 'https://harvest.greenhouse.io'


def _gh(*bodies: Any, on_behalf_of: str | None = '1234') -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return GreenhouseToolSet(
        api_key='gh-secret', on_behalf_of=on_behalf_of, transport=transport
    ), transport


def _vals(*values: Any) -> list[Any]:
    return list(values)


def test_constructor_and_basic_auth_with_blank_password() -> None:
    with pytest.raises(ValueError, match='api_key is required'):
        GreenhouseToolSet(api_key='')
    tool, transport = _gh([])
    tool.list_jobs()
    request = transport.requests[0]
    assert request.url == f'{_BASE}/v1/jobs'
    token = request.headers['Authorization'].removeprefix('Basic ')
    assert base64.b64decode(token).decode() == 'gh-secret:'
    assert tool.client is tool.client


def test_list_jobs_params_summary_and_passthrough() -> None:
    job = {
        'id': 1,
        'name': 'Engineer',
        'status': 'open',
        'offices': [{'name': 'Berlin'}, 'junk', {}],
        'opened_at': 'o',
        'closed_at': None,
    }
    tool, transport = _gh(
        [job, 'junk'], [job], {'message': 'not a list'}, [{'id': 2, 'offices': 'odd'}]
    )
    result = tool.list_jobs(status='open', per_page=5, page=2, include_ids=True)
    request = transport.requests[0]
    assert request.params == {'per_page': 5, 'page': 2, 'status': 'open'}
    assert result['jobs'][0] == {
        'job_ref': 'job_1',
        'name': 'Engineer',
        'status': 'open',
        'office_names': ['Berlin', ''],
        'opened_at': 'o',
        'closed_at': None,
        'job_id': 1,
    }
    plain = tool.list_jobs()
    assert transport.requests[1].params == {'per_page': 25, 'page': 1}
    assert 'job_id' not in plain['jobs'][0]
    assert tool.list_jobs() == {'message': 'not a list'}
    assert tool.list_jobs()['jobs'][0]['office_names'] == []


def test_list_candidates_params_summary_and_passthrough() -> None:
    candidate = {
        'id': 9,
        'first_name': 'Ada',
        'last_name': 'Lovelace',
        'email_addresses': [{'value': 'ada@example.test'}, {'value': 'other@example.test'}],
        'title': 'Analyst',
        'company': 'Engines',
        'application_date': 'ad',
        'created_at': 'ca',
    }
    sparse = {
        'id': 10,
        'first_name': 'Solo',
        'last_name': '',
        'email_addresses': ['odd'],
        'title': None,
        'company': None,
        'created_at': 'ca',
    }
    tool, transport = _gh(
        [candidate, 'junk', sparse], [candidate], {'message': 'nope'}, [{'email_addresses': []}]
    )
    result = tool.list_candidates(
        email='ada@example.test',
        updated_after='2026-01-01',
        job_id=3,
        per_page=5,
        page=2,
        include_ids=True,
    )
    request = transport.requests[0]
    assert request.url == f'{_BASE}/v1/candidates'
    assert request.params == {
        'per_page': 5,
        'page': 2,
        'email': 'ada@example.test',
        'updated_after': '2026-01-01',
        'job_id': 3,
    }
    assert result['candidates'][0] == {
        'candidate_ref': 'candidate_1',
        'name': 'Ada Lovelace',
        'email': 'ada@example.test',
        'title': 'Analyst',
        'company': 'Engines',
        'application_date': 'ad',
        'candidate_id': 9,
    }
    assert result['candidates'][1] == {
        'candidate_ref': 'candidate_3',
        'name': 'Solo',
        'email': '',
        'title': '',
        'company': '',
        'application_date': 'ca',
        'candidate_id': 10,
    }
    plain = tool.list_candidates()
    assert transport.requests[1].params == {'per_page': 25, 'page': 1}
    assert 'candidate_id' not in plain['candidates'][0]
    assert tool.list_candidates() == {'message': 'nope'}
    assert tool.list_candidates()['candidates'][0]['email'] == ''


def test_read_requests() -> None:
    tool, transport = _gh(*[{}] * 9)
    tool.get_job(5)
    tool.get_candidate(6)
    tool.list_applications()
    tool.list_applications(job_id=5, status='active', per_page=10, page=3)
    tool.list_scorecards()
    tool.list_scorecards(application_id=7, per_page=10, page=2)
    tool.list_offers()
    tool.list_offers(application_id=7, per_page=10, page=2)
    got = [(r.method, r.url.removeprefix(_BASE), r.params) for r in transport.requests[:8]]
    assert got == [
        ('GET', '/v1/jobs/5', {}),
        ('GET', '/v1/candidates/6', {}),
        ('GET', '/v1/applications', {'per_page': 25, 'page': 1}),
        ('GET', '/v1/applications', {'per_page': 10, 'page': 3, 'job_id': 5, 'status': 'active'}),
        ('GET', '/v1/scorecards', {'per_page': 25, 'page': 1}),
        ('GET', '/v1/applications/7/scorecards', {'per_page': 10, 'page': 2}),
        ('GET', '/v1/offers', {'per_page': 25, 'page': 1}),
        ('GET', '/v1/applications/7/offers', {'per_page': 10, 'page': 2}),
    ]


def test_write_requests_carry_on_behalf_of() -> None:
    tool, transport = _gh({}, {}, {}, {})
    tool.create_candidate({'first_name': 'Ada'})
    tool.advance_application(7, from_stage_id=3)
    tool.reject_application(8, rejection_reason_id=2)
    tool.reject_application({'application_id': '9'}, rejection_reason_id=2, notes='n')
    got = [
        (r.method, r.url.removeprefix(_BASE), r.json_body, r.headers['On-Behalf-Of'])
        for r in transport.requests
    ]
    assert got == [
        ('POST', '/v1/candidates', {'first_name': 'Ada'}, '1234'),
        ('POST', '/v1/applications/7/advance', {'from_stage_id': 3}, '1234'),
        ('POST', '/v1/applications/8/reject', {'rejection_reason_id': 2}, '1234'),
        ('POST', '/v1/applications/9/reject', {'rejection_reason_id': 2, 'notes': 'n'}, '1234'),
    ]


def test_write_requires_on_behalf_of_and_reads_do_not_send_it() -> None:
    tool, transport = _gh({}, on_behalf_of=None)
    tool.get_job(1)
    assert 'On-Behalf-Of' not in transport.requests[0].headers
    for call in (
        lambda: tool.create_candidate({'a': 1}),
        lambda: tool.advance_application(1, from_stage_id=2),
        lambda: tool.reject_application(1, rejection_reason_id=2),
    ):
        with pytest.raises(ValueError, match='on_behalf_of must be set in the constructor'):
            call()
    assert len(transport.requests) == 1


def test_validation_errors() -> None:
    tool, transport = _gh()
    calls = [
        (lambda: tool.get_job(0), 'job_id is required'),
        (lambda: tool.get_candidate(0), 'candidate_id is required'),
        (lambda: tool.create_candidate({}), 'candidate must be non-empty'),
        (
            lambda: tool.advance_application(0, from_stage_id=1),
            'application_id and from_stage_id are required',
        ),
        (
            lambda: tool.advance_application(1, from_stage_id=0),
            'application_id and from_stage_id are required',
        ),
        (
            lambda: tool.reject_application(1, rejection_reason_id=0),
            'rejection_reason_id is required',
        ),
    ]
    for call, match in calls:
        with pytest.raises(ValueError, match=match):
            call()
    assert transport.requests == []


def test_application_id_resolution() -> None:
    tool, transport = _gh(*[{}] * 7)
    for value in _vals(
        '11',
        {'id': 12},
        {'application_id': '13', 'id': 99},
        [{'x': 1}, 14],
        ({'id': 15},),
        {'id': {'id': 16}},
        [[], '17'],
    ):
        tool.reject_application(value, rejection_reason_id=1)
    assert [r.url.split('/')[-2] for r in transport.requests] == [
        '11',
        '12',
        '13',
        '14',
        '15',
        '16',
        '17',
    ]


def test_application_id_rejections() -> None:
    tool, transport = _gh()
    for bad, match in (
        (True, 'positive integer'),
        (0, 'positive integer'),
        (-5, 'positive integer'),
        ('0', 'positive integer'),
        ('-3', 'positive integer'),
        ('abc', 'must be numeric'),
        ('', 'application_id is required'),
        (None, 'application_id is required'),
        ({}, 'application_id is required'),
        ({'application_id': None}, 'application_id is required'),
        ([], 'application_id is required'),
        (['x', 0], 'application_id is required'),
        (1.5, 'application_id is required'),
    ):
        with pytest.raises(ValueError, match=match):
            tool.reject_application(bad, rejection_reason_id=1)
    assert transport.requests == []
