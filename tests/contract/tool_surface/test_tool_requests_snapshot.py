"""The committed record of the HTTP requests every tool sends matches the package.

Each HTTP connector is built with placeholder credentials and a recording
transport (no network), and each of its tools is called twice: once with only
its required arguments and once with every argument, all generated from the
tool's own published input schema. ``requests.jsonl`` records, per call, every
outgoing request (method, URL, ordered query parameters, headers, body) and the
outcome (the result, or the exception type and message). Headers every request
of a connector shares are recorded once on the connector's line.

Connectors that speak no HTTP (files, databases, mail) are listed with the
reason; their behavior is pinned by their own tests.

Clocks, UUIDs and sleeps are frozen so the record is byte-identical on every
run. Any real network use fails the call and shows up in the record.

Regenerate with MAIVN_TOOLS_WRITE_REQUESTS_SNAPSHOT=1 and review the diff:
inside a refactor a diff here is a public behavior change.
"""

# pyright: strict

from __future__ import annotations

import datetime as _dt
import hashlib
import inspect
import json
import os
import random
import re
import time
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest

from maivn_tools.connectors.bluesky import connector as bluesky_connector
from maivn_tools.connectors.generic_api import (
    GenericHttpConnector,
    GraphQLConnector,
    GraphQLOperation,
    HttpEndpoint,
)
from maivn_tools.connectors.partner_hubs.zapier import ZapierConnector
from maivn_tools.core.backends import public_tool_members
from maivn_tools.core.metadata import AuthMode, ProviderMetadata
from maivn_tools.runtime.http import UrllibTransport

from .arguments import (
    CLASS_ARGUMENTS,
    CONSTRUCTOR_SETTINGS,
    OMIT,
    RESPONSE_BODIES,
    TOOL_ARGUMENTS,
)
from .harness import RecordingTransport, constructor_kwargs, discover_toolset_classes

if TYPE_CHECKING:
    from collections.abc import Callable

    from maivn_tools.runtime.http import HttpRequest, HttpResponse

HERE = Path(__file__).parent
REQUESTS_PATH = HERE / 'requests.jsonl'
WRITE_ENV = 'MAIVN_TOOLS_WRITE_REQUESTS_SNAPSHOT'

INLINE_LIMIT = 160
MAX_REQUESTS_PER_CALL = 25
MAX_SLEEPS_PER_CALL = 25
FROZEN_EPOCH = 1_767_323_045.0  # 2026-01-02T03:04:05Z
_ADDRESS = re.compile(r' at 0x[0-9A-Fa-f]+')

NOT_DRIVEN: dict[str, str] = {
    'DocumentsToolSet': 'local files only (no HTTP); pinned by tests/documents',
    'IMAPToolSet': 'IMAP protocol through an injected client factory, not HTTP',
    'ImagesToolSet': 'local rendering through an injected generator, not HTTP',
    'LocalFilesToolSet': 'local filesystem only (no HTTP)',
    'MySQLToolSet': 'database driver through a connection factory, not HTTP',
    'PDFToolSet': 'local files only (no HTTP); pinned by tests/pdf',
    'PostgresToolSet': 'database driver through a connection factory, not HTTP',
    'PresentationsToolSet': 'local files only (no HTTP); pinned by tests/presentations',
    'SMTPToolSet': 'SMTP protocol through an injected client factory, not HTTP',
    'SQLServerToolSet': 'database driver through a connection factory, not HTTP',
    'SQLiteToolSet': 'local database file, not HTTP',
    'WorkbooksToolSet': 'local files only (no HTTP); pinned by tests/workbooks',
}


class _CallBudgetExceeded(BaseException):
    """Stops a tool that keeps polling: a BaseException so connectors cannot swallow it."""


class _NetworkBlocked(BaseException):
    """Raised when a connector bypasses the injected transport."""


class _BudgetTransport(RecordingTransport):
    def send(self, request: HttpRequest) -> HttpResponse:
        if len(self.requests) >= MAX_REQUESTS_PER_CALL:
            raise _CallBudgetExceeded
        return super().send(request)


class _FrozenDatetime(_dt.datetime):
    @classmethod
    def now(cls, tz: _dt.tzinfo | None = None) -> _FrozenDatetime:
        return cls.fromtimestamp(FROZEN_EPOCH, tz=tz)

    @classmethod
    def utcnow(cls) -> _FrozenDatetime:
        return cls.fromtimestamp(FROZEN_EPOCH, tz=_dt.timezone.utc).replace(tzinfo=None)


