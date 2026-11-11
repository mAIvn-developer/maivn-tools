# pyright: strict
"""Characterization of the Azure DevOps tools: tolerant inputs, summaries, request shapes."""

from __future__ import annotations

import base64
import json
from typing import Any, cast

import pytest

from maivn_tools.connectors.azure_devops import AzureDevOpsToolSet
from maivn_tools.connectors.azure_devops.connector import (
    _PATAuth,  # pyright: ignore[reportPrivateUsage]
)
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://dev.azure.com/acme'
API = '7.1'


def _ado() -> tuple[AzureDevOpsToolSet, MockTransport]:
    transport = MockTransport()
    return AzureDevOpsToolSet(organization='acme', pat='pat-fake', transport=transport), transport


def _params(**extra: Any) -> dict[str, Any]:
    return {'api-version': API, **extra}


# MARK: - Construction and auth


def test_constructor_requires_values_and_authenticates_with_the_pat() -> None:
    with pytest.raises(ValueError, match='organization is required'):
        AzureDevOpsToolSet(organization='', pat='p')
    with pytest.raises(ValueError, match='pat is required'):
        AzureDevOpsToolSet(organization='acme', pat='')
    ado, transport = _ado()
    transport.enqueue(json_response({'value': []}))
    ado.list_projects(include_metadata=False)
    request = transport.requests[0]
    token = base64.b64encode(b':pat-fake').decode()
    assert request.headers['Authorization'] == f'Basic {token}'
    assert request.url == f'{BASE}/_apis/projects'
    assert ado.client is ado.client


def test_pat_auth_validates_and_describes_without_the_secret() -> None:
    with pytest.raises(ValueError, match='pat must be a non-empty string'):
        _PATAuth('')
    description = _PATAuth('pat-fake').describe()
    assert description['scheme'] == 'pat'
    assert 'pat-fake' not in str(description)


# MARK: - Projects and repositories


def test_list_projects_parameters_and_summary() -> None:
    ado, transport = _ado()
    transport.enqueue(
        json_response(
            {
                'count': 2,
                'value': [
                    {
                        'id': 'p-guid',
                        'name': 'Alpha',
                        'description': None,
                        'state': 'wellFormed',
                        'visibility': 'private',
                        'lastUpdateTime': '2026-05-01',
                        'url': 'https://dev.azure.com/acme/_apis/projects/p-guid',
                    },
                    'junk',
                ],
            },
            headers={'x-ms-continuationtoken': 'next-page'},
        )
    )
    result = ado.list_projects(
        state='wellFormed', top=5, skip=2, continuation_token='tok', include_ids=True
    )
    assert transport.requests[0].params == _params(
        stateFilter='wellFormed', continuationToken='tok', **{'$top': 5, '$skip': 2}
    )
    assert result == {
        'projects': [
            {
                'project_ref': 'project_1',
                'name': 'Alpha',
                'description': '',
                'state': 'wellFormed',
                'visibility': 'private',
                'last_updated': '2026-05-01',
                'project_id': 'p-guid',
                'url': 'https://dev.azure.com/acme/_apis/projects/p-guid',
            }
        ],
        'count': 2,
        'continuation_token': 'next-page',
    }


def test_raw_passthrough_when_metadata_is_disabled_or_payload_is_not_an_object() -> None:
    ado, transport = _ado()
    raw = {'value': [{'name': 'Alpha'}]}
    for _ in range(6):
        transport.enqueue(json_response(raw))
    for _ in range(6):
        transport.enqueue(json_response(['a', 'list']))
    assert ado.list_projects(include_metadata=False) == raw
    assert ado.list_repositories('Alpha', include_metadata=False) == raw
    assert ado.list_pull_requests('Alpha', 'repo', include_metadata=False) == raw
    assert ado.list_branches('Alpha', 'repo', include_metadata=False) == raw
    assert ado.list_pipelines('Alpha', include_metadata=False) == raw
    assert ado.list_builds('Alpha', include_metadata=False) == raw
    assert transport.requests[1].url == f'{BASE}/Alpha/_apis/git/repositories'
    odd = ['a', 'list']
    assert ado.list_projects() == odd
    assert ado.list_repositories('Alpha') == odd
    assert ado.list_pull_requests('Alpha', 'repo') == odd
    assert ado.list_branches('Alpha', 'repo') == odd
    assert ado.list_pipelines('Alpha') == odd
    assert ado.list_builds('Alpha') == odd


