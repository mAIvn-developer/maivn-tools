# pyright: strict
"""Characterization tests for the Bitwarden Secrets Manager (SDK-server) connector.

Pins the Warden header contract, the JSON bodies sent to each SDK-server
route, id resolution, and that listing never surfaces secret values.
"""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.bitwarden import BitwardenToolSet
from maivn_tools.runtime import AuthError
from maivn_tools.testing import MockTransport, json_response, text_response

_TOKEN = '0.fake-machine-token.for-tests-only'
_ORG = 'org-1111'
_BASE = 'http://localhost:9998/rest/api/1'


def _bw(*bodies: Any, **kwargs: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    connector = BitwardenToolSet(
        access_token=_TOKEN, organization_id=_ORG, transport=transport, **kwargs
    )
    return connector, transport


# MARK: Construction


@pytest.mark.parametrize(
    'kwargs',
    [
        {'access_token': '', 'organization_id': _ORG},
        {'access_token': _TOKEN, 'organization_id': ''},
    ],
)
def test_constructor_requires_token_and_org(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match='access_token and organization_id are required'):
        BitwardenToolSet(**kwargs)


def test_default_headers_carry_token_and_omit_unset_overrides() -> None:
    tool, transport = _bw({'data': []})
    tool.list_secrets()
    sent = transport.requests[0]
    assert sent.url == f'{_BASE}/secrets'
    assert sent.headers['Warden-Access-Token'] == _TOKEN
    assert sent.headers['Accept'] == 'application/json'
    assert sent.headers['Content-Type'] == 'application/json'
    assert 'Authorization' not in sent.headers
    for name in ('Warden-Api-Url', 'Warden-Identity-Url', 'Warden-State-Path'):
        assert name not in sent.headers
    assert tool.client is not None


def test_optional_warden_headers_and_base_url_trailing_slash() -> None:
    tool, transport = _bw(
        {'data': []},
        base_url='https://sdk.internal.test:9443/',
        api_url='https://api.bitwarden.eu',
        identity_url='https://identity.bitwarden.eu',
        state_path='/var/lib/bws/state',
    )
    tool.list_secrets()
    sent = transport.requests[0]
    assert sent.url == 'https://sdk.internal.test:9443/rest/api/1/secrets'
    assert sent.headers['Warden-Api-Url'] == 'https://api.bitwarden.eu'
    assert sent.headers['Warden-Identity-Url'] == 'https://identity.bitwarden.eu'
    assert sent.headers['Warden-State-Path'] == '/var/lib/bws/state'


def test_empty_optional_overrides_are_not_sent() -> None:
    tool, transport = _bw({'data': []}, api_url='', identity_url='', state_path='')
    tool.list_secrets()
    headers = transport.requests[0].headers
    assert not {'Warden-Api-Url', 'Warden-Identity-Url', 'Warden-State-Path'} & set(headers)


# MARK: list_secrets


def test_list_secrets_summarizes_without_values() -> None:
    payload = {
        'data': [
            {'id': 's-1', 'key': 'DB_URL', 'organizationId': _ORG, 'value': 'leak-1'},
            'not-a-dict',
            {'id': 's-2', 'value': 'leak-2', 'note': 'n'},
        ]
    }
    tool, transport = _bw(payload)
    result = tool.list_secrets()
    sent = transport.requests[0]
    assert sent.method == 'GET'
    assert sent.json_body == {'organizationId': _ORG}
    assert result == {
        'secrets': [
            {'secret_ref': 'secret_1', 'key': 'DB_URL'},
            {'secret_ref': 'secret_2', 'key': ''},
        ]
    }
    assert 'leak' not in repr(result)


def test_list_secrets_include_ids() -> None:
    tool, _ = _bw({'data': [{'id': 's-1', 'key': 'A'}, {'key': 'B'}]})
    assert tool.list_secrets(include_ids=True) == {
        'secrets': [
            {'secret_ref': 'secret_1', 'key': 'A', 'secret_id': 's-1'},
            {'secret_ref': 'secret_2', 'key': 'B', 'secret_id': ''},
        ]
    }


@pytest.mark.parametrize('payload', [[{'id': 's'}], {'data': {'id': 's'}}, {}, 'x'])
def test_list_secrets_tolerates_unexpected_shapes(payload: Any) -> None:
    tool, _ = _bw(payload)
    assert tool.list_secrets() == {'secrets': []}


# MARK: Reads


@pytest.mark.parametrize(
    'secret_id',
    ['s-9', {'secret_id': 's-9', 'id': 'ignored'}, {'id': 's-9'}, ['s-9', 's-10']],
)
def test_get_secret_resolves_first_id(secret_id: Any) -> None:
    secret = {'id': 's-9', 'key': 'K', 'value': 'v'}
    tool, transport = _bw(secret)
    assert tool.get_secret(secret_id) == secret
    sent = transport.requests[0]
    assert (sent.method, sent.url) == ('GET', f'{_BASE}/secret')
    assert sent.json_body == {'id': 's-9'}


def test_get_secrets_by_ids_accepts_mixed_list() -> None:
    tool, transport = _bw({'data': []})
    tool.get_secrets_by_ids(['a', {'id': 'b'}, {'secret_id': 'c', 'id': 'x'}, '', {'id': ''}, 7])
    sent = transport.requests[0]
    assert (sent.method, sent.url) == ('GET', f'{_BASE}/secrets-by-ids')
    assert sent.json_body == {'ids': ['a', 'b', 'c']}


def test_dict_with_empty_secret_id_falls_back_to_id() -> None:
    tool, transport = _bw({}, {})
    tool.get_secret({'secret_id': '', 'id': 's-3'})
    tool.get_secrets_by_ids([{'secret_id': '', 'id': 's-4'}])
    assert transport.requests[0].json_body == {'id': 's-3'}
    assert transport.requests[1].json_body == {'ids': ['s-4']}


@pytest.mark.parametrize('bad', ['', [], [''], [{}], {'id': ''}, {}, 42, None])
def test_unresolvable_ids_raise_before_any_request(bad: Any) -> None:
    tool, transport = _bw()
    with pytest.raises(ValueError, match='expected secret id string'):
        tool.get_secret(bad)
    with pytest.raises(ValueError, match='expected secret id string'):
        tool.delete_secrets(bad)
    assert transport.requests == []


# MARK: Writes


def test_create_secret_body_defaults() -> None:
    tool, transport = _bw({'id': 'new'})
    assert tool.create_secret(key='API_KEY', value='v-1') == {'id': 'new'}
    sent = transport.requests[0]
    assert (sent.method, sent.url) == ('POST', f'{_BASE}/secret')
    assert sent.json_body == {'key': 'API_KEY', 'value': 'v-1', 'note': '', 'organizationId': _ORG}


def test_create_secret_with_note_and_projects() -> None:
    tool, transport = _bw({'id': 'new'})
    tool.create_secret(key='K', value='V', note='rotated', project_ids=['p-1', 'p-2'])
    assert transport.requests[0].json_body == {
        'key': 'K',
        'value': 'V',
        'note': 'rotated',
        'organizationId': _ORG,
        'projectIds': ['p-1', 'p-2'],
    }


@pytest.mark.parametrize(('key', 'value'), [('', 'v'), ('k', '')])
def test_create_secret_requires_key_and_value(key: str, value: str) -> None:
    tool, transport = _bw()
    with pytest.raises(ValueError, match='key and value are required'):
        tool.create_secret(key=key, value=value)
    assert transport.requests == []


def test_update_secret_full_body() -> None:
    tool, transport = _bw({'id': 's-1'})
    tool.update_secret({'id': 's-1'}, key='K2', value='V2', note='N2', project_ids=['p-9'])
    sent = transport.requests[0]
    assert (sent.method, sent.url) == ('PUT', f'{_BASE}/secret')
    assert sent.json_body == {
        'id': 's-1',
        'key': 'K2',
        'value': 'V2',
        'note': 'N2',
        'organizationId': _ORG,
        'projectIds': ['p-9'],
    }


def test_update_secret_projects_only_is_accepted() -> None:
    # U06-D28: fields not given are read from the current secret first.
    tool, transport = _bw({'id': 's-1', 'key': 'K', 'value': 'V', 'note': 'N'}, {'id': 's-1'})
    tool.update_secret('s-1', project_ids=[])
    body = transport.requests[1].json_body
    assert body['projectIds'] == []
    assert body['id'] == 's-1'
    assert (body['key'], body['value'], body['note']) == ('K', 'V', 'N')


def test_update_secret_requires_a_field() -> None:
    tool, transport = _bw()
    with pytest.raises(ValueError, match='at least one update field is required'):
        tool.update_secret('s-1')
    assert transport.requests == []


def test_delete_secrets_sends_all_ids() -> None:
    tool, transport = _bw({'data': [{'id': 'a', 'error': None}]})
    result = tool.delete_secrets([{'id': 'a'}, 'b'])
    sent = transport.requests[0]
    assert (sent.method, sent.url) == ('DELETE', f'{_BASE}/secret')
    assert sent.json_body == {'ids': ['a', 'b']}
    assert result == {'data': [{'id': 'a', 'error': None}]}


# MARK: Secrecy


def test_errors_do_not_echo_the_access_token() -> None:
    transport = MockTransport()
    transport.enqueue(text_response('unauthorized', status=401))
    tool = BitwardenToolSet(access_token=_TOKEN, organization_id=_ORG, transport=transport)
    with pytest.raises(AuthError) as caught:
        tool.get_secret('s-1')
    assert _TOKEN not in str(caught.value)
    assert _TOKEN not in repr(caught.value.detail)
    assert _TOKEN not in repr(tool)


def test_update_secret_without_projects_omits_project_ids() -> None:
    tool, transport = _bw({'id': 's-1'})
    tool.update_secret('s-1', key='K', value='V', note='N')
    assert transport.requests[0].json_body == {
        'id': 's-1',
        'key': 'K',
        'value': 'V',
        'note': 'N',
        'organizationId': _ORG,
    }
