# pyright: strict
"""Characterization tests for the Jira connector (request shapes, validation, summaries)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.jira import JiraToolSet
from maivn_tools.testing import MockTransport, json_response

_BASE = 'https://acme.atlassian.test'


def _doc(text: str) -> dict[str, Any]:
    """Jira v3 text as Atlassian Document Format (U06-D18)."""
    return {
        'type': 'doc',
        'version': 1,
        'content': [{'type': 'paragraph', 'content': [{'type': 'text', 'text': text}]}],
    }


def _jira(*bodies: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    tool = JiraToolSet(
        base_url=_BASE + '/', email='dev@example.test', api_token='tok', transport=transport
    )
    return tool, transport


def test_constructor_requires_all_credentials_and_uses_basic_auth() -> None:
    bad_credentials: list[dict[str, Any]] = [
        {'base_url': '', 'email': 'e', 'api_token': 't'},
        {'base_url': 'https://x', 'email': '', 'api_token': 't'},
        {'base_url': 'https://x', 'email': 'e', 'api_token': ''},
    ]
    for kwargs in bad_credentials:
        with pytest.raises(ValueError):
            JiraToolSet(**kwargs)
    tool, transport = _jira({'accountId': 'a'})
    assert tool.myself() == {'accountId': 'a'}
    request = transport.requests[0]
    assert request.url == f'{_BASE}/rest/api/3/myself'
    assert request.headers['Authorization'].startswith('Basic ')
    assert request.headers['Accept'] == 'application/json'
    assert tool.client is tool.client


# (method, args, kwargs, http method, path, params, json body)
_CASES: list[tuple[str, tuple[Any, ...], dict[str, Any], str, str, dict[str, Any], Any]] = [
    ('get_issue', ('PROJ-1',), {}, 'GET', '/rest/api/3/issue/PROJ-1', {}, None),
    (
        'get_issue',
        ({'key': 'PROJ-2'},),
        {'fields': ['summary', 'status']},
        'GET',
        '/rest/api/3/issue/PROJ-2',
        {'fields': 'summary,status'},
        None,
    ),
    (
        'create_issue',
        ('PROJ', 'Broken login', 'Bug'),
        {},
        'POST',
        '/rest/api/3/issue',
        {},
        {
            'fields': {
                'project': {'key': 'PROJ'},
                'summary': 'Broken login',
                'issuetype': {'name': 'Bug'},
            }
        },
    ),
    (
        'create_issue',
        ('PROJ', 'S', 'Task'),
        {
            'description': 'd',
            'assignee_account_id': 'acc-1',
            'labels': ['ui'],
            'extra_fields': {'priority': {'name': 'High'}},
        },
        'POST',
        '/rest/api/3/issue',
        {},
        {
            'fields': {
                'project': {'key': 'PROJ'},
                'summary': 'S',
                'issuetype': {'name': 'Task'},
                'description': _doc('d'),
                'assignee': {'accountId': 'acc-1'},
                'labels': ['ui'],
                'priority': {'name': 'High'},
            }
        },
    ),
    (
        'update_issue',
        ('PROJ-3', {'summary': 'new'}),
        {},
        'PUT',
        '/rest/api/3/issue/PROJ-3',
        {},
        {'fields': {'summary': 'new'}},
    ),
    (
        'add_comment',
        ({'issue_key': 'PROJ-4'}, 'hello'),
        {},
        'POST',
        '/rest/api/3/issue/PROJ-4/comment',
        {},
        {'body': _doc('hello')},
    ),
    (
        'transition_issue',
        ('PROJ-5', '31'),
        {},
        'POST',
        '/rest/api/3/issue/PROJ-5/transitions',
        {},
        {'transition': {'id': '31'}},
    ),
    (
        'list_transitions',
        ({'issueKey': 'PROJ-6'},),
        {},
        'GET',
        '/rest/api/3/issue/PROJ-6/transitions',
        {},
        None,
    ),
    (
        'delete_issue',
        ('PROJ-7',),
        {},
        'DELETE',
        '/rest/api/3/issue/PROJ-7',
        {'deleteSubtasks': 'false'},
        None,
    ),
    (
        'delete_issue',
        ('PROJ-7',),
        {'delete_subtasks': True},
        'DELETE',
        '/rest/api/3/issue/PROJ-7',
        {'deleteSubtasks': 'true'},
        None,
    ),
    (
        'assign_issue',
        ('PROJ-8',),
        {},
        'PUT',
        '/rest/api/3/issue/PROJ-8/assignee',
        {},
        {'accountId': None},
    ),
    (
        'assign_issue',
        ('PROJ-8',),
        {'account_id': 'acc-9'},
        'PUT',
        '/rest/api/3/issue/PROJ-8/assignee',
        {},
        {'accountId': 'acc-9'},
    ),
    (
        'list_comments',
        ('PROJ-9',),
        {'start_at': 10, 'max_results': 5},
        'GET',
        '/rest/api/3/issue/PROJ-9/comment',
        {'startAt': 10, 'maxResults': 5},
        None,
    ),
    (
        'update_comment',
        ('PROJ-9', '100', 'edited'),
        {},
        'PUT',
        '/rest/api/3/issue/PROJ-9/comment/100',
        {},
        {'body': _doc('edited')},
    ),
    (
        'delete_comment',
        ('PROJ-9', '100'),
        {},
        'DELETE',
        '/rest/api/3/issue/PROJ-9/comment/100',
        {},
        None,
    ),
    (
        'list_worklogs',
        ('PROJ-9',),
        {},
        'GET',
        '/rest/api/3/issue/PROJ-9/worklog',
        {'startAt': 0, 'maxResults': 100},
        None,
    ),
    (
        'add_worklog',
        ('PROJ-9',),
        {'time_spent': '1h'},
        'POST',
        '/rest/api/3/issue/PROJ-9/worklog',
        {},
        {'timeSpent': '1h'},
    ),
    (
        'add_worklog',
        ('PROJ-9',),
        {'time_spent': '2h', 'comment': 'c', 'started': '2026-01-01T09:00:00.000+0000'},
        'POST',
        '/rest/api/3/issue/PROJ-9/worklog',
        {},
        {'timeSpent': '2h', 'comment': _doc('c'), 'started': '2026-01-01T09:00:00.000+0000'},
    ),
    (
        'link_issues',
        (),
        {'inward_issue': 'A-1', 'outward_issue': 'B-2', 'link_type': 'Blocks'},
        'POST',
        '/rest/api/3/issueLink',
        {},
        {'type': {'name': 'Blocks'}, 'inwardIssue': {'key': 'A-1'}, 'outwardIssue': {'key': 'B-2'}},
    ),
    ('delete_issue_link', ('777',), {}, 'DELETE', '/rest/api/3/issueLink/777', {}, None),
    ('delete_attachment', ('888',), {}, 'DELETE', '/rest/api/3/attachment/888', {}, None),
    ('get_project', ('PROJ',), {}, 'GET', '/rest/api/3/project/PROJ', {}, None),
    (
        'list_issue_types',
        ('PROJ',),
        {},
        'GET',
        '/rest/api/3/issue/createmeta/PROJ/issuetypes',
        {},
        None,
    ),
    ('get_user', ('acc-1',), {}, 'GET', '/rest/api/3/user', {'accountId': 'acc-1'}, None),
    (
        'search_users',
        ('ada',),
        {'start_at': 5, 'max_results': 10},
        'GET',
        '/rest/api/3/user/search',
        {'query': 'ada', 'startAt': 5, 'maxResults': 10},
        None,
    ),
    ('list_statuses', (), {}, 'GET', '/rest/api/3/status', {}, None),
    ('list_priorities', (), {}, 'GET', '/rest/api/3/priority', {}, None),
    ('list_resolutions', (), {}, 'GET', '/rest/api/3/resolution', {}, None),
    ('list_fields', (), {}, 'GET', '/rest/api/3/field', {}, None),
    ('list_boards', (), {}, 'GET', '/rest/agile/1.0/board', {'startAt': 0, 'maxResults': 50}, None),
    (
        'list_boards',
        (),
        {'type': 'scrum', 'project_key': 'PROJ', 'start_at': 2, 'max_results': 3},
        'GET',
        '/rest/agile/1.0/board',
        {'startAt': 2, 'maxResults': 3, 'type': 'scrum', 'projectKeyOrId': 'PROJ'},
        None,
    ),
    (
        'list_sprints',
        (4,),
        {},
        'GET',
        '/rest/agile/1.0/board/4/sprint',
        {'startAt': 0, 'maxResults': 50},
        None,
    ),
    (
        'list_sprints',
        (4,),
        {'state': 'active', 'start_at': 1, 'max_results': 2},
        'GET',
        '/rest/agile/1.0/board/4/sprint',
        {'startAt': 1, 'maxResults': 2, 'state': 'active'},
        None,
    ),
    ('get_sprint', (12,), {}, 'GET', '/rest/agile/1.0/sprint/12', {}, None),
    ('list_versions', ('PROJ',), {}, 'GET', '/rest/api/3/project/PROJ/versions', {}, None),
]


@pytest.mark.parametrize(('method', 'args', 'kwargs', 'verb', 'path', 'params', 'body'), _CASES)
def test_request_shapes(  # noqa: PLR0913
    method: str,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
    verb: str,
    path: str,
    params: dict[str, Any],
    body: Any,
) -> None:
    tool, transport = _jira({'ok': True})
    result = getattr(tool, method)(*args, **kwargs)
    request = transport.requests[0]
    assert (request.method, request.url, request.params, request.json_body) == (
        verb,
        _BASE + path,
        params,
        body,
    )
    assert len(transport.requests) == 1
    assert result is not None


def test_write_tools_report_status_and_keys() -> None:
    tool, _ = _jira({}, {}, {}, {}, {}, {}, {})
    assert tool.update_issue('PROJ-1', {'summary': 's'}) == {
        'updated': True,
        'key': 'PROJ-1',
        'status': 200,
    }
    assert tool.transition_issue('PROJ-1', '2') == {
        'transitioned': True,
        'key': 'PROJ-1',
        'status': 200,
    }
    assert tool.delete_issue({'key': 'PROJ-1'}) == {'key': 'PROJ-1', 'deleted': True}
    assert tool.assign_issue('PROJ-1', account_id='a') == {
        'assigned': True,
        'key': 'PROJ-1',
        'status': 200,
    }
    assert tool.delete_comment('PROJ-1', '9') == {'id': '9', 'deleted': True}
    assert tool.link_issues(inward_issue='A-1', outward_issue='B-1', link_type='Blocks') == {
        'linked': True,
        'status': 200,
    }
    assert tool.delete_issue_link('5') == {'id': '5', 'deleted': True}


_VALIDATION: list[tuple[str, tuple[Any, ...], dict[str, Any], str]] = [
    ('search_issues', ('',), {}, 'jql'),
    ('search_issues', ('project = X',), {'max_results': 0}, 'max_results'),
    ('search_issues', ('project = X',), {'max_results': 101}, 'max_results'),
    ('get_issue', ('',), {}, 'issue_key'),
    ('get_issue', (None,), {}, 'could not extract'),
    ('get_issue', ({'nokey': 1},), {}, 'could not extract'),
    ('get_issue', ([],), {}, 'could not extract'),
    ('create_issue', ('', 's', 't'), {}, 'project_key'),
    ('create_issue', ('P', '', 't'), {}, 'summary'),
    ('create_issue', ('P', 's', ''), {}, 'issue_type'),
    ('update_issue', ('P-1', {}), {}, 'fields'),
    ('add_comment', ('P-1', ''), {}, 'body'),
    ('transition_issue', ('P-1', ''), {}, 'transition_id'),
    ('update_comment', ('P-1', '', 'b'), {}, 'comment_id and body'),
    ('update_comment', ('P-1', '1', ''), {}, 'comment_id and body'),
    ('delete_comment', ('P-1', ''), {}, 'comment_id'),
    ('add_worklog', ('P-1',), {'time_spent': ''}, 'time_spent'),
    (
        'link_issues',
        (),
        {'inward_issue': '', 'outward_issue': 'B', 'link_type': 'T'},
        'must be non-empty',
    ),
    (
        'link_issues',
        (),
        {'inward_issue': 'A', 'outward_issue': '', 'link_type': 'T'},
        'must be non-empty',
    ),
    (
        'link_issues',
        (),
        {'inward_issue': 'A', 'outward_issue': 'B', 'link_type': ''},
        'must be non-empty',
    ),
    ('delete_issue_link', ('',), {}, 'link_id'),
    ('delete_attachment', ('',), {}, 'attachment_id'),
    ('get_project', ('',), {}, 'project_key'),
    ('list_issue_types', ('',), {}, 'project_key'),
    ('get_user', ('',), {}, 'account_id'),
    ('search_users', ('',), {}, 'query'),
    ('list_versions', ('',), {}, 'project_key'),
]


@pytest.mark.parametrize(('method', 'args', 'kwargs', 'match'), _VALIDATION)
def test_validation_errors_are_raised_before_any_request(
    method: str, args: tuple[Any, ...], kwargs: dict[str, Any], match: str
) -> None:
    tool, transport = _jira()
    with pytest.raises(ValueError, match=match):
        getattr(tool, method)(*args, **kwargs)
    assert transport.requests == []


def test_issue_key_extraction_from_nested_candidates() -> None:
    tool, transport = _jira({}, {})
    tool.get_issue([{'nothing': 1}, {'key': 'A-1'}])
    tool.get_issue(({'issue_key': 'A-2'},))
    with pytest.raises(ValueError, match='could not extract'):
        tool.get_issue([{'nothing': 1}, ''])
    assert [r.url.rsplit('/', 1)[1] for r in transport.requests] == ['A-1', 'A-2']


def test_search_issues_payload_and_summary() -> None:
    issue = {
        'id': '10001',
        'key': 'PROJ-1',
        'fields': {
            'summary': 'Broken',
            'status': {'name': 'Open'},
            'assignee': {'displayName': 'Ada'},
            'priority': {'name': 'High'},
            'issuetype': {'name': 'Bug'},
            'updated': '2026-01-02',
        },
    }
    tool, transport = _jira(
        {
            'issues': [issue, 'junk', {'key': 'PROJ-2', 'fields': 'oops'}],
            'nextPageToken': 'n',
            'isLast': False,
        },
        {'issues': [issue]},
        {'raw': 1},
        {},
    )
    result = tool.search_issues(
        'project = PROJ',
        next_page_token='tok',
        max_results=10,
        fields=['summary'],
        include_ids=True,
    )
    request = transport.requests[0]
    assert (request.method, request.url) == ('POST', f'{_BASE}/rest/api/3/search/jql')
    assert request.json_body == {
        'jql': 'project = PROJ',
        'maxResults': 10,
        'nextPageToken': 'tok',
        'fields': ['summary'],
    }
    assert result['nextPageToken'] == 'n'
    assert result['isLast'] is False
    assert result['issues'][0] == {
        'issue_ref': 'issue_1',
        'key': 'PROJ-1',
        'summary': 'Broken',
        'status': 'Open',
        'assignee': 'Ada',
        'priority': 'High',
        'issue_type': 'Bug',
        'updated': '2026-01-02',
        'issue_id': '10001',
    }
    assert result['issues'][1] == {
        'issue_ref': 'issue_3',
        'key': 'PROJ-2',
        'summary': '',
        'status': '',
        'assignee': '',
        'priority': '',
        'issue_type': '',
        'updated': '',
        'issue_id': '',
    }
    plain = tool.search_issues('project = PROJ')
    assert transport.requests[1].json_body == {'jql': 'project = PROJ', 'maxResults': 25}
    assert 'issue_id' not in plain['issues'][0]
    assert tool.search_issues('x', include_metadata=False) == {'raw': 1}
    assert tool.search_issues('x') == {'issues': [], 'nextPageToken': None, 'isLast': None}


def test_issue_summary_tolerates_non_dict_fields() -> None:
    tool, _ = _jira(
        {
            'issues': [
                {
                    'key': 'A-1',
                    'fields': {'status': 'x', 'assignee': 5, 'priority': [], 'issuetype': None},
                }
            ]
        }
    )
    summary = tool.search_issues('x')['issues'][0]
    assert (summary['status'], summary['assignee'], summary['priority'], summary['issue_type']) == (
        '',
        '',
        '',
        '',
    )


def test_list_attachments_reads_the_attachment_field() -> None:
    tool, transport = _jira(
        {'fields': {'attachment': [{'id': '1', 'filename': 'a.png'}]}},
        {'fields': 'odd'},
        {},
    )
    assert tool.list_attachments('PROJ-1') == {
        'key': 'PROJ-1',
        'attachments': [{'id': '1', 'filename': 'a.png'}],
    }
    assert transport.requests[0].params == {'fields': 'attachment'}
    assert transport.requests[0].url == f'{_BASE}/rest/api/3/issue/PROJ-1'
    assert tool.list_attachments('PROJ-1')['attachments'] == []
    assert tool.list_attachments('PROJ-1')['attachments'] == []


def test_list_projects_params_summary_and_raw() -> None:
    project = {
        'id': '1',
        'key': 'PROJ',
        'name': 'Project',
        'projectTypeKey': 'software',
        'lead': {'displayName': 'Ada'},
    }
    tool, transport = _jira(
        {
            'values': [project, 'junk', {'key': 'X', 'lead': 'odd'}],
            'startAt': 5,
            'maxResults': 10,
            'total': 42,
            'isLast': False,
        },
        {'values': [project]},
        {'raw': True},
        {},
    )
    result = tool.list_projects(start_at=5, max_results=10, expand='lead', include_ids=True)
    assert transport.requests[0].url == f'{_BASE}/rest/api/3/project/search'
    assert transport.requests[0].params == {'startAt': 5, 'maxResults': 10, 'expand': 'lead'}
    assert result['projects'][0] == {
        'project_ref': 'project_1',
        'key': 'PROJ',
        'name': 'Project',
        'type': 'software',
        'lead': 'Ada',
        'project_id': '1',
    }
    assert result['projects'][1]['lead'] == ''
    assert (result['startAt'], result['maxResults'], result['total'], result['isLast']) == (
        5,
        10,
        42,
        False,
    )
    plain = tool.list_projects()
    assert transport.requests[1].params == {'startAt': 0, 'maxResults': 25}
    assert 'project_id' not in plain['projects'][0]
    assert plain['total'] == 1
    assert tool.list_projects(include_metadata=False) == {'raw': True}
    empty = tool.list_projects(start_at=3, max_results=7)
    assert empty == {'projects': [], 'startAt': 3, 'maxResults': 7, 'total': 0, 'isLast': None}
