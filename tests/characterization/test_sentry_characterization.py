# pyright: strict
"""Characterization tests for the Sentry connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.sentry import SentryToolSet
from maivn_tools.runtime.http import HttpResponse
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://sentry.io/api/0'
PREVIOUS = '<https://sentry.io/x?cursor=0:0:1>; rel="previous"; results="false"; cursor="0:0:1"'


def _sentry(*bodies: Any, link: str | None = None) -> tuple[SentryToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        headers = {'Link': link} if link is not None else None
        transport.enqueue(json_response(body, headers=headers))
    return SentryToolSet(auth_token='sntrys_fake', transport=transport), transport


def test_constructor_auth_and_validation() -> None:
    sentry, transport = _sentry([])
    sentry.list_organizations()
    assert transport.requests[0].url == f'{BASE}/organizations/'
    assert transport.requests[0].headers['Authorization'] == 'Bearer sntrys_fake'
    assert sentry.client.auth is not None
    with pytest.raises(ValueError, match='auth_token is required'):
        SentryToolSet(auth_token='')


# MARK: - Issues


def test_list_issues_summaries_and_cursor() -> None:
    link = (
        f'{PREVIOUS}, '
        '<https://sentry.io/api/0/projects/o/p/issues/?cursor=0:25:0>; rel="next"; '
        'results="true"; cursor="0:25:0"'
    )
    sentry, transport = _sentry(
        [
            {
                'id': '101',
                'title': 'Boom',
                'culprit': 'app.main',
                'status': 'unresolved',
                'level': 'error',
                'count': '7',
                'lastSeen': 't',
                'permalink': 'https://sentry.io/i/101',
            },
            'junk',
            {'id': '103'},
        ],
        link=link,
    )
    result = sentry.list_issues(
        org_slug='o',
        project_slug='p',
        query='is:unresolved',
        limit=100,
        cursor='0:0:0',
        include_ids=True,
    )
    request = transport.requests[0]
    assert request.url == f'{BASE}/projects/o/p/issues/'
    assert request.params == {'limit': 25, 'query': 'is:unresolved', 'cursor': '0:0:0'}
    assert result['next_cursor'] == '0:25:0'
    assert result['issues'][0] == {
        'issue_ref': 'issue_1',
        'title': 'Boom',
        'culprit': 'app.main',
        'status': 'unresolved',
        'level': 'error',
        'count': '7',
        'last_seen': 't',
        'permalink': 'https://sentry.io/i/101',
        'issue_id': '101',
    }
    assert result['issues'][1]['issue_ref'] == 'issue_3'
    assert result['issues'][1]['title'] == ''


def test_list_issues_accepts_wrapped_payloads_and_raw_mode() -> None:
    sentry, transport = _sentry({'issues': [{'id': '1'}]}, {'issues': None}, [{'id': 'raw'}])
    wrapped = sentry.list_issues(org_slug='o', project_slug='p')
    assert transport.requests[0].params == {'limit': 25}
    assert 'issue_id' not in wrapped['issues'][0]
    assert wrapped['next_cursor'] is None
    assert sentry.list_issues(org_slug='o', project_slug='p')['issues'] == []
    raw = sentry.list_issues(org_slug='o', project_slug='p', include_metadata=False, limit=100)
    assert raw == [{'id': 'raw'}]
    assert transport.requests[2].params == {'limit': 100}


def test_list_issues_validation() -> None:
    sentry, transport = _sentry()
    for bad in (0, 101):
        with pytest.raises(ValueError, match='limit must be between 1 and 100'):
            sentry.list_issues(org_slug='o', project_slug='p', limit=bad)
    with pytest.raises(ValueError, match='org_slug and project_slug are required'):
        sentry.list_issues(org_slug='', project_slug='p')
    assert transport.requests == []


_LINKS: list[tuple[str, str | None]] = [
    ('<u>; rel="next"; results="true"; cursor="abc"', 'abc'),
    ('<u>; rel="NEXT"; RESULTS="TRUE"; CURSOR="abc"', 'abc'),
    ('<u>; rel="next"; cursor="abc"', 'abc'),
    ('<u>; rel="next"; results="false"; cursor="abc"', None),
    ('<u>; rel="next"; results="true"', None),
    ('<u>; rel="next"; results="true"; cursor=""', None),
    ('<u>; rel="previous"; results="true"; cursor="abc"', None),
    (f'{PREVIOUS}, <n>; rel="next"; results="true"; cursor="xyz"', 'xyz'),
]


@pytest.mark.parametrize(('link', 'expected'), _LINKS)
def test_next_cursor_parsing(link: str, expected: str | None) -> None:
    sentry, _ = _sentry([], link=link)
    assert sentry.list_issues(org_slug='o', project_slug='p')['next_cursor'] == expected


def test_missing_link_header_has_no_cursor() -> None:
    transport = MockTransport()
    transport.enqueue(HttpResponse(status=200, headers={}, body=b'[]', url='u'))
    sentry = SentryToolSet(auth_token='t', transport=transport)
    assert sentry.list_issues(org_slug='o', project_slug='p')['next_cursor'] is None


# MARK: - Single-issue operations


_ISSUE_IDS: list[tuple[Any, str]] = [
    ('42', '42'),
    (43, '43'),
    ({'issue_id': '44'}, '44'),
    ({'id': 45}, '45'),
    ({'issue_id': '', 'id': '46'}, '46'),
    ([{'id': 47}, 'other'], '47'),
]


@pytest.mark.parametrize(('candidate', 'expected'), _ISSUE_IDS)
def test_issue_id_resolution(candidate: Any, expected: str) -> None:
    sentry, transport = _sentry({})
    sentry.get_issue(candidate, org_slug='o')
    assert transport.requests[0].url == f'{BASE}/organizations/o/issues/{expected}/'


_BAD_ISSUE_IDS: list[tuple[Any, str]] = [
    ('', 'issue_id is required'),
    (True, 'issue_id must be a non-empty string'),
    ({}, 'issue_id must be a non-empty string'),
    ({'id': ''}, 'issue_id must be a non-empty string'),
    ([], 'issue_id must be a non-empty string'),
    (None, 'issue_id must be a non-empty string'),
    (1.5, 'issue_id must be a non-empty string'),
]


@pytest.mark.parametrize(('candidate', 'message'), _BAD_ISSUE_IDS)
def test_issue_id_failures_make_no_request(candidate: Any, message: str) -> None:
    sentry, transport = _sentry()
    with pytest.raises(ValueError, match=message):
        sentry.get_issue(candidate, org_slug='o')
    assert transport.requests == []


def test_update_events_and_delete_issue() -> None:
    sentry, transport = _sentry({}, {}, {}, {})
    sentry.update_issue(
        {'id': 5},
        org_slug='o',
        status='resolved',
        assigned_to='user:1',
        is_bookmarked=True,
        has_seen=False,
    )
    sentry.list_events_for_issue(5, org_slug='o', full=True, cursor='c1')
    sentry.list_events_for_issue(5, org_slug='o')
    assert sentry.delete_issue('5', org_slug='o') == {
        'issue_id': '5',
        'deleted': True,
        'status': 200,
    }
    update, events, events_bare, delete = transport.requests
    assert (update.method, update.url) == ('PUT', f'{BASE}/organizations/o/issues/5/')
    assert update.json_body == {
        'status': 'resolved',
        'assignedTo': 'user:1',
        'isBookmarked': True,
        'hasSeen': False,
    }
    assert events.url == f'{BASE}/organizations/o/issues/5/events/'
    assert events.params == {'full': 'true', 'cursor': 'c1'}
    assert events_bare.params == {'full': 'false'}
    assert (delete.method, delete.url) == ('DELETE', f'{BASE}/organizations/o/issues/5/')
    with pytest.raises(ValueError, match='at least one field is required'):
        sentry.update_issue(5, org_slug='o')
    with pytest.raises(ValueError, match='org_slug is required'):
        sentry.get_issue(5, org_slug='')
    with pytest.raises(ValueError, match='org_slug is required'):
        sentry.delete_issue(5, org_slug='')


# MARK: - Projects, releases, alerts


def test_projects_and_releases() -> None:
    sentry, transport = _sentry({}, {}, {}, {}, {}, {})
    sentry.list_projects('o')
    sentry.get_project(org_slug='o', project_slug='p')
    sentry.list_releases('o')
    sentry.create_release(
        org_slug='o',
        version='1.2.3',
        projects=['p'],
        ref='abc123',
        url='https://example.test/r',
        commits=[{'id': 'abc123'}],
    )
    sentry.create_release(org_slug='o', version='1.2.4', projects=['p'])
    assert [r.url for r in transport.requests[:3]] == [
        f'{BASE}/organizations/o/projects/',
        f'{BASE}/projects/o/p/',
        f'{BASE}/organizations/o/releases/',
    ]
    full, bare = transport.requests[3:5]
    assert (full.method, full.url) == ('POST', f'{BASE}/organizations/o/releases/')
    assert full.json_body == {
        'version': '1.2.3',
        'projects': ['p'],
        'ref': 'abc123',
        'url': 'https://example.test/r',
        'commits': [{'id': 'abc123'}],
    }
    assert bare.json_body == {'version': '1.2.4', 'projects': ['p']}
    with pytest.raises(ValueError, match='org_slug is required'):
        sentry.list_projects('')
    with pytest.raises(ValueError, match='org_slug and project_slug are required'):
        sentry.get_project(org_slug='o', project_slug='')
    with pytest.raises(ValueError, match='org_slug is required'):
        sentry.list_releases('')
    with pytest.raises(ValueError, match='org_slug, version, and projects are required'):
        sentry.create_release(org_slug='o', version='1', projects=[])


def test_list_alert_rules() -> None:
    sentry, transport = _sentry(
        [
            {
                'id': '1',
                'name': 'High error rate',
                'environment': 'prod',
                'frequency': 30,
                'conditions': [{}, {}],
                'actions': [{}],
            },
            'junk',
            {'id': '3', 'conditions': None},
        ],
        {'rules': [{'id': '4'}]},
        {'rules': None},
        {'raw': True},
    )
    result = sentry.list_alert_rules(org_slug='o', project_slug='p', include_ids=True)
    assert transport.requests[0].url == f'{BASE}/projects/o/p/rules/'
    assert result['alerts'][0] == {
        'alert_ref': 'alert_1',
        'name': 'High error rate',
        'environment': 'prod',
        'frequency': 30,
        'conditions_count': 2,
        'actions_count': 1,
        'alert_id': '1',
    }
    assert result['alerts'][1]['alert_ref'] == 'alert_3'
    assert result['alerts'][1]['conditions_count'] == 0
    wrapped = sentry.list_alert_rules(org_slug='o', project_slug='p')
    assert 'alert_id' not in wrapped['alerts'][0]
    assert sentry.list_alert_rules(org_slug='o', project_slug='p') == {'alerts': []}
    assert sentry.list_alert_rules(org_slug='o', project_slug='p', include_metadata=False) == {
        'raw': True
    }
    with pytest.raises(ValueError, match='org_slug and project_slug are required'):
        sentry.list_alert_rules(org_slug='', project_slug='p')
