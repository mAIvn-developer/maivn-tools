# pyright: strict
"""Characterization of the Bitbucket Cloud tools: repo references, listings, mutations."""

from __future__ import annotations

import base64
from collections.abc import Callable
from typing import Any, cast

import pytest

from maivn_tools.connectors.bitbucket import BitbucketToolSet
from maivn_tools.testing import MockTransport, json_response, text_response

BASE = 'https://api.bitbucket.org/2.0'


def _bb() -> tuple[Any, MockTransport]:
    # Typed Any: tools take tolerant union inputs (str | dict | int) the tests exercise directly.
    transport = MockTransport()
    return BitbucketToolSet(token='bb-token-fake', transport=transport), transport


# MARK: - Construction


def test_constructor_requires_a_credential_and_picks_the_auth_scheme() -> None:
    with pytest.raises(ValueError, match='provide either token or email\\+api_token'):
        BitbucketToolSet()
    with pytest.raises(ValueError, match='provide either token or email\\+api_token'):
        BitbucketToolSet(email='a@example.test')
    transport = MockTransport()
    transport.enqueue(json_response({}))
    transport.enqueue(json_response({}))
    BitbucketToolSet(token='tok', transport=transport).get_current_user()
    basic = BitbucketToolSet(
        email='a@example.test',
        api_token='api-fake',
        base_url='https://bb.example.test/',
        transport=transport,
    )
    basic.get_current_user()
    bearer_request, basic_request = transport.requests
    assert bearer_request.headers['Authorization'] == 'Bearer tok'
    expected = base64.b64encode(b'a@example.test:api-fake').decode()
    assert basic_request.headers['Authorization'] == f'Basic {expected}'
    assert basic_request.url == 'https://bb.example.test/2.0/user'
    assert basic.client is basic.client


# MARK: - Repository references


def test_repository_reference_shapes() -> None:
    bb, transport = _bb()
    for _ in range(9):
        transport.enqueue(json_response({}))
    bb.get_repository('ws', 'repo')
    bb.get_repository('ws/repo')
    bb.get_repository({'full_name': 'ws/repo'})
    bb.get_repository({'destination': {'repository': {'full_name': 'dws/drepo'}}})
    bb.get_repository({'workspace': {'slug': 'wss'}, 'slug': 'slugged'})
    bb.get_repository({'workspace': {'name': 'wsn'}, 'name': 'named'})
    bb.get_repository({'workspace': 'plain-ws', 'slug': 'plain-repo'})
    bb.get_repository({'full_name': 'no-slash', 'workspace': 'w', 'slug': 's'})
    bb.get_repository(
        {'destination': {'repository': {'full_name': 'noslash'}}, 'workspace': 'w2', 'slug': 's2'}
    )
    assert [r.url.removeprefix(f'{BASE}/repositories/') for r in transport.requests] == [
        'ws/repo',
        'ws/repo',
        'ws/repo',
        'dws/drepo',
        'wss/slugged',
        'wsn/named',
        'plain-ws/plain-repo',
        'w/s',
        'w2/s2',
    ]


@pytest.mark.parametrize(
    ('args', 'message'),
    [
        (('justworkspace',), "must be 'workspace/repo_slug'"),
        (('', 'repo'), 'provide .workspace, repo_slug'),
        (('ws', ''), 'provide .workspace, repo_slug'),
        ((7,), 'provide .workspace, repo_slug'),
        (({'other': 1},), 'repo dict must expose full_name or workspace\\+slug'),
        (({'destination': 'bad', 'workspace': 1},), 'repo dict must expose'),
    ],
)
def test_repository_reference_errors(args: tuple[Any, ...], message: str) -> None:
    bb, transport = _bb()
    with pytest.raises(ValueError, match=message):
        bb.get_repository(*args)
    assert transport.requests == []


# MARK: - Users, workspaces, repositories


def test_user_and_workspace_requests() -> None:
    bb, transport = _bb()
    transport.enqueue(json_response({}))
    transport.enqueue(json_response({}))
    bb.list_workspaces(page=2, pagelen=5)
    bb.list_workspaces()
    assert transport.requests[0].url == f'{BASE}/workspaces'
    assert transport.requests[0].params == {'page': 2, 'pagelen': 5}
    assert transport.requests[1].params == {'page': 1, 'pagelen': 10}


