# pyright: strict, reportPrivateUsage=false
"""Characterization of the Linear tools: auth styles, GraphQL envelope, issue ids, summaries."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.linear import LinearToolSet
from maivn_tools.connectors.linear.connector import _LinearApiKeyAuth
from maivn_tools.testing import MockTransport, json_response

ENDPOINT = 'https://api.linear.app/graphql'


def _linear(*, use_bearer: bool = False) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return LinearToolSet(
        api_key='lin_api_fake', use_bearer=use_bearer, transport=transport
    ), transport


def _data(**data: Any) -> Any:
    return json_response({'data': data})


# MARK: - Auth and envelope


def test_api_key_auth_has_no_bearer_prefix() -> None:
    with pytest.raises(ValueError, match='api_key must be a non-empty string'):
        _LinearApiKeyAuth('')
    auth = _LinearApiKeyAuth('lin_api_fake')
    assert auth.apply({'headers': {'X': '1'}})['headers'] == {
        'X': '1',
        'Authorization': 'lin_api_fake',
    }
    assert auth.apply({})['headers']['Authorization'] == 'lin_api_fake'
    assert auth.describe()['header'] == 'Authorization'
    assert 'lin_api_fake' not in str(auth.describe())


def test_constructor_variants() -> None:
    with pytest.raises(ValueError, match='api_key is required'):
        LinearToolSet(api_key='')
    plain, plain_transport = _linear()
    bearer, bearer_transport = _linear(use_bearer=True)
    plain_transport.enqueue(_data(viewer={'id': '1'}))
    bearer_transport.enqueue(_data(viewer={'id': '1'}))
    assert plain.viewer() == {'viewer': {'id': '1'}}
    bearer.viewer()
    assert plain_transport.requests[0].url == ENDPOINT
    assert plain_transport.requests[0].headers['Authorization'] == 'lin_api_fake'
    assert bearer_transport.requests[0].headers['Authorization'] == 'Bearer lin_api_fake'
    custom_transport = MockTransport()
    custom_transport.enqueue(_data())
    custom = LinearToolSet(
        api_key='k', base_url='https://linear.example.test/graphql', transport=custom_transport
    )
    custom.viewer()
    assert custom_transport.requests[0].url == 'https://linear.example.test/graphql'
    assert plain.client is plain.client


def test_graphql_errors_become_value_errors_and_missing_data_is_empty() -> None:
    linear, transport = _linear()
    transport.enqueue(json_response({'errors': [{'message': 'Not found'}]}))
    transport.enqueue(json_response({}))
    with pytest.raises(ValueError, match=r'Linear GraphQL error: .*Not found'):
        linear.viewer()
    assert linear.viewer() == {}


# MARK: - Listings


def test_simple_listings_send_paging_variables() -> None:
    linear, transport = _linear()
    for _ in range(5):
        transport.enqueue(_data())
    linear.list_teams(first=10, after='cursor')
    linear.list_teams()
    linear.list_users(first=5)
    linear.list_projects(after='p')
    linear.list_cycles(first=3, after='c')
    variables = [r.json_body['variables'] for r in transport.requests]
    assert variables == [
        {'first': 10, 'after': 'cursor'},
        {'first': 25, 'after': None},
        {'first': 5, 'after': None},
        {'first': 25, 'after': 'p'},
        {'first': 3, 'after': 'c'},
    ]
    assert 'query' in transport.requests[0].json_body
    for bad in (0, 251):
        with pytest.raises(ValueError, match='first must be between 1 and 250'):
            linear.list_teams(first=bad)
        with pytest.raises(ValueError, match='first must be between 1 and 250'):
            linear.list_issues(first=bad)


def test_issue_listing_variables_and_summaries() -> None:
    linear, transport = _linear()
    body = {
        'issues': {
            'nodes': [
                {
                    'id': 'uuid-1',
                    'identifier': 'ENG-1',
                    'title': 'Crash',
                    'state': {'name': 'In Progress'},
                    'priority': 2,
                    'assignee': {'name': 'Ann'},
                    'team': {'key': 'ENG'},
                    'updatedAt': 't',
                    'url': 'https://linear.app/x/issue/ENG-1',
                },
                'junk',
                {'identifier': 'ENG-3', 'state': 'bad', 'assignee': None, 'team': ['bad']},
            ],
            'pageInfo': {'hasNextPage': True, 'endCursor': 'c'},
        }
    }
    transport.enqueue(_data(**body))
    transport.enqueue(_data(**body))
    transport.enqueue(_data(issues=None))
    result = linear.list_issues(
        first=10,
        after='c0',
        filter={'team': {'key': {'eq': 'ENG'}}},
        order_by='updatedAt',
        include_ids=True,
    )
    raw = linear.list_issues(include_metadata=False)
    empty = linear.list_issues()
    first = transport.requests[0].json_body['variables']
    assert first == {
        'first': 10,
        'after': 'c0',
        'filter': {'team': {'key': {'eq': 'ENG'}}},
        'orderBy': 'updatedAt',
    }
    assert transport.requests[1].json_body['variables'] == {'first': 25, 'after': None}
    assert result['issues'][0] == {
        'issue_ref': 'issue_1',
        'identifier': 'ENG-1',
        'title': 'Crash',
        'status': 'In Progress',
        'priority': 2,
        'assignee': 'Ann',
        'team': 'ENG',
        'updated_at': 't',
        'url': 'https://linear.app/x/issue/ENG-1',
        'issue_id': 'uuid-1',
    }
    assert result['issues'][1]['issue_ref'] == 'issue_3'
    assert result['issues'][1]['status'] == ''
    assert result['issues'][1]['assignee'] == ''
    assert result['issues'][1]['team'] == ''
    assert result['pageInfo'] == {'hasNextPage': True, 'endCursor': 'c'}
    assert raw == body
    assert empty == {'issues': [], 'pageInfo': {}}
    with pytest.raises(ValueError, match="order_by must be 'createdAt' or 'updatedAt'"):
        linear.list_issues(order_by='priority')


# MARK: - Issue ids and mutations


def test_issue_id_shapes() -> None:
    linear, transport = _linear()
    for _ in range(7):
        transport.enqueue(_data())
    linear.get_issue('ENG-1')
    linear.get_issue({'identifier': 'ENG-2', 'issue_id': 'x', 'id': 'y'})
    linear.get_issue({'issue_id': 'ENG-3', 'id': 'y'})
    linear.get_issue({'id': 'ENG-4'})
    linear.get_issue({'identifier': '', 'id': 'ENG-5'})
    linear.get_issue([{}, {'identifier': 'ENG-6'}])
    linear.get_issue(('ENG-7',))
    assert [r.json_body['variables']['id'] for r in transport.requests] == [
        'ENG-1',
        'ENG-2',
        'ENG-3',
        'ENG-4',
        'ENG-5',
        'ENG-6',
        'ENG-7',
    ]


_BAD_ISSUES: list[Any] = ['', {}, {'id': ''}, [], [{}, ''], 5, None]


@pytest.mark.parametrize('candidate', _BAD_ISSUES)
def test_issue_id_failures(candidate: Any) -> None:
    linear, transport = _linear()
    with pytest.raises(ValueError, match=r'issue_id must be a non-empty string|could not extract'):
        linear.get_issue(candidate)
    assert transport.requests == []


def test_issue_mutations() -> None:
    linear, transport = _linear()
    for _ in range(6):
        transport.enqueue(_data())
    linear.create_issue(team_id='t1', title='New')
    linear.create_issue(
        team_id='t1',
        title='New',
        description='D',
        assignee_id='u1',
        priority=1,
        label_ids=['l1'],
        state_id='s1',
        project_id='p1',
    )
    linear.update_issue({'identifier': 'ENG-1'}, {'title': 'Renamed'})
    linear.archive_issue('ENG-1')
    linear.list_comments({'id': 'ENG-1'})
    linear.create_comment(issue_id='ENG-1', body='Looks good')
    minimal, full, update, archive, comments, comment = transport.requests
    assert minimal.json_body['variables'] == {'input': {'teamId': 't1', 'title': 'New'}}
    assert full.json_body['variables']['input'] == {
        'teamId': 't1',
        'title': 'New',
        'description': 'D',
        'assigneeId': 'u1',
        'priority': 1,
        'labelIds': ['l1'],
        'stateId': 's1',
        'projectId': 'p1',
    }
    assert update.json_body['variables'] == {'id': 'ENG-1', 'input': {'title': 'Renamed'}}
    assert archive.json_body['variables'] == {'id': 'ENG-1'}
    assert comments.json_body['variables'] == {'issueId': 'ENG-1'}
    assert comment.json_body['variables'] == {'input': {'issueId': 'ENG-1', 'body': 'Looks good'}}
    with pytest.raises(ValueError, match='team_id and title must be non-empty'):
        linear.create_issue(team_id='', title='x')
    with pytest.raises(ValueError, match='team_id and title must be non-empty'):
        linear.create_issue(team_id='t', title='')
    with pytest.raises(ValueError, match='fields must be a non-empty dict'):
        linear.update_issue('ENG-1', {})
    with pytest.raises(ValueError, match='body must be a non-empty string'):
        linear.create_comment(issue_id='ENG-1', body='')


def test_raw_graphql_passthrough() -> None:
    linear, transport = _linear()
    transport.enqueue(_data(ok=True))
    transport.enqueue(_data(ok=True))
    assert linear.graphql('query { viewer { id } }') == {'ok': True}
    linear.graphql('query Q($id: String!) { issue(id: $id) { id } }', variables={'id': 'ENG-1'})
    plain, with_vars = transport.requests
    assert plain.json_body == {'query': 'query { viewer { id } }'}
    assert with_vars.json_body['variables'] == {'id': 'ENG-1'}
    with pytest.raises(ValueError, match='query must be a non-empty string'):
        linear.graphql('')
