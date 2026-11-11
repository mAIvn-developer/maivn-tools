# pyright: strict
"""Characterization tests for the HashiCorp Vault connector.

Pins the ``X-Vault-Token`` / namespace headers, every KV v2, token and
transit route with its body, and that ``kv_list`` returns names only.
"""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.vault import VaultToolSet
from maivn_tools.runtime import PermissionDeniedError
from maivn_tools.testing import MockTransport, json_response, text_response

_TOKEN = 'hvs.fake-vault-token-for-tests'
_BASE = 'https://vault.example.test:8200'


def _vault(*bodies: Any, **kwargs: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    kwargs.setdefault('base_url', _BASE)
    return VaultToolSet(token=_TOKEN, transport=transport, **kwargs), transport


# MARK: Construction and auth


@pytest.mark.parametrize(
    'kwargs', [{'base_url': '', 'token': _TOKEN}, {'base_url': _BASE, 'token': ''}]
)
def test_constructor_requires_base_url_and_token(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match='base_url and token are required'):
        VaultToolSet(**kwargs)


def test_token_header_without_namespace() -> None:
    tool, transport = _vault({'initialized': True}, base_url=f'{_BASE}/')
    assert tool.get_health() == {'initialized': True}
    sent = transport.requests[0]
    assert (sent.method, sent.url) == ('GET', f'{_BASE}/v1/sys/health')
    assert sent.headers['X-Vault-Token'] == _TOKEN
    assert sent.headers['Accept'] == 'application/json'
    assert sent.headers['Content-Type'] == 'application/json'
    assert 'Authorization' not in sent.headers
    assert 'X-Vault-Namespace' not in sent.headers
    assert tool.client is not None


def test_namespace_header() -> None:
    tool, transport = _vault({}, namespace='team-a/')
    tool.list_mounts()
    sent = transport.requests[0]
    assert sent.url == f'{_BASE}/v1/sys/mounts'
    assert sent.headers['X-Vault-Namespace'] == 'team-a/'


def test_errors_do_not_echo_the_token() -> None:
    transport = MockTransport()
    transport.enqueue(text_response('{"errors":["permission denied"]}', status=403))
    tool = VaultToolSet(base_url=_BASE, token=_TOKEN, transport=transport)
    with pytest.raises(PermissionDeniedError) as caught:
        tool.kv_get(mount='secret', path='app')
    assert _TOKEN not in str(caught.value)
    assert _TOKEN not in repr(caught.value.detail)


# MARK: KV v2


def test_kv_get_latest_and_version() -> None:
    body = {'data': {'data': {'k': 'v'}, 'metadata': {'version': 3}}}
    tool, transport = _vault(body, body, body)
    assert tool.kv_get(mount='secret', path='apps/web') == body
    tool.kv_get(mount='secret', path='apps/web', version=2)
    tool.kv_get(mount='secret', path='apps/web', version=0)
    latest, versioned, zero = transport.requests
    assert (latest.method, latest.url) == ('GET', f'{_BASE}/v1/secret/data/apps/web')
    assert latest.params == {}
    assert versioned.params == {'version': 2}
    assert zero.params == {'version': 0}


def test_kv_put_with_and_without_cas() -> None:
    tool, transport = _vault({'data': {'version': 1}}, {'data': {'version': 2}})
    tool.kv_put(mount='secret', path='apps/web', data={'k': 'v'})
    tool.kv_put(mount='secret', path='apps/web', data={'k': 'v2'}, cas=0)
    plain, cas = transport.requests
    assert (plain.method, plain.url) == ('POST', f'{_BASE}/v1/secret/data/apps/web')
    assert plain.json_body == {'data': {'k': 'v'}}
    assert cas.json_body == {'data': {'k': 'v2'}, 'options': {'cas': 0}}


def test_kv_patch_uses_merge_patch_content_type() -> None:
    tool, transport = _vault({'data': {}})
    tool.kv_patch(mount='kv', path='p', data={'only': 'this'})
    sent = transport.requests[0]
    assert (sent.method, sent.url) == ('PATCH', f'{_BASE}/v1/kv/data/p')
    assert sent.headers['Content-Type'] == 'application/merge-patch+json'
    assert sent.json_body == {'data': {'only': 'this'}}


def test_kv_delete_latest_and_specific_versions() -> None:
    transport = MockTransport()
    transport.enqueue(text_response('', status=204))
    transport.enqueue(json_response({}))
    tool = VaultToolSet(base_url=_BASE, token=_TOKEN, transport=transport)
    assert tool.kv_delete(mount='secret', path='a') == {'status': 204, 'deleted': True}
    assert tool.kv_delete(mount='secret', path='a', versions=[1, 2]) == {}
    latest, versions = transport.requests
    assert (latest.method, latest.url, latest.json_body) == (
        'DELETE',
        f'{_BASE}/v1/secret/data/a',
        None,
    )
    assert (versions.method, versions.url, versions.json_body) == (
        'POST',
        f'{_BASE}/v1/secret/delete/a',
        {'versions': [1, 2]},
    )


def test_kv_destroy_route() -> None:
    tool, transport = _vault({})
    tool.kv_destroy(mount='secret', path='a', versions=[4])
    sent = transport.requests[0]
    assert (sent.method, sent.url, sent.json_body) == (
        'POST',
        f'{_BASE}/v1/secret/destroy/a',
        {'versions': [4]},
    )


def test_kv_list_names_only() -> None:
    payload = {'data': {'keys': ['db', 'nested/', 7, 'api']}, 'lease_id': ''}
    tool, transport = _vault(payload)
    result = tool.kv_list(mount='secret', path='apps/')
    sent = transport.requests[0]
    assert (sent.method, sent.url) == ('GET', f'{_BASE}/v1/secret/metadata/apps/')
    assert sent.params == {'list': 'true'}
    assert result == {
        'secrets': [
            {'secret_ref': 'secret_1', 'key': 'db', 'is_directory': False},
            {'secret_ref': 'secret_2', 'key': 'nested/', 'is_directory': True},
            {'secret_ref': 'secret_3', 'key': 'api', 'is_directory': False},
        ],
        'mount': 'secret',
        'path': 'apps/',
    }


@pytest.mark.parametrize(
    ('path', 'expected'),
    [
        ('apps/', ['apps/db', 'apps/nested/']),
        ('/apps', ['apps/db', 'apps/nested/']),
        ('/', ['db', 'nested/']),
    ],
)
def test_kv_list_include_ids_builds_paths(path: str, expected: list[str]) -> None:
    tool, _ = _vault({'data': {'keys': ['db', 'nested/']}})
    result = tool.kv_list(mount='secret', path=path, include_ids=True)
    assert [entry['path'] for entry in result['secrets']] == expected


@pytest.mark.parametrize('payload', [[], {'data': []}, {'data': {'keys': 'db'}}, {}])
def test_kv_list_tolerates_unexpected_shapes(payload: Any) -> None:
    tool, _ = _vault(payload)
    assert tool.kv_list(mount='secret', path='a')['secrets'] == []


@pytest.mark.parametrize(
    ('tool_name', 'kwargs', 'message'),
    [
        ('kv_get', {'mount': '', 'path': 'p'}, 'mount and path are required'),
        ('kv_put', {'mount': 'm', 'path': 'p', 'data': {}}, 'mount, path, and data are required'),
        ('kv_patch', {'mount': 'm', 'path': '', 'data': {'a': 1}}, 'mount, path, and data'),
        ('kv_delete', {'mount': 'm', 'path': ''}, 'mount and path are required'),
        ('kv_destroy', {'mount': 'm', 'path': 'p', 'versions': []}, 'mount, path, and versions'),
        ('kv_list', {'mount': '', 'path': 'p'}, 'mount and path are required'),
        (
            'transit_encrypt',
            {'mount': 'transit', 'key_name': 'k', 'plaintext': ''},
            'mount, key_name, and plaintext are required',
        ),
        (
            'transit_decrypt',
            {'mount': 'transit', 'key_name': '', 'ciphertext': 'c'},
            'mount, key_name, and ciphertext are required',
        ),
    ],
)
def test_tools_validate_before_request(
    tool_name: str, kwargs: dict[str, Any], message: str
) -> None:
    tool, transport = _vault()
    with pytest.raises(ValueError, match=message):
        getattr(tool, tool_name)(**kwargs)
    assert transport.requests == []


# MARK: Token and transit


def test_token_lookup_and_renew() -> None:
    tool, transport = _vault({'data': {'ttl': 10}}, {'auth': {}}, {'auth': {}})
    assert tool.lookup_token_self() == {'data': {'ttl': 10}}
    tool.renew_token_self()
    tool.renew_token_self(increment='24h')
    lookup, renew, renew_inc = transport.requests
    assert (lookup.method, lookup.url) == ('GET', f'{_BASE}/v1/auth/token/lookup-self')
    assert (renew.method, renew.url, renew.json_body) == (
        'POST',
        f'{_BASE}/v1/auth/token/renew-self',
        None,
    )
    assert renew_inc.json_body == {'increment': '24h'}


def test_transit_encrypt_and_decrypt_bodies() -> None:
    tool, transport = _vault(
        {'data': {'ciphertext': 'vault:v1:abc'}},
        {'data': {}},
        {'data': {'plaintext': 'aGk='}},
        {'data': {}},
    )
    assert tool.transit_encrypt(mount='transit', key_name='orders', plaintext='aGk=') == {
        'data': {'ciphertext': 'vault:v1:abc'}
    }
    tool.transit_encrypt(mount='transit', key_name='orders', plaintext='aGk=', context='Y3R4')
    tool.transit_decrypt(mount='transit', key_name='orders', ciphertext='vault:v1:abc')
    tool.transit_decrypt(mount='transit', key_name='orders', ciphertext='vault:v1:abc', context='')
    enc, enc_ctx, dec, dec_ctx = transport.requests
    assert (enc.method, enc.url, enc.json_body) == (
        'POST',
        f'{_BASE}/v1/transit/encrypt/orders',
        {'plaintext': 'aGk='},
    )
    assert enc_ctx.json_body == {'plaintext': 'aGk=', 'context': 'Y3R4'}
    assert (dec.method, dec.url, dec.json_body) == (
        'POST',
        f'{_BASE}/v1/transit/decrypt/orders',
        {'ciphertext': 'vault:v1:abc'},
    )
    assert dec_ctx.json_body == {'ciphertext': 'vault:v1:abc', 'context': ''}