def test_repository_summaries_hide_and_show_ids() -> None:
    ado, transport = _ado()
    repos = {
        'value': [
            {
                'id': 'r1',
                'name': 'api',
                'project': {'id': 'p1', 'name': 'Alpha'},
                'defaultBranch': 'refs/heads/main',
                'size': 7,
                'isDisabled': True,
                'webUrl': 'https://dev.azure.com/acme/Alpha/_git/api',
            },
            {'id': 'r2', 'name': 'bare', 'remoteUrl': 'https://remote.example.test/bare'},
        ]
    }
    transport.enqueue(json_response(repos))
    transport.enqueue(json_response(repos))
    plain = ado.list_repositories({'name': 'Alpha'})
    with_ids = ado.list_repositories({'id': 'p1'}, include_ids=True)
    assert plain['repositories'][0] == {
        'repo_ref': 'repo_1',
        'name': 'api',
        'project': 'Alpha',
        'default_branch': 'main',
        'size': 7,
        'is_disabled': True,
        'web_url': 'https://dev.azure.com/acme/Alpha/_git/api',
    }
    assert plain['repositories'][1]['web_url'] == 'https://remote.example.test/bare'
    assert plain['repositories'][1]['project'] == ''
    assert with_ids['repositories'][0]['repo_id'] == 'r1'
    assert with_ids['repositories'][0]['project_id'] == 'p1'
    assert with_ids['repositories'][1]['project_id'] is None
    assert transport.requests[1].url == f'{BASE}/p1/_apis/git/repositories'


def test_project_and_repository_inputs_are_validated() -> None:
    ado, transport = _ado()
    with pytest.raises(ValueError, match='project must be a non-empty string or project dict'):
        ado.get_project('')
    with pytest.raises(ValueError, match='project must be a non-empty string or project dict'):
        ado.get_project({'other': 'x'})
    with pytest.raises(ValueError, match='project must be a non-empty string or project dict'):
        ado.get_project(cast('Any', 7))
    with pytest.raises(ValueError, match='repository must be a non-empty string or repository'):
        ado.get_repository('Alpha', '')
    with pytest.raises(ValueError, match='repository must be a non-empty string or repository'):
        ado.get_repository('Alpha', {'other': 'x'})
    with pytest.raises(ValueError, match='repository must be a non-empty string or repository'):
        ado.get_repository('Alpha', cast('Any', 7))
    assert transport.requests == []


# MARK: - Pull requests


def test_pull_request_listing_status_and_summary() -> None:
    ado, transport = _ado()
    pr = {
        'pullRequestId': 12,
        'title': 'Fix it',
        'status': 'active',
        'isDraft': True,
        'createdBy': {'displayName': 'Alice', 'uniqueName': 'alice@example.test'},
        'sourceRefName': 'refs/heads/fix',
        'targetRefName': 'refs/heads/main',
        'mergeStatus': 'succeeded',
        'repository': {'id': 'r1', 'name': 'api'},
        'creationDate': '2026-05-01',
        'codeReviewId': 99,
    }
    transport.enqueue(json_response({'value': [pr, {'pullRequestId': 13, 'createdBy': 'x'}]}))
    transport.enqueue(json_response({'value': [pr]}))
    ado.list_pull_requests('Alpha', 'api', status='active', top=3, skip=1, include_ids=True)
    ado.list_pull_requests('Alpha', 'api')
    first, second = transport.requests
    assert first.url == f'{BASE}/Alpha/_apis/git/repositories/api/pullrequests'
    assert first.params == _params(**{'$top': 3, '$skip': 1, 'searchCriteria.status': 'active'})
    assert 'searchCriteria.status' not in second.params
    with pytest.raises(ValueError, match='invalid status'):
        ado.list_pull_requests('Alpha', 'api', status='bogus')


def test_pull_request_summary_shape() -> None:
    ado, transport = _ado()
    pr = {
        'pullRequestId': 12,
        'title': 'Fix it',
        'status': 'active',
        'createdBy': {'uniqueName': 'alice@example.test'},
        'sourceRefName': 'refs/heads/fix',
        'targetRefName': 'refs/heads/main',
        'repository': {'id': 'r1', 'name': 'api'},
        'codeReviewId': 99,
    }
    transport.enqueue(json_response({'value': [pr, {'pullRequestId': 13, 'repository': 'bad'}]}))
    result = ado.list_pull_requests('Alpha', 'api', include_ids=True)
    first, second = result['pull_requests']
    assert first['pr_ref'] == 'pr_1'
    assert first['author'] == 'alice@example.test'
    assert first['repository'] == 'api'
    assert first['repo_id'] == 'r1'
    assert first['code_review_id'] == 99
    assert first['is_draft'] is False
    assert second['repository'] == ''
    assert 'repo_id' not in second
    assert second['author'] == ''


