# pyright: strict
from __future__ import annotations

import sys
from typing import Any

import pytest

from maivn_tools.connectors.mcp_bridge import (
    MCPBridge,
    MCPHttpServer,
    MCPServerSpec,
    MCPStdioServer,
)


def test_mcp_server_spec_validates_inputs() -> None:
    with pytest.raises(ValueError):
        MCPServerSpec(name='')
    with pytest.raises(ValueError):
        MCPServerSpec(name='x', rate_limit_per_minute=0)


def test_mcp_stdio_server_requires_command() -> None:
    with pytest.raises(ValueError):
        MCPStdioServer(name='x')


def test_mcp_http_server_requires_url() -> None:
    with pytest.raises(ValueError):
        MCPHttpServer(name='x')


@pytest.mark.parametrize('spec_class', [MCPServerSpec, MCPStdioServer, MCPHttpServer])
def test_removed_soft_error_retry_fails_with_what_to_do(spec_class: type[MCPServerSpec]) -> None:
    message = r"no longer accepts 'soft_error_retry'.*remove the argument"
    with pytest.raises(TypeError, match=message):
        spec_class(name='x', soft_error_retry=True)  # type: ignore[call-arg]


def test_mcp_bridge_passes_kwargs_to_fake_mcp_server(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[dict[str, Any]] = []

    class FakeMCPServer:
        def __init__(self, **kwargs: Any) -> None:
            captured.append(kwargs)

    fake_module = type('FakeMaivnModule', (), {'MCPServer': FakeMCPServer})
    monkeypatch.setitem(sys.modules, 'maivn', fake_module)

    bridge = MCPBridge(
        [
            MCPStdioServer(
                name='fs',
                command='uvx',
                args=('mcp-filesystem',),
                env={'FOO': 'bar'},
                prefix='fs.',
                rate_limit_per_minute=10,
                default_args={'root': '/srv'},
            ),
            MCPHttpServer(
                name='search',
                url='https://mcp.example.com',
                headers={'X-Tenant': 'abc'},
                bearer_token='token',
            ),
        ]
    )
    servers = bridge.build()
    assert len(servers) == 2

    stdio = captured[0]
    assert stdio['transport'] == 'stdio'
    assert stdio['command'] == 'uvx'
    assert stdio['args'] == ['mcp-filesystem']
    assert stdio['env'] == {'FOO': 'bar'}
    assert stdio['tool_name_prefix'] == 'fs.'
    assert stdio['max_calls_per_minute'] == 10
    assert 'soft_error_handling' not in stdio
    assert stdio['default_tool_args'] == {'root': '/srv'}

    http = captured[1]
    assert http['transport'] == 'http'
    assert http['url'] == 'https://mcp.example.com'
    assert http['headers'] == {'X-Tenant': 'abc', 'Authorization': 'Bearer token'}
    assert 'bearer_token' not in http


def test_mcp_bridge_builds_real_sdk_servers_from_every_spec_field() -> None:
    """Every spec field reaches the real SDK class, which refuses unknown fields."""
    from maivn import MCPServer  # noqa: PLC0415 - the real SDK class, not a fake

    bridge = MCPBridge(
        [
            MCPStdioServer(
                name='fs',
                command='uvx',
                args=('mcp-filesystem',),
                env={'FOO': 'bar'},
                cwd='/srv',
                prefix='fs',
                rate_limit_per_minute=10,
                default_args={'root': '/srv'},
                scopes=('files.read',),
            ),
            MCPHttpServer(
                name='search',
                url='https://mcp.example.com',
                headers={'X-Tenant': 'abc'},
                bearer_token='token',
            ),
        ]
    )

    stdio, http = bridge.build()

    assert isinstance(stdio, MCPServer)
    assert stdio.transport == 'stdio'
    assert stdio.command == 'uvx'
    assert stdio.args == ['mcp-filesystem']
    assert stdio.env == {'FOO': 'bar'}
    assert stdio.working_dir == '/srv'
    assert stdio.tool_name_prefix == 'fs'
    assert stdio.max_calls_per_minute == 10
    assert stdio.default_tool_args == {'root': '/srv'}
    assert isinstance(http, MCPServer)
    assert http.transport == 'http'
    assert http.url == 'https://mcp.example.com'
    assert http.headers == {'X-Tenant': 'abc', 'Authorization': 'Bearer token'}


def test_mcp_bridge_rejects_unknown_spec_subtype(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeMCPServer:
        def __init__(self, **kwargs: Any) -> None:
            pass

    fake_module = type('FakeMaivnModule', (), {'MCPServer': FakeMCPServer})
    monkeypatch.setitem(sys.modules, 'maivn', fake_module)

    bridge = MCPBridge([MCPServerSpec(name='x')])
    with pytest.raises(TypeError):
        bridge.build()
