"""The committed record of what every connector exposes matches the package.

Three compact JSON Lines files, one entry per line, sorted keys:

* ``surface.jsonl``: every public module (no underscore in its dotted path) and
  every name it exports (``__all__``, or its own top-level public definitions):
  kind, call signature (parameter names, kinds and defaults), class ancestry,
  public members, enum members, dataclass fields, constants by value.
* ``tools.jsonl``: every ``@toolset`` class, registered through the package's
  own path (:func:`maivn_tools.register_connector`) with placeholder
  credentials: toolset options, provider metadata (auth modes, scopes,
  capabilities), the resolved backend, and per tool the owned contract spec
  (tool id, name, namespace, auth reference, description digest, schema
  digests) plus every ``__maivn_*__`` decorator attribute the SDK reads
  (permissions, destructive, dependencies). Registered OAuth descriptors
  (provider ids, scopes, endpoint URLs, environment-variable names) close it.
* ``schemas.jsonl``: every tool input/output schema and shared ``$defs`` entry
  once, keyed by digest.

Any change to these files changes what agents or the platform see. Regenerate by
running this file with MAIVN_TOOLS_WRITE_SURFACE_SNAPSHOT=1 set and review the
diff: inside a refactor a diff here is a public behavior change.
"""

# pyright: strict

from __future__ import annotations

import ast
import dataclasses
import enum
import hashlib
import importlib
import inspect
import json
import os
import re
import sys
import tempfile
import types
import typing
from pathlib import Path
from typing import Any, cast

import pydantic

from maivn_tools.auth import oauth_descriptor
from maivn_tools.core.backends import TOOLSET_ATTR, backend_snapshot, public_tool_members
from maivn_tools.core.registration import register_connector

from .harness import RecordingTransport, constructor_kwargs, discover_toolset_classes, walk_modules

if typing.TYPE_CHECKING:
    from maivn_tools.core.backends import ToolSetRegistration

HERE = Path(__file__).parent
SURFACE_PATH = HERE / 'surface.jsonl'
TOOLS_PATH = HERE / 'tools.jsonl'
SCHEMAS_PATH = HERE / 'schemas.jsonl'
WRITE_ENV = 'MAIVN_TOOLS_WRITE_SURFACE_SNAPSHOT'

# Text longer than this is recorded by length and digest, not inline.
INLINE_TEXT_LIMIT = 120

_PROTOCOL_DUNDERS = frozenset(
    {
        '__aenter__',
        '__aexit__',
        '__aiter__',
        '__anext__',
        '__bool__',
        '__call__',
        '__contains__',
        '__enter__',
        '__eq__',
        '__exit__',
        '__getitem__',
        '__hash__',
        '__iter__',
        '__len__',
        '__next__',
        '__str__',
    },
)
_ADDRESS = re.compile(r' at 0x[0-9A-Fa-f]+')
_MAIVN_ATTR = re.compile(r'^__maivn_\w+__$')
_PARAMETER_KINDS = {
    inspect.Parameter.POSITIONAL_ONLY: 'pos',
    inspect.Parameter.POSITIONAL_OR_KEYWORD: 'pos_or_kw',
    inspect.Parameter.VAR_POSITIONAL: '*',
    inspect.Parameter.KEYWORD_ONLY: 'kw',
    inspect.Parameter.VAR_KEYWORD: '**',
}


def _is_tools(module: str) -> bool:
    return module == 'maivn_tools' or module.startswith('maivn_tools.')


def _is_public_module(name: str) -> bool:
    return not any(part.startswith('_') for part in name.split('.'))


def _clean_repr(value: object) -> str:
    return _ADDRESS.sub('', repr(value))


def _stdlib_mro(mro: list[str]) -> list[str]:
    """Show the 3.10 ``StrEnum`` backport as the 3.11+ standard class it stands in for."""
    if 'maivn_tools._compat.StrEnum' not in mro:
        return mro
    shown = ['enum.StrEnum' if name == 'maivn_tools._compat.StrEnum' else name for name in mro]
    if 'enum.ReprEnum' not in shown:
        shown.insert(shown.index('enum.Enum'), 'enum.ReprEnum')
    return shown


