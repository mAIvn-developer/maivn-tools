# pyright: strict
"""Characterization of the Lever tools: sandbox routing, summaries, pagination, mutations."""

from __future__ import annotations

import base64
from typing import Any

import pytest

from maivn_tools.connectors.lever import LeverToolSet
from maivn_tools.testing import MockTransport, json_response

LIVE = 'https://api.lever.co/v1'
SANDBOX = 'https://api.sandbox.lever.co/v1'


def _lever(*, sandbox: bool = False) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return LeverToolSet(api_key='lever-fake', sandbox=sandbox, transport=transport), transport


# MARK: - Construction


def test_constructor_hosts_and_basic_auth() -> None:
    with pytest.raises(ValueError, match='api_key is required'):
        LeverToolSet(api_key='')
    live, live_transport = _lever()
    sandbox, sandbox_transport = _lever(sandbox=True)
    live_transport.enqueue(json_response({'data': []}))
    sandbox_transport.enqueue(json_response({'data': []}))
    live.list_stages()
    sandbox.list_stages()
    assert live_transport.requests[0].url == f'{LIVE}/stages'
    assert sandbox_transport.requests[0].url == f'{SANDBOX}/stages'
    expected = base64.b64encode(b'lever-fake:').decode()
    assert live_transport.requests[0].headers['Authorization'] == f'Basic {expected}'
    assert live.client is live.client


# MARK: - Opportunities


def test_opportunity_listing_and_summaries() -> None:
    lever, transport = _lever()
    body = {
        'data': [
            {
                'id': 'o1',
                'name': 'Ann Lee',
                'emails': ['ann@example.test', 'other@example.test'],
                'headline': 'Engineer',
                'stage': {'text': 'Onsite'},
                'archived': {'reason': 'x'},
                'createdAt': 1,
            },
            'junk',
            {'emails': [5], 'stage': 'Applied'},
            {'emails': 'bad', 'name': None},
        ],
        'next': 'cursor',
        'hasNext': True,
    }
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(['not', 'a', 'dict']))
    transport.enqueue(json_response({'data': 'not-a-list'}))
    result = lever.list_opportunities(
        contact_id='c1',
        email='ann@example.test',
        posting_id='p1',
        stage_id='s1',
        archived=True,
        limit=5,
        offset='tok',
        include_ids=True,
    )
    plain = lever.list_opportunities(archived=False)
    odd_list = lever.list_opportunities()
    odd_data = lever.list_opportunities()
    first, second = transport.requests[:2]
    assert first.url == f'{LIVE}/opportunities'
    assert first.params == {
        'limit': 5,
        'contact_id': 'c1',
        'email': 'ann@example.test',
        'posting_id': 'p1',
        'stage_id': 's1',
        'archived': 'true',
        'offset': 'tok',
    }
    assert second.params == {'limit': 25, 'archived': 'false'}
    ann, applied, bare = result['candidates']
    assert ann == {
        'candidate_ref': 'candidate_1',
        'name': 'Ann Lee',
        'email': 'ann@example.test',
        'headline': 'Engineer',
        'stage': 'Onsite',
        'archived': True,
        'created_at': 1,
        'opportunity_id': 'o1',
    }
    assert applied['candidate_ref'] == 'candidate_3'
    assert applied['email'] == ''
    assert applied['stage'] == 'Applied'
    assert applied['archived'] is False
    assert bare['email'] == ''
    assert bare['name'] == ''
    assert result['next'] == 'cursor'
    assert result['hasNext'] is True
    assert 'opportunity_id' not in plain['candidates'][0]
    assert odd_list == ['not', 'a', 'dict']
    assert odd_data == {'data': 'not-a-list'}


