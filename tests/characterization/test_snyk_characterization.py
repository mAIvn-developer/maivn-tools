# pyright: strict
"""Characterization of the Snyk tools: REST version params, summaries, v1 POST endpoints."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.snyk import SnykToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://api.snyk.io'


def _snyk() -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return SnykToolSet(api_token='snyk-fake', transport=transport), transport


# MARK: - Construction


def test_constructor_auth_version_and_base_url() -> None:
    with pytest.raises(ValueError, match='api_token is required'):
        SnykToolSet(api_token='')
    snyk, transport = _snyk()
    transport.enqueue(json_response({'data': []}))
    snyk.list_organizations()
    request = transport.requests[0]
    assert request.url == f'{BASE}/rest/orgs'
    assert request.headers['Authorization'] == 'token snyk-fake'
    assert request.headers['Accept'] == 'application/vnd.api+json'
    assert request.params['version'] == '2024-10-15'
    pinned_transport = MockTransport()
    pinned_transport.enqueue(json_response({'data': []}))
    pinned = SnykToolSet(
        api_token='k',
        version='2025-01-01',
        base_url='https://snyk.example.test/',
        transport=pinned_transport,
    )
    pinned.list_organizations()
    assert pinned_transport.requests[0].params['version'] == '2025-01-01'
    assert pinned_transport.requests[0].url == 'https://snyk.example.test/rest/orgs'
    assert snyk.client is snyk.client


# MARK: - Listings


def test_organization_listing() -> None:
    snyk, transport = _snyk()
    body = {
        'data': [
            {'id': 'org1', 'attributes': {'name': 'Acme', 'slug': 'acme'}},
            'junk',
            {'id': 'org3', 'attributes': 'bad'},
        ],
        'links': {'next': '/rest/orgs?starting_after=x'},
    }
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response({'data': 'not-a-list'}))
    transport.enqueue(json_response(['not', 'a', 'dict']))
    result = snyk.list_organizations(limit=5, starting_after='cur', include_ids=True)
    plain = snyk.list_organizations()
    odd_data = snyk.list_organizations()
    odd_payload = snyk.list_organizations()
    first, second = transport.requests[:2]
    assert first.params == {'version': '2024-10-15', 'limit': 5, 'starting_after': 'cur'}
    assert second.params == {'version': '2024-10-15', 'limit': 25}
    assert result['organizations'][0] == {
        'org_ref': 'org_1',
        'name': 'Acme',
        'slug': 'acme',
        'org_id': 'org1',
    }
    assert result['organizations'][1] == {
        'org_ref': 'org_2',
        'name': '',
        'slug': '',
        'org_id': 'org3',
    }
    assert result['links'] == {'next': '/rest/orgs?starting_after=x'}
    assert 'org_id' not in plain['organizations'][0]
    assert odd_data == {'organizations': []}
    assert odd_payload == {'organizations': []}
    for bad in (0, 101):
        with pytest.raises(ValueError, match='limit must be between 1 and 100'):
            snyk.list_organizations(limit=bad)


def test_project_listing_and_lookup() -> None:
    snyk, transport = _snyk()
    body = {
        'data': [
            {
                'id': 'p1',
                'attributes': {
                    'name': 'api',
                    'origin': 'github',
                    'type': 'npm',
                    'status': 'active',
                },
            },
            'junk',
            {},
        ],
        'links': {'next': 'x'},
    }
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response({'data': None}))
    transport.enqueue(json_response({'data': {'id': 'p1'}}))
    result = snyk.list_projects(org_id='org1', limit=5, starting_after='cur', include_ids=True)
    plain = snyk.list_projects(org_id='org1')
    odd = snyk.list_projects(org_id='org1')
    snyk.get_project(org_id='org1', project_id='p1')
    first, second, _, got = transport.requests
    assert first.url == f'{BASE}/rest/orgs/org1/projects'
    assert first.params == {'version': '2024-10-15', 'limit': 5, 'starting_after': 'cur'}
    assert second.params == {'version': '2024-10-15', 'limit': 25}
    assert result['projects'][0] == {
        'project_ref': 'project_1',
        'name': 'api',
        'origin': 'github',
        'type': 'npm',
        'target_reference': '',
        'status': 'active',
        'project_id': 'p1',
    }
    assert result['projects'][1]['project_ref'] == 'project_2'
    assert result['links'] == {'next': 'x'}
    assert 'project_id' not in plain['projects'][0]
    assert odd == {'projects': []}
    assert got.url == f'{BASE}/rest/orgs/org1/projects/p1'
    assert got.params == {'version': '2024-10-15'}
    with pytest.raises(ValueError, match='org_id is required'):
        snyk.list_projects(org_id='')
    for bad in (0, 101):
        with pytest.raises(ValueError, match='limit must be between 1 and 100'):
            snyk.list_projects(org_id='org1', limit=bad)
    with pytest.raises(ValueError, match='org_id and project_id are required'):
        snyk.get_project(org_id='org1', project_id='')


def test_issue_listing() -> None:
    snyk, transport = _snyk()
    body = {
        'data': [
            {
                'id': 'i1',
                'attributes': {
                    'title': 'Prototype pollution',
                    'effective_severity_level': 'high',
                    'severity': 'low',
                    'type': 'package_vulnerability',
                    'ignored': 1,
                    'key': 'k1',
                },
            },
            'junk',
            {'attributes': {'severity': 'medium'}},
        ],
        'links': {'next': 'x'},
    }
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response({'data': 'bad'}))
    result = snyk.list_issues(
        org_id='org1',
        project_id='p1',
        limit=5,
        starting_after='cur',
        status=['open', 'resolved'],
        include_ids=True,
    )
    plain = snyk.list_issues(org_id='org1', project_id='p1')
    odd = snyk.list_issues(org_id='org1', project_id='p1')
    first, second, _ = transport.requests
    assert first.url == f'{BASE}/rest/orgs/org1/issues'
    assert first.params == {
        'version': '2024-10-15',
        'limit': 5,
        'scan_item.id': 'p1',
        'scan_item.type': 'project',
        'starting_after': 'cur',
        'status': 'open,resolved',
    }
    assert 'status' not in second.params
    assert 'starting_after' not in second.params
    assert result['vulns'][0] == {
        'vuln_ref': 'vuln_1',
        'title': 'Prototype pollution',
        'severity': 'high',
        'type': 'package_vulnerability',
        'status': '',
        'ignored': True,
        'created_at': '',
        'vuln_id': 'i1',
        'key': 'k1',
    }
    assert result['vulns'][1]['severity'] == 'medium'
    assert result['links'] == {'next': 'x'}
    assert 'vuln_id' not in plain['vulns'][0]
    assert odd == {'vulns': []}
    with pytest.raises(ValueError, match='org_id and project_id are required'):
        snyk.list_issues(org_id='', project_id='p1')
    for bad in (0, 101):
        with pytest.raises(ValueError, match='limit must be between 1 and 100'):
            snyk.list_issues(org_id='org1', project_id='p1', limit=bad)


# MARK: - v1 endpoints


def test_v1_endpoints() -> None:
    snyk, transport = _snyk()
    for _ in range(6):
        transport.enqueue(json_response({'ok': True}))
    snyk.list_aggregated_issues(org_id='org1', project_id='p1')
    snyk.list_aggregated_issues(org_id='org1', project_id='p1', filters={'severities': ['high']})
    snyk.trigger_test(org_id='org1', project_id='p1')
    snyk.deactivate_project(org_id='org1', project_id='p1')
    snyk.list_dependencies(org_id='org1')
    snyk.list_dependencies(org_id='org1', project_id='p1', page=2, per_page=50)
    plain, filtered, test, deactivate, deps, deps_project = transport.requests
    assert plain.url == f'{BASE}/v1/org/org1/project/p1/aggregated-issues'
    assert plain.json_body == {'filters': {}}
    assert filtered.json_body == {'filters': {'severities': ['high']}}
    assert (test.method, test.url) == ('POST', f'{BASE}/v1/org/org1/project/p1/test')
    assert deactivate.url == f'{BASE}/v1/org/org1/project/p1/deactivate'
    assert deps.url == f'{BASE}/v1/org/org1/dependencies'
    assert deps.params == {'page': 1, 'perPage': 100}
    assert deps.json_body == {}
    assert deps_project.params == {'page': 2, 'perPage': 50}
    assert deps_project.json_body == {'filters': {'projects': ['p1']}}
    with pytest.raises(ValueError, match='org_id and project_id are required'):
        snyk.list_aggregated_issues(org_id='org1', project_id='')
    with pytest.raises(ValueError, match='org_id and project_id are required'):
        snyk.trigger_test(org_id='', project_id='p1')
    with pytest.raises(ValueError, match='org_id and project_id are required'):
        snyk.deactivate_project(org_id='org1', project_id='')
    with pytest.raises(ValueError, match='org_id is required'):
        snyk.list_dependencies(org_id='')