def test_repository_listing_summary_and_raw() -> None:
    bb, transport = _bb()
    transport.enqueue(
        json_response(
            {
                'values': [
                    {
                        'full_name': 'ws/api',
                        'slug': 'api',
                        'uuid': '{u-1}',
                        'workspace': {'slug': 'ws'},
                        'mainbranch': {'name': 'main'},
                        'description': None,
                        'is_private': True,
                    },
                    'junk',
                    {'name': 'fallback', 'workspace': 'bad', 'mainbranch': 'bad'},
                ],
                'next': f'{BASE}/repositories/ws?page=2',
            }
        )
    )
    transport.enqueue(json_response({'values': []}))
    transport.enqueue(json_response(['list']))
    result = bb.list_repositories(
        'ws', role='member', q='name~"a"', sort='-updated_on', include_ids=True
    )
    raw = bb.list_repositories('ws', include_metadata=False)
    odd = bb.list_repositories('ws')
    request = transport.requests[0]
    assert request.url == f'{BASE}/repositories/ws'
    assert request.params == {
        'page': 1,
        'pagelen': 10,
        'role': 'member',
        'q': 'name~"a"',
        'sort': '-updated_on',
    }
    assert raw == {'values': []}
    assert odd == ['list']
    first, second = result['repositories']
    assert first['workspace'] == 'ws'
    assert first['default_branch'] == 'main'
    assert first['description'] == ''
    assert first['uuid'] == '{u-1}'
    assert second['slug'] == 'fallback'
    assert second['workspace'] == ''
    assert second['default_branch'] == ''
    assert 'uuid' not in second or second['uuid'] is None
    assert result['next'] == f'{BASE}/repositories/ws?page=2'
    with pytest.raises(ValueError, match='workspace must be a non-empty string'):
        bb.list_repositories('')


# MARK: - Pull requests


def test_pull_request_listing() -> None:
    bb, transport = _bb()
    pr: dict[str, Any] = {
        'id': 7,
        'title': 'Fix',
        'state': 'OPEN',
        'author': {'nickname': 'ann'},
        'source': {'branch': {'name': 'fix'}},
        'destination': {'branch': {'name': 'main'}},
        'links': {'html': {'href': 'https://bitbucket.org/ws/api/pull-requests/7'}},
    }
    transport.enqueue(
        json_response(
            {'values': [pr, 'junk', {'id': 8, 'source': 'bad', 'links': {'html': 'bad'}}]}
        )
    )
    transport.enqueue(json_response({'values': [{'id': 9, 'links': 'bad'}]}))
    transport.enqueue(json_response({'values': []}))
    result = bb.list_pull_requests('ws/api', state='MERGED', q='title~"x"', page=2, pagelen=3)
    plain = bb.list_pull_requests({'full_name': 'ws/api'})
    raw = bb.list_pull_requests('ws', 'api', include_metadata=False)
    first, second, third = transport.requests
    assert first.url == f'{BASE}/repositories/ws/api/pullrequests'
    assert first.params == {'page': 2, 'pagelen': 3, 'state': 'MERGED', 'q': 'title~"x"'}
    assert second.params == {'page': 1, 'pagelen': 10}
    assert raw == {'values': []}
    pull, odd = result['pull_requests']
    assert pull['author'] == 'ann'
    assert pull['source_branch'] == 'fix'
    assert pull['destination_branch'] == 'main'
    assert pull['html_url'] == 'https://bitbucket.org/ws/api/pull-requests/7'
    assert odd['source_branch'] == ''
    assert odd['author'] == ''
    assert 'html_url' not in odd
    assert 'html_url' not in plain['pull_requests'][0]
    assert third.params == {'page': 1, 'pagelen': 10}
    with pytest.raises(ValueError, match='state must be OPEN/MERGED/DECLINED/SUPERSEDED'):
        bb.list_pull_requests('ws/api', state='open')


def test_pull_request_creation_payload() -> None:
    bb, transport = _bb()
    transport.enqueue(json_response({'id': 1}))
    transport.enqueue(json_response({'id': 2}))
    bb.create_pull_request(
        'ws/api',
        title='T',
        source_branch='a',
        destination_branch='main',
        description='D',
        close_source_branch=True,
        reviewers=['{u-1}'],
    )
    bb.create_pull_request('ws', 'api', title='T', source_branch='a', destination_branch='main')
    full, minimal = transport.requests
    assert full.url == f'{BASE}/repositories/ws/api/pullrequests'
    assert full.json_body == {
        'title': 'T',
        'source': {'branch': {'name': 'a'}},
        'destination': {'branch': {'name': 'main'}},
        'description': 'D',
        'close_source_branch': True,
        'reviewers': [{'uuid': '{u-1}'}],
    }
    assert set(minimal.json_body) == {'title', 'source', 'destination'}
    with pytest.raises(ValueError, match='title must be non-empty'):
        bb.create_pull_request('ws/api', title='', source_branch='a', destination_branch='b')


