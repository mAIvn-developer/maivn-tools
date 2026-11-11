# pyright: strict
"""Characterization tests for the Okta connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.okta import OktaToolSet
from maivn_tools.testing import MockTransport, json_response

ORG = 'https://dev-1.okta.test'
NEXT_LINK = (
    f'<{ORG}/api/v1/users?limit=2&after=cursor-9>; rel="next", <{ORG}/api/v1/users>; rel="self"'
)


def _okta(*responses: Any) -> tuple[OktaToolSet, MockTransport]:
    transport = MockTransport()
    for response in responses:
        transport.enqueue(response)
    return OktaToolSet(org_url=f'{ORG}/', api_token='ssws-fake', transport=transport), transport


def _ok(body: Any, **headers: str) -> Any:
    return json_response(body, headers=headers or None)


def test_constructor_auth_and_validation() -> None:
    okta, transport = _okta(_ok([]))
    okta.list_groups()
    request = transport.requests[0]
    assert request.url == f'{ORG}/api/v1/groups'
    assert request.headers['Authorization'] == 'SSWS ssws-fake'
    assert request.headers['Content-Type'] == 'application/json'
    assert okta.client.auth is not None
    with pytest.raises(ValueError, match='org_url and api_token are required'):
        OktaToolSet(org_url='', api_token='t')
    with pytest.raises(ValueError, match='org_url and api_token are required'):
        OktaToolSet(org_url='https://x', api_token='')


# MARK: - Users


def test_list_users_params_summaries_and_next_cursor() -> None:
    okta, transport = _okta(
        _ok(
            [
                {
                    'id': '00u1',
                    'status': 'ACTIVE',
                    'lastLogin': 'l',
                    'profile': {
                        'email': 'a@example.test',
                        'login': 'a@example.test',
                        'firstName': 'Ann',
                        'lastName': 'Lee',
                    },
                },
                'junk',
                {'id': '00u3', 'profile': {'login': 'only-login', 'lastName': 'Solo'}},
                {'id': '00u4', 'profile': 'bad'},
            ],
            Link=NEXT_LINK,
        )
    )
    result = okta.list_users(
        q='ann',
        filter='status eq "ACTIVE"',
        search='profile.firstName eq "Ann"',
        limit=2,
        after='c0',
        include_ids=True,
    )
    request = transport.requests[0]
    assert request.url == f'{ORG}/api/v1/users'
    assert request.params == {
        'limit': 2,
        'q': 'ann',
        'filter': 'status eq "ACTIVE"',
        'search': 'profile.firstName eq "Ann"',
        'after': 'c0',
    }
    assert result['next_after'] == 'cursor-9'
    first, second, third = result['users']
    assert first == {
        'user_ref': 'user_1',
        'email': 'a@example.test',
        'name': 'Ann Lee',
        'login': 'a@example.test',
        'status': 'ACTIVE',
        'last_login': 'l',
        'user_id': '00u1',
    }
    assert second['user_ref'] == 'user_2'
    assert second['email'] == 'only-login'
    assert second['name'] == 'Solo'
    assert third['name'] == ''


def test_list_users_wrapped_payload_and_missing_link() -> None:
    okta, transport = _okta(
        _ok({'users': [{'id': 'u1'}, 'junk'], 'total': 1}),
        _ok('oops'),
        _ok([], Link=f'<{ORG}/api/v1/users?after=x>; rel="prev"'),
        _ok([], Link=f'<{ORG}/api/v1/users?limit=5>; rel="next"'),
    )
    wrapped = okta.list_users()
    assert transport.requests[0].params == {'limit': 25}
    assert wrapped['total'] == 1
    assert wrapped['next_after'] is None
    assert 'user_id' not in wrapped['users'][0]
    assert okta.list_users() == {'users': [], 'next_after': None}
    assert okta.list_users()['next_after'] is None
    assert okta.list_users()['next_after'] is None


def test_list_users_limit_validation() -> None:
    okta, transport = _okta()
    for bad in (0, 201):
        with pytest.raises(ValueError, match='limit must be between 1 and 200'):
            okta.list_users(limit=bad)
    assert transport.requests == []


def test_user_requests() -> None:
    okta, transport = _okta(
        _ok({'id': 'u1'}),
        _ok({'id': 'u2'}),
        _ok({'id': 'u3'}),
        _ok({'id': 'u1'}),
        _ok({}),
        _ok({}),
        _ok({}),
    )
    okta.get_user('00u1')
    okta.create_user(
        profile={'login': 'a@example.test'},
        credentials={'password': {'value': 'pw'}},
        group_ids=['g1'],
        activate=False,
    )
    okta.create_user(profile={'login': 'b@example.test'})
    okta.update_user({'id': '00u1'}, profile={'firstName': 'A'}, credentials={'x': 1})
    assert okta.suspend_user('00u1') == {'status': 200, 'suspended': True}
    assert okta.unsuspend_user({'user_id': '00u1'}) == {'status': 200, 'unsuspended': True}
    assert okta.deactivate_user({'profile': {'login': 'a@example.test'}}) == {
        'status': 200,
        'deactivated': True,
    }
    get, create, create_bare, update, suspend, unsuspend, deactivate = transport.requests
    assert get.url == f'{ORG}/api/v1/users/00u1'
    assert (create.method, create.url, create.params) == (
        'POST',
        f'{ORG}/api/v1/users',
        {'activate': 'false'},
    )
    assert create.json_body == {
        'profile': {'login': 'a@example.test'},
        'credentials': {'password': {'value': 'pw'}},
        'groupIds': ['g1'],
    }
    assert create_bare.params == {'activate': 'true'}
    assert create_bare.json_body == {'profile': {'login': 'b@example.test'}}
    assert (update.method, update.url) == ('POST', f'{ORG}/api/v1/users/00u1')
    assert update.json_body == {'profile': {'firstName': 'A'}, 'credentials': {'x': 1}}
    assert suspend.url == f'{ORG}/api/v1/users/00u1/lifecycle/suspend'
    assert unsuspend.url == f'{ORG}/api/v1/users/00u1/lifecycle/unsuspend'
    assert deactivate.url == f'{ORG}/api/v1/users/a%40example.test/lifecycle/deactivate'


def test_user_validation() -> None:
    okta, transport = _okta()
    with pytest.raises(ValueError, match='user_id is required'):
        okta.get_user('')
    with pytest.raises(ValueError, match='profile is required'):
        okta.create_user(profile={})
    with pytest.raises(ValueError, match='at least one update field is required'):
        okta.update_user('00u1')
    assert transport.requests == []


_BAD_USER_IDS: list[Any] = [
    '',
    None,
    5,
    {},
    {'id': ''},
    {'profile': {}},
    {'profile': {'login': ''}},
    {'profile': 'x'},
]


@pytest.mark.parametrize('candidate', _BAD_USER_IDS)
def test_user_id_resolution_failures(candidate: Any) -> None:
    okta, transport = _okta()
    with pytest.raises(ValueError, match="expected a user id string or a user dict with 'id'"):
        okta.suspend_user(candidate)
    assert transport.requests == []


# MARK: - Groups and applications


def test_list_groups_summaries_and_cursor() -> None:
    okta, transport = _okta(
        _ok(
            [
                {
                    'id': '00g1',
                    'type': 'OKTA_GROUP',
                    'profile': {'name': 'Eng', 'description': 'd'},
                },
                'junk',
                {'id': '00g3', 'profile': 'bad'},
            ],
            Link=NEXT_LINK,
        ),
        _ok({'not': 'a list'}),
    )
    result = okta.list_groups(
        q='eng', filter='type eq "OKTA_GROUP"', limit=3, after='c0', include_ids=True
    )
    request = transport.requests[0]
    assert request.url == f'{ORG}/api/v1/groups'
    assert request.params == {
        'limit': 3,
        'q': 'eng',
        'filter': 'type eq "OKTA_GROUP"',
        'after': 'c0',
    }
    assert result['next_after'] == 'cursor-9'
    assert result['groups'][0] == {
        'group_ref': 'group_1',
        'name': 'Eng',
        'description': 'd',
        'type': 'OKTA_GROUP',
        'group_id': '00g1',
    }
    assert result['groups'][1]['group_ref'] == 'group_2'
    assert result['groups'][1]['name'] == ''
    assert okta.list_groups() == {'groups': [], 'next_after': None}
    assert transport.requests[1].params == {'limit': 25}
    for bad in (0, 201):
        with pytest.raises(ValueError, match='limit must be between 1 and 200'):
            okta.list_groups(limit=bad)


def test_list_applications_summaries_and_cursor() -> None:
    okta, transport = _okta(
        _ok(
            [
                {
                    'id': '0oa1',
                    'name': 'bookmark',
                    'label': 'Docs',
                    'status': 'ACTIVE',
                    'signOnMode': 'BOOKMARK',
                },
                'junk',
                {'id': '0oa3'},
            ],
            Link=NEXT_LINK,
        ),
        _ok(7),
    )
    result = okta.list_applications(q='docs', limit=3, after='c0', include_ids=True)
    request = transport.requests[0]
    assert request.url == f'{ORG}/api/v1/apps'
    assert request.params == {'limit': 3, 'q': 'docs', 'after': 'c0'}
    assert result['next_after'] == 'cursor-9'
    assert result['apps'][0] == {
        'app_ref': 'app_1',
        'name': 'bookmark',
        'label': 'Docs',
        'status': 'ACTIVE',
        'sign_on_mode': 'BOOKMARK',
        'app_id': '0oa1',
    }
    assert result['apps'][1]['app_ref'] == 'app_2'
    assert okta.list_applications() == {'apps': [], 'next_after': None}
    for bad in (0, 201):
        with pytest.raises(ValueError, match='limit must be between 1 and 200'):
            okta.list_applications(limit=bad)
