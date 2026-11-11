# pyright: strict
"""Characterization of the JumpCloud tools: result coercion, id resolution, summaries."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, cast

import pytest

from maivn_tools.connectors.jumpcloud import JumpCloudToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://console.jumpcloud.com'


def _jc() -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return JumpCloudToolSet(api_key='jc-key-fake', transport=transport), transport


# MARK: - Construction


def test_constructor_header_and_base_url() -> None:
    with pytest.raises(ValueError, match='api_key is required'):
        JumpCloudToolSet(api_key='')
    jc, transport = _jc()
    transport.enqueue(json_response([]))
    jc.list_systems()
    assert transport.requests[0].headers['x-api-key'] == 'jc-key-fake'
    assert transport.requests[0].url == f'{BASE}/api/systems'
    custom_transport = MockTransport()
    custom_transport.enqueue(json_response([]))
    JumpCloudToolSet(
        api_key='k', base_url='https://jc.example.test/', transport=custom_transport
    ).list_systems()
    assert custom_transport.requests[0].url == 'https://jc.example.test/api/systems'
    assert jc.client is jc.client


# MARK: - Result coercion


@pytest.mark.parametrize('key', ['results', 'data', 'users', 'groups', 'systems'])
def test_wrapped_result_lists_are_unwrapped(key: str) -> None:
    jc, transport = _jc()
    transport.enqueue(json_response({key: [{'_id': 'u1', 'email': 'a@example.test'}, 'junk']}))
    users = jc.list_users(include_ids=True)['users']
    assert [(u['user_ref'], u['email'], u['user_id']) for u in users] == [
        ('user_1', 'a@example.test', 'u1')
    ]


def test_unrecognised_payloads_yield_no_rows() -> None:
    jc, transport = _jc()
    transport.enqueue(json_response({'results': 'not-a-list', 'other': [{'_id': 'x'}]}))
    transport.enqueue(json_response('text'))
    transport.enqueue(json_response([{'_id': 'u1'}, 'junk', 7]))
    assert jc.list_users() == {'users': []}
    assert jc.list_users() == {'users': []}
    assert [u['user_ref'] for u in jc.list_users()['users']] == ['user_1']


# MARK: - Users


def test_user_listing_parameters_summary_and_total_count() -> None:
    jc, transport = _jc()
    transport.enqueue(
        json_response(
            {
                'results': [
                    {
                        '_id': 'u1',
                        'email': 'ann@example.test',
                        'username': 'ann',
                        'firstname': 'Ann',
                        'lastname': 'Lee',
                        'suspended': True,
                        'activated': True,
                        'lastLogin': 't',
                    },
                    {'id': 'u2', 'firstname': '', 'lastname': 'Solo'},
                    {},
                ],
                'totalCount': 3,
            }
        )
    )
    transport.enqueue(json_response([]))
    result = jc.list_users(
        skip=5, limit=10, filter='email:$eq:ann@example.test', search='ann', include_ids=True
    )
    plain = jc.list_users()
    first, second = transport.requests
    assert first.url == f'{BASE}/api/systemusers'
    assert first.params == {
        'skip': 5,
        'limit': 10,
        'filter': 'email:$eq:ann@example.test',
        'search': 'ann',
    }
    assert second.params == {'skip': 0, 'limit': 25}
    ann, solo, empty = result['users']
    assert ann == {
        'user_ref': 'user_1',
        'email': 'ann@example.test',
        'username': 'ann',
        'name': 'Ann Lee',
        'suspended': True,
        'activated': True,
        'last_login': 't',
        'user_id': 'u1',
    }
    assert solo['name'] == 'Solo'
    assert solo['user_id'] == 'u2'
    assert empty['user_id'] == ''
    assert result['totalCount'] == 3
    assert plain == {'users': []}
    for bad in (0, 101):
        with pytest.raises(ValueError, match='limit must be between 1 and 100'):
            jc.list_users(limit=bad)


def test_user_mutations_and_id_shapes() -> None:
    jc, transport = _jc()
    for _ in range(8):
        transport.enqueue(json_response({'_id': 'u1'}))
    jc.get_user('u1')
    jc.create_user(username='ann', email='ann@example.test')
    jc.create_user(
        username='bob',
        email='bob@example.test',
        firstname='Bob',
        lastname='Ray',
        password='pw-fake',
    )
    jc.update_user('u1', suspended=True)
    jc.update_user(
        {'user_id': 'u2', '_id': 'ignored'},
        firstname='A',
        lastname='B',
        attributes=[{'name': 'k', 'value': 'v'}],
    )
    jc.update_user({'_id': 'u3'}, suspended=False)
    jc.update_user({'id': 'u4'}, suspended=False)
    deleted = jc.delete_user({'_id': 'u5'})
    got, created, full, suspend, update_full, by_underscore, by_id, delete = transport.requests
    assert got.url == f'{BASE}/api/systemusers/u1'
    assert created.json_body == {'username': 'ann', 'email': 'ann@example.test'}
    assert full.json_body == {
        'username': 'bob',
        'email': 'bob@example.test',
        'firstname': 'Bob',
        'lastname': 'Ray',
        'password': 'pw-fake',
    }
    assert (suspend.method, suspend.url, suspend.json_body) == (
        'PUT',
        f'{BASE}/api/systemusers/u1',
        {'suspended': True},
    )
    assert update_full.url.endswith('/systemusers/u2')
    assert update_full.json_body == {
        'firstname': 'A',
        'lastname': 'B',
        'attributes': [{'name': 'k', 'value': 'v'}],
    }
    assert by_underscore.url.endswith('/systemusers/u3')
    assert by_id.url.endswith('/systemusers/u4')
    assert by_id.json_body == {'suspended': False}
    assert (delete.method, delete.url) == ('DELETE', f'{BASE}/api/systemusers/u5')
    assert deleted == {'user_id': 'u5', 'deleted': True, 'status': 200}
    with pytest.raises(ValueError, match='user_id is required'):
        jc.get_user('')
    with pytest.raises(ValueError, match='username and email are required'):
        jc.create_user(username='', email='a@example.test')
    with pytest.raises(ValueError, match='at least one update field is required'):
        jc.update_user('u1')
    bad_ids: list[Any] = ['', {}, {'_id': ''}, 5, None, []]
    for bad in bad_ids:
        with pytest.raises(ValueError, match="expected a user id string or a user dict with '_id'"):
            jc.delete_user(bad)


# MARK: - Groups, systems, applications


def test_group_listing_and_membership() -> None:
    jc, transport = _jc()
    transport.enqueue(
        json_response([{'id': 'g1', 'name': 'Eng', 'type': 'user_group'}, 'junk', {'_id': 'g3'}])
    )
    transport.enqueue(json_response([{'_id': 'g2'}]))
    transport.enqueue(json_response({}, status=204))
    transport.enqueue(json_response({}, status=204))
    result = jc.list_user_groups(skip=2, limit=5, filter='name:$eq:Eng', include_ids=True)
    plain = jc.list_user_groups()
    jc.manage_user_group_member(group_id='g1', user_id={'_id': 'u1'}, op='add')
    jc.manage_user_group_member(group_id='g1', user_id='u2', op='remove')
    first, second, add, remove = transport.requests
    assert first.url == f'{BASE}/api/v2/usergroups'
    assert first.params == {'skip': 2, 'limit': 5, 'filter': 'name:$eq:Eng'}
    assert second.params == {'skip': 0, 'limit': 25}
    assert result['groups'][0] == {
        'group_ref': 'group_1',
        'name': 'Eng',
        'description': '',
        'type': 'user_group',
        'group_id': 'g1',
    }
    assert result['groups'][1]['group_id'] == 'g3'
    assert plain['groups'][0].get('group_id') is None
    assert add.url == f'{BASE}/api/v2/usergroups/g1/members'
    assert add.json_body == {'op': 'add', 'type': 'user', 'id': 'u1'}
    assert remove.json_body == {'op': 'remove', 'type': 'user', 'id': 'u2'}
    for bad in (0, 101):
        with pytest.raises(ValueError, match='limit must be between 1 and 100'):
            jc.list_user_groups(limit=bad)
    with pytest.raises(ValueError, match='group_id is required'):
        jc.manage_user_group_member(group_id='', user_id='u1', op='add')
    with pytest.raises(ValueError, match='op must be add or remove'):
        jc.manage_user_group_member(group_id='g1', user_id='u1', op='toggle')


_PAGED: list[tuple[str, str, str, str, str, str]] = [
    ('list_systems', '/api/systems', 'systems', 'system', 'system_id', '_id'),
    ('list_applications', '/api/applications', 'apps', 'app', 'app_id', 'id'),
]


@pytest.mark.parametrize(('tool', 'path', 'key', 'ref', 'id_key', 'id_field'), _PAGED)
def test_system_and_application_listings(  # noqa: PLR0913
    tool: str, path: str, key: str, ref: str, id_key: str, id_field: str
) -> None:
    jc, transport = _jc()
    other_field = 'id' if id_field == '_id' else '_id'
    transport.enqueue(
        json_response(
            [
                {id_field: 'x1', 'hostname': 'web-1', 'displayLabel': 'Label', 'active': True},
                {other_field: 'x2', 'displayLabel': 'Fallback'},
            ]
        )
    )
    transport.enqueue(json_response([{id_field: 'x1'}]))
    call = cast('Callable[..., Any]', getattr(jc, tool))
    with_ids = call(skip=3, limit=7, include_ids=True)
    plain = call()
    assert transport.requests[0].url == f'{BASE}{path}'
    assert transport.requests[0].params == {'skip': 3, 'limit': 7}
    assert transport.requests[1].params == {'skip': 0, 'limit': 25}
    assert with_ids[key][0][id_key] == 'x1'
    assert with_ids[key][1][id_key] == 'x2'
    assert with_ids[key][1][f'{ref}_ref'] == f'{ref}_2'
    assert id_key not in plain[key][0]
    for bad in (0, 101):
        with pytest.raises(ValueError, match='limit must be between 1 and 100'):
            call(limit=bad)


def test_system_hostname_and_application_label_fallbacks() -> None:
    jc, transport = _jc()
    transport.enqueue(json_response([{'displayName': 'Laptop', 'os': 'Mac OS X', 'version': '14'}]))
    transport.enqueue(json_response([{'displayLabel': 'Slack', 'ssoType': 'saml', 'active': True}]))
    system = jc.list_systems()['systems'][0]
    app = jc.list_applications()['apps'][0]
    assert system['hostname'] == 'Laptop'
    assert system['os'] == 'Mac OS X'
    assert app == {'app_ref': 'app_1', 'name': 'Slack', 'sso_type': 'saml', 'active': True}
