# pyright: strict
"""Characterization tests for the GitHub connector (request shapes, tolerant inputs, validation)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.github import GitHubToolSet
from maivn_tools.testing import MockTransport, json_response

_API = 'https://api.github.com'


def _gh(*bodies: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return GitHubToolSet('ghp_fake', transport=transport), transport


# MARK: Construction


def test_constructor_rejects_blank_token_and_user_agent() -> None:
    with pytest.raises(ValueError, match='token'):
        GitHubToolSet('')
    with pytest.raises(ValueError, match='user_agent'):
        GitHubToolSet('t', user_agent='')


def test_constructor_honors_enterprise_base_url_and_user_agent() -> None:
    transport = MockTransport()
    transport.enqueue(json_response({'login': 'me'}))
    tool = GitHubToolSet(
        'ghp_fake',
        base_url='https://ghe.example.test/api/v3',
        user_agent='agent/9',
        transport=transport,
    )
    tool.get_authenticated_user()
    request = transport.requests[0]
    assert request.url == 'https://ghe.example.test/api/v3/user'
    assert request.headers['User-Agent'] == 'agent/9'
    assert tool.client is tool.client


# MARK: Tolerant owner/repo resolution


@pytest.mark.parametrize(
    ('args', 'expected'),
    [
        (('octocat', 'hello'), '/repos/octocat/hello'),
        (('octocat/hello',), '/repos/octocat/hello'),
        (({'full_name': 'octocat/hello'},), '/repos/octocat/hello'),
        (({'owner': {'login': 'octocat'}, 'name': 'hello'},), '/repos/octocat/hello'),
        (({'owner': {'name': 'octocat'}, 'name': 'hello'},), '/repos/octocat/hello'),
        (({'owner': 'octocat', 'name': 'hello'},), '/repos/octocat/hello'),
        (({'full_name': 'nodash', 'owner': {'login': 'o'}, 'name': 'n'},), '/repos/o/n'),
    ],
)
def test_get_repository_accepts_every_documented_repo_shape(
    args: tuple[Any, ...], expected: str
) -> None:
    tool, transport = _gh({'ok': True})
    assert tool.get_repository(*args) == {'ok': True}
    assert transport.requests[0].url == _API + expected


@pytest.mark.parametrize(
    'args',
    [
        ('noslash',),
        ({'name': 'only-name'},),
        ({'owner': {'login': 'x'}},),
        ('octocat', ''),
        ('', 'hello'),
        (123,),
    ],
)
def test_get_repository_rejects_unresolvable_repo_references(args: tuple[Any, ...]) -> None:
    tool, transport = _gh()
    with pytest.raises(ValueError):
        tool.get_repository(*args)
    assert transport.requests == []


def test_repo_full_name_keeps_extra_slashes_inside_one_encoded_segment() -> None:
    # U06-D2: the repo part is one segment, so it cannot address another endpoint.
    tool, transport = _gh({})
    tool.get_repository('octocat/hello/world')
    assert transport.requests[0].url == f'{_API}/repos/octocat/hello%2Fworld'


# MARK: Issue/PR number resolution


def test_get_issue_accepts_numbers_in_every_tolerant_shape() -> None:
    tool, transport = _gh({}, {}, {}, {}, {})
    tool.get_issue('o', 'r', 1)
    tool.get_issue('o/r', 2)
    tool.get_issue({'full_name': 'o/r'}, 3)
    tool.get_issue({'full_name': 'o/r', 'number': 4})
    tool.get_issue({'full_name': 'o/r', 'issue_number': 5})
    assert [r.url.removeprefix(_API) for r in transport.requests] == [
        '/repos/o/r/issues/1',
        '/repos/o/r/issues/2',
        '/repos/o/r/issues/3',
        '/repos/o/r/issues/4',
        '/repos/o/r/issues/5',
    ]


@pytest.mark.parametrize(
    'args',
    [
        ('o', 'r'),
        ('o', 'r', 'seven'),
        ({'full_name': 'o/r', 'number': 'x'},),
        ('o', 1),
        (),
    ],
)
def test_get_issue_rejects_bad_issue_references(args: tuple[Any, ...]) -> None:
    tool, transport = _gh()
    with pytest.raises((ValueError, TypeError)):
        tool.get_issue(*args)
    assert transport.requests == []


def test_issue_dict_without_integer_number_is_rejected() -> None:
    tool, _ = _gh()
    with pytest.raises(ValueError, match='int or an issue/PR dict'):
        tool.close_issue({'full_name': 'o/r', 'number': 'nine'})


def test_get_pull_request_resolves_number() -> None:
    tool, transport = _gh({'number': 9})
    assert tool.get_pull_request('o', 'r', 9) == {'number': 9}
    assert transport.requests[0].url == f'{_API}/repos/o/r/pulls/9'


# MARK: Listing validation and summaries


@pytest.mark.parametrize('per_page', [0, 101, -5])
def test_listing_tools_reject_out_of_range_per_page(per_page: int) -> None:
    tool, transport = _gh()
    calls = [
        lambda: tool.list_repositories(per_page=per_page),
        lambda: tool.list_issues('o', 'r', per_page=per_page),
        lambda: tool.list_pull_requests('o', 'r', per_page=per_page),
        lambda: tool.list_branches('o', 'r', per_page=per_page),
        lambda: tool.list_commits('o', 'r', per_page=per_page),
        lambda: tool.list_releases('o', 'r', per_page=per_page),
        lambda: tool.list_workflows('o', 'r', per_page=per_page),
        lambda: tool.list_workflow_runs('o', 'r', per_page=per_page),
        lambda: tool.list_organization_repos('acme', per_page=per_page),
        lambda: tool.search_code('x', per_page=per_page),
        lambda: tool.search_issues('x', per_page=per_page),
        lambda: tool.search_repositories('x', per_page=per_page),
        lambda: tool.search_users('x', per_page=per_page),
    ]
    for call in calls:
        with pytest.raises(ValueError, match='per_page must be between 1 and 100'):
            call()
    assert transport.requests == []


def test_per_page_boundaries_are_inclusive() -> None:
    tool, transport = _gh([], [])
    tool.list_issues('o', 'r', per_page=1)
    tool.list_issues('o', 'r', per_page=100)
    assert [r.params['per_page'] for r in transport.requests] == [1, 100]


def test_list_repositories_sends_sort_type_and_paging() -> None:
    tool, transport = _gh([])
    result = tool.list_repositories('member', 'pushed', 5, 3)
    assert result == {'repositories': [], 'count': 0, 'page': 3}
    request = transport.requests[0]
    assert request.url == f'{_API}/user/repos'
    assert request.params == {'type': 'member', 'sort': 'pushed', 'per_page': 5, 'page': 3}


def test_raw_mode_returns_provider_payload_for_every_summarized_list() -> None:
    raw: list[dict[str, Any]] = [{'x': 1}]
    tool, _ = _gh(raw, raw, raw, raw, raw, raw, raw)
    assert tool.list_repositories(include_metadata=False) == raw
    assert tool.list_issues('o', 'r', include_metadata=False) == raw
    assert tool.list_pull_requests('o', 'r', include_metadata=False) == raw
    assert tool.list_branches('o', 'r', include_metadata=False) == raw
    assert tool.list_commits('o', 'r', include_metadata=False) == raw
    assert tool.list_releases('o', 'r', include_metadata=False) == raw
    assert tool.list_organization_repos('acme', include_metadata=False) == raw


def test_non_list_payloads_pass_through_unsummarized() -> None:
    envelope = {'message': 'weird'}
    tool, _ = _gh(envelope, envelope, envelope, envelope, envelope, envelope)
    assert tool.list_repositories() == envelope
    assert tool.list_issues('o', 'r') == envelope
    assert tool.list_pull_requests('o', 'r') == envelope
    assert tool.list_branches('o', 'r') == envelope
    assert tool.list_commits('o', 'r') == envelope
    assert tool.list_releases('o', 'r') == envelope


def test_list_pull_requests_filters_and_summary_with_ids() -> None:
    pr = {
        'id': 77,
        'node_id': 'PR_x',
        'number': 12,
        'title': 'Add thing',
        'state': 'open',
        'draft': True,
        'user': {'login': 'octocat'},
        'head': {'ref': 'feature'},
        'base': {'ref': 'main'},
        'merged': False,
        'mergeable_state': 'clean',
        'comments': 2,
        'review_comments': 1,
        'html_url': 'https://github.test/pr/12',
    }
    tool, transport = _gh([pr, 'garbage'])
    result = tool.list_pull_requests(
        'o', 'r', state='closed', base='main', head='o:feature', page=2, include_ids=True
    )
    assert transport.requests[0].params == {
        'state': 'closed',
        'per_page': 10,
        'page': 2,
        'base': 'main',
        'head': 'o:feature',
    }
    assert result['count'] == 1
    assert result['state'] == 'closed'
    summary = result['pull_requests'][0]
    assert summary['pr_ref'] == 'pr_1'
    assert summary['pr_number'] == 12
    assert summary['head'] == 'feature'
    assert summary['base'] == 'main'
    assert summary['author'] == 'octocat'
    assert summary['pr_id'] == 77
    assert summary['node_id'] == 'PR_x'


def test_list_pull_requests_omits_ids_by_default() -> None:
    tool, _ = _gh([{'number': 1}])
    summary = tool.list_pull_requests('o', 'r')['pull_requests'][0]
    assert 'pr_id' not in summary
    assert summary['author'] == ''
    assert summary['head'] == ''


def test_issue_and_repo_summaries_with_ids_and_label_shapes() -> None:
    issue: dict[str, Any] = {
        'id': 5,
        'node_id': 'I_5',
        'number': 3,
        'title': 'T',
        'labels': [{'name': 'bug'}, 'plain'],
        'assignees': [{'login': 'a'}, 'ignored'],
        'pull_request': {},
    }
    repo = {'id': 8, 'node_id': 'R_8', 'full_name': 'o/r', 'owner': 'direct-string'}
    tool, _ = _gh([issue], [repo])
    issues = tool.list_issues('o', 'r', include_ids=True)
    summary = issues['issues'][0]
    assert summary['labels'] == ['bug', 'plain']
    assert summary['assignees'] == ['a']
    assert summary['is_pull_request'] is True
    assert (summary['issue_id'], summary['node_id']) == (5, 'I_5')
    repos = tool.list_organization_repos('acme', include_ids=True)
    assert repos['repositories'][0]['owner'] == ''
    assert repos['repositories'][0]['repo_id'] == 8
    assert repos['repositories'][0]['node_id'] == 'R_8'


def test_list_issues_sends_labels_and_assignee() -> None:
    tool, transport = _gh([])
    tool.list_issues('o', 'r', state='all', labels='bug,ui', assignee='octocat', page=4)
    assert transport.requests[0].params == {
        'state': 'all',
        'per_page': 10,
        'page': 4,
        'labels': 'bug,ui',
        'assignee': 'octocat',
    }


def test_list_branches_protected_flag_and_summary() -> None:
    branch = {
        'name': 'main',
        'protected': True,
        'commit': {'sha': 'abcdef1234567', 'node_id': 'C_1'},
    }
    tool, transport = _gh([branch], [branch])
    result = tool.list_branches('o', 'r', protected=False)
    assert transport.requests[0].params == {'per_page': 25, 'page': 1, 'protected': 'false'}
    assert result['branches'][0]['short_sha'] == 'abcdef1'
    assert result['branches'][0]['branch_ref'] == 'branch_1'
    assert 'commit_node_id' not in result['branches'][0]
    with_ids = tool.list_branches('o', 'r', protected=True, include_ids=True)
    assert transport.requests[1].params['protected'] == 'true'
    assert with_ids['branches'][0]['commit_node_id'] == 'C_1'


def test_list_commits_filters_and_summary() -> None:
    commit = {
        'sha': '0123456789abcdef',
        'node_id': 'C_9',
        'commit': {
            'message': 'Fix bug\n\nlong body',
            'author': {'name': 'Ada', 'date': '2026-01-01'},
        },
        'html_url': 'https://github.test/c/1',
    }
    bare = {'sha': None, 'commit': {'message': None, 'author': 'nobody'}}
    tool, transport = _gh([commit, bare])
    result = tool.list_commits(
        'o',
        'r',
        sha='main',
        path='src/a.py',
        author='ada',
        since='2026-01-01T00:00:00Z',
        until='2026-02-01T00:00:00Z',
        include_ids=True,
    )
    assert transport.requests[0].params == {
        'per_page': 10,
        'page': 1,
        'sha': 'main',
        'path': 'src/a.py',
        'author': 'ada',
        'since': '2026-01-01T00:00:00Z',
        'until': '2026-02-01T00:00:00Z',
    }
    first, second = result['commits']
    assert first['message'] == 'Fix bug'
    assert first['short_sha'] == '0123456'
    assert first['author'] == 'Ada'
    assert first['authored_at'] == '2026-01-01'
    assert first['node_id'] == 'C_9'
    assert second['message'] == ''
    assert second['short_sha'] == ''
    assert second['author'] == ''


def test_list_releases_summary() -> None:
    release = {'id': 3, 'node_id': 'REL', 'tag_name': 'v1', 'name': 'One', 'author': {'login': 'a'}}
    tool, transport = _gh([release])
    result = tool.list_releases('o', 'r', include_ids=True, page=2)
    assert transport.requests[0].params == {'per_page': 10, 'page': 2}
    assert result['releases'][0]['release_id'] == 3
    assert result['releases'][0]['tag_name'] == 'v1'
    assert result['releases'][0]['author'] == 'a'


def test_list_workflows_summary_and_raw_envelope() -> None:
    envelope = {
        'total_count': 9,
        'workflows': [{'id': 4, 'node_id': 'W', 'name': 'CI', 'state': 'active'}, 'junk'],
    }
    tool, transport = _gh(envelope, envelope, [1, 2])
    result = tool.list_workflows('o', 'r', include_ids=True)
    assert transport.requests[0].url == f'{_API}/repos/o/r/actions/workflows'
    assert result['total_count'] == 9
    assert result['workflows'][0]['workflow_id'] == 4
    assert result['workflows'][0]['node_id'] == 'W'
    assert tool.list_workflows('o', 'r', include_metadata=False) == envelope
    assert tool.list_workflows('o', 'r') == [1, 2]


def test_list_workflow_runs_urls_filters_and_summary() -> None:
    envelope = {
        'workflow_runs': [
            {
                'id': 1,
                'node_id': 'N',
                'check_suite_id': 55,
                'head_sha': 'deadbeefcafe',
                'actor': {'login': 'bot'},
                'conclusion': None,
            },
            'junk',
        ]
    }
    tool, transport = _gh(envelope, envelope, envelope, [1])
    scoped = tool.list_workflow_runs(
        'o',
        'r',
        workflow_id='ci.yml',
        status='completed',
        branch='main',
        event='push',
        include_ids=True,
    )
    unscoped = tool.list_workflow_runs('o', 'r')
    assert transport.requests[0].url == f'{_API}/repos/o/r/actions/workflows/ci.yml/runs'
    assert transport.requests[0].params == {
        'per_page': 10,
        'page': 1,
        'status': 'completed',
        'branch': 'main',
        'event': 'push',
    }
    assert transport.requests[1].url == f'{_API}/repos/o/r/actions/runs'
    assert transport.requests[1].params == {'per_page': 10, 'page': 1}
    run = scoped['workflow_runs'][0]
    assert run['short_sha'] == 'deadbee'
    assert run['actor'] == 'bot'
    assert (run['node_id'], run['check_suite_id']) == ('N', 55)
    assert 'node_id' not in unscoped['workflow_runs'][0]
    assert scoped['total_count'] == 1
    assert tool.list_workflow_runs('o', 'r', include_metadata=False) == envelope
    assert tool.list_workflow_runs('o', 'r') == [1]


# MARK: Search


@pytest.mark.parametrize(
    'method', ['search_code', 'search_issues', 'search_repositories', 'search_users']
)
def test_search_tools_require_a_query(method: str) -> None:
    tool, transport = _gh()
    with pytest.raises(ValueError, match='query must be a non-empty string'):
        getattr(tool, method)('')
    assert transport.requests == []


@pytest.mark.parametrize(
    ('method', 'path'),
    [
        ('search_code', '/search/code'),
        ('search_issues', '/search/issues'),
        ('search_repositories', '/search/repositories'),
        ('search_users', '/search/users'),
    ],
)
def test_search_tools_send_query_order_sort_and_paging(method: str, path: str) -> None:
    tool, transport = _gh({'items': []}, {'items': []})
    getattr(tool, method)('language:python', sort='stars', order='asc', per_page=7, page=2)
    getattr(tool, method)('x')
    assert transport.requests[0].url == _API + path
    assert transport.requests[0].params == {
        'q': 'language:python',
        'order': 'asc',
        'per_page': 7,
        'page': 2,
        'sort': 'stars',
    }
    assert 'sort' not in transport.requests[1].params
    assert transport.requests[1].params['order'] == 'desc'


def test_search_repositories_summary_and_raw() -> None:
    envelope = {
        'total_count': 40,
        'incomplete_results': True,
        'items': [{'id': 1, 'node_id': 'R', 'full_name': 'o/r'}, 'junk'],
    }
    tool, _ = _gh(envelope, envelope, [1, 2])
    result = tool.search_repositories('q', include_ids=True)
    assert result['total_count'] == 40
    assert result['incomplete_results'] is True
    assert result['repositories'][0]['repo_id'] == 1
    assert tool.search_repositories('q', include_metadata=False) == envelope
    weird = tool.search_repositories('q')
    assert weird == {'repositories': [], 'total_count': 0, 'incomplete_results': False, 'page': 1}


def test_search_issues_summary_handles_non_envelope_payloads() -> None:
    envelope = {'items': [{'number': 1, 'id': 9, 'node_id': 'I'}]}
    tool, _ = _gh(envelope, [1])
    result = tool.search_issues('q', include_ids=True, page=3)
    assert result['total_count'] == 1
    assert result['incomplete_results'] is False
    assert result['page'] == 3
    assert result['issues'][0]['issue_id'] == 9
    weird = tool.search_issues('q')
    assert weird == {'issues': [], 'total_count': 0, 'incomplete_results': False, 'page': 1}


# MARK: Issue mutations


def test_create_issue_minimal_payload_and_blank_title() -> None:
    tool, transport = _gh({'number': 1})
    tool.create_issue('o', 'r', title='Only title')
    assert transport.requests[0].json_body == {'title': 'Only title'}
    with pytest.raises(ValueError, match='title'):
        tool.create_issue('o', 'r', title='')


def test_update_issue_with_dicts_and_with_explicit_arguments() -> None:
    tool, transport = _gh({}, {})
    issue = {'full_name': 'o/r', 'number': 7}
    tool.update_issue(issue, {'title': 'new'})
    tool.update_issue('o', 'r', 8, {'state': 'closed'})
    assert transport.requests[0].method == 'PATCH'
    assert transport.requests[0].url == f'{_API}/repos/o/r/issues/7'
    assert transport.requests[0].json_body == {'title': 'new'}
    assert transport.requests[1].url == f'{_API}/repos/o/r/issues/8'
    assert transport.requests[1].json_body == {'state': 'closed'}


def test_update_issue_requires_a_non_empty_patch() -> None:
    tool, transport = _gh()
    with pytest.raises(ValueError, match='patch must contain at least one field'):
        tool.update_issue('o', 'r', 8, {})
    with pytest.raises(ValueError, match='patch must contain at least one field'):
        tool.update_issue('o', 'r', 8)
    assert transport.requests == []


def test_close_and_reopen_issue_set_state() -> None:
    tool, transport = _gh({}, {})
    tool.close_issue('o', 'r', 1)
    tool.reopen_issue('o/r', 2)
    assert [(r.method, r.json_body) for r in transport.requests] == [
        ('PATCH', {'state': 'closed'}),
        ('PATCH', {'state': 'open'}),
    ]
    assert transport.requests[1].url == f'{_API}/repos/o/r/issues/2'


def test_label_and_comment_validation() -> None:
    tool, transport = _gh()
    with pytest.raises(ValueError, match='labels'):
        tool.add_issue_labels('o', 'r', 1, [])
    with pytest.raises(ValueError, match='label'):
        tool.remove_issue_label('o', 'r', 1, '')
    with pytest.raises(ValueError, match='body'):
        tool.update_issue_comment('o', 'r', 5, '')
    assert transport.requests == []


def test_label_and_comment_requests() -> None:
    tool, transport = _gh([{'name': 'bug'}], {'x': 1}, [{'id': 1}], {'id': 5}, {'ok': 1})
    assert tool.add_issue_labels('o', 'r', 1, ['bug']) == [{'name': 'bug'}]
    assert tool.remove_issue_label('o', 'r', 1, 'bug') == {'removed': 'bug'}
    assert tool.list_issue_comments('o', 'r', 1, per_page=5, page=2) == [{'id': 1}]
    assert tool.update_issue_comment('o', 'r', 5, 'edited') == {'id': 5}
    assert tool.delete_issue_comment('o', 'r', 5) == {'id': 5, 'deleted': True}
    got = [(r.method, r.url.removeprefix(_API), r.params, r.json_body) for r in transport.requests]
    assert got == [
        ('POST', '/repos/o/r/issues/1/labels', {}, {'labels': ['bug']}),
        ('DELETE', '/repos/o/r/issues/1/labels/bug', {}, None),
        ('GET', '/repos/o/r/issues/1/comments', {'per_page': 5, 'page': 2}, None),
        ('PATCH', '/repos/o/r/issues/comments/5', {}, {'body': 'edited'}),
        ('DELETE', '/repos/o/r/issues/comments/5', {}, None),
    ]


def test_lock_issue_reasons_and_unlock() -> None:
    tool, transport = _gh({}, {}, {})
    assert tool.lock_issue('o', 'r', 1) == {'locked': True, 'status': 200}
    assert tool.lock_issue('o', 'r', 1, lock_reason='spam') == {'locked': True, 'status': 200}
    assert tool.unlock_issue('o', 'r', 1) == {'unlocked': True, 'status': 200}
    assert [r.json_body for r in transport.requests] == [None, {'lock_reason': 'spam'}, None]
    assert [r.method for r in transport.requests] == ['PUT', 'PUT', 'DELETE']
    with pytest.raises(ValueError, match='lock_reason'):
        tool.lock_issue('o', 'r', 1, lock_reason='because')
    assert len(transport.requests) == 3


# MARK: Pull request mutations


def test_create_pull_request_payload_and_validation() -> None:
    tool, transport = _gh({'number': 1}, {'number': 2})
    tool.create_pull_request('o', 'r', title='T', head='feat', base='main')
    tool.create_pull_request(
        'o/r',
        title='T',
        head='feat',
        base='main',
        body='B',
        draft=True,
        maintainer_can_modify=False,
    )
    assert transport.requests[0].json_body == {
        'title': 'T',
        'head': 'feat',
        'base': 'main',
        'draft': False,
        'maintainer_can_modify': True,
    }
    assert transport.requests[1].json_body == {
        'title': 'T',
        'head': 'feat',
        'base': 'main',
        'draft': True,
        'maintainer_can_modify': False,
        'body': 'B',
    }
    for kwargs in (
        {'title': '', 'head': 'h', 'base': 'b'},
        {'title': 't', 'head': '', 'base': 'b'},
        {'title': 't', 'head': 'h', 'base': ''},
    ):
        with pytest.raises(ValueError, match='non-empty'):
            tool.create_pull_request('o', 'r', **kwargs)


def test_update_pull_request_and_empty_patch() -> None:
    tool, transport = _gh({})
    tool.update_pull_request('o', 'r', 4, {'title': 'x'})
    assert transport.requests[0].method == 'PATCH'
    assert transport.requests[0].url == f'{_API}/repos/o/r/pulls/4'
    with pytest.raises(ValueError, match='patch'):
        tool.update_pull_request('o', 'r', 4, {})


def test_merge_pull_request_payload_methods_and_validation() -> None:
    tool, transport = _gh({'merged': True}, {'merged': True}, {'merged': True})
    tool.merge_pull_request('o', 'r', 5)
    tool.merge_pull_request(
        'o', 'r', 5, merge_method='squash', commit_title='T', commit_message='M'
    )
    tool.merge_pull_request({'full_name': 'o/r', 'number': 6}, merge_method='rebase')
    assert transport.requests[0].method == 'PUT'
    assert transport.requests[0].url == f'{_API}/repos/o/r/pulls/5/merge'
    assert transport.requests[0].json_body == {'merge_method': 'merge'}
    assert transport.requests[1].json_body == {
        'merge_method': 'squash',
        'commit_title': 'T',
        'commit_message': 'M',
    }
    assert transport.requests[2].url == f'{_API}/repos/o/r/pulls/6/merge'
    with pytest.raises(ValueError, match='merge_method'):
        tool.merge_pull_request('o', 'r', 5, merge_method='octopus')
    assert len(transport.requests) == 3


@pytest.mark.parametrize(
    ('method', 'suffix'),
    [
        ('list_pull_request_files', 'files'),
        ('list_pull_request_commits', 'commits'),
        ('list_pull_request_reviews', 'reviews'),
    ],
)
def test_pull_request_sublists_use_paging(method: str, suffix: str) -> None:
    tool, transport = _gh([{'x': 1}], [])
    assert getattr(tool, method)('o', 'r', 3, per_page=50, page=2) == [{'x': 1}]
    getattr(tool, method)('o', 'r', 3)
    assert transport.requests[0].url == f'{_API}/repos/o/r/pulls/3/{suffix}'
    assert transport.requests[0].params == {'per_page': 50, 'page': 2}
    assert transport.requests[1].params == {'per_page': 30, 'page': 1}


def test_create_pull_request_review_events_and_payload() -> None:
    tool, transport = _gh({'id': 1}, {'id': 2})
    tool.create_pull_request_review('o', 'r', 3)
    tool.create_pull_request_review(
        'o',
        'r',
        3,
        body='LGTM',
        event='APPROVE',
        comments=[{'path': 'a.py', 'body': 'nit', 'line': 2}],
        commit_id='abc',
    )
    assert transport.requests[0].json_body == {}
    assert transport.requests[1].json_body == {
        'body': 'LGTM',
        'event': 'APPROVE',
        'comments': [{'path': 'a.py', 'body': 'nit', 'line': 2}],
        'commit_id': 'abc',
    }
    assert transport.requests[1].url == f'{_API}/repos/o/r/pulls/3/reviews'
    for event in ('APPROVE', 'REQUEST_CHANGES', 'COMMENT', 'PENDING'):
        t2, _ = _gh({})
        t2.create_pull_request_review('o', 'r', 3, event=event)
    with pytest.raises(ValueError, match='event must be'):
        tool.create_pull_request_review('o', 'r', 3, event='MERGE')


def test_request_pull_request_reviewers() -> None:
    tool, transport = _gh({}, {}, {})
    tool.request_pull_request_reviewers('o', 'r', 3, reviewers=['a'])
    tool.request_pull_request_reviewers('o', 'r', 3, team_reviewers=['core'])
    tool.request_pull_request_reviewers('o', 'r', 3, reviewers=['a', 'b'], team_reviewers=['core'])
    assert [r.json_body for r in transport.requests] == [
        {'reviewers': ['a']},
        {'team_reviewers': ['core']},
        {'reviewers': ['a', 'b'], 'team_reviewers': ['core']},
    ]
    assert transport.requests[0].url == f'{_API}/repos/o/r/pulls/3/requested_reviewers'
    with pytest.raises(ValueError, match='at least one'):
        tool.request_pull_request_reviewers('o', 'r', 3)
    with pytest.raises(ValueError, match='at least one'):
        tool.request_pull_request_reviewers('o', 'r', 3, reviewers=[], team_reviewers=[])


# MARK: Branches, commits, contents


def test_branch_tools_requests_and_validation() -> None:
    tool, transport = _gh({'name': 'main'}, {'ref': 'refs/heads/x'})
    assert tool.get_branch('o', 'r', 'main') == {'name': 'main'}
    tool.create_branch('o', 'r', branch='x', sha='abc123')
    assert transport.requests[0].url == f'{_API}/repos/o/r/branches/main'
    assert transport.requests[1].url == f'{_API}/repos/o/r/git/refs'
    assert transport.requests[1].json_body == {'ref': 'refs/heads/x', 'sha': 'abc123'}
    with pytest.raises(ValueError, match='branch'):
        tool.get_branch('o', 'r', '')
    with pytest.raises(ValueError, match='branch and sha'):
        tool.create_branch('o', 'r', branch='', sha='s')
    with pytest.raises(ValueError, match='branch and sha'):
        tool.create_branch('o', 'r', branch='b', sha='')


def test_delete_branch_accepts_all_documented_shapes() -> None:
    tool, transport = _gh({}, {}, {}, {}, {})
    assert tool.delete_branch('o', 'r', 'feature/x') == {'branch': 'feature/x', 'deleted': True}
    tool.delete_branch('o/r', 'b2')
    tool.delete_branch({'full_name': 'o/r'}, 'b3')
    tool.delete_branch({'full_name': 'o/r'}, {'name': 'b4'})
    tool.delete_branch('o', 'r', {'branch': 'b5'})
    assert [r.method for r in transport.requests] == ['DELETE'] * 5
    assert [r.url.removeprefix(_API) for r in transport.requests] == [
        '/repos/o/r/git/refs/heads/feature/x',
        '/repos/o/r/git/refs/heads/b2',
        '/repos/o/r/git/refs/heads/b3',
        '/repos/o/r/git/refs/heads/b4',
        '/repos/o/r/git/refs/heads/b5',
    ]


def test_delete_branch_rejects_blank_or_unresolvable_branch() -> None:
    tool, transport = _gh()
    for branch in ('', {}, {'name': ''}, 5):
        with pytest.raises(ValueError):
            tool.delete_branch('o', 'r', branch)
    with pytest.raises(ValueError):
        tool.delete_branch('o/r', 7)
    assert transport.requests == []


def test_commit_lookup_and_compare() -> None:
    tool, transport = _gh({'sha': 'a'}, {'status': 'ahead'})
    tool.get_commit('o', 'r', 'main')
    tool.compare_commits('o', 'r', 'v1', 'v2')
    assert transport.requests[0].url == f'{_API}/repos/o/r/commits/main'
    assert transport.requests[1].url == f'{_API}/repos/o/r/compare/v1...v2'
    with pytest.raises(ValueError, match='ref'):
        tool.get_commit('o', 'r', '')
    with pytest.raises(ValueError, match='base and head'):
        tool.compare_commits('o', 'r', '', 'v2')
    with pytest.raises(ValueError, match='base and head'):
        tool.compare_commits('o', 'r', 'v1', '')


def test_file_contents_readme_and_tags() -> None:
    tool, transport = _gh({}, {}, {}, {}, [])
    tool.get_file_contents('o', 'r', 'src/a.py')
    tool.get_file_contents('o', 'r', 'src/a.py', ref='dev')
    tool.get_readme('o', 'r')
    tool.get_readme('o', 'r', ref='v1')
    tool.list_tags('o', 'r', per_page=5, page=3)
    assert transport.requests[0].url == f'{_API}/repos/o/r/contents/src/a.py'
    assert transport.requests[0].params == {}
    assert transport.requests[1].params == {'ref': 'dev'}
    assert transport.requests[2].url == f'{_API}/repos/o/r/readme'
    assert transport.requests[2].params == {}
    assert transport.requests[3].params == {'ref': 'v1'}
    assert transport.requests[4].params == {'per_page': 5, 'page': 3}


def test_create_or_update_file_payload_and_validation() -> None:
    tool, transport = _gh({}, {})
    tool.create_or_update_file('o', 'r', 'a.txt', message='add', content_base64='aGk=')
    tool.create_or_update_file(
        'o',
        'r',
        'a.txt',
        message='edit',
        content_base64='aGk=',
        branch='dev',
        sha='blob1',
        committer={'name': 'C', 'email': 'c@example.test'},
        author={'name': 'A', 'email': 'a@example.test'},
    )
    assert transport.requests[0].method == 'PUT'
    assert transport.requests[0].json_body == {'message': 'add', 'content': 'aGk='}
    assert transport.requests[1].json_body == {
        'message': 'edit',
        'content': 'aGk=',
        'branch': 'dev',
        'sha': 'blob1',
        'committer': {'name': 'C', 'email': 'c@example.test'},
        'author': {'name': 'A', 'email': 'a@example.test'},
    }
    for path, message, content in (('', 'm', 'c'), ('p', '', 'c'), ('p', 'm', '')):
        with pytest.raises(ValueError, match='non-empty'):
            tool.create_or_update_file('o', 'r', path, message=message, content_base64=content)


def test_delete_repo_file_payload_and_validation() -> None:
    tool, transport = _gh({'commit': {}}, {'commit': {}})
    tool.delete_repo_file('o', 'r', 'a.txt', message='rm', sha='blob1')
    tool.delete_repo_file('o', 'r', 'a.txt', message='rm', sha='blob1', branch='dev')
    assert transport.requests[0].method == 'DELETE'
    assert transport.requests[0].url == f'{_API}/repos/o/r/contents/a.txt'
    assert transport.requests[0].json_body == {'message': 'rm', 'sha': 'blob1'}
    assert transport.requests[1].json_body == {'message': 'rm', 'sha': 'blob1', 'branch': 'dev'}
    for path, message, sha in (('', 'm', 's'), ('p', '', 's'), ('p', 'm', '')):
        with pytest.raises(ValueError, match='non-empty'):
            tool.delete_repo_file('o', 'r', path, message=message, sha=sha)


# MARK: Releases


def test_release_lifecycle_requests() -> None:
    tool, transport = _gh({'id': 1}, {'id': 1}, {'id': 2}, {'id': 2}, {'id': 2}, {})
    tool.get_release('o', 'r', 1)
    tool.get_latest_release('o', 'r')
    tool.create_release('o', 'r', tag_name='v1')
    tool.create_release(
        'o',
        'r',
        tag_name='v2',
        target_commitish='main',
        name='Two',
        body='notes',
        draft=True,
        prerelease=True,
    )
    tool.update_release('o', 'r', 2, {'draft': False})
    assert tool.delete_release('o', 'r', 2) == {'id': 2, 'deleted': True}
    got = [(r.method, r.url.removeprefix(_API), r.json_body) for r in transport.requests]
    assert got == [
        ('GET', '/repos/o/r/releases/1', None),
        ('GET', '/repos/o/r/releases/latest', None),
        ('POST', '/repos/o/r/releases', {'tag_name': 'v1', 'draft': False, 'prerelease': False}),
        (
            'POST',
            '/repos/o/r/releases',
            {
                'tag_name': 'v2',
                'draft': True,
                'prerelease': True,
                'target_commitish': 'main',
                'name': 'Two',
                'body': 'notes',
            },
        ),
        ('PATCH', '/repos/o/r/releases/2', {'draft': False}),
        ('DELETE', '/repos/o/r/releases/2', None),
    ]


def test_release_validation() -> None:
    tool, transport = _gh()
    with pytest.raises(ValueError, match='tag_name'):
        tool.create_release('o', 'r', tag_name='')
    with pytest.raises(ValueError, match='patch'):
        tool.update_release('o', 'r', 1, {})
    assert transport.requests == []


# MARK: Actions


def test_workflow_run_actions() -> None:
    tool, transport = _gh({'id': 1}, {}, {}, {}, {}, {'total_count': 0, 'check_runs': []})
    tool.get_workflow_run('o', 'r', 1)
    assert tool.cancel_workflow_run('o', 'r', 1) == {'cancelled': True, 'status': 200}
    assert tool.rerun_workflow('o', 'r', 1) == {'rerun': True, 'status': 200}
    assert tool.dispatch_workflow('o', 'r', 'ci.yml', ref='main') == {
        'dispatched': True,
        'status': 200,
    }
    tool.dispatch_workflow('o', 'r', 12, ref='main', inputs={'env': 'prod'})
    tool.list_check_runs('o', 'r', 'main', per_page=5, page=2)
    got = [(r.method, r.url.removeprefix(_API), r.json_body) for r in transport.requests]
    assert got == [
        ('GET', '/repos/o/r/actions/runs/1', None),
        ('POST', '/repos/o/r/actions/runs/1/cancel', None),
        ('POST', '/repos/o/r/actions/runs/1/rerun', None),
        ('POST', '/repos/o/r/actions/workflows/ci.yml/dispatches', {'ref': 'main'}),
        (
            'POST',
            '/repos/o/r/actions/workflows/12/dispatches',
            {'ref': 'main', 'inputs': {'env': 'prod'}},
        ),
        ('GET', '/repos/o/r/commits/main/check-runs', None),
    ]
    assert transport.requests[-1].params == {'per_page': 5, 'page': 2}


def test_actions_validation() -> None:
    tool, transport = _gh()
    with pytest.raises(ValueError, match='ref'):
        tool.dispatch_workflow('o', 'r', 1, ref='')
    with pytest.raises(ValueError, match='ref'):
        tool.list_check_runs('o', 'r', '')
    assert transport.requests == []


# MARK: Collaborators, organizations, misc


def test_collaborator_requests_and_validation() -> None:
    tool, transport = _gh([], [], {'invited': True}, {})
    tool.list_collaborators('o', 'r')
    tool.list_collaborators('o', 'r', affiliation='direct', per_page=5, page=2)
    tool.add_collaborator('o', 'r', 'octocat')
    assert tool.remove_collaborator('o', 'r', 'octocat') == {'username': 'octocat', 'removed': True}
    assert transport.requests[0].params == {'per_page': 30, 'page': 1}
    assert transport.requests[1].params == {'per_page': 5, 'page': 2, 'affiliation': 'direct'}
    assert (transport.requests[2].method, transport.requests[2].json_body) == (
        'PUT',
        {'permission': 'push'},
    )
    assert transport.requests[2].url == f'{_API}/repos/o/r/collaborators/octocat'
    assert transport.requests[3].method == 'DELETE'
    with pytest.raises(ValueError, match='username'):
        tool.add_collaborator('o', 'r', '')
    with pytest.raises(ValueError, match='permission'):
        tool.add_collaborator('o', 'r', 'octocat', permission='owner')
    with pytest.raises(ValueError, match='username'):
        tool.remove_collaborator('o', 'r', '')


def test_organization_tools() -> None:
    tool, transport = _gh([], [], [], [])
    tool.list_organization_repos('acme', type='private', per_page=5, page=2)
    tool.list_organization_members('acme', per_page=5, page=2)
    tool.list_teams('acme')
    tool.list_forks('o', 'r', sort='stargazers', per_page=5, page=2)
    got = [(r.url.removeprefix(_API), r.params) for r in transport.requests]
    assert got == [
        ('/orgs/acme/repos', {'type': 'private', 'per_page': 5, 'page': 2}),
        ('/orgs/acme/members', {'per_page': 5, 'page': 2}),
        ('/orgs/acme/teams', {'per_page': 30, 'page': 1}),
        ('/repos/o/r/forks', {'sort': 'stargazers', 'per_page': 5, 'page': 2}),
    ]
    for call in (
        lambda: tool.list_organization_repos(''),
        lambda: tool.list_organization_members(''),
        lambda: tool.list_teams(''),
    ):
        with pytest.raises(ValueError, match='org must be a non-empty string'):
            call()


def test_fork_stargazers_rate_limit_and_user() -> None:
    tool, transport = _gh({}, {}, [], {'rate': {}}, {'login': 'octocat'})
    tool.fork_repository('o', 'r')
    tool.fork_repository('o', 'r', organization='acme', name='renamed')
    tool.list_stargazers('o', 'r', per_page=5, page=2)
    tool.get_rate_limit()
    assert tool.get_user('octocat') == {'login': 'octocat'}
    assert transport.requests[0].json_body is None
    assert transport.requests[1].json_body == {'organization': 'acme', 'name': 'renamed'}
    assert transport.requests[2].url == f'{_API}/repos/o/r/stargazers'
    assert transport.requests[3].url == f'{_API}/rate_limit'
    assert transport.requests[4].url == f'{_API}/users/octocat'
    with pytest.raises(ValueError, match='username'):
        tool.get_user('')


# MARK: Internal helpers with no public caller


def test_resolve_issue_number_accepts_plain_ints_and_rejects_other_shapes() -> None:
    resolve = GitHubToolSet._resolve_issue_number  # pyright: ignore[reportPrivateUsage]  # noqa: SLF001
    assert resolve(7) == 7
    assert resolve({'issue_number': 8}) == 8
    with pytest.raises(ValueError, match='int or an issue/PR dict'):
        resolve('7')


def test_resolve_repo_from_full_name_splits_on_the_first_slash() -> None:
    resolve = GitHubToolSet._resolve_repo_from_full_name  # pyright: ignore[reportPrivateUsage]  # noqa: SLF001
    assert resolve('octocat/hello/world') == ('octocat', 'hello/world')
    with pytest.raises(ValueError, match="full_name must be 'owner/repo'"):
        resolve('octocat')


def test_summaries_ignore_non_string_logins() -> None:
    tool, _ = _gh([{'number': 1, 'user': {'login': 5}}, {'number': 2, 'user': 'octocat'}])
    issues = tool.list_issues('o', 'r')['issues']
    assert [i['author'] for i in issues] == ['', '']


def test_add_collaborator_accepts_every_documented_permission() -> None:
    for permission in ('pull', 'triage', 'push', 'maintain', 'admin'):
        tool, transport = _gh({})
        tool.add_collaborator('o', 'r', 'octocat', permission=permission)
        assert transport.requests[0].json_body == {'permission': permission}
