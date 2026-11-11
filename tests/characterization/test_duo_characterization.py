# pyright: strict
"""Characterization tests for the Duo Admin API connector.

The request signature is pinned exactly: the Date is frozen through
``monkeypatch`` and the expected HMAC is recomputed here from the documented
canonical string (date, method, host, path, sorted params).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
from types import SimpleNamespace
from typing import Any

import pytest

import maivn_tools.connectors.duo.connector as duo_module
from maivn_tools.connectors.duo import DuoToolSet
from maivn_tools.testing import MockTransport, json_response

_HOST = 'api-test.duosecurity.test'
_BASE = f'https://{_HOST}'
_IKEY = 'DIFAKEINTEGRATIONKEY'
_SKEY = 'fake-secret-key-for-tests-only'
_FROZEN = 'Tue, 21 Aug 2012 17:29:18 -0000'


def _fixed_date(*args: Any, **kwargs: Any) -> str:
    return _FROZEN


@pytest.fixture(autouse=True)
def frozen_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr('email.utils.formatdate', _fixed_date)


def _duo(*bodies: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return DuoToolSet(ikey=_IKEY, skey=_SKEY, api_host=_HOST, transport=transport), transport


def _expected_authorization(method: str, path: str, params: str) -> str:
    canonical = f'{_FROZEN}\n{method}\n{_HOST}\n{path}\n{params}'
    signature = hmac.new(_SKEY.encode(), canonical.encode(), hashlib.sha512).hexdigest()
    return 'Basic ' + base64.b64encode(f'{_IKEY}:{signature}'.encode()).decode()


def test_constructor_requires_all_three_credentials() -> None:
    bad: list[dict[str, Any]] = [
        {'ikey': '', 'skey': 's', 'api_host': 'h'},
        {'ikey': 'i', 'skey': '', 'api_host': 'h'},
        {'ikey': 'i', 'skey': 's', 'api_host': ''},
    ]
    for kwargs in bad:
        with pytest.raises(ValueError, match='ikey, skey, and api_host are required'):
            DuoToolSet(**kwargs)


def test_get_request_signature_is_exact() -> None:
    tool, transport = _duo({'response': [], 'stat': 'OK'})
    tool.list_users(username='root', offset=10, limit=5)
    request = transport.requests[0]
    assert request.url == f'{_BASE}/admin/v1/users'
    assert request.params == {'offset': 10, 'limit': 5, 'username': 'root'}
    assert request.headers['Date'] == _FROZEN
    assert request.headers['Authorization'] == _expected_authorization(
        'GET', '/admin/v1/users', 'limit=5&offset=10&username=root'
    )
    assert request.headers['Accept'] == 'application/json'


def test_post_and_delete_sign_their_own_method() -> None:
    tool, transport = _duo({'response': {}}, {'response': {}}, {'response': {}})
    tool.create_user(username='root', email='root@example.test')
    tool.delete_user('user-1')
    tool.disable_user({'user_id': 'user-2'})
    create, delete, disable = transport.requests
    assert create.method == 'POST'
    assert create.headers['Authorization'] == _expected_authorization(
        'POST', '/admin/v1/users', 'email=root%40example.test&status=active&username=root'
    )
    assert delete.method == 'DELETE'
    assert delete.url == f'{_BASE}/admin/v1/users/user-1'
    assert delete.headers['Authorization'] == _expected_authorization(
        'DELETE', '/admin/v1/users/user-1', ''
    )
    assert disable.headers['Authorization'] == _expected_authorization(
        'POST', '/admin/v1/users/user-2', 'status=disabled'
    )


def test_signature_depends_on_the_secret_and_the_parameters() -> None:
    tool, transport = _duo({}, {})
    other = DuoToolSet(ikey=_IKEY, skey='another-secret', api_host=_HOST, transport=transport)
    tool.list_groups()
    other.list_groups()
    first, second = transport.requests
    assert first.headers['Authorization'] != second.headers['Authorization']
    assert _SKEY not in first.headers['Authorization']
    assert (
        _SKEY
        not in base64.b64decode(first.headers['Authorization'].removeprefix('Basic ')).decode()
    )


def test_auth_strategy_flattens_and_sorts_multi_value_params() -> None:
    tool, _ = _duo()
    auth = tool.client.auth
    applied = auth.apply(
        {
            'method': 'get',
            'url': f'{_BASE}/admin/v1/things',
            'params': {'b': ['2', 3], 'a': 'x', 'c': 5},
            'headers': {'X-Keep': '1'},
        }
    )
    assert applied['headers']['X-Keep'] == '1'
    assert applied['headers']['Date'] == _FROZEN
    assert applied['headers']['Authorization'] == _expected_authorization(
        'GET', '/admin/v1/things', 'a=x&b=2&b=3&c=5'
    )


def test_auth_strategy_defaults_and_description() -> None:
    tool, _ = _duo()
    auth = tool.client.auth
    applied = auth.apply({})
    assert applied['headers']['Authorization'] == _expected_authorization('GET', '', '')
    description = auth.describe()
    assert description == {'mode': 'api_key', 'scheme': 'duo-hmac-sha512'}
    assert _SKEY not in str(description)


def test_list_users_summary_ids_and_metadata() -> None:
    user = {
        'user_id': 'DU1',
        'username': 'root',
        'email': 'root@example.test',
        'realname': 'Root',
        'status': 'active',
        'last_login': 1700000000,
    }
    tool, _ = _duo(
        {'response': [user, 'junk'], 'metadata': {'next_offset': 25}},
        {'response': [user]},
        {'response': 'oops'},
        'not-a-dict',
    )
    result = tool.list_users(include_ids=True)
    assert result == {
        'users': [
            {
                'user_ref': 'user_1',
                'username': 'root',
                'email': 'root@example.test',
                'realname': 'Root',
                'status': 'active',
                'last_login': 1700000000,
                'user_id': 'DU1',
            }
        ],
        'metadata': {'next_offset': 25},
    }
    plain = tool.list_users()
    assert 'user_id' not in plain['users'][0]
    assert 'metadata' not in plain
    assert tool.list_users() == {'users': []}
    assert tool.list_users() == {'users': []}


def test_list_phones_and_groups() -> None:
    phone = {
        'phone_id': 'DP1',
        'number': '+15555550100',
        'name': 'work',
        'platform': 'ios',
        'type': 'Mobile',
        'activated': 1,
    }
    group = {
        'group_id': 'DG1',
        'name': 'staff',
        'desc': 'All staff',
        'status': 'Active',
        'mobile_otp_enabled': 1,
        'push_enabled': 0,
    }
    tool, transport = _duo(
        {'response': [phone]}, {'response': [phone]}, {'response': [group]}, {'response': [group]}
    )
    with_ids = tool.list_phones(number='+15555550100', offset=5, limit=10, include_ids=True)
    assert transport.requests[0].url == f'{_BASE}/admin/v1/phones'
    assert transport.requests[0].params == {'offset': 5, 'limit': 10, 'number': '+15555550100'}
    assert with_ids['phones'][0] == {
        'phone_ref': 'phone_1',
        'number': '+15555550100',
        'name': 'work',
        'platform': 'ios',
        'type': 'Mobile',
        'activated': True,
        'phone_id': 'DP1',
    }
    assert 'phone_id' not in tool.list_phones()['phones'][0]
    assert transport.requests[1].params == {'offset': 0, 'limit': 25}
    groups = tool.list_groups(offset=1, limit=2, include_ids=True)
    assert transport.requests[2].params == {'offset': 1, 'limit': 2}
    assert groups['groups'][0] == {
        'group_ref': 'group_1',
        'name': 'staff',
        'description': 'All staff',
        'status': 'Active',
        'mobile_otp_enabled': True,
        'push_enabled': False,
        'group_id': 'DG1',
    }
    assert 'group_id' not in tool.list_groups()['groups'][0]


@pytest.mark.parametrize('method', ['list_users', 'list_phones', 'list_groups'])
def test_listing_limit_boundaries(method: str) -> None:
    tool, transport = _duo({'response': []}, {'response': []})
    for bad in (0, 301):
        with pytest.raises(ValueError, match='limit must be between 1 and 300'):
            getattr(tool, method)(limit=bad)
    assert transport.requests == []
    getattr(tool, method)(limit=1)
    getattr(tool, method)(limit=300)
    assert [r.params['limit'] for r in transport.requests] == [1, 300]


def test_user_lookup_and_group_association() -> None:
    tool, transport = _duo({}, {})
    tool.get_user('DU1')
    tool.associate_group_with_user(user_id={'id': 'DU2'}, group_id='DG1')
    assert (transport.requests[0].method, transport.requests[0].url) == (
        'GET',
        f'{_BASE}/admin/v1/users/DU1',
    )
    assert (transport.requests[1].method, transport.requests[1].url) == (
        'POST',
        f'{_BASE}/admin/v1/users/DU2/groups',
    )
    assert transport.requests[1].params == {'group_id': 'DG1'}


def test_create_user_statuses_and_optional_fields() -> None:
    tool, transport = _duo(*[{}] * 4)
    for status in ('active', 'bypass', 'disabled', 'locked out'):
        tool.create_user(username='u', status=status)
    assert [r.params['status'] for r in transport.requests] == [
        'active',
        'bypass',
        'disabled',
        'locked out',
    ]
    tool2, transport2 = _duo({})
    tool2.create_user(username='u', email='e@example.test', realname='R')
    assert transport2.requests[0].params == {
        'username': 'u',
        'status': 'active',
        'email': 'e@example.test',
        'realname': 'R',
    }


def test_validation_errors_are_raised_before_any_request() -> None:
    tool, transport = _duo()
    cases: list[tuple[Any, str]] = [
        (lambda: tool.get_user(''), 'user_id is required'),
        (lambda: tool.create_user(username=''), 'username is required'),
        (lambda: tool.create_user(username='u', status='frozen'), 'invalid status'),
        (lambda: tool.disable_user(''), 'expected a user id string'),
        (lambda: tool.disable_user({'x': 1}), 'expected a user id string'),
        (lambda: tool.delete_user(None), 'expected a user id string'),
        (lambda: tool.associate_group_with_user(user_id='u', group_id=''), 'group_id is required'),
        (
            lambda: tool.associate_group_with_user(user_id=5, group_id='g'),
            'expected a user id string',
        ),
    ]
    for call, match in cases:
        with pytest.raises(ValueError, match=match):
            call()
    assert transport.requests == []


def test_user_id_resolution_prefers_user_id_key() -> None:
    tool, transport = _duo({})
    tool.delete_user({'id': 'loses', 'user_id': 'wins'})
    assert transport.requests[0].url.endswith('/admin/v1/users/wins')


def test_integrations_listing_uses_v3() -> None:
    tool, transport = _duo({'response': []})
    tool.list_integrations()
    assert transport.requests[0].url == f'{_BASE}/admin/v3/integrations'


def test_authentication_logs_window_defaults_use_the_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(duo_module, 'time', SimpleNamespace(time=lambda: 1_700_000_000.5))
    tool, transport = _duo({}, {}, {})
    tool.list_authentication_logs()
    tool.list_authentication_logs(mintime=10, maxtime=20, limit=5)
    tool.list_authentication_logs(mintime=7.9)
    assert transport.requests[0].url == f'{_BASE}/admin/v2/logs/authentication'
    assert transport.requests[0].params == {
        'limit': 100,
        'mintime': 1_700_000_000_500 - 86_400_000,
        'maxtime': 1_700_000_000_500,
    }
    assert transport.requests[1].params == {'limit': 5, 'mintime': 10, 'maxtime': 20}
    assert transport.requests[2].params == {
        'limit': 100,
        'mintime': 7,
        'maxtime': 1_700_000_000_500,
    }
