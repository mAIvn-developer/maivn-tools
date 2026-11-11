# pyright: strict
"""Characterization of the PostHog tools: host pairing, project paths, summaries."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.posthog import PostHogToolSet
from maivn_tools.testing import MockTransport, json_response


def _ph(
    *, host: str | None = None, project_api_key: str | None = 'phc_fake'
) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    kwargs: dict[str, Any] = {} if host is None else {'host': host}
    return (
        PostHogToolSet(
            personal_api_key='phx_fake',
            project_api_key=project_api_key,
            project_id=42,
            transport=transport,
            **kwargs,
        ),
        transport,
    )


# MARK: - Construction and host pairing


def test_constructor_requires_key_and_project() -> None:
    with pytest.raises(ValueError, match='personal_api_key and project_id are required'):
        PostHogToolSet(personal_api_key='', project_id=1)
    with pytest.raises(ValueError, match='personal_api_key and project_id are required'):
        PostHogToolSet(personal_api_key='k', project_id=0)


@pytest.mark.parametrize(
    ('host', 'management', 'ingestion'),
    [
        (None, 'us.posthog.com', 'us.i.posthog.com'),
        ('eu.posthog.com', 'eu.posthog.com', 'eu.i.posthog.com'),
        ('app.posthog.com', 'app.posthog.com', 'app.i.posthog.com'),
        ('posthog.internal.example', 'posthog.internal.example', 'posthog.internal.example'),
    ],
)
def test_management_and_ingestion_hosts_are_paired(
    host: str | None, management: str, ingestion: str
) -> None:
    ph, transport = _ph(host=host)
    transport.enqueue(json_response({'results': []}))
    transport.enqueue(json_response({'status': 1}))
    ph.list_cohorts()
    ph.capture(event='signup', distinct_id='u1')
    cohorts, capture = transport.requests
    assert cohorts.url == f'https://{management}/api/projects/42/cohorts/'
    assert cohorts.headers['Authorization'] == 'Bearer phx_fake'
    assert capture.url == f'https://{ingestion}/i/v0/e/'
    assert ph.client is ph.client


# MARK: - Capture


def test_capture_body_and_requirements() -> None:
    ph, transport = _ph()
    transport.enqueue(json_response({'status': 1}))
    transport.enqueue(json_response({'status': 1}))
    ph.capture(event='signup', distinct_id='u1')
    ph.capture(
        event='purchase',
        distinct_id='u1',
        properties={'amount': 5},
        timestamp='2026-05-01T00:00:00Z',
    )
    minimal, full = transport.requests
    assert minimal.json_body == {'api_key': 'phc_fake', 'event': 'signup', 'distinct_id': 'u1'}
    assert full.json_body == {
        'api_key': 'phc_fake',
        'event': 'purchase',
        'distinct_id': 'u1',
        'properties': {'amount': 5},
        'timestamp': '2026-05-01T00:00:00Z',
    }
    with pytest.raises(ValueError, match='event and distinct_id are required'):
        ph.capture(event='', distinct_id='u1')
    keyless, keyless_transport = _ph(project_api_key=None)
    with pytest.raises(ValueError, match='project_api_key must be set to capture events'):
        keyless.capture(event='e', distinct_id='u1')
    assert keyless_transport.requests == []


# MARK: - Listings


def test_event_listing() -> None:
    ph, transport = _ph()
    body = {
        'results': [
            {
                'id': 'e1',
                'event': 'signup',
                'distinct_id': 'u1',
                'timestamp': 't',
                'person': {'name': 'Ann'},
            },
            'junk',
            {'person': 'bad'},
        ],
        'next': 'https://us.posthog.com/next',
    }
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response({'detail': 'not a result list'}))
    result = ph.list_events(
        after='a', before='b', distinct_id='u1', event='signup', limit=5, include_ids=True
    )
    plain = ph.list_events()
    odd = ph.list_events()
    first, second, _ = transport.requests
    assert first.url == 'https://us.posthog.com/api/projects/42/events/'
    assert first.params == {
        'limit': 5,
        'after': 'a',
        'before': 'b',
        'distinct_id': 'u1',
        'event': 'signup',
    }
    assert second.params == {'limit': 25}
    assert result['events'][0] == {
        'event_ref': 'event_1',
        'event': 'signup',
        'distinct_id': 'u1',
        'timestamp': 't',
        'person_name': 'Ann',
        'event_id': 'e1',
    }
    assert result['events'][1]['event_ref'] == 'event_3'
    assert result['events'][1]['person_name'] == ''
    assert result['next'] == 'https://us.posthog.com/next'
    assert 'event_id' not in plain['events'][0]
    assert odd == {'detail': 'not a result list'}


def test_insight_listing_and_lookup() -> None:
    ph, transport = _ph()
    body = {
        'results': [
            {
                'id': 7,
                'short_id': 'abc',
                'derived_name': 'Weekly signups',
                'created_by': {'email': 'ann@example.test'},
                'updated_at': 't',
            },
            'junk',
            {'name': 'Named', 'created_by': 'bad'},
        ],
        'next': None,
    }
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response({'detail': 'x'}))
    transport.enqueue(json_response({'id': 7}))
    result = ph.list_insights(limit=3, include_ids=True)
    plain = ph.list_insights()
    odd = ph.list_insights()
    ph.get_insight(7)
    assert transport.requests[0].url == 'https://us.posthog.com/api/projects/42/insights/'
    assert transport.requests[0].params == {'limit': 3}
    assert transport.requests[1].params == {'limit': 25}
    assert result['insights'][0] == {
        'insight_ref': 'insight_1',
        'name': 'Weekly signups',
        'description': '',
        'created_by': 'ann@example.test',
        'updated_at': 't',
        'insight_id': 7,
        'short_id': 'abc',
    }
    assert result['insights'][1]['name'] == 'Named'
    assert result['insights'][1]['created_by'] == ''
    assert 'insight_id' not in plain['insights'][0]
    assert odd == {'detail': 'x'}
    assert transport.requests[3].url == 'https://us.posthog.com/api/projects/42/insights/7/'
    with pytest.raises(ValueError, match='insight_id is required'):
        ph.get_insight(0)


def test_person_listing() -> None:
    ph, transport = _ph()
    body = {
        'results': [
            {
                'id': 'p1',
                'properties': {'name': 'Ann', 'email': 'ann@example.test'},
                'distinct_ids': ['u1', 'u2'],
                'created_at': 't',
            },
            'junk',
            {'properties': {'email': 'only@example.test'}, 'distinct_ids': 'bad'},
            {'properties': 'bad'},
        ],
        'next': 'cursor',
    }
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response({'detail': 'x'}))
    result = ph.list_persons(search='ann', distinct_id='u1', limit=5, include_ids=True)
    plain = ph.list_persons()
    odd = ph.list_persons()
    first, second, _ = transport.requests
    assert first.url == 'https://us.posthog.com/api/projects/42/persons/'
    assert first.params == {'limit': 5, 'search': 'ann', 'distinct_id': 'u1'}
    assert second.params == {'limit': 25}
    ann, only, bare = result['persons']
    assert ann == {
        'person_ref': 'person_1',
        'name': 'Ann',
        'email': 'ann@example.test',
        'distinct_id': 'u1',
        'created_at': 't',
        'person_id': 'p1',
        'distinct_ids': ['u1', 'u2'],
    }
    assert only['name'] == 'only@example.test'
    assert only['distinct_id'] == ''
    assert only['distinct_ids'] == []
    assert bare['person_ref'] == 'person_4'
    assert 'person_id' not in plain['persons'][0]
    assert odd == {'detail': 'x'}


# MARK: - Queries and feature flags


def test_hogql_and_feature_flags() -> None:
    ph, transport = _ph()
    for _ in range(6):
        transport.enqueue(json_response({'results': []}))
    ph.query_hogql(query='SELECT 1')
    ph.list_feature_flags()
    ph.create_feature_flag(key='beta')
    ph.create_feature_flag(key='gamma', name='Gamma', filters={'groups': []}, active=False)
    ph.update_feature_flag(9, active=False)
    ph.update_feature_flag(9, filters={'groups': []}, name='New')
    hogql, flags, create, create_full, deactivate, update_full = transport.requests
    assert hogql.url == 'https://us.posthog.com/api/projects/42/query/'
    assert hogql.json_body == {'query': {'kind': 'HogQLQuery', 'query': 'SELECT 1'}}
    assert flags.url == 'https://us.posthog.com/api/projects/42/feature_flags/'
    assert create.json_body == {'key': 'beta', 'active': True}
    assert create_full.json_body == {
        'key': 'gamma',
        'active': False,
        'name': 'Gamma',
        'filters': {'groups': []},
    }
    assert (deactivate.method, deactivate.url) == (
        'PATCH',
        'https://us.posthog.com/api/projects/42/feature_flags/9/',
    )
    assert deactivate.json_body == {'active': False}
    assert update_full.json_body == {'filters': {'groups': []}, 'name': 'New'}
    with pytest.raises(ValueError, match='query is required'):
        ph.query_hogql(query='')
    with pytest.raises(ValueError, match='key is required'):
        ph.create_feature_flag(key='')
    with pytest.raises(ValueError, match='flag_id is required'):
        ph.update_feature_flag(0, active=True)
    with pytest.raises(ValueError, match='at least one update field is required'):
        ph.update_feature_flag(9)


def test_an_empty_project_api_key_is_treated_as_missing() -> None:
    blank, transport = _ph(project_api_key='')
    with pytest.raises(ValueError, match='project_api_key must be set to capture events'):
        blank.capture(event='e', distinct_id='u1')
    assert transport.requests == []