class _Clock:
    """Deterministic uuid4, time, sleep and random, reset before every tool call."""

    def __init__(self) -> None:
        self.uuids = 0
        self.sleeps = 0

    def reset(self) -> None:
        self.uuids = 0
        self.sleeps = 0
        # MIME boundaries (email.generator) come from the module-level generator.
        random.seed(0)

    def uuid4(self) -> uuid.UUID:
        self.uuids += 1
        return uuid.UUID(int=self.uuids, version=4)

    def sleep(self, _seconds: float) -> None:
        self.sleeps += 1
        if self.sleeps > MAX_SLEEPS_PER_CALL:
            raise _CallBudgetExceeded


# MARK: Argument generation


def _resolve(schema: dict[str, Any], root: dict[str, Any]) -> dict[str, Any]:
    reference = schema.get('$ref')
    if isinstance(reference, str) and reference.startswith('#/$defs/'):
        return _resolve(
            cast('dict[str, Any]', root['$defs'][reference.removeprefix('#/$defs/')]), root
        )
    return schema


def _string_for(name: str, schema: dict[str, Any]) -> str | bytes:  # noqa: PLR0911 - one return per value family
    fmt = schema.get('format')
    lowered = name.lower()
    if fmt == 'binary':
        return f'{lowered}-1'.encode()
    if 'base64' in lowered:
        return 'aGVsbG8='
    if lowered == 'sql':
        return 'SELECT 1'
    if fmt == 'date-time' or lowered.endswith(('_at', '_time', 'datetime', 'timestamp')):
        return '2026-01-02T03:04:05Z'
    if fmt == 'date' or 'date' in lowered:
        return '2026-01-02'
    if fmt == 'email' or 'email' in lowered:
        return 'person@example.test'
    if fmt in ('uri', 'url') or lowered.endswith(('url', 'uri')) or 'webhook' in lowered:
        return 'https://hooks.example.test/target'
    if 'path' in lowered or 'file' in lowered:
        return 'folder/item.txt'
    return f'{lowered.replace("_", "-")}-1'


def _value_for(  # noqa: C901, PLR0911, PLR0912 - one branch per JSON schema shape
    name: str,
    schema: dict[str, Any],
    root: dict[str, Any],
    *,
    full: bool,
    depth: int = 0,
) -> object:
    schema = _resolve(schema, root)
    if 'const' in schema:
        return schema['const']
    if 'enum' in schema:
        return cast('list[object]', schema['enum'])[-1 if full else 0]
    options = cast('list[dict[str, Any]] | None', schema.get('anyOf') or schema.get('oneOf'))
    if options:
        concrete = [option for option in options if _resolve(option, root).get('type') != 'null']
        if concrete:
            return _value_for(name, concrete[0], root, full=full, depth=depth)
        return None
    kind = schema.get('type')
    if kind is None and name.lower().endswith(('_id', '_number', 'id', 'number')):
        # An unannotated identifier: digits survive both string checks and int coercion.
        return '101'
    if isinstance(kind, list):
        kind = next((k for k in cast('list[str]', kind) if k != 'null'), 'string')
    if kind == 'boolean':
        default = schema.get('default')
        return not default if isinstance(default, bool) else True
    if kind == 'integer':
        minimum = schema.get('minimum', schema.get('exclusiveMinimum', 1))
        maximum = schema.get('maximum')
        value = max(2, int(minimum) + 1)
        return min(value, int(maximum)) if isinstance(maximum, int) else value
    if kind == 'number':
        return 1.5
    if kind == 'array':
        items = cast('dict[str, Any]', schema.get('items') or {'type': 'string'})
        if depth > 4:
            return []
        return [_value_for(name.removesuffix('s') or name, items, root, full=full, depth=depth + 1)]
    if kind == 'object':
        properties = cast('dict[str, dict[str, Any]]', schema.get('properties') or {})
        if not properties or depth > 4:
            return {'key': 'value'}
        return _arguments_for(
            {'properties': properties, **schema}, root, full=full, depth=depth + 1
        )
    return _string_for(name, schema)


def _arguments_for(
    schema: dict[str, Any], root: dict[str, Any], *, full: bool, depth: int = 0
) -> dict[str, object]:
    properties = cast('dict[str, dict[str, Any]]', schema.get('properties') or {})
    required = set(cast('list[str]', schema.get('required') or []))
    return {
        name: _value_for(name, property_schema, root, full=full, depth=depth)
        for name, property_schema in properties.items()
        if full or name in required
    }


# MARK: Recording


def _compact(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), sort_keys=True)


def _ordered(value: object) -> str:
    """Bodies keep their key order: it is what goes on the wire."""
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), default=repr)


def _short(text: str) -> object:
    if len(text) <= INLINE_LIMIT:
        return text
    return {'chars': len(text), 'sha256': hashlib.sha256(text.encode()).hexdigest()[:16]}