def test_create_pull_request_payload() -> None:
    ado, transport = _ado()
    transport.enqueue(json_response({'pullRequestId': 1}))
    transport.enqueue(json_response({'pullRequestId': 2}))
    ado.create_pull_request(
        'Alpha',
        'api',
        source_ref='refs/heads/a',
        target_ref='refs/heads/main',
        title='T',
        description='D',
        reviewers=['r1', 'r2'],
    )
    ado.create_pull_request(
        'Alpha', 'api', source_ref='refs/heads/a', target_ref='refs/heads/main', title='T'
    )
    full, minimal = transport.requests
    assert full.url == f'{BASE}/Alpha/_apis/git/repositories/api/pullrequests'
    assert full.json_body == {
        'sourceRefName': 'refs/heads/a',
        'targetRefName': 'refs/heads/main',
        'title': 'T',
        'description': 'D',
        'reviewers': [{'id': 'r1'}, {'id': 'r2'}],
    }
    assert set(minimal.json_body) == {'sourceRefName', 'targetRefName', 'title'}
    with pytest.raises(ValueError, match='project, repository, and title are required'):
        ado.create_pull_request('Alpha', 'api', source_ref='a', target_ref='b', title='')


def test_complete_pull_request_accepts_explicit_ids_and_pr_dicts() -> None:
    ado, transport = _ado()
    for _ in range(3):
        transport.enqueue(json_response({'status': 'completed'}))
    ado.complete_pull_request(
        'Alpha',
        'api',
        5,
        last_merge_source_commit='abc',
        squash_merge=True,
        delete_source_branch=True,
    )
    pr_dict = {
        'pullRequestId': 6,
        'repository': {'name': 'api', 'project': {'name': 'Alpha'}},
        'lastMergeSourceCommit': {'commitId': 'derived'},
    }
    ado.complete_pull_request(cast('Any', pr_dict))
    ado.complete_pull_request(cast('Any', pr_dict), last_merge_source_commit='explicit')
    explicit, derived, overridden = transport.requests
    assert (explicit.method, explicit.url) == (
        'PATCH',
        f'{BASE}/Alpha/_apis/git/repositories/api/pullrequests/5',
    )
    assert explicit.json_body == {
        'status': 'completed',
        'lastMergeSourceCommit': {'commitId': 'abc'},
        'completionOptions': {'squashMerge': True, 'deleteSourceBranch': True},
    }
    assert derived.url.endswith('/Alpha/_apis/git/repositories/api/pullrequests/6')
    assert derived.json_body['lastMergeSourceCommit'] == {'commitId': 'derived'}
    assert overridden.json_body['lastMergeSourceCommit'] == {'commitId': 'explicit'}


def test_complete_pull_request_input_errors() -> None:
    ado, transport = _ado()
    with pytest.raises(ValueError, match='last_merge_source_commit is required'):
        ado.complete_pull_request('Alpha', 'api', 5)
    with pytest.raises(ValueError, match='pull_request_id must be an int'):
        ado.complete_pull_request('Alpha', 'api', cast('Any', '5'), last_merge_source_commit='x')
    with pytest.raises(ValueError, match=r'provide .* or a PR dict'):
        ado.complete_pull_request('Alpha', 'api', last_merge_source_commit='x')
    bad_dicts: list[dict[str, Any]] = [
        {'pullRequestId': 'six'},
        {'pullRequestId': 6, 'repository': 'bad'},
        {'pullRequestId': 6, 'repository': {'name': 'api'}},
        {'pullRequestId': 6, 'repository': {'project': {'name': 'Alpha'}}},
    ]
    for pr_dict in bad_dicts:
        with pytest.raises(ValueError, match='pull request dict must expose'):
            ado.complete_pull_request(cast('Any', pr_dict), last_merge_source_commit='x')
    assert transport.requests == []


def test_pull_request_dict_without_commit_object_has_no_derived_commit() -> None:
    ado, transport = _ado()
    pr_dict = {'id': 8, 'repository': {'name': 'api', 'project': {'name': 'Alpha'}}}
    with pytest.raises(ValueError, match='last_merge_source_commit is required'):
        ado.complete_pull_request(cast('Any', pr_dict))
    pr_dict['lastMergeSourceCommit'] = 'bad'  # type: ignore[assignment]
    with pytest.raises(ValueError, match='last_merge_source_commit is required'):
        ado.complete_pull_request(cast('Any', pr_dict))
    assert transport.requests == []


# MARK: - Branches, files, work items


