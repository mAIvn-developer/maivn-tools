# pyright: strict
"""Secret-manager ids and paths cannot reach other endpoints (U06-D2).

Id-like parameters (one URL segment, fully encoded): Infisical
``organization_id``, ``workspace_id``, ``secret_name``; 1Password ``vault_id``,
``item_id``; Vault ``key_name``. Path-like parameters (each segment encoded,
``/`` kept, ``.``/``..`` refused): Vault ``mount`` and secret ``path``.
Doppler and Bitwarden put no caller value into a URL path.
"""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.infisical import InfisicalToolSet
from maivn_tools.connectors.onepassword import OnePasswordToolSet
from maivn_tools.connectors.vault import VaultToolSet
from maivn_tools.testing import MockTransport, json_response

HOSTILE = '../admin?x=1#f'
ENCODED = '..%2Fadmin%3Fx%3D1%23f'


def _transport(count: int = 1) -> MockTransport:
    transport = MockTransport()
    for _ in range(count):
        transport.enqueue(json_response({}))
    return transport


def _vault(transport: MockTransport) -> VaultToolSet:
    return VaultToolSet(base_url='https://vault.example.test', token='t', transport=transport)


def test_vault_secret_paths_keep_slashes_and_encode_each_segment() -> None:
    transport = _transport()

    _vault(transport).kv_get(mount='kv/team', path='apps/web app#1')

    assert transport.requests[0].url == (
        'https://vault.example.test/v1/kv/team/data/apps/web%20app%231'
    )


def test_vault_list_keeps_a_folder_trailing_slash() -> None:
    transport = _transport()

    _vault(transport).kv_list(mount='secret', path='team/')

    assert transport.requests[0].url == 'https://vault.example.test/v1/secret/metadata/team/'


@pytest.mark.parametrize('path', ['../sys/policy', 'a/../../sys', 'a/./b'])
def test_vault_refuses_dot_segments_before_any_request(path: str) -> None:
    transport = _transport()

    with pytest.raises(ValueError, match='path segment'):
        _vault(transport).kv_get(mount='secret', path=path)

    assert transport.requests == []


def test_vault_transit_key_name_is_one_segment() -> None:
    transport = _transport()

    _vault(transport).transit_encrypt(mount='transit', key_name=HOSTILE, plaintext='aGk=')

    assert transport.requests[0].url == f'https://vault.example.test/v1/transit/encrypt/{ENCODED}'


def test_infisical_ids_are_single_segments() -> None:
    transport = _transport(3)
    infisical = InfisicalToolSet(access_token='t', transport=transport)

    infisical.get_project(HOSTILE)
    infisical.get_secret(secret_name=HOSTILE, workspace_id='ws-1', environment='dev')
    infisical.list_projects(organization_id=HOSTILE)

    paths = [request.url.split('.com', 1)[1] for request in transport.requests]
    assert paths == [
        f'/api/v1/workspace/{ENCODED}',
        f'/api/v3/secrets/raw/{ENCODED}',
        f'/api/v2/organizations/{ENCODED}/workspaces',
    ]


def test_onepassword_ids_are_single_segments() -> None:
    transport = _transport(2)
    onepassword = OnePasswordToolSet(
        base_url='https://connect.example.test', access_token='t', transport=transport
    )

    onepassword.get_vault(HOSTILE)
    onepassword.get_item(vault_id=HOSTILE, item_id='a/b')

    urls: list[Any] = [request.url for request in transport.requests]
    assert urls == [
        f'https://connect.example.test/v1/vaults/{ENCODED}',
        f'https://connect.example.test/v1/vaults/{ENCODED}/items/a%2Fb',
    ]