def test_pull_request_get_merge_and_decline() -> None:
    bb, transport = _bb()
    for _ in range(7):
        transport.enqueue(json_response({}))
    bb.get_pull_request('ws', 'api', 7)
    bb.merge_pull_request('ws', 'api', 7)
    bb.merge_pull_request(
        'ws/api', 8, merge_strategy='squash', message='msg', close_source_branch=True
    )
    bb.merge_pull_request({'id': 9, 'full_name': 'ws/api'})
    bb.merge_pull_request({'pr_id': 10, 'full_name': 'ws/api'})
    bb.decline_pull_request('ws', 'api', 11)
    bb.merge_pull_request('ws', 'api', 12, merge_strategy='fast_forward')
    got, plain, full, from_dict, from_pr_id, declined, fast = transport.requests
    assert got.url == f'{BASE}/repositories/ws/api/pullrequests/7'
    assert plain.url.endswith('/ws/api/pullrequests/7/merge')
    assert plain.json_body is None
    assert full.url.endswith('/ws/api/pullrequests/8/merge')
    assert full.json_body == {
        'merge_strategy': 'squash',
        'message': 'msg',
        'close_source_branch': True,
    }
    assert from_dict.url.endswith('/ws/api/pullrequests/9/merge')
    assert from_pr_id.url.endswith('/ws/api/pullrequests/10/merge')
    assert declined.url.endswith('/pullrequests/11/decline')
    assert fast.json_body == {'merge_strategy': 'fast_forward'}
    with pytest.raises(ValueError, match='merge_strategy must be merge_commit/squash/fast_forward'):
        bb.merge_pull_request('ws', 'api', 7, merge_strategy='rebase')


@pytest.mark.parametrize(
    'args',
    [
        ({'id': 'seven', 'full_name': 'ws/api'},),
        ({'id': 0, 'full_name': 'ws/api'},),
        ('ws/api',),
        ('ws', 'api', '7'),
        ('ws', 7, 7),
    ],
)
def test_merge_reference_errors(args: tuple[Any, ...]) -> None:
    bb, transport = _bb()
    with pytest.raises(ValueError, match=r'expected an int pr_id|provide \(workspace'):
        bb.merge_pull_request(*args)
    assert transport.requests == []


# MARK: - Issues, pipelines, branches, files


def test_issue_listing_and_creation() -> None:
    bb, transport = _bb()
    transport.enqueue(
        json_response(
            {
                'values': [
                    {
                        'id': 3,
                        'title': 'Bug',
                        'reporter': {'username': 'ann'},
                        'assignee': 'bad',
                        'links': {'html': {'href': 'https://bitbucket.org/ws/api/issues/3'}},
                    },
                    'junk',
                    {'id': 4, 'links': {'html': 'bad'}},
                ]
            }
        )
    )
    transport.enqueue(json_response({'values': []}))
    transport.enqueue(json_response({'values': []}))
    for _ in range(2):
        transport.enqueue(json_response({'id': 5}))
    result = bb.list_issues('ws/api', q='state="open"', page=2, pagelen=4)
    bb.list_issues('ws', 'api')
    raw = bb.list_issues('ws', 'api', include_metadata=False)
    bb.create_issue('ws/api', title='Crash')
    bb.create_issue('ws', 'api', title='Add', content='Details', kind='task', priority='major')
    listing, plain = transport.requests[:2]
    assert listing.params == {'page': 2, 'pagelen': 4, 'q': 'state="open"'}
    assert plain.params == {'page': 1, 'pagelen': 10}
    assert raw == {'values': []}
    bug, other = result['issues']
    assert bug['reporter'] == 'ann'
    assert bug['assignee'] == ''
    assert bug['html_url'] == 'https://bitbucket.org/ws/api/issues/3'
    assert 'html_url' not in other
    minimal, full = transport.requests[3:]
    assert minimal.json_body == {'title': 'Crash', 'kind': 'bug'}
    assert full.json_body == {
        'title': 'Add',
        'kind': 'task',
        'content': {'raw': 'Details'},
        'priority': 'major',
    }
    with pytest.raises(ValueError, match='title must be a non-empty string'):
        bb.create_issue('ws/api', title='')
    with pytest.raises(ValueError, match='kind must be bug/enhancement/proposal/task'):
        bb.create_issue('ws/api', title='x', kind='epic')