def test_branch_listing_and_summary() -> None:
    ado, transport = _ado()
    body = {
        'value': [
            {
                'name': 'refs/heads/main',
                'objectId': 'abcdef1234567890',
                'creator': {'uniqueName': 'alice@example.test'},
            },
            {'name': 'plain', 'objectId': None, 'creator': {'id': 'guid'}},
            {'name': 'x', 'creator': {'unknown': 1}},
        ]
    }
    transport.enqueue(json_response(body))
    result = ado.list_branches('Alpha', 'api', continuation_token='tok', include_ids=True)
    request = transport.requests[0]
    assert request.url == f'{BASE}/Alpha/_apis/git/repositories/api/refs'
    assert request.params['continuationToken'] == 'tok'
    main, plain, odd = result['branches']
    assert main['name'] == 'main'
    assert main['short_sha'] == 'abcdef1'
    assert main['creator'] == 'alice@example.test'
    assert main['sha'] == 'abcdef1234567890'
    assert plain['name'] == 'plain'
    assert plain['short_sha'] == ''
    assert plain['creator'] == 'guid'
    assert odd['creator'] == ''


def test_get_file_and_work_item_requests() -> None:
    ado, transport = _ado()
    for _ in range(8):
        transport.enqueue(json_response({}))
    ado.get_file('Alpha', 'api', path='/README.md')
    ado.get_file('Alpha', 'api', path='/README.md', version='dev')
    ado.get_work_item(5)
    ado.get_work_item(5, expand='all')
    ado.wiql_query('Alpha', query='SELECT [System.Id] FROM WorkItems')
    plain_file, versioned, plain_item, expanded, wiql = transport.requests[:5]
    assert plain_file.url == f'{BASE}/Alpha/_apis/git/repositories/api/items'
    assert plain_file.params == _params(path='/README.md', includeContent='true')
    assert versioned.params['versionDescriptor.version'] == 'dev'
    assert plain_item.url == f'{BASE}/_apis/wit/workitems/5'
    assert plain_item.params == _params()
    assert expanded.params == _params(**{'$expand': 'all'})
    assert (wiql.method, wiql.url) == ('POST', f'{BASE}/Alpha/_apis/wit/wiql')
    assert wiql.json_body == {'query': 'SELECT [System.Id] FROM WorkItems'}
    with pytest.raises(ValueError, match='path must be a non-empty string'):
        ado.get_file('Alpha', 'api', path='')
    with pytest.raises(ValueError, match='project and query must be non-empty'):
        ado.wiql_query('Alpha', query='')


def test_work_item_mutations_use_json_patch() -> None:
    ado, transport = _ado()
    for _ in range(5):
        transport.enqueue(json_response({'id': 1}))
    ado.create_work_item('Alpha', type='Bug', title='Crash')
    ado.create_work_item(
        'Alpha',
        type='Task',
        title='Do it',
        description='Details',
        extra_fields={'System.Tags': 'a;b', 'Custom.Field': 3},
    )
    ado.update_work_item(5, {'System.State': 'Closed'})
    ado.delete_work_item(5)
    deleted = ado.delete_work_item(6, destroy=True)
    minimal, full, update, trash, destroy = transport.requests
    assert minimal.url == f'{BASE}/Alpha/_apis/wit/workitems/$Bug'
    assert minimal.headers['Content-Type'] == 'application/json-patch+json'
    assert json.loads(cast('bytes', minimal.data)) == [
        {'op': 'add', 'path': '/fields/System.Title', 'value': 'Crash'}
    ]
    assert json.loads(cast('bytes', full.data)) == [
        {'op': 'add', 'path': '/fields/System.Title', 'value': 'Do it'},
        {'op': 'add', 'path': '/fields/System.Description', 'value': 'Details'},
        {'op': 'add', 'path': '/fields/System.Tags', 'value': 'a;b'},
        {'op': 'add', 'path': '/fields/Custom.Field', 'value': 3},
    ]
    assert update.method == 'PATCH'
    assert json.loads(cast('bytes', update.data)) == [
        {'op': 'add', 'path': '/fields/System.State', 'value': 'Closed'}
    ]
    assert trash.method == 'DELETE'
    assert 'destroy' not in trash.params
    assert destroy.params['destroy'] == 'true'
    assert deleted == {'id': 6, 'deleted': True, 'destroyed': True}
    with pytest.raises(ValueError, match='project, type, and title are required'):
        ado.create_work_item('Alpha', type='', title='x')
    with pytest.raises(ValueError, match='project, type, and title are required'):
        ado.create_work_item('Alpha', type='Bug', title='')
    with pytest.raises(ValueError, match='fields must be a non-empty dict'):
        ado.update_work_item(5, {})


