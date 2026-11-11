# pyright: strict
"""Characterization of the GitLab tools: project encoding, listings, summaries, validation."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, cast

import pytest

from maivn_tools.connectors.gitlab import GitLabToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://gitlab.com/api/v4'


def _gl() -> tuple[Any, MockTransport]:
    # Typed Any: several list tools return a dict-or-list union that the tests index directly.
    transport = MockTransport()
    return GitLabToolSet(token='glpat-fake', transport=transport), transport


# MARK: - Construction and project references


def test_constructor_and_headers() -> None:
    with pytest.raises(ValueError, match='token is required'):
        GitLabToolSet(token='')
    transport = MockTransport()
    gl = GitLabToolSet(
        token='glpat-fake', base_url='https://git.example.test/', transport=transport
    )
    transport.enqueue(json_response({}))
    gl.get_current_user()
    request = transport.requests[0]
    assert request.url == 'https://git.example.test/api/v4/user'
    assert gl.client is gl.client
    assert 'glpat-fake' in str(request.headers)


def test_project_references_are_encoded_for_the_url_path() -> None:
    gl, transport = _gl()
    for _ in range(5):
        transport.enqueue(json_response({}))
    gl.get_project('group/sub group/repo')
    gl.get_project(42)
    gl.get_project({'path_with_namespace': 'g/r', 'id': 1})
    gl.get_project({'full_path': 'g/full'})
    gl.get_project({'id': 7})
    # U06-D2: dot segments are refused before any request.
    with pytest.raises(ValueError, match='path segment'):
        gl.get_project('../../admin?x=1')
    assert [r.url.removeprefix(f'{BASE}/projects/') for r in transport.requests] == [
        'group%2Fsub%20group%2Frepo',
        '42',
        'g%2Fr',
        'g%2Ffull',
        '7',
    ]


def test_project_reference_errors() -> None:
    gl, transport = _gl()
    with pytest.raises(ValueError, match='project must be non-empty'):
        gl.get_project('')
    with pytest.raises(ValueError, match='project dict must expose path_with_namespace or id'):
        gl.get_project({'name': 'x'})
    with pytest.raises(ValueError, match='project must be an int, string, or project dict'):
        gl.get_project(cast('Any', 1.5))
    assert transport.requests == []


# MARK: - Users and projects


def test_list_users_filters() -> None:
    gl, transport = _gl()
    transport.enqueue(json_response([]))
    transport.enqueue(json_response([]))
    transport.enqueue(json_response([]))
    gl.list_users()
    gl.list_users(search='ann', username='ann1', active=True, page=2, per_page=5)
    gl.list_users(active=False)
    plain, full, inactive = transport.requests
    assert plain.params == {'page': 1, 'per_page': 20}
    assert full.params == {
        'page': 2,
        'per_page': 5,
        'search': 'ann',
        'username': 'ann1',
        'active': 'true',
    }
    assert inactive.params['active'] == 'false'


def test_list_projects_parameters_and_summary() -> None:
    gl, transport = _gl()
    transport.enqueue(json_response([]))
    transport.enqueue(
        json_response(
            [
                {
                    'id': 9,
                    'path_with_namespace': 'g/r',
                    'name': 'r',
                    'namespace': {'full_path': 'g'},
                    'description': None,
                    'star_count': 3,
                },
                'junk',
                {'id': 10, 'namespace': 'bad'},
            ]
        )
    )
    gl.list_projects()
    result = gl.list_projects(
        search='r', membership=True, owned=False, archived=True, order_by='name', sort='asc', page=3
    )
    default, full = transport.requests
    assert default.params == {
        'page': 1,
        'per_page': 10,
        'order_by': 'last_activity_at',
        'sort': 'desc',
    }
    assert full.params == {
        'page': 3,
        'per_page': 10,
        'order_by': 'name',
        'sort': 'asc',
        'search': 'r',
        'membership': 'true',
        'owned': 'false',
        'archived': 'true',
    }
    first, second = result['projects']
    assert first['namespace'] == 'g'
    assert first['description'] == ''
    assert first['star_count'] == 3
    assert 'project_id' not in first
    assert second['namespace'] == ''
    assert result['count'] == 2
    assert result['page'] == 3


# MARK: - Table-driven listing behaviour

_LIST_CASES: list[tuple[str, str, str, dict[str, Any]]] = [
    ('list_projects', '/projects', 'projects', {}),
    ('list_issues', '/projects/g%2Fr/issues', 'issues', {'project': 'g/r'}),
    ('list_merge_requests', '/projects/g%2Fr/merge_requests', 'merge_requests', {'project': 'g/r'}),
    ('list_pipelines', '/projects/g%2Fr/pipelines', 'pipelines', {'project': 'g/r'}),
    ('list_branches', '/projects/g%2Fr/repository/branches', 'branches', {'project': 'g/r'}),
    ('list_commits', '/projects/g%2Fr/repository/commits', 'commits', {'project': 'g/r'}),
]


@pytest.mark.parametrize(('tool', 'path', 'key', 'args'), _LIST_CASES)
def test_listing_tools_validate_per_page_and_pass_through_raw(
    tool: str, path: str, key: str, args: dict[str, Any]
) -> None:
    gl, transport = _gl()
    call = cast('Callable[..., Any]', getattr(gl, tool))
    for bad in (0, 101):
        with pytest.raises(ValueError, match='per_page must be between 1 and 100'):
            call(**args, per_page=bad)
    assert transport.requests == []
    transport.enqueue(json_response([{'id': 1}]))
    transport.enqueue(json_response({'message': 'not a list'}))
    transport.enqueue(json_response([{'id': 1}, 'junk', {'id': 2}]))
    assert call(**args, include_metadata=False) == [{'id': 1}]
    assert call(**args) == {'message': 'not a list'}
    summarized = call(**args, per_page=100)
    assert transport.requests[0].url == f'{BASE}{path}'
    assert transport.requests[2].params['per_page'] == 100
    assert summarized['count'] == 2
    assert len(summarized[key]) == 2


def test_issue_listing_filters_and_summary() -> None:
    gl, transport = _gl()
    transport.enqueue(
        json_response(
            [
                {
                    'id': 5,
                    'iid': 2,
                    'title': 'Bug',
                    'state': 'opened',
                    'author': {'username': 'ann'},
                    'assignees': [{'name': 'Bob'}, 'junk', {'unknown': 1}],
                    'labels': ['bug'],
                    'project_id': 9,
                }
            ]
        )
    )
    transport.enqueue(json_response([]))
    result = gl.list_issues(
        'g/r',
        state='closed',
        labels=['a', 'b'],
        assignee_username='bob',
        author_username='ann',
        include_ids=True,
    )
    gl.list_issues('g/r')
    full, plain = transport.requests
    assert full.params == {
        'page': 1,
        'per_page': 10,
        'state': 'closed',
        'labels': 'a,b',
        'assignee_username': 'bob',
        'author_username': 'ann',
    }
    assert plain.params == {'page': 1, 'per_page': 10}
    issue = result['issues'][0]
    assert issue['author'] == 'ann'
    assert issue['assignees'] == ['Bob', '']
    assert issue['issue_id'] == 5
    assert issue['project_id'] == 9
    with pytest.raises(ValueError, match='state must be opened/closed/all'):
        gl.list_issues('g/r', state='merged')


def test_merge_request_listing_summary_and_state_validation() -> None:
    gl, transport = _gl()
    transport.enqueue(
        json_response(
            [{'id': 4, 'iid': 1, 'title': 'MR', 'work_in_progress': True, 'project_id': 9}]
        )
    )
    transport.enqueue(json_response([]))
    result = gl.list_merge_requests('g/r', state='merged', include_ids=True)
    gl.list_merge_requests('g/r')
    stateful, plain = transport.requests
    assert stateful.params['state'] == 'merged'
    assert 'state' not in plain.params
    mr = result['merge_requests'][0]
    assert mr['draft'] is True
    assert mr['mr_id'] == 4
    assert mr['project_id'] == 9
    with pytest.raises(ValueError, match='state must be opened/closed/merged/all'):
        gl.list_merge_requests('g/r', state='draft')


def test_pipeline_branch_and_commit_summaries() -> None:
    gl, transport = _gl()
    transport.enqueue(
        json_response(
            [{'id': 8, 'status': 'success', 'sha': 'abcdef1234', 'ref': 'main', 'project_id': 9}]
        )
    )
    transport.enqueue(
        json_response(
            [
                {'name': 'main', 'commit': {'id': 'abcdef1234'}, 'default': True},
                {'name': 'odd', 'commit': 'bad'},
            ]
        )
    )
    transport.enqueue(
        json_response(
            [
                {
                    'id': 'c0ffee1234',
                    'message': 'Fix\n\nLong body',
                    'author_name': 'Ann',
                    'created_at': '2026-05-01',
                },
                {'sha': 'deadbeef99', 'title': 'Title only', 'authored_date': '2026-05-02'},
                {'id': 'nomsg'},
            ]
        )
    )
    pipelines = gl.list_pipelines('g/r', status='failed', ref='main', include_ids=True)
    branches = gl.list_branches('g/r', search='ma', include_ids=True)
    commits = gl.list_commits(
        'g/r', ref_name='main', since='2026-01-01', until='2026-02-01', include_ids=True
    )
    pipeline_request, branch_request, commit_request = transport.requests
    assert pipeline_request.params == {'page': 1, 'per_page': 10, 'status': 'failed', 'ref': 'main'}
    assert branch_request.params == {'per_page': 25, 'search': 'ma'}
    assert commit_request.params == {
        'per_page': 10,
        'ref_name': 'main',
        'since': '2026-01-01',
        'until': '2026-02-01',
    }
    pipeline = pipelines['pipelines'][0]
    assert (pipeline['short_sha'], pipeline['sha'], pipeline['project_id']) == (
        'abcdef12',
        'abcdef1234',
        9,
    )
    main, odd = branches['branches']
    assert (main['short_sha'], main['sha'], main['default']) == ('abcdef12', 'abcdef1234', True)
    assert (odd['short_sha'], odd['sha']) == ('', '')
    fix, title_only, bare = commits['commits']
    assert fix['title'] == 'Fix'
    assert fix['authored_at'] == '2026-05-01'
    assert fix['sha'] == 'c0ffee1234'
    assert title_only['title'] == 'Title only'
    assert title_only['short_sha'] == 'deadbeef'
    assert title_only['authored_at'] == '2026-05-02'
    assert bare['title'] == ''


def test_summaries_hide_ids_by_default() -> None:
    gl, transport = _gl()
    transport.enqueue(json_response([{'id': 1, 'sha': 'abc', 'project_id': 2}]))
    transport.enqueue(json_response([{'name': 'main', 'commit': {'id': 'abc'}}]))
    transport.enqueue(json_response([{'id': 'abc', 'message': 'm'}]))
    transport.enqueue(json_response([{'id': 1, 'project_id': 2}]))
    assert 'sha' not in gl.list_pipelines('g/r')['pipelines'][0]
    assert 'sha' not in gl.list_branches('g/r')['branches'][0]
    assert 'sha' not in gl.list_commits('g/r')['commits'][0]
    assert 'mr_id' not in gl.list_merge_requests('g/r')['merge_requests'][0]


# MARK: - Issue mutations


def test_issue_get_create_update_delete() -> None:
    gl, transport = _gl()
    for _ in range(7):
        transport.enqueue(json_response({'iid': 1}))
    gl.get_issue('g/r', 1)
    gl.create_issue('g/r', title='T')
    gl.create_issue(
        'g/r', title='T', description='D', labels=['a', 'b'], assignee_ids=[1], milestone_id=4
    )
    gl.update_issue('g/r', 3, {'state_event': 'close'})
    gl.update_issue({'iid': 4, 'project_id': 9}, {'title': 'new'})
    gl.update_issue({'iid': 5, 'project': 'g/other'}, {'title': 'newer'})
    deleted = gl.delete_issue('g/r', 6)
    got, minimal, full, updated, from_dict, from_project, removed = transport.requests
    assert got.url == f'{BASE}/projects/g%2Fr/issues/1'
    assert minimal.json_body == {'title': 'T'}
    assert full.json_body == {
        'title': 'T',
        'description': 'D',
        'labels': 'a,b',
        'assignee_ids': [1],
        'milestone_id': 4,
    }
    assert (updated.method, updated.url, updated.json_body) == (
        'PUT',
        f'{BASE}/projects/g%2Fr/issues/3',
        {'state_event': 'close'},
    )
    assert from_dict.url == f'{BASE}/projects/9/issues/4'
    assert from_project.url == f'{BASE}/projects/g%2Fother/issues/5'
    assert removed.method == 'DELETE'
    assert deleted == {'iid': 6, 'deleted': True}


def test_issue_mutation_validation() -> None:
    gl, transport = _gl()
    with pytest.raises(ValueError, match='title must be a non-empty string'):
        gl.create_issue('g/r', title='')
    with pytest.raises(ValueError, match='fields must be a non-empty dict'):
        gl.update_issue('g/r', 3, {})
    with pytest.raises(ValueError, match='fields must be a non-empty dict'):
        gl.update_issue('g/r', 3)
    with pytest.raises(ValueError, match='issue dict must expose project_id or project'):
        gl.update_issue({'iid': 4}, {'title': 'x'})
    with pytest.raises(ValueError, match="expected an int iid or an issue dict with 'iid'"):
        gl.update_issue({'iid': 'four', 'project_id': 1}, {'title': 'x'})
    assert transport.requests == []


# MARK: - Merge requests, pipelines, files, search


def test_merge_request_creation_merge_and_get() -> None:
    gl, transport = _gl()
    for _ in range(5):
        transport.enqueue(json_response({'iid': 1}))
    gl.create_merge_request('g/r', source_branch='a', target_branch='main', title='T')
    gl.create_merge_request(
        'g/r',
        source_branch='a',
        target_branch='main',
        title='T',
        description='D',
        assignee_ids=[1],
        reviewer_ids=[2],
        remove_source_branch=False,
    )
    gl.merge_merge_request('g/r', 3)
    gl.merge_merge_request(
        'g/r', 3, merge_commit_message='msg', squash=True, should_remove_source_branch=False
    )
    gl.get_merge_request('g/r', 3)
    minimal, full, bare_merge, full_merge, got = transport.requests
    assert minimal.json_body == {'source_branch': 'a', 'target_branch': 'main', 'title': 'T'}
    assert full.json_body == {
        'source_branch': 'a',
        'target_branch': 'main',
        'title': 'T',
        'description': 'D',
        'assignee_ids': [1],
        'reviewer_ids': [2],
        'remove_source_branch': False,
    }
    assert (bare_merge.method, bare_merge.url) == (
        'PUT',
        f'{BASE}/projects/g%2Fr/merge_requests/3/merge',
    )
    assert bare_merge.json_body is None
    assert full_merge.json_body == {
        'merge_commit_message': 'msg',
        'squash': True,
        'should_remove_source_branch': False,
    }
    assert got.url == f'{BASE}/projects/g%2Fr/merge_requests/3'
    with pytest.raises(ValueError, match='title are required'):
        gl.create_merge_request('g/r', source_branch='a', target_branch='main', title='')


def test_pipeline_trigger_get_file_and_blob_search() -> None:
    gl, transport = _gl()
    for _ in range(6):
        transport.enqueue(json_response({}))
    gl.trigger_pipeline('g/r', ref='main')
    gl.trigger_pipeline('g/r', ref='main', variables={'ENV': 'prod'})
    gl.get_pipeline('g/r', 7)
    gl.get_file('g/r', file_path='src/app main.py', ref='dev')
    gl.search_blobs('g/r', search='TODO')
    gl.search_blobs('g/r', search='TODO', ref='dev')
    plain, with_vars, got, file_request, search, search_ref = transport.requests
    assert plain.json_body == {'ref': 'main'}
    assert with_vars.json_body == {'ref': 'main', 'variables': [{'key': 'ENV', 'value': 'prod'}]}
    assert got.url == f'{BASE}/projects/g%2Fr/pipelines/7'
    assert file_request.url == f'{BASE}/projects/g%2Fr/repository/files/src%2Fapp%20main.py'
    assert file_request.params == {'ref': 'dev'}
    assert search.params == {'scope': 'blobs', 'search': 'TODO'}
    assert search_ref.params['ref'] == 'dev'
    with pytest.raises(ValueError, match='ref must be a non-empty string'):
        gl.trigger_pipeline('g/r', ref='')
    with pytest.raises(ValueError, match='file_path and ref must be non-empty'):
        gl.get_file('g/r', file_path='', ref='dev')
    with pytest.raises(ValueError, match='file_path and ref must be non-empty'):
        gl.get_file('g/r', file_path='a', ref='')
    with pytest.raises(ValueError, match='search must be a non-empty string'):
        gl.search_blobs('g/r', search='')
