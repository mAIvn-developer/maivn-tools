# pyright: strict
"""Characterization tests for ``maivn_tools.core.backends``.

Toolsets here are plain classes whose methods carry the toolify marker
attribute directly, so the module is exercised without the SDK decorators:
provider naming fallbacks, auth-scheme mapping to vault references, tool
naming and description precedence, input-schema derivation edge cases, spec
lookup, backend snapshots and the MCP executor's outcome mapping.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from types import SimpleNamespace
from typing import Any, cast

import pytest
from maivn_contracts.tools import (
    ErrorToolOutcome,
    FunctionToolSpec,
    MCPRegistryServerRef,
    MCPServerRef,
    MCPToolSpec,
    OkToolOutcome,
    SystemToolSpec,
    ToolCall,
    ToolCallLineage,
    ToolSpecRef,
)

import maivn_tools.core.backends as backends_module
from maivn_tools.core import (
    AuthMode,
    MCPToolBackendExecutor,
    MCPToolSetBackend,
    NativeToolSetBackend,
    ProviderMetadata,
    backend_snapshot,
    public_tool_members,
    resolve_toolset_backend,
    spec_ref_for,
    toolset_contract_specs,
)
from maivn_tools.core.backends import (
    CONTRACT_VERSION,
    DEFAULT_TIMEOUT_MS,
    OUTPUT_SCHEMA_ATTR,
    TOOL_DEPENDENCIES_ATTR,
    TOOLIFY_ATTR,
    TOOLSET_ATTR,
    namespace_for,
    provider_name_for,
)

# MARK: Fixture helpers


def _tool(
    name: str | None = None, description: str | None = None
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    def mark(fn: Callable[..., Any]) -> Callable[..., Any]:
        setattr(fn, TOOLIFY_ATTR, SimpleNamespace(name=name, description=description))
        return fn

    return mark


def _metadata(name: str, *modes: AuthMode) -> ProviderMetadata:
    return ProviderMetadata(name=name, display_name=name.title(), version='1.0.0', auth_modes=modes)


class AcmeCrmToolSet:
    __maivn_toolset__ = SimpleNamespace(prefix='acme-crm')
    metadata = _metadata('acme_crm', AuthMode.OAUTH2_AUTH_CODE)

    @_tool()
    def list_deals(self, stage: str, limit: int = 10) -> dict[str, Any]:
        """List deals.

        Second paragraph.
        """
        return {}

    @_tool(name='find person!', description='Search people by email.')
    def search(self, email: str) -> dict[str, Any]:
        return {}

    @_tool()
    def ping(self) -> dict[str, Any]:
        return {}

    def helper(self) -> None:
        """Not a tool."""

    @_tool()
    def _hidden(self) -> None:
        return None


# MARK: Provider naming


def test_provider_name_from_provider_metadata_is_normalized() -> None:
    class T:
        metadata = _metadata('My-Provider.v2', AuthMode.BEARER)

    assert provider_name_for(T()) == 'my_provider_v2'


def test_provider_name_from_metadata_like_object() -> None:
    class T:
        metadata = SimpleNamespace(name='Linear App')

    assert provider_name_for(T()) == 'linear_app'


def test_provider_name_falls_back_to_prefix_then_class_name() -> None:
    class WithPrefix:
        __maivn_toolset__ = SimpleNamespace(prefix='Zen-Desk')
        metadata = SimpleNamespace(name='')

    class AcmeCRMToolSet:
        pass

    class Plain:
        __maivn_toolset__ = SimpleNamespace(prefix='')

    assert provider_name_for(WithPrefix()) == 'zen_desk'
    assert provider_name_for(AcmeCRMToolSet()) == 'acmecrm'
    assert provider_name_for(Plain()) == 'plain'


@pytest.mark.parametrize(
    ('raw', 'expected'),
    [('9lives', 'tool_9lives'), ('___', 'tool'), ('__Mixed Case__', 'mixed_case')],
)
def test_provider_name_identifier_rules(raw: str, expected: str) -> None:
    class T:
        metadata = SimpleNamespace(name=raw)

    assert provider_name_for(T()) == expected


def test_namespace_replaces_underscores() -> None:
    assert namespace_for('google_workspace') == 'maivn-tools.google-workspace'
    assert namespace_for('github') == 'maivn-tools.github'


# MARK: Auth references


@pytest.mark.parametrize(
    ('mode', 'scheme'),
    [
        (AuthMode.API_KEY, 'api_key'),
        (AuthMode.BEARER, 'bearer'),
        (AuthMode.BASIC, 'basic'),
        (AuthMode.OAUTH2_AUTH_CODE, 'oauth'),
        (AuthMode.OAUTH2_CLIENT_CREDENTIALS, 'oauth'),
        (AuthMode.OAUTH2_DEVICE_CODE, 'oauth'),
        (AuthMode.OAUTH2_PKCE, 'oauth'),
        (AuthMode.SERVICE_ACCOUNT, 'custom'),
        (AuthMode.CUSTOM, 'custom'),
    ],
)
def test_first_auth_mode_maps_to_vault_reference(mode: AuthMode, scheme: str) -> None:
    class T:
        metadata = _metadata('acme', mode, AuthMode.BEARER)

    backend = resolve_toolset_backend(T())
    assert backend.credential_ref is not None
    assert backend.credential_ref.scheme == scheme
    assert backend.credential_ref.secret_ref == 'vault://connectors/acme'


@pytest.mark.parametrize(
    'metadata',
    [
        _metadata('acme', AuthMode.NONE, AuthMode.BEARER),
        _metadata('acme'),
        SimpleNamespace(name='acme', auth_modes=()),
        SimpleNamespace(name='acme'),
        None,
    ],
)
def test_no_credential_reference_without_a_usable_auth_mode(metadata: object) -> None:
    class T:
        pass

    toolset = T()
    setattr(toolset, 'metadata', metadata)  # noqa: B010 - instance attribute fixture
    assert resolve_toolset_backend(toolset).credential_ref is None


def test_metadata_like_object_with_auth_modes_is_honored() -> None:
    class T:
        metadata = SimpleNamespace(name='acme', auth_modes=(AuthMode.BASIC,))

    ref = resolve_toolset_backend(T()).credential_ref
    assert ref is not None
    assert (ref.scheme, ref.secret_ref) == ('basic', 'vault://connectors/acme')


# MARK: Backend selection


def test_official_provider_gets_mcp_backend() -> None:
    backend = resolve_toolset_backend(AcmeCrmToolSet())
    assert isinstance(backend, MCPToolSetBackend)
    assert backend.kind == 'mcp'
    assert backend.namespace == 'maivn-tools.acme-crm'
    assert backend.server_ref == MCPRegistryServerRef(kind='registry', name='acme_crm')


@pytest.mark.parametrize(
    ('name', 'scope'),
    [('duo', 'provider_none'), ('openai', 'provider_none'), ('sqlite', 'platform_primitive')],
)
def test_native_providers_get_native_backend(name: str, scope: str) -> None:
    class T:
        metadata = _metadata(name, AuthMode.API_KEY)

    backend = resolve_toolset_backend(T())
    assert isinstance(backend, NativeToolSetBackend)
    assert backend.kind == 'native'
    assert backend.receiver_scope == scope


# MARK: Tool members


def test_public_tool_members_order_names_and_descriptions() -> None:
    members = public_tool_members(AcmeCrmToolSet())
    assert [m.method_name for m in members] == ['list_deals', 'ping', 'search']
    by_method = {m.method_name: m for m in members}
    assert by_method['list_deals'].tool_name == 'ACME_CRM_list_deals'
    assert by_method['list_deals'].description == 'List deals.\n\nSecond paragraph.'
    assert by_method['search'].tool_name == 'ACME_CRM_find_person'
    assert by_method['search'].description == 'Search people by email.'
    assert by_method['ping'].description == 'Invoke ACME_CRM_ping.'
    assert by_method['ping'].output_schema is None


def test_tool_names_without_prefix_and_with_output_schema() -> None:
    class Bare:
        @_tool(name='')
        def run(self) -> None:
            return None

    output: dict[str, Any] = {'type': 'object', 'properties': {'ok': {'type': 'boolean'}}}
    setattr(Bare.run, OUTPUT_SCHEMA_ATTR, output)  # noqa: B010 - marker attribute fixture
    (member,) = public_tool_members(Bare())
    assert member.tool_name == 'run'
    assert member.output_schema == output


def test_input_schema_required_defaults_and_varargs() -> None:
    class T:
        @_tool()
        def call(self, a: int, b: str = 'x', *rest: int, flag: bool, **extra: Any) -> None:
            return None

        @_tool()
        def noargs(self) -> None:
            return None

        @_tool()
        def untyped(self, thing, other=1) -> None:  # noqa: ANN001  # pyright: ignore[reportMissingParameterType, reportUnknownParameterType]
            return None

    members = {m.method_name: m for m in public_tool_members(T())}
    assert members['call'].input_schema == {
        'type': 'object',
        'properties': {
            'a': {'type': 'integer'},
            'b': {'type': 'string'},
            'flag': {'type': 'boolean'},
        },
        'additionalProperties': False,
        'required': ['a', 'flag'],
    }
    assert members['noargs'].input_schema == {
        'type': 'object',
        'properties': {},
        'additionalProperties': False,
    }
    assert members['untyped'].input_schema == {
        'type': 'object',
        'properties': {'thing': {'description': 'thing'}, 'other': {'description': 'other'}},
        'additionalProperties': False,
        'required': ['thing'],
    }


def test_dependency_arguments_are_excluded() -> None:
    class T:
        @_tool()
        def call(self, query: str, conn: str, secret: str) -> None:
            return None

    setattr(T.call, TOOL_DEPENDENCIES_ATTR, [SimpleNamespace(arg_name='conn'), object()])  # noqa: B010
    setattr(
        T.call, backends_module.PRIVATE_DATA_DEPENDENCIES_ATTR, [SimpleNamespace(arg_name='secret')]
    )  # noqa: B010
    # Only lists are read: a tuple of dependencies is ignored, so 'query' stays published.
    interrupts = (SimpleNamespace(arg_name='query'),)
    setattr(T.call, backends_module.INTERRUPT_DEPENDENCIES_ATTR, interrupts)  # noqa: B010
    (member,) = public_tool_members(T())
    assert list(member.input_schema['properties']) == ['query']
    assert member.input_schema['required'] == ['query']


def test_uninspectable_callable_gets_empty_object_schema() -> None:
    class Opaque:
        __signature__ = 'not a signature'

        def __call__(self) -> None:
            return None

    opaque = Opaque()
    setattr(opaque, TOOLIFY_ATTR, SimpleNamespace(name='opaque', description='Opaque tool.'))  # noqa: B010

    class T:
        pass

    toolset = T()
    setattr(toolset, 'opaque', opaque)  # noqa: B010
    (member,) = public_tool_members(toolset)
    assert member.input_schema == {'type': 'object', 'properties': {}}
    assert member.description == 'Opaque tool.'


class _RefusingAdapter:
    """Stand-in for a pydantic adapter that cannot render any annotation."""

    def __init__(self, annotation: object) -> None:
        message = f'cannot render {annotation!r}'
        raise ValueError(message)


def test_unrenderable_annotations_fall_back_to_builtin_map(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class T:
        @_tool()
        def call(  # noqa: PLR0913 - one parameter per builtin fallback
            self,
            flag: bool,
            count: int,
            ratio: float,
            name: str,
            items: list,  # pyright: ignore[reportMissingTypeArgument, reportUnknownParameterType]
            pair: tuple,  # pyright: ignore[reportMissingTypeArgument, reportUnknownParameterType]
            data: dict,  # pyright: ignore[reportMissingTypeArgument, reportUnknownParameterType]
            other: bytes,
        ) -> None:
            return None

    monkeypatch.setattr(backends_module, 'TypeAdapter', _RefusingAdapter)
    (member,) = public_tool_members(T())
    assert member.input_schema['properties'] == {
        'flag': {'type': 'boolean'},
        'count': {'type': 'integer'},
        'ratio': {'type': 'number'},
        'name': {'type': 'string'},
        'items': {'type': 'array'},
        'pair': {'type': 'array'},
        'data': {'type': 'object'},
        'other': {'description': 'other'},
    }


def test_unresolvable_hints_fall_back_per_parameter(monkeypatch: pytest.MonkeyPatch) -> None:
    def raising_hints(*_args: object, **_kwargs: object) -> dict[str, object]:
        message = 'NotImportable'
        raise NameError(message)

    class T:
        @_tool()
        def call(self, value: int) -> None:
            return None

    monkeypatch.setattr(backends_module, 'get_type_hints', raising_hints)
    (member,) = public_tool_members(T())
    # Without resolved hints the string annotation still renders through pydantic.
    assert member.input_schema['properties'] == {'value': {'type': 'integer'}}


# MARK: Contract specs and registrations


def test_mcp_contract_specs_and_registration_lookup() -> None:
    registration = toolset_contract_specs(AcmeCrmToolSet())
    assert registration.toolset_name == 'AcmeCrmToolSet'
    assert registration.provider_name == 'acme_crm'
    first = registration.specs[0]
    assert isinstance(first, MCPToolSpec)
    assert first.tool_id == 'acme_crm.list_deals'
    assert first.namespace == 'maivn-tools.acme-crm'
    assert first.version == CONTRACT_VERSION == '2026-07-08'
    assert first.timeout_ms == DEFAULT_TIMEOUT_MS == 30000
    assert first.idempotency == 'unknown'
    assert first.schema_policy == 'passthrough'
    assert first.tool_name == 'ACME_CRM_list_deals'
    ref = registration.spec_ref_for('ACME_CRM_find_person')
    assert ref == ToolSpecRef(
        tool_id='acme_crm.search', namespace='maivn-tools.acme-crm', version=CONTRACT_VERSION
    )
    assert spec_ref_for(first) == ToolSpecRef(
        tool_id='acme_crm.list_deals', namespace='maivn-tools.acme-crm', version=CONTRACT_VERSION
    )
    with pytest.raises(KeyError, match='unknown tool name for registration: search'):
        registration.spec_ref_for('search')


def test_native_specs_are_named_by_name_field() -> None:
    class SqliteToolSet:
        metadata = _metadata('sqlite', AuthMode.NONE)
        __maivn_toolset__ = SimpleNamespace(prefix='sqlite')

        @_tool()
        def query(self, sql: str) -> None:
            """Run SQL."""

    class OpenAiToolSet:
        metadata = _metadata('openai', AuthMode.API_KEY)

        @_tool()
        def chat(self) -> None:
            return None

    system = toolset_contract_specs(SqliteToolSet())
    (system_spec,) = system.specs
    assert isinstance(system_spec, SystemToolSpec)
    assert (system_spec.name, system_spec.description) == ('SQLITE_query', 'Run SQL.')
    assert system_spec.auth is None
    assert system.spec_ref_for('SQLITE_query').tool_id == 'sqlite.query'

    function = toolset_contract_specs(OpenAiToolSet())
    (function_spec,) = function.specs
    assert isinstance(function_spec, FunctionToolSpec)
    assert function_spec.name == 'chat'
    assert function_spec.auth is not None
    assert function_spec.auth.secret_ref == 'vault://connectors/openai'


def test_backend_snapshots() -> None:
    mcp = backend_snapshot(toolset_contract_specs(AcmeCrmToolSet()))
    assert mcp == {
        'kind': 'mcp',
        'provider_name': 'acme_crm',
        'namespace': 'maivn-tools.acme-crm',
        'spec_count': 3,
        'server_ref': {'kind': 'registry', 'name': 'acme_crm'},
        'credential_ref': {'scheme': 'oauth', 'secret_ref': 'vault://connectors/acme_crm'},
    }

    class NoAuthMcp:
        metadata = _metadata('acme', AuthMode.NONE)

    class DuoToolSet:
        metadata = _metadata('duo', AuthMode.BASIC)

    class FilesToolSet:
        metadata = _metadata('files', AuthMode.NONE)

    assert backend_snapshot(toolset_contract_specs(NoAuthMcp())) == {
        'kind': 'mcp',
        'provider_name': 'acme',
        'namespace': 'maivn-tools.acme',
        'spec_count': 0,
        'server_ref': {'kind': 'registry', 'name': 'acme'},
    }
    assert backend_snapshot(toolset_contract_specs(DuoToolSet())) == {
        'kind': 'native',
        'provider_name': 'duo',
        'namespace': 'maivn-tools.duo',
        'spec_count': 0,
        'receiver_scope': 'provider_none',
        'credential_ref': {'scheme': 'basic', 'secret_ref': 'vault://connectors/duo'},
    }
    assert backend_snapshot(toolset_contract_specs(FilesToolSet())) == {
        'kind': 'native',
        'provider_name': 'files',
        'namespace': 'maivn-tools.files',
        'spec_count': 0,
        'receiver_scope': 'platform_primitive',
    }


# MARK: MCP executor


class _FakeClient:
    def __init__(self, result: object = None, error: BaseException | None = None) -> None:
        self.result = result
        self.error = error
        self.calls: list[tuple[MCPServerRef, str, dict[str, Any]]] = []

    async def call_tool(
        self, server_ref: MCPServerRef, tool_name: str, arguments: Mapping[str, Any]
    ) -> Any:
        self.calls.append((server_ref, tool_name, dict(arguments)))
        if self.error is not None:
            raise self.error
        return self.result


def _spec_and_call() -> tuple[MCPToolSpec, ToolCall]:
    registration = toolset_contract_specs(AcmeCrmToolSet())
    spec = cast(MCPToolSpec, registration.specs[0])
    call = ToolCall(
        call_id='call-1',
        spec_ref=spec_ref_for(spec),
        arguments={'stage': 'won', 'limit': 2},
        lineage=ToolCallLineage(session_id='session-1', invocation_id='invocation-1'),
    )
    return spec, call


def test_executor_returns_ok_outcome() -> None:
    client = _FakeClient(result={'deals': [1, 2]})
    spec, call = _spec_and_call()
    outcome = asyncio.run(MCPToolBackendExecutor(client).execute(spec, call))
    assert isinstance(outcome, OkToolOutcome)
    assert (outcome.call_id, outcome.status, outcome.result) == ('call-1', 'ok', {'deals': [1, 2]})
    assert outcome.duration_ms >= 0
    assert client.calls == [
        (
            MCPRegistryServerRef(kind='registry', name='acme_crm'),
            'ACME_CRM_list_deals',
            {'stage': 'won', 'limit': 2},
        )
    ]


@pytest.mark.parametrize(
    ('error', 'message'),
    [
        (RuntimeError('server unavailable'), 'server unavailable'),
        (TypeError('bad args'), 'bad args'),
        (ValueError(''), 'ValueError'),
    ],
)
def test_executor_maps_client_errors_to_error_outcome(error: Exception, message: str) -> None:
    spec, call = _spec_and_call()
    outcome = asyncio.run(MCPToolBackendExecutor(_FakeClient(error=error)).execute(spec, call))
    assert isinstance(outcome, ErrorToolOutcome)
    assert outcome.call_id == 'call-1'
    assert outcome.status == 'error'
    assert outcome.duration_ms >= 0
    assert (outcome.error.code, outcome.error.message, outcome.error.retryable) == (
        'mcp_tool_error',
        message,
        False,
    )


def test_executor_lets_other_exceptions_propagate() -> None:
    spec, call = _spec_and_call()
    with pytest.raises(KeyError):
        asyncio.run(MCPToolBackendExecutor(_FakeClient(error=KeyError('x'))).execute(spec, call))


def test_toolset_marker_attribute_name() -> None:
    assert TOOLSET_ATTR == '__maivn_toolset__'
    assert TOOLIFY_ATTR == '__maivn_toolify__'