def _is_type_form(value: object) -> bool:
    return typing.get_origin(value) is not None or type(value).__module__ in {
        'typing',
        'typing_extensions',
    }


def _compact(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), sort_keys=True)


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]


def _is_field_default(field: dataclasses.Field[Any], value: object) -> bool:
    if field.default is not dataclasses.MISSING:
        default: object = field.default
    elif field.default_factory is not dataclasses.MISSING:
        default = field.default_factory()
    else:
        return False
    return type(value) is type(default) and value == default


def _text(value: str | None) -> object:
    """Short text inline; long text (docstrings, descriptions) by length and digest."""
    if value is None or len(value) <= INLINE_TEXT_LIMIT:
        return value
    return {'chars': len(value), 'sha256': _digest(value)}


class _Recorder:
    """Describes objects as JSON values, storing every schema once by digest."""

    def __init__(self, public_names: dict[int, str]) -> None:
        self.public_names = public_names
        self.schemas: dict[str, object] = {}

    def display(self, value: object) -> str:
        public = self.public_names.get(id(value))
        if public is not None:
            return public
        module = cast('str', getattr(value, '__module__', '') or '')
        qualname = cast('str', getattr(value, '__qualname__', type(value).__qualname__))
        return f'{module}.{qualname}'

    def value(self, value: object) -> object:  # noqa: C901, PLR0911 - one branch per value shape
        """Encode a constant, default or decorator attribute deterministically."""
        if value is None or isinstance(value, (bool, int, float, str)):
            return value
        if isinstance(value, enum.Enum):
            return {'enum': f'{self.display(type(value))}.{value.name}'}
        if isinstance(value, (tuple, list)):
            key = 'tuple' if isinstance(value, tuple) else 'list'
            return {key: [self.value(item) for item in cast('tuple[object, ...]', value)]}
        if isinstance(value, (set, frozenset)):
            items = [self.value(item) for item in cast('frozenset[object]', value)]
            return {'set': sorted(items, key=_compact)}
        if isinstance(value, dict):
            pairs = [
                [self.value(key), self.value(item)]
                for key, item in cast('dict[object, object]', value).items()
            ]
            return {'dict': pairs}
        if isinstance(value, re.Pattern):
            return {'pattern': cast('re.Pattern[str]', value).pattern}
        if _is_type_form(value):
            return {'type': _clean_repr(value)}
        if isinstance(value, type):
            return {'class': self.display(value)}
        if dataclasses.is_dataclass(value):
            # Fields still at their declared default are left out: the record names
            # what a connector chose, and the class's defaults are in surface.jsonl
            # (or, for SDK classes, in the SDK's own snapshot).
            return {
                'dataclass': self.display(type(value)),
                'fields': {
                    field.name: self.value(getattr(value, field.name))
                    for field in dataclasses.fields(value)
                    if not _is_field_default(field, getattr(value, field.name))
                },
            }
        if callable(value):
            return {'callable': self.display(value)}
        return {'repr': _clean_repr(value)}

    def signature(self, value: object) -> object:
        """Parameter names, kinds and defaults; annotations are not part of the record."""
        try:
            signature = inspect.signature(cast('Any', value))
        except (TypeError, ValueError):
            return None
        parameters: list[object] = []
        for parameter in signature.parameters.values():
            entry: list[object] = [parameter.name, _PARAMETER_KINDS[parameter.kind]]
            if parameter.default is not inspect.Parameter.empty:
                entry.append(self.value(parameter.default))
            parameters.append(entry)
        return parameters

    def schema(self, schema: object) -> object:
        """Store a JSON schema (and each of its ``$defs``) once; return its digest."""
        if schema is None:
            return None
        body = cast('dict[str, Any]', json.loads(json.dumps(schema)))
        defs = cast('dict[str, object] | None', body.pop('$defs', None))
        if defs:
            body['$defs'] = {name: self.schema(definition) for name, definition in defs.items()}
        digest = _digest(_compact(body))
        self.schemas[digest] = body
        return digest

    def describe(self, value: object, *, path: str) -> dict[str, object]:
        if inspect.ismodule(value):
            return {'kind': 'module', 'name': value.__name__}
        public = self.public_names.get(id(value))
        # Before 3.12 the same `Callable[..., Any]` object is shared by every module that
        # spells it, so identity says nothing about whether one name aliases another.
        shared_generic = sys.version_info < (3, 12) and typing.get_origin(value) is not None
        if public is not None and public != path and not shared_generic:
            return {'kind': 'alias', 'of': public}
        if _is_type_form(value):
            return {'kind': 'type', 'repr': _clean_repr(value)}
        if isinstance(value, type):
            return self.describe_class(value)
        if callable(value):
            return {
                'kind': 'async function' if inspect.iscoroutinefunction(value) else 'function',
                'signature': self.signature(value),
            }
        return {'kind': 'value', 'value': self.value(value)}

    def describe_class(self, cls: type[object]) -> dict[str, object]:
        if not _is_tools(cls.__module__):
            return {'kind': 'external class', 'name': f'{cls.__module__}.{cls.__qualname__}'}
        entry: dict[str, object] = {
            'kind': 'class',
            'mro': _stdlib_mro(
                [self.display(base) for base in cls.__mro__[1:] if base is not object]
            ),
            'abstract': inspect.isabstract(cls),
        }
        if issubclass(cls, enum.Enum):
            entry['kind'] = 'enum'
            entry['members'] = {
                name: self.value(member.value) for name, member in cls.__members__.items()
            }
            return entry
        entry['signature'] = self.signature(cls)
        if issubclass(cls, pydantic.BaseModel):
            entry['kind'] = 'model'
            entry['fields'] = list(cls.model_fields)
            entry['schema'] = self.schema(cls.model_json_schema())
        elif dataclasses.is_dataclass(cls):
            params = cast('Any', cls).__dataclass_params__
            entry['kind'] = 'dataclass'
            entry['dataclass'] = {
                'frozen': params.frozen,
                'eq': params.eq,
                'order': params.order,
                'fields': [self.field(field) for field in dataclasses.fields(cls)],
            }
        entry['members'] = self.members(cls)
        return entry

    def field(self, field: dataclasses.Field[object]) -> list[object]:
        entry: list[object] = [field.name, field.init, bool(getattr(field, 'kw_only', False))]
        if field.default is not dataclasses.MISSING:
            entry.append(self.value(field.default))
        elif field.default_factory is not dataclasses.MISSING:
            entry.append({'factory': self.value(field.default_factory)})
        return entry

    def members(self, cls: type[object]) -> dict[str, object]:
        """Public members the package itself defines on the class or its ancestors."""
        found: dict[str, object] = {}
        for owner in cls.__mro__:
            if not _is_tools(owner.__module__):
                continue
            for name, raw in vars(owner).items():
                if name in found:
                    continue
                if name.startswith('_') and name not in _PROTOCOL_DUNDERS:
                    continue
                if issubclass(cls, pydantic.BaseModel) and (
                    name in cls.model_fields or name == 'model_config'
                ):
                    continue
                found[name] = self.member(raw)
        return dict(sorted(found.items()))

    def member(self, raw: object) -> object:  # noqa: PLR0911 - one branch per descriptor type
        if raw is None:
            return {'kind': 'none'}
        if isinstance(raw, staticmethod):
            return {'kind': 'staticmethod', 'signature': self.signature(raw.__func__)}
        if isinstance(raw, classmethod):
            function = cast('Any', raw).__func__
            return {'kind': 'classmethod', 'signature': self.signature(function)}
        if isinstance(raw, property):
            return {'kind': 'property', 'settable': raw.fset is not None}
        if isinstance(raw, types.MemberDescriptorType):
            return {'kind': 'slot'}
        if type(raw).__name__ == 'cached_property':
            return {'kind': 'cached_property'}
        if inspect.isfunction(raw):
            kind = 'async method' if inspect.iscoroutinefunction(raw) else 'method'
            return {'kind': kind, 'signature': self.signature(raw)}
        if isinstance(raw, type):
            return {'kind': 'nested class', 'class': self.display(raw)}
        return {'kind': 'attribute', 'value': self.value(raw)}


