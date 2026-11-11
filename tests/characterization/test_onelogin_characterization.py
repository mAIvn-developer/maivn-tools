# pyright: strict
"""Characterization tests for the OneLogin connector."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.onelogin import OneLoginToolSet
from maivn_tools.testing import MockTransport, json_response

_BASE = 'https://acme.onelogin.com'


def _ol(*bodies: Any, headers: dict[str, str] | None = None) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body, headers=headers))
    return OneLoginToolSet(
        access_token='ol-secret', subdomain='acme', transport=transport
    ), transport


def _vals(*values: Any) -> list[Any]:
    return list(values)


def test_constructor_regions_and_headers() -> None:
    with pytest.raises(ValueError, match='access_token and subdomain are required'):
        OneLoginToolSet(access_token='', subdomain='acme')
    with pytest.raises(ValueError, match='access_token and subdomain are required'):
        OneLoginToolSet(access_token='t', subdomain='')
    with pytest.raises(ValueError, match='region must be us or eu'):
        OneLoginToolSet(access_token='t', subdomain='acme', region='ap')
    tool, transport = _ol({'data': []})
    tool.list_roles()
    assert transport.requests[0].url == f'{_BASE}/api/2/roles'
    assert transport.requests[0].headers['Authorization'] == 'Bearer ol-secret'
    assert tool.client is tool.client
    eu = MockTransport()
    eu.enqueue(json_response([]))
    OneLoginToolSet(access_token='t', subdomain='acme', region='eu', transport=eu).list_roles()
    assert eu.requests[0].url == 'https://acme.onelogin.eu/api/2/roles'


def test_list_users_params_headers_and_summary() -> None:
    user = {
        'id': 7,
        'email': 'ada@example.test',
        'username': 'ada',
        'firstname': 'Ada',
        'lastname': 'Lovelace',
        'status': 1,
        'last_login': 't',
        'locked_until': None,
    }
    tool, transport = _ol(
        [user, 'junk', {'id': 8}],
        headers={'After-Cursor': 'after', 'Before-Cursor': 'before', 'Total-Count': '42'},
    )
    result = tool.list_users(
        fields=['id', 'email'], email='ada@example.test', cursor='c', limit=5, include_ids=True
    )
    request = transport.requests[0]
    assert request.url == f'{_BASE}/api/2/users'
    assert request.params == {
        'limit': 5,
        'fields': 'id,email',
        'email': 'ada@example.test',
        'cursor': 'c',
    }
    assert result['after_cursor'] == 'after'
    assert result['before_cursor'] == 'before'
    assert result['total_count'] == '42'
    assert result['users'][0] == {
        'user_ref': 'user_1',
        'email': 'ada@example.test',
        'username': 'ada',
        'name': 'Ada Lovelace',
        'status': 1,
        'last_login': 't',
        'locked_until': None,
        'user_id': 7,
    }
    assert result['users'][1]['name'] == ''
    assert result['users'][1]['user_id'] == 8


def test_list_users_defaults_and_payload_shapes() -> None:
    tool, transport = _ol(
        {'data': [{'id': 1, 'firstname': 'Solo'}]},
        {'users': [{'id': 2, 'lastname': 'Only'}]},
        {'roles': 'oops', 'other': 1},
        'text',
    )
    first = tool.list_users()
    assert transport.requests[0].params == {'limit': 25}
    assert first['users'][0]['name'] == 'Solo'
    assert 'user_id' not in first['users'][0]
    assert not {'after_cursor', 'before_cursor', 'total_count'} & set(first)
    assert tool.list_users()['users'][0]['name'] == 'Only'
    assert tool.list_users() == {'users': []}
    assert tool.list_users() == {'users': []}


def test_list_users_limit_boundaries() -> None:
    tool, transport = _ol([], [])
    for bad in (0, 1001):
        with pytest.raises(ValueError, match='limit must be between 1 and 1000'):
            tool.list_users(limit=bad)
    assert transport.requests == []
    tool.list_users(limit=1)
    tool.list_users(limit=1000)
    assert [r.params['limit'] for r in transport.requests] == [1, 1000]


def test_roles_and_apps_summaries() -> None:
    tool, _ = _ol(
        {'data': [{'id': 3, 'name': 'Admin'}, 'junk', {}]},
        {'data': [{'id': 3, 'name': 'Admin'}]},
        {
            'apps': [
                {'id': 9, 'name': 'CRM', 'auth_method': 2, 'connector_id': 11, 'visible': 1},
                {},
            ]
        },
        {'apps': [{'id': 9}]},
    )
    roles = tool.list_roles(include_ids=True)
    assert roles == {
        'roles': [
            {'role_ref': 'role_1', 'name': 'Admin', 'role_id': 3},
            {'role_ref': 'role_2', 'name': '', 'role_id': 0},
        ]
    }
    assert 'role_id' not in tool.list_roles()['roles'][0]
    apps = tool.list_apps(include_ids=True)
    assert apps['apps'][0] == {
        'app_ref': 'app_1',
        'name': 'CRM',
        'auth_method': 2,
        'connector_id': 11,
        'visible': True,
        'app_id': 9,
    }
    assert apps['apps'][1] == {
        'app_ref': 'app_2',
        'name': '',
        'auth_method': '',
        'connector_id': 0,
        'visible': False,
        'app_id': 0,
    }
    assert apps['apps'][0]['visible'] is True
    assert 'app_id' not in tool.list_apps()['apps'][0]


def test_user_crud_requests() -> None:
    tool, transport = _ol(*[{'ok': True}] * 6)
    tool.get_user(7)
    tool.create_user(email='ada@example.test')
    tool.create_user(
        email='ada@example.test',
        username='ada',
        firstname='Ada',
        lastname='Lovelace',
        password='pw-1',
        password_confirmation='pw-1',
    )
    tool.update_user({'user_id': 7}, body={'firstname': 'A'})
    assert tool.delete_user({'id': 7}) == {'user_id': 7, 'deleted': True, 'status': 200}
    tool.lock_user(7)
    got = [(r.method, r.url.removeprefix(_BASE), r.json_body) for r in transport.requests]
    assert got == [
        ('GET', '/api/2/users/7', None),
        ('POST', '/api/2/users', {'email': 'ada@example.test'}),
        (
            'POST',
            '/api/2/users',
            {
                'email': 'ada@example.test',
                'username': 'ada',
                'firstname': 'Ada',
                'lastname': 'Lovelace',
                'password': 'pw-1',
                'password_confirmation': 'pw-1',
            },
        ),
        ('PUT', '/api/2/users/7', {'firstname': 'A'}),
        ('DELETE', '/api/2/users/7', None),
        ('PUT', '/api/1/users/7/lock_user', {'locked_until': 0}),
    ]


def test_lock_user_duration() -> None:
    tool, transport = _ol({})
    tool.lock_user({'user_id': 9}, locked_until=30)
    assert transport.requests[0].json_body == {'locked_until': 30}
    assert transport.requests[0].url == f'{_BASE}/api/1/users/9/lock_user'


def test_assign_role_posts_once_per_role() -> None:
    tool, transport = _ol({}, {}, {})
    result = tool.assign_role_to_user(user_id=7, role_ids=[1, 2])
    assert result == {'user_id': 7, 'assigned_role_ids': [1, 2]}
    assert [(r.method, r.url.removeprefix(_BASE), r.json_body) for r in transport.requests] == [
        ('POST', '/api/2/roles/1/users', [7]),
        ('POST', '/api/2/roles/2/users', [7]),
    ]


def test_list_events_params() -> None:
    tool, transport = _ol({}, {})
    tool.list_events()
    tool.list_events(from_timestamp=1700000000, event_type_id=5, page=2, per_page=10)
    assert transport.requests[0].url == f'{_BASE}/api/1/events'
    assert transport.requests[0].params == {'page': 1, 'per_page': 50}
    assert transport.requests[1].params == {
        'page': 2,
        'per_page': 10,
        'from_timestamp': 1700000000,
        'event_type_id': 5,
    }


def test_validation_and_user_id_resolution() -> None:
    tool, transport = _ol()
    with pytest.raises(ValueError, match='user_id is required'):
        tool.get_user(0)
    with pytest.raises(ValueError, match='email is required'):
        tool.create_user(email='')
    with pytest.raises(ValueError, match='body is required'):
        tool.update_user(7, body={})
    with pytest.raises(ValueError, match='role_ids is required'):
        tool.assign_role_to_user(user_id=7, role_ids=[])
    for bad in _vals(0, '7', None, {}, {'id': 0}, {'id': '7'}, 1.5, False):  # noqa: FBT003
        with pytest.raises(ValueError, match='expected a user id int'):
            tool.delete_user(bad)
        with pytest.raises(ValueError, match='expected a user id int'):
            tool.lock_user(bad)
    assert transport.requests == []


def test_user_dict_prefers_user_id_key() -> None:
    tool, transport = _ol({})
    tool.update_user({'id': 1, 'user_id': 2}, body={'x': 1})
    assert transport.requests[0].url.endswith('/api/2/users/2')
