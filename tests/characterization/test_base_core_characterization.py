# pyright: strict
"""Characterization tests for ``maivn_tools.core`` permissions, connections and registration."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

import pytest

from maivn_tools.core import (
    AuthMode,
    ConnectionHealth,
    ConnectionMetadata,
    ConnectionStatus,
    PermissionFlag,
    PermissionSet,
    TokenMetadata,
    ToolSetRegistration,
    register_connector,
    register_tools,
    require_permissions,
    resolve_connector_tools,
)
from maivn_tools.core.backends import TOOLIFY_ATTR
from maivn_tools.core.permissions import DESTRUCTIVE_FLAG_NAMES, NAME_TO_PERMISSION_FLAG

# MARK: Permissions


def test_from_names_and_all() -> None:
    assert PermissionSet.from_names(['write', 'read']).to_list() == ['read', 'write']
    assert PermissionSet.from_names([]).is_empty()
    assert PermissionSet.all().to_list() == [
        'read',
        'write',
        'delete',
        'export',
        'import',
        'admin',
        'impersonate',
    ]
    with pytest.raises(ValueError, match=r"unknown permission flags: \['READ', 'zap'\]"):
        PermissionSet.from_names(['read', 'zap', 'READ'])


def test_includes_requires_every_bit() -> None:
    granted = PermissionSet(PermissionFlag.READ | PermissionFlag.WRITE)
    assert granted.includes(PermissionFlag.READ)
    assert granted.includes(PermissionFlag.READ | PermissionFlag.WRITE)
    assert not granted.includes(PermissionFlag.READ | PermissionFlag.DELETE)
    assert granted.includes(PermissionFlag.NONE)


@pytest.mark.parametrize('name', sorted(NAME_TO_PERMISSION_FLAG))
def test_destructive_flags(name: str) -> None:
    single = PermissionSet.from_names([name])
    assert single.is_destructive() is (name in DESTRUCTIVE_FLAG_NAMES)
    assert {'delete', 'import', 'admin', 'impersonate'} == set(DESTRUCTIVE_FLAG_NAMES)


def test_set_algebra_membership_and_equality() -> None:
    read = PermissionSet(PermissionFlag.READ)
    both = read | PermissionFlag.WRITE
    assert both == PermissionSet(PermissionFlag.READ | PermissionFlag.WRITE)
    assert (both | read) == both
    assert (both & PermissionFlag.WRITE) == PermissionFlag.WRITE
    assert (both & PermissionSet(PermissionFlag.DELETE)).is_empty()
    assert PermissionFlag.READ in both
    assert PermissionFlag.DELETE not in both
    assert 'read' not in both
    assert both != 'read'
    assert both != PermissionFlag.READ
    assert read == PermissionFlag.READ
    assert hash(both) == hash(PermissionSet(PermissionFlag.READ | PermissionFlag.WRITE))
    assert len({both, PermissionSet(PermissionFlag.WRITE | PermissionFlag.READ)}) == 1
    assert repr(both) == "PermissionSet(['read', 'write'])"
    assert repr(PermissionSet()) == 'PermissionSet([])'
    assert both.flags == PermissionFlag.READ | PermissionFlag.WRITE


def test_require_permissions() -> None:
    granted = PermissionSet.from_names(['read', 'write'])
    require_permissions(granted, PermissionFlag.READ)
    require_permissions(granted, PermissionSet.from_names(['write']))
    require_permissions(granted, PermissionSet())
    with pytest.raises(
        PermissionError, match=r"missing required permissions: \['delete', 'admin'\]"
    ):
        require_permissions(granted, PermissionSet.from_names(['admin', 'read', 'delete']))


# MARK: Connections


_ISSUED = datetime(2026, 9, 1, 12, 0, tzinfo=timezone.utc)


def test_connection_to_dict_full_and_secret_free() -> None:
    token = TokenMetadata(
        fingerprint='a1b2c3d4',
        issued_at=_ISSUED,
        expires_at=_ISSUED + timedelta(hours=1),
        scopes=('repo', 'read:org'),
        refreshable=True,
    )
    connection = ConnectionMetadata(
        connection_id='conn-1',
        provider='github',
        auth_mode=AuthMode.OAUTH2_AUTH_CODE,
        account='octo-user',
        tenant='octo-org',
        scopes=('repo',),
        token=token,
        health=ConnectionHealth(
            status=ConnectionStatus.ACTIVE, checked_at=_ISSUED, detail='ok', latency_ms=42
        ),
        labels={'env': 'prod'},
        created_at=_ISSUED,
        updated_at=_ISSUED + timedelta(days=1),
    )
    assert connection.is_active()
    assert connection.to_dict() == {
        'connection_id': 'conn-1',
        'provider': 'github',
        'auth_mode': 'oauth2_auth_code',
        'account': 'octo-user',
        'tenant': 'octo-org',
        'scopes': ['repo'],
        'token': {
            'fingerprint': 'a1b2c3d4',
            'issued_at': '2026-09-01T12:00:00+00:00',
            'expires_at': '2026-09-01T13:00:00+00:00',
            'scopes': ['repo', 'read:org'],
            'refreshable': True,
        },
        'health': {
            'status': 'active',
            'checked_at': '2026-09-01T12:00:00+00:00',
            'detail': 'ok',
            'latency_ms': 42,
        },
        'labels': {'env': 'prod'},
        'created_at': '2026-09-01T12:00:00+00:00',
        'updated_at': '2026-09-02T12:00:00+00:00',
    }


def test_connection_defaults() -> None:
    connection = ConnectionMetadata(connection_id='c', provider='p')
    assert not connection.is_active()
    assert connection.to_dict() == {
        'connection_id': 'c',
        'provider': 'p',
        'auth_mode': 'none',
        'account': None,
        'tenant': None,
        'scopes': [],
        'token': None,
        'health': {
            'status': 'unconfigured',
            'checked_at': None,
            'detail': None,
            'latency_ms': None,
        },
        'labels': {},
        'created_at': None,
        'updated_at': None,
    }


def test_token_without_timestamps_serializes_nulls() -> None:
    view = ConnectionMetadata(connection_id='c', provider='p', token=TokenMetadata()).to_dict()
    assert view['token'] == {
        'fingerprint': None,
        'issued_at': None,
        'expires_at': None,
        'scopes': [],
        'refreshable': False,
    }


@pytest.mark.parametrize(
    ('kwargs', 'message'),
    [
        ({'connection_id': '', 'provider': 'p'}, 'connection_id is required'),
        ({'connection_id': 'c', 'provider': ''}, 'provider is required'),
    ],
)
def test_connection_validation(kwargs: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        ConnectionMetadata(**kwargs)


def test_token_expiry_boundary() -> None:
    expires = _ISSUED + timedelta(hours=1)
    token = TokenMetadata(expires_at=expires)
    assert token.is_expired(now=expires) is True
    assert token.is_expired(now=expires - timedelta(microseconds=1)) is False
    assert TokenMetadata().is_expired(now=expires) is False
    assert TokenMetadata(expires_at=datetime(2000, 1, 1, tzinfo=timezone.utc)).is_expired()


# MARK: Registration


def _marked(name: str) -> Any:
    def tool(self: object) -> str:
        return name

    setattr(tool, TOOLIFY_ATTR, SimpleNamespace(name=None, description=f'{name} tool'))
    return tool


class _GithubToolSet:
    __maivn_toolset__ = SimpleNamespace(prefix='github')
    list_repos = _marked('list_repos')


class _RecordingHost:
    def __init__(self) -> None:
        self.tools: list[object] = []

    def add_tool(self, tool: object) -> object:
        self.tools.append(tool)
        return ('added', tool)


def test_register_connector_returns_registration_for_minimal_host() -> None:
    host = _RecordingHost()
    (registration,) = register_connector(host, _GithubToolSet())
    assert isinstance(registration, ToolSetRegistration)
    assert registration.toolset_name == '_GithubToolSet'
    assert [spec.tool_id for spec in registration.specs] == ['github.list_repos']
    assert host.tools == []


def test_register_connector_prefers_host_add_toolset() -> None:
    class Host(_RecordingHost):
        def __init__(self) -> None:
            super().__init__()
            self.backends: list[ToolSetRegistration] = []
            self.toolsets: list[object] = []

        def add_toolset_backend(self, registration: ToolSetRegistration) -> None:
            self.backends.append(registration)

        def add_toolset(self, toolset: object) -> list[str]:
            self.toolsets.append(toolset)
            return ['tool-a', 'tool-b']

    host = Host()
    connector = _GithubToolSet()
    assert register_connector(host, connector) == ['tool-a', 'tool-b']
    assert host.toolsets == [connector]
    assert [b.provider_name for b in host.backends] == ['github']


def test_register_connector_builder_paths() -> None:
    class Builder:
        def tools(self) -> list[str]:
            return ['t1', 't2']

    host = _RecordingHost()
    assert register_connector(host, Builder()) == [('added', 't1'), ('added', 't2')]
    assert register_connector(host, iter(['t3'])) == [('added', 't3')]
    assert resolve_connector_tools(['x', 'y']) == ['x', 'y']  # pyright: ignore[reportArgumentType]


def test_register_tools_requires_add_tool() -> None:
    with pytest.raises(TypeError, match="requires a host with an 'add_tool' method"):
        register_tools(object(), ['t'])  # pyright: ignore[reportArgumentType]