# MARK: - Pipelines and builds


def test_pipelines_summary_and_run_payload() -> None:
    ado, transport = _ado()
    transport.enqueue(
        json_response(
            {
                'value': [
                    {
                        'id': 4,
                        'name': 'CI',
                        'folder': '\\',
                        'revision': 3,
                        'url': 'https://dev.azure.com/acme/_apis/pipelines/4',
                        '_links': {
                            'web': {
                                'href': 'https://dev.azure.com/acme/Alpha/_build?definitionId=4'
                            }
                        },
                    },
                    {'id': 5, 'name': 'CD', '_links': 'bad'},
                ]
            }
        )
    )
    transport.enqueue(json_response({'id': 1}))
    transport.enqueue(json_response({'id': 2}))
    result = ado.list_pipelines('Alpha', continuation_token='tok', include_ids=True)
    ado.run_pipeline('Alpha', 4)
    ado.run_pipeline('Alpha', 4, branch='refs/heads/dev', variables={'env': 'prod'})
    listing, plain_run, full_run = transport.requests
    assert listing.url == f'{BASE}/Alpha/_apis/pipelines'
    assert listing.params['continuationToken'] == 'tok'
    ci, cd = result['pipelines']
    assert ci['web_url'] == 'https://dev.azure.com/acme/Alpha/_build?definitionId=4'
    assert ci['url'] == 'https://dev.azure.com/acme/_apis/pipelines/4'
    assert cd['web_url'] == ''
    assert plain_run.url == f'{BASE}/Alpha/_apis/pipelines/4/runs'
    assert plain_run.json_body == {}
    assert full_run.json_body == {
        'resources': {'repositories': {'self': {'refName': 'refs/heads/dev'}}},
        'variables': {'env': {'value': 'prod', 'isSecret': False}},
    }


def test_builds_parameters_and_summary() -> None:
    ado, transport = _ado()
    transport.enqueue(
        json_response(
            {
                'value': [
                    {
                        'id': 90,
                        'buildNumber': '2026.1',
                        'status': 'completed',
                        'result': 'succeeded',
                        'sourceBranch': 'refs/heads/main',
                        'sourceVersion': 'abcdef1234',
                        'definition': {'id': 4, 'name': 'CI'},
                        'requestedBy': {'displayName': 'Alice'},
                        'url': 'https://dev.azure.com/acme/_apis/build/builds/90',
                    },
                    {'id': 91, 'definition': 'bad', 'sourceBranch': None},
                ]
            }
        )
    )
    transport.enqueue(json_response({'value': []}))
    result = ado.list_builds(
        'Alpha', definitions=[4, 5], top=3, continuation_token='t', include_ids=True
    )
    ado.list_builds('Alpha')
    first, second = transport.requests
    assert first.url == f'{BASE}/Alpha/_apis/build/builds'
    assert first.params == _params(**{'$top': 3}, continuationToken='t', definitions='4,5')
    assert 'definitions' not in second.params
    built, odd = result['builds']
    assert built['source_branch'] == 'main'
    assert built['short_sha'] == 'abcdef1'
    assert built['definition'] == 'CI'
    assert built['definition_id'] == 4
    assert built['requested_by'] == 'Alice'
    assert built['url'] == 'https://dev.azure.com/acme/_apis/build/builds/90'
    assert odd['definition'] == ''
    assert 'definition_id' not in odd
    assert odd['source_branch'] == ''


def test_completion_flags_are_independent_and_all_statuses_are_accepted() -> None:
    ado, transport = _ado()
    transport.enqueue(json_response({'status': 'completed'}))
    transport.enqueue(json_response({'status': 'completed'}))
    ado.complete_pull_request(
        'Alpha',
        'api',
        5,
        last_merge_source_commit='abc',
        squash_merge=True,
        delete_source_branch=False,
    )
    ado.complete_pull_request(
        'Alpha',
        'api',
        5,
        last_merge_source_commit='abc',
        squash_merge=False,
        delete_source_branch=True,
    )
    squash_only, delete_only = transport.requests
    assert squash_only.json_body['completionOptions'] == {
        'squashMerge': True,
        'deleteSourceBranch': False,
    }
    assert delete_only.json_body['completionOptions'] == {
        'squashMerge': False,
        'deleteSourceBranch': True,
    }
    for status in ('abandoned', 'active', 'all', 'completed', 'notSet'):
        transport.enqueue(json_response({'value': []}))
        ado.list_pull_requests('Alpha', 'api', status=status)
        assert transport.requests[-1].params['searchCriteria.status'] == status