def public_modules() -> list[str]:
    return sorted(name for name in walk_modules() if _is_public_module(name))


def _module_names(module: types.ModuleType) -> list[str]:
    """``__all__`` in order, or the module's own top-level public definitions, sorted."""
    exported = cast('list[str] | None', getattr(module, '__all__', None))
    if exported is not None:
        return list(exported)
    source = Path(cast('str', module.__file__)).read_text(encoding='utf-8')
    type_alias = cast('type[ast.stmt] | None', getattr(ast, 'TypeAlias', None))
    names: set[str] = set()
    for node in ast.parse(source).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif type_alias is not None and isinstance(node, type_alias):  # `type X = ...`, 3.12+
            names.add(cast('Any', node).name.id)
    return sorted(name for name in names if not name.startswith('_'))


def _public_names(modules: list[str]) -> dict[int, str]:
    """Return the first public path of every class and function, in module and export order."""
    names: dict[int, str] = {}
    for module_name in modules:
        module = importlib.import_module(module_name)
        for name in _module_names(module):
            value = getattr(module, name)
            if isinstance(value, type) or inspect.isfunction(value):
                names.setdefault(id(value), f'{module_name}:{name}')
    return names


class _Host:
    """A registration host that keeps the resolved toolset registration."""

    def __init__(self) -> None:
        self.registrations: list[ToolSetRegistration] = []

    def add_tool(self, tool: object) -> object:
        return tool

    def add_toolset_backend(self, registration: ToolSetRegistration) -> None:
        self.registrations.append(registration)