def _request_record(request: HttpRequest) -> dict[str, object]:
    record: dict[str, object] = {
        'method': request.method,
        'url': request.url,
        'headers': dict(request.headers),
    }
    if request.params:
        record['params'] = _ordered(list(request.params.items()))
    if request.json is not None:
        record['json'] = _short(_ordered(request.json))
    if isinstance(request.data, str):
        # A tool handed the transport text where bytes belong (schema-generated input).
        record['data_text'] = _short(request.data)
    elif request.data is not None:
        try:
            record['data'] = _short(request.data.decode('utf-8'))
        except UnicodeDecodeError:
            record['data'] = {
                'bytes': len(request.data),
                'sha256': hashlib.sha256(request.data).hexdigest()[:16],
            }
    if request.timeout != 30.0:  # noqa: PLR2004 - the client default; anything else is a choice
        record['timeout'] = request.timeout
    return record


def _outcome(call: Callable[[], object]) -> dict[str, object]:
    try:
        result = call()
    except _CallBudgetExceeded:
        return {'stopped': 'call budget exceeded (polling)'}
    except _NetworkBlocked:
        return {'stopped': 'network blocked: the transport was bypassed'}
    except Exception as error:  # noqa: BLE001 - the error is the recorded outcome
        return {'error': type(error).__name__, 'message': _short(_ADDRESS.sub('', str(error)))}
    try:
        return {'result': _short(_ordered(result))}
    except (TypeError, ValueError):
        return {'result_type': type(result).__name__}


def _tool_arguments(
    owner: str, tool: str, schema: dict[str, Any], *, full: bool
) -> dict[str, object]:
    arguments = _arguments_for(schema, schema, full=full)
    for name, value in CLASS_ARGUMENTS.get(owner, {}).items():
        if name in arguments:
            arguments[name] = value
    for name, value in TOOL_ARGUMENTS.get(f'{owner}.{tool}', {}).items():
        if value is OMIT:
            arguments.pop(name, None)
        else:
            arguments[name] = value
    return arguments


def _drive(
    label: str,
    tools: list[tuple[str, Callable[..., object], dict[str, Any]]],
    transport: _BudgetTransport,
    clock: _Clock,
) -> list[dict[str, object]]:
    """Call each tool with required-only and with all arguments; return call records."""
    owner = label.rpartition(':')[2]
    calls: list[dict[str, object]] = []
    for name, function, schema in tools:
        for mode in ('required', 'all'):
            arguments = _tool_arguments(owner, name, schema, full=mode == 'all')
            transport.requests.clear()
            clock.reset()
            outcome = _outcome(lambda function=function, arguments=arguments: function(**arguments))
            calls.append(
                {
                    'call': f'{label}.{name}#{mode}',
                    'outcome': outcome,
                    'requests': [_request_record(request) for request in transport.requests],
                }
            )
    return calls


def _hoist_common_headers(calls: list[dict[str, object]]) -> dict[str, str]:
    requests = [
        cast('dict[str, object]', request)
        for call in calls
        for request in cast('list[object]', call['requests'])
    ]
    if not requests:
        return {}
    first, *rest = (cast('dict[str, str]', request['headers']) for request in requests)
    common = {
        key: value
        for key, value in first.items()
        if all(headers.get(key) == value for headers in rest)
    }
    for request in requests:
        headers = cast('dict[str, str]', request['headers'])
        request['headers'] = {key: value for key, value in headers.items() if key not in common}
    return common


def _toolset_lines(scratch: Path, clock: _Clock) -> list[str]:
    lines: list[str] = []
    for path, cls in discover_toolset_classes().items():
        if cls.__name__ in NOT_DRIVEN:
            lines.append(_compact({'connector': path, 'not_driven': NOT_DRIVEN[cls.__name__]}))
            continue
        transport = _BudgetTransport(body=RESPONSE_BODIES.get(cls.__name__, b'{}'))
        settings = {
            **constructor_kwargs(cls, scratch, transport),
            **CONSTRUCTOR_SETTINGS.get(cls.__name__, {}),
        }
        toolset = cls(**settings)
        tools = [
            (member.method_name, getattr(toolset, member.method_name), member.input_schema)
            for member in public_tool_members(toolset)
        ]
        lines.extend(_connector_lines(path, tools, transport, clock))
        # Which connectors declare an idempotency header (POST/PATCH replay, U06-D37).
        client = getattr(toolset, '_client', None)
        declared = getattr(client, 'idempotency_header', None)
        if declared is not None:
            lines.append(_compact({'connector': f'{path}#idempotency', 'header': declared}))
    return lines


def _connector_lines(
    label: str,
    tools: list[tuple[str, Callable[..., object], dict[str, Any]]],
    transport: _BudgetTransport,
    clock: _Clock,
) -> list[str]:
    calls = _drive(label, tools, transport, clock)
    common = _hoist_common_headers(calls)
    return [
        _compact({'connector': label, 'common_headers': common}),
        *(_compact(call) for call in calls),
    ]