def test_opportunity_actions() -> None:
    lever, transport = _lever()
    for _ in range(4):
        transport.enqueue(json_response({'data': {}}))
    lever.get_opportunity('o1')
    lever.create_opportunity(perform_as='u1', opportunity={'name': 'Bob'})
    lever.update_opportunity_stage('o1', perform_as='u1', stage_id='s2')
    lever.archive_opportunity('o1', perform_as='u1', archive_reason_id='r1')
    got, created, staged, archived = transport.requests
    assert got.url == f'{LIVE}/opportunities/o1'
    assert (created.method, created.params, created.json_body) == (
        'POST',
        {'perform_as': 'u1'},
        {'name': 'Bob'},
    )
    assert (staged.method, staged.url) == ('PUT', f'{LIVE}/opportunities/o1/stage')
    assert staged.params == {'perform_as': 'u1'}
    assert staged.json_body == {'stage': 's2'}
    assert (archived.method, archived.url) == ('PUT', f'{LIVE}/opportunities/o1/archived')
    assert archived.json_body == {'reason': 'r1'}
    with pytest.raises(ValueError, match='opportunity_id is required'):
        lever.get_opportunity('')
    with pytest.raises(ValueError, match='perform_as and opportunity are required'):
        lever.create_opportunity(perform_as='', opportunity={'name': 'x'})
    with pytest.raises(ValueError, match='are required'):
        lever.update_opportunity_stage('o1', perform_as='u1', stage_id='')
    with pytest.raises(ValueError, match='are required'):
        lever.archive_opportunity('o1', perform_as='', archive_reason_id='r1')


# MARK: - Postings, users, feedback


def test_posting_listing() -> None:
    lever, transport = _lever()
    body = {
        'data': [
            {
                'id': 'p1',
                'text': 'Engineer',
                'state': 'published',
                'categories': {'team': 'Platform', 'location': 'Remote'},
            },
            'junk',
            {'categories': 'bad'},
        ],
        'next': 'n',
    }
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(['list']))
    transport.enqueue(json_response({'data': None}))
    transport.enqueue(json_response({'id': 'p1'}))
    result = lever.list_postings(
        state='published', location='Remote', limit=5, offset='o', include_ids=True
    )
    plain = lever.list_postings()
    odd_list = lever.list_postings()
    odd_data = lever.list_postings()
    lever.get_posting('p1')
    first, second = transport.requests[:2]
    assert first.url == f'{LIVE}/postings'
    assert first.params == {'limit': 5, 'state': 'published', 'location': 'Remote', 'offset': 'o'}
    assert second.params == {'limit': 25}
    assert result['jobs'][0] == {
        'job_ref': 'job_1',
        'title': 'Engineer',
        'state': 'published',
        'team': 'Platform',
        'department': '',
        'location': 'Remote',
        'commitment': '',
        'created_at': '',
        'posting_id': 'p1',
    }
    assert result['jobs'][1]['job_ref'] == 'job_3'
    assert result['hasNext'] is False
    assert 'posting_id' not in plain['jobs'][0]
    assert odd_list == ['list']
    assert odd_data == {'data': None}
    assert transport.requests[-1].url == f'{LIVE}/postings/p1'
    with pytest.raises(ValueError, match='posting_id is required'):
        lever.get_posting('')


def test_user_listing_and_feedback() -> None:
    lever, transport = _lever()
    body = {
        'data': [
            {'id': 'u1', 'name': 'Ann', 'email': 'ann@example.test', 'accessRole': 'admin'},
            'junk',
            {'name': None},
        ],
        'hasNext': True,
    }
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(['list']))
    transport.enqueue(json_response({'data': 'x'}))
    transport.enqueue(json_response({'data': []}))
    transport.enqueue(json_response({'data': []}))
    result = lever.list_users(access_role='admin', limit=5, offset='o', include_ids=True)
    plain = lever.list_users()
    odd_list = lever.list_users()
    odd_data = lever.list_users()
    lever.list_feedback('o1')
    lever.list_feedback('o1', limit=3, offset='tok')
    first, second = transport.requests[:2]
    assert first.url == f'{LIVE}/users'
    assert first.params == {'limit': 5, 'access_role': 'admin', 'offset': 'o'}
    assert second.params == {'limit': 25}
    assert result['users'][0] == {
        'user_ref': 'user_1',
        'name': 'Ann',
        'email': 'ann@example.test',
        'access_role': 'admin',
        'deactivated_at': '',
        'user_id': 'u1',
    }
    assert result['users'][1]['user_ref'] == 'user_3'
    assert result['users'][1]['name'] == ''
    assert result['hasNext'] is True
    assert 'user_id' not in plain['users'][0]
    assert odd_list == ['list']
    assert odd_data == {'data': 'x'}
    plain_feedback, paged_feedback = transport.requests[4:]
    assert plain_feedback.url == f'{LIVE}/opportunities/o1/feedback'
    assert plain_feedback.params == {'limit': 25}
    assert paged_feedback.params == {'limit': 3, 'offset': 'tok'}
    with pytest.raises(ValueError, match='opportunity_id is required'):
        lever.list_feedback('')