def _tool_lines(recorder: _Recorder, scratch: Path) -> list[str]:
    lines: list[str] = []
    for path, cls in discover_toolset_classes().items():
        toolset = cls(**constructor_kwargs(cls, scratch, RecordingTransport()))
        host = _Host()
        returned = register_connector(host, toolset)
        (registration,) = host.registrations
        assert returned == [registration]
        options = vars(cls)[TOOLSET_ATTR]
        metadata = getattr(toolset, 'metadata', None)
        metadata_record: dict[str, object] | None = None
        if metadata is not None and hasattr(metadata, 'to_dict'):
            metadata_record = cast('dict[str, object]', metadata.to_dict())
            metadata_record['description'] = _text(cast('str', metadata_record['description']))
        # tool_id is '<provider>.<method>' and provider names carry no dots.
        spec_records = {
            spec.tool_id.split('.', 1)[1]: _spec_record(recorder, spec)
            for spec in registration.specs
        }
        assert len(spec_records) == len(registration.specs)
        # Fields every spec of the toolset shares (kind, namespace, version, auth,
        # server, timeout) are recorded once on the toolset line.
        common = _common_fields(list(spec_records.values()))
        lines.append(
            _compact(
                {
                    'toolset': path,
                    'toolset_name': registration.toolset_name,
                    'options': recorder.value(options),
                    'metadata': metadata_record,
                    'backend': cast(
                        'object', json.loads(json.dumps(backend_snapshot(registration)))
                    ),
                    'spec_common': common,
                }
            )
        )
        # The MCP spec carries no description, so the derived one is pinned here.
        descriptions = {
            member.method_name: member.description for member in public_tool_members(toolset)
        }
        for member_name in sorted(dir(toolset)):
            if member_name.startswith('_'):
                continue
            method = getattr(toolset, member_name)
            if not hasattr(method, '__maivn_toolify__'):
                continue
            attributes = {
                name: recorder.value(getattr(method, name))
                for name in sorted(dir(method))
                # The output schema is the spec's output_schema, recorded by digest.
                if _MAIVN_ATTR.match(name) and name != '__maivn_output_schema__'
            }
            spec = spec_records.pop(member_name)
            lines.append(
                _compact(
                    {
                        'tool': f'{path}.{member_name}',
                        'attributes': attributes,
                        'description': _text(descriptions[member_name]),
                        'spec': {key: value for key, value in spec.items() if key not in common},
                    }
                )
            )
        assert not spec_records, f'specs without a decorated method: {sorted(spec_records)}'
    for connector_id in sorted(_registered_descriptors()):
        descriptor = _registered_descriptors()[connector_id]
        lines.append(
            _compact({'oauth_descriptor': connector_id, 'value': recorder.value(descriptor)})
        )
    return lines