def _builder_lines(clock: _Clock) -> list[str]:
    """Drive the configurable connectors, one representative configuration each."""
    metadata = ProviderMetadata(
        name='example', display_name='Example API', version='0.1.0', auth_modes=(AuthMode.NONE,)
    )
    lines: list[str] = []

    transport = _BudgetTransport()
    generic = GenericHttpConnector(
        metadata=metadata,
        base_url='https://api.example.test',
        transport=transport,
        default_headers={'Accept': 'application/json'},
        endpoints=[
            HttpEndpoint(
                name='get_user', method='GET', path='/users/{user_id}', query_params=('expand',)
            ),
            HttpEndpoint(
                name='create_user',
                method='POST',
                path='/orgs/{org}/users',
                body_params=('name', 'email'),
                static_query={'v': '2'},
                static_headers={'X-Static': 'on'},
            ),
        ],
    )
    generic_schemas: dict[str, dict[str, Any]] = {
        'get_user': {'properties': {'user_id': {}, 'expand': {}}, 'required': ['user_id']},
        'create_user': {
            'properties': {'org': {}, 'name': {}, 'email': {}},
            'required': ['org', 'name'],
        },
    }
    lines.extend(
        _connector_lines(
            'GenericHttpConnector',
            [(tool.__name__, tool, generic_schemas[tool.__name__]) for tool in generic.tools()],
            transport,
            clock,
        )
    )

    transport = _BudgetTransport()
    graphql = GraphQLConnector(
        metadata=metadata,
        endpoint='https://api.example.test/graphql',
        transport=transport,
        operations=[GraphQLOperation(name='viewer', query='query { viewer { id } }')],
    )
    lines.extend(
        _connector_lines(
            'GraphQLConnector',
            [
                (tool.__name__, tool, {'properties': {'variables': {'type': 'object'}}})
                for tool in graphql.tools()
            ],
            transport,
            clock,
        )
    )

    transport = _BudgetTransport()
    zapier = ZapierConnector(
        webhook_urls={'notify': 'https://hooks.zapier.com/hooks/catch/1/abc/'},
        transport=transport,
    )
    lines.extend(
        _connector_lines(
            'ZapierConnector',
            [
                (tool.__name__, tool, {'properties': {'payload': {'type': 'object'}}})
                for tool in zapier.tools()
            ],
            transport,
            clock,
        )
    )
    return lines


def render(monkeypatch: pytest.MonkeyPatch, scratch: Path) -> str:
    clock = _Clock()
    monkeypatch.chdir(scratch)
    monkeypatch.setattr(uuid, 'uuid4', clock.uuid4)
    monkeypatch.setattr(time, 'time', lambda: FROZEN_EPOCH)
    monkeypatch.setattr(time, 'sleep', clock.sleep)
    # SigV4 reads `datetime.datetime.now` through the module, so the module is patched.
    monkeypatch.setattr(_dt, 'datetime', _FrozenDatetime)
    monkeypatch.setattr(bluesky_connector, 'datetime', _FrozenDatetime)

    def blocked(_self: object, _request: object) -> object:
        raise _NetworkBlocked

    monkeypatch.setattr(UrllibTransport, 'send', blocked)
    state = random.getstate()
    try:
        lines = [*_toolset_lines(scratch, clock), *_builder_lines(clock)]
    finally:
        random.setstate(state)
    return '\n'.join(lines) + '\n'


def _keyed(text: str) -> dict[str, str]:
    keyed: dict[str, str] = {}
    for line in text.splitlines():
        record = cast('dict[str, object]', json.loads(line))
        keyed[str(record.get('call') or record.get('connector'))] = line
    return keyed


def test_tool_requests_match_the_snapshot(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Every tool sends the same requests and returns the same outcome."""
    live = render(monkeypatch, tmp_path)
    if os.environ.get(WRITE_ENV) == '1':
        REQUESTS_PATH.write_text(live, encoding='utf-8', newline='\n')
    committed = REQUESTS_PATH.read_text(encoding='utf-8')

    old, new = _keyed(committed), _keyed(live)
    changed = sorted(key for key in old.keys() | new.keys() if old.get(key) != new.get(key))
    if not changed and live != committed:
        changed = ['<line order>']
    assert not changed, (
        f'{len(changed)} recorded calls changed, first: {changed[:10]}; if intended, rerun '
        f'with {WRITE_ENV}=1 and review the diff (a request change needs orchestrator approval)'
    )


def test_every_http_connector_is_driven_or_explained() -> None:
    """A connector without a transport must say why it is not driven, and vice versa."""
    for cls in discover_toolset_classes().values():
        takes_transport = 'transport' in inspect.signature(cls.__init__).parameters
        assert takes_transport != (cls.__name__ in NOT_DRIVEN), cls.__name__
