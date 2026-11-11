# pyright: strict
"""Characterization tests for the Auth0 connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.auth0 import Auth0ToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://tenant.us.auth0.com/api/v2'


def _auth0(*bodies: Any) -> tuple[Auth0ToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return (
        Auth0ToolSet(domain='tenant.us.auth0.com/', access_token='mgmt-fake', transport=transport),
        transport,
    )


def test_constructor_auth_and_validation() -> None:
    auth0, transport = _auth0({'logs': []})
    auth0.list_logs()
    request = transport.requests[0]
    assert request.url == f'{BASE}/logs'
    assert request.headers['Authorization'] == 'Bearer mgmt-fake'
    assert request.headers['Content-Type'] == 'application/json'
    assert auth0.client.auth is not None
    with pytest.raises(ValueError, match='domain and access_token are required'):
        Auth0ToolSet(domain='', access_token='t')
    with pytest.raises(ValueError, match='domain and access_token are required'):
        Auth0ToolSet(domain='d', access_token='')


# MARK: - Users


def test_list_users_params_and_wrapper_fields() -> None:
    auth0, transport = _auth0(
        {
            'users': [
                {
                    'user_id': 'auth0|1',
                    'email': 'a@example.test',
                    'nickname': 'ann',
                    'blocked': 1,
                    'email_verified': True,
                    'last_login': 'l',
                    'logins_count': 4,
                },
                'junk',
            ],
            'total': 1,
            'start': 0,
        }
    )
    result = auth0.list_users(
        q='email:"a@example.test"',
        page=2,
        per_page=10,
        include_totals=True,
        sort='last_login:-1',
        include_ids=True,
    )
    request = transport.requests[0]
    assert request.url == f'{BASE}/users'
    assert request.params == {
        'page': 2,
        'per_page': 10,
        'include_totals': 'true',
        'q': 'email:"a@example.test"',
        'search_engine': 'v3',
        'sort': 'last_login:-1',
    }
    assert result == {
        'users': [
            {
                'user_ref': 'user_1',
                'email': 'a@example.test',
                'name': 'ann',
                'blocked': True,
                'email_verified': True,
                'last_login': 'l',
                'logins_count': 4,
                'user_id': 'auth0|1',
            }
        ],
        'total': 1,
        'start': 0,
    }


def test_list_users_accepts_bare_lists_and_ignores_other_payloads() -> None:
    auth0, transport = _auth0([{'user_id': 'u1'}, 5, {'user_id': 'u2'}], 'not-a-container')
    result = auth0.list_users()
    assert transport.requests[0].params == {'page': 0, 'per_page': 25, 'include_totals': 'false'}
    assert [u['user_ref'] for u in result['users']] == ['user_1', 'user_2']
    assert all('user_id' not in u for u in result['users'])
    assert auth0.list_users() == {'users': []}


def test_list_users_validation() -> None:
    auth0, transport = _auth0()
    for bad in (0, 101):
        with pytest.raises(ValueError, match='per_page must be between 1 and 100'):
            auth0.list_users(per_page=bad)
    assert transport.requests == []


def test_user_crud_requests_quote_ids() -> None:
    auth0, transport = _auth0({'user_id': 'auth0|1'}, {'user_id': 'u'}, {'user_id': 'auth0|1'}, {})
    auth0.get_user('auth0|1/../x')
    auth0.create_user(
        connection='Username-Password-Authentication',
        email='a@example.test',
        username='ann',
        password='pw',
        user_metadata={'n': 1},
        app_metadata={'r': 'x'},
        email_verified=True,
    )
    auth0.update_user({'user_id': 'auth0|1'}, blocked=False, email='b@example.test')
    assert auth0.delete_user({'id': 'auth0|1'}) == {
        'user_id': 'auth0|1',
        'deleted': True,
        'status': 200,
    }
    get, create, update, delete = transport.requests
    assert get.url == f'{BASE}/users/auth0%7C1%2F..%2Fx'
    assert (create.method, create.url) == ('POST', f'{BASE}/users')
    assert create.json_body == {
        'connection': 'Username-Password-Authentication',
        'email_verified': True,
        'email': 'a@example.test',
        'username': 'ann',
        'password': 'pw',
        'user_metadata': {'n': 1},
        'app_metadata': {'r': 'x'},
    }
    assert (update.method, update.url) == ('PATCH', f'{BASE}/users/auth0%7C1')
    assert update.json_body == {'blocked': False, 'email': 'b@example.test'}
    assert (delete.method, delete.url) == ('DELETE', f'{BASE}/users/auth0%7C1')


def test_user_validation() -> None:
    auth0, transport = _auth0()
    with pytest.raises(ValueError, match='user_id is required'):
        auth0.get_user('')
    with pytest.raises(ValueError, match='connection is required'):
        auth0.create_user(connection='', email='a@example.test')
    with pytest.raises(ValueError, match='email or username is required'):
        auth0.create_user(connection='c')
    with pytest.raises(ValueError, match='at least one update field is required'):
        auth0.update_user('u1')
    assert transport.requests == []


_BAD_USER_IDS: list[tuple[Any, ...]] = [
    ('',),
    (5,),
    (None,),
    ({},),
    ({'user_id': ''},),
    ({'id': 5},),
]


@pytest.mark.parametrize('args', _BAD_USER_IDS)
def test_user_id_resolution_failures(args: tuple[Any, ...]) -> None:
    auth0, transport = _auth0()
    with pytest.raises(ValueError, match="expected a user_id string or a user dict with 'user_id'"):
        auth0.delete_user(*args)
    assert transport.requests == []


# MARK: - Roles, connections, clients, organizations


def test_list_roles_shapes_and_ids() -> None:
    auth0, transport = _auth0(
        [{'id': 'rol_1', 'name': 'admin', 'description': 'Admins'}, 'junk'],
        {'roles': [{'id': 'rol_2', 'name': 'dev'}], 'total': 1},
        7,
    )
    listed = auth0.list_roles(page=1, per_page=5, include_totals=True, include_ids=True)
    assert transport.requests[0].url == f'{BASE}/roles'
    assert transport.requests[0].params == {'page': 1, 'per_page': 5, 'include_totals': 'true'}
    assert listed == {
        'roles': [
            {'role_ref': 'role_1', 'name': 'admin', 'description': 'Admins', 'role_id': 'rol_1'}
        ]
    }
    wrapped = auth0.list_roles()
    assert wrapped == {
        'roles': [{'role_ref': 'role_1', 'name': 'dev', 'description': ''}],
        'total': 1,
    }
    assert auth0.list_roles() == {'roles': []}
    for bad in (0, 101):
        with pytest.raises(ValueError, match='per_page must be between 1 and 100'):
            auth0.list_roles(per_page=bad)


def test_list_connections_shapes_and_filter() -> None:
    auth0, transport = _auth0(
        [{'id': 'con_1', 'name': 'db', 'strategy': 'auth0', 'is_domain_connection': 1}, 4],
        {'connections': [{'id': 'con_2', 'name': 'sso'}], 'total': 1},
        'oops',
    )
    listed = auth0.list_connections(strategy='auth0', page=2, per_page=3, include_ids=True)
    assert transport.requests[0].url == f'{BASE}/connections'
    assert transport.requests[0].params == {
        'page': 2,
        'per_page': 3,
        'include_totals': 'false',
        'strategy': 'auth0',
    }
    assert listed['connections'] == [
        {
            'connection_ref': 'connection_1',
            'name': 'db',
            'strategy': 'auth0',
            'is_domain_connection': True,
            'connection_id': 'con_1',
        }
    ]
    wrapped = auth0.list_connections()
    assert 'strategy' not in transport.requests[1].params
    assert wrapped['total'] == 1
    assert wrapped['connections'][0]['is_domain_connection'] is False
    assert auth0.list_connections() == {'connections': []}
    for bad in (0, 101):
        with pytest.raises(ValueError, match='per_page must be between 1 and 100'):
            auth0.list_connections(per_page=bad)


def test_list_clients_shapes_and_ids() -> None:
    auth0, transport = _auth0(
        [{'client_id': 'cid', 'name': 'Web', 'app_type': 'spa', 'is_first_party': 1}, 'junk'],
        {'clients': [{'name': 'M2M'}], 'total': 1},
        None,
    )
    listed = auth0.list_clients(include_ids=True)
    assert transport.requests[0].url == f'{BASE}/clients'
    assert listed == {
        'apps': [
            {
                'app_ref': 'app_1',
                'name': 'Web',
                'app_type': 'spa',
                'is_first_party': True,
                'client_id': 'cid',
            }
        ]
    }
    wrapped = auth0.list_clients()
    assert wrapped['apps'] == [
        {'app_ref': 'app_1', 'name': 'M2M', 'app_type': '', 'is_first_party': False}
    ]
    assert wrapped['total'] == 1
    assert auth0.list_clients() == {'apps': []}
    for bad in (0, 101):
        with pytest.raises(ValueError, match='per_page must be between 1 and 100'):
            auth0.list_clients(per_page=bad)


def test_list_organizations_shapes_and_ids() -> None:
    auth0, transport = _auth0(
        [{'id': 'org_1', 'name': 'acme', 'display_name': 'Acme'}, 'junk'],
        {'organizations': [{'name': 'beta'}], 'total': 1},
        3.5,
    )
    listed = auth0.list_organizations(include_ids=True)
    assert transport.requests[0].url == f'{BASE}/organizations'
    assert listed == {
        'organizations': [
            {'org_ref': 'org_1', 'name': 'acme', 'display_name': 'Acme', 'org_id': 'org_1'}
        ]
    }
    wrapped = auth0.list_organizations()
    assert wrapped['organizations'] == [{'org_ref': 'org_1', 'name': 'beta', 'display_name': ''}]
    assert wrapped['total'] == 1
    assert auth0.list_organizations() == {'organizations': []}
    for bad in (0, 101):
        with pytest.raises(ValueError, match='per_page must be between 1 and 100'):
            auth0.list_organizations(per_page=bad)


def test_list_logs_query() -> None:
    auth0, transport = _auth0([], [])
    auth0.list_logs(q='type:f', page=1, per_page=5)
    auth0.list_logs()
    assert transport.requests[0].params == {'page': 1, 'per_page': 5, 'q': 'type:f'}
    assert transport.requests[1].params == {'page': 0, 'per_page': 50}