def _common_fields(records: list[dict[str, object]]) -> dict[str, object]:
    if not records:
        return {}
    first, *rest = records
    return {
        key: value
        for key, value in first.items()
        if key not in ('tool_id', 'tool_name', 'name', 'input_schema', 'output_schema')
        and all(key in other and _compact(other[key]) == _compact(value) for other in rest)
    }


def _registered_descriptors() -> dict[str, object]:
    # The registry has no public listing; reading it is the only way to see every
    # descriptor the package registers at import time.
    registry = oauth_descriptor._DESCRIPTORS  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    return dict(cast('dict[str, object]', registry))


def _spec_record(recorder: _Recorder, spec: Any) -> dict[str, object]:
    dumped = cast('dict[str, object]', spec.model_dump(mode='json'))
    for key in ('input_schema', 'output_schema'):
        if key in dumped:
            dumped[key] = recorder.schema(dumped[key])
    if 'description' in dumped:
        dumped['description'] = _text(cast('str | None', dumped['description']))
    return dumped


def render() -> tuple[str, str, str]:
    modules = public_modules()
    recorder = _Recorder(_public_names(modules))
    surface: list[str] = []
    for module_name in modules:
        module = importlib.import_module(module_name)
        exported = getattr(module, '__all__', None)
        surface.append(_compact({'module': module_name, 'has_all': exported is not None}))
        for name in _module_names(module):
            path = f'{module_name}:{name}'
            value = getattr(module, name)
            if name == '__version__':
                description: dict[str, object] = {'kind': 'value', 'value': '<release version>'}
            else:
                description = recorder.describe(value, path=path)
            surface.append(_compact({'path': path, **description}))
    with tempfile.TemporaryDirectory() as scratch:
        tools = _tool_lines(recorder, Path(scratch))
    schemas = [
        _compact({'digest': digest, 'schema': body})
        for digest, body in sorted(recorder.schemas.items())
    ]
    return (
        '\n'.join(surface) + '\n',
        '\n'.join(tools) + '\n',
        '\n'.join(schemas) + '\n',
    )


def _keyed(text: str) -> dict[str, str]:
    lines: dict[str, str] = {}
    for line in text.splitlines():
        record = cast('dict[str, object]', json.loads(line))
        key = next(
            (
                record[name]
                for name in ('path', 'module', 'toolset', 'tool', 'oauth_descriptor', 'digest')
                if name in record
            ),
            line,
        )
        lines[str(key)] = line
    return lines


def changed_keys(live: str, committed: str) -> list[str]:
    old, new = _keyed(committed), _keyed(live)
    changed = sorted(key for key in old.keys() | new.keys() if old.get(key) != new.get(key))
    if not changed and live != committed:
        return ['<line order>']
    return changed


def test_every_toolset_class_is_recorded() -> None:
    """A connector added anywhere in the package must join the record."""
    recorded = {
        cast('str', json.loads(line)['toolset'])
        for line in TOOLS_PATH.read_text(encoding='utf-8').splitlines()
        if '"toolset":' in line
    }

    assert set(discover_toolset_classes()) == recorded


def test_every_public_module_is_recorded() -> None:
    """A public module added anywhere in the package must join the record."""
    recorded = {
        cast('str', json.loads(line)['module'])
        for line in SURFACE_PATH.read_text(encoding='utf-8').splitlines()
        if line.startswith('{"has_all"')
    }

    assert set(public_modules()) == recorded


def test_tool_surface_matches_the_snapshot() -> None:
    """Every public name, connector, tool, scope and schema is unchanged."""
    live = dict(zip((SURFACE_PATH, TOOLS_PATH, SCHEMAS_PATH), render(), strict=True))
    if os.environ.get(WRITE_ENV) == '1':
        for path, text in live.items():
            path.write_text(text, encoding='utf-8', newline='\n')

    changed = {
        path.name: changed_keys(text, path.read_text(encoding='utf-8'))
        for path, text in live.items()
    }
    assert not any(changed.values()), (
        f'tool surface changed: {changed}; if intended, rerun with {WRITE_ENV}=1 '
        'and review the diff (a surface change needs orchestrator approval)'
    )