def test_pipeline_listing_summary_and_runs() -> None:
    bb, transport = _bb()
    transport.enqueue(
        json_response(
            {
                'values': [
                    {
                        'build_number': 12,
                        'uuid': '{p-1}',
                        'state': {'name': 'COMPLETED', 'result': {'name': 'SUCCESSFUL'}},
                        'target': {'ref_name': 'main', 'commit': {'hash': 'abcdef1234'}},
                        'creator': {'display_name': 'Ann'},
                    },
                    'junk',
                    {'build_number': 13, 'state': 'bad', 'target': 'bad'},
                    {'build_number': 14, 'state': {'name': 'PENDING', 'result': 'bad'}},
                ]
            }
        )
    )
    transport.enqueue(json_response({'values': []}))
    transport.enqueue(json_response({'values': []}))
    transport.enqueue(json_response({}))
    transport.enqueue(json_response({}))
    result = bb.list_pipelines('ws/api', page=2, pagelen=3, include_ids=True)
    bb.list_pipelines('ws', 'api')
    raw = bb.list_pipelines('ws', 'api', include_metadata=False)
    bb.run_pipeline('ws/api', branch='main')
    bb.run_pipeline('ws', 'api', commit='abc123')
    listing = transport.requests[0]
    assert listing.params == {'page': 2, 'pagelen': 3}
    done, odd, pending = result['pipelines']
    assert done == {
        'pipeline_ref': 'pipeline_1',
        'build_number': 12,
        'state': 'COMPLETED',
        'result': 'SUCCESSFUL',
        'branch': 'main',
        'short_sha': 'abcdef1',
        'creator': 'Ann',
        'created_on': '',
        'completed_on': '',
        'uuid': '{p-1}',
    }
    assert odd['state'] == ''
    assert odd['branch'] == ''
    assert odd['short_sha'] == ''
    assert pending['result'] == ''
    assert raw == {'values': []}
    branch_run, commit_run = transport.requests[3:]
    assert branch_run.url == f'{BASE}/repositories/ws/api/pipelines'
    assert branch_run.json_body == {
        'target': {'ref_type': 'branch', 'type': 'pipeline_ref_target', 'ref_name': 'main'}
    }
    assert commit_run.json_body == {
        'target': {'type': 'pipeline_commit_target', 'commit': {'hash': 'abc123'}}
    }
    with pytest.raises(ValueError, match='provide either branch or commit'):
        bb.run_pipeline('ws/api')


def test_branch_listing_and_file_contents() -> None:
    bb, transport = _bb()
    transport.enqueue(
        json_response(
            {
                'values': [
                    {'name': 'main', 'target': {'hash': 'abcdef1234'}},
                    'junk',
                    {'name': 'odd', 'target': 'bad'},
                ],
                'next': 'cursor',
            }
        )
    )
    transport.enqueue(json_response({'values': []}))
    transport.enqueue(json_response({'values': []}))
    transport.enqueue(text_response('# README'))
    result = bb.list_branches('ws/api', q='name~"m"', page=3, include_ids=True)
    bb.list_branches('ws', 'api')
    raw = bb.list_branches('ws', 'api', include_metadata=False)
    contents = bb.get_file_contents('ws', 'api', commit_or_branch='main', path='docs/README.md')
    listing, plain = transport.requests[:2]
    assert listing.url == f'{BASE}/repositories/ws/api/refs/branches'
    assert listing.params == {'page': 3, 'q': 'name~"m"'}
    assert plain.params == {'page': 1}
    assert raw == {'values': []}
    main, odd = result['branches']
    assert main == {
        'branch_ref': 'branch_1',
        'name': 'main',
        'short_sha': 'abcdef1',
        'sha': 'abcdef1234',
    }
    assert odd['short_sha'] == ''
    assert 'sha' not in odd
    assert result['next'] == 'cursor'
    assert transport.requests[3].url == f'{BASE}/repositories/ws/api/src/main/docs/README.md'
    assert contents == {'path': 'docs/README.md', 'ref': 'main', 'status': 200, 'body': '# README'}
    for kwargs in (
        {'workspace': '', 'repo_slug': 'api', 'commit_or_branch': 'main', 'path': 'p'},
        {'workspace': 'ws', 'repo_slug': '', 'commit_or_branch': 'main', 'path': 'p'},
        {'workspace': 'ws', 'repo_slug': 'api', 'commit_or_branch': '', 'path': 'p'},
        {'workspace': 'ws', 'repo_slug': 'api', 'commit_or_branch': 'main', 'path': ''},
    ):
        with pytest.raises(ValueError, match=r'is required|are required'):
            cast('Callable[..., Any]', bb.get_file_contents)(**kwargs)
