"""Shared harness for the tool-surface and request snapshots.

Both snapshots need every connector the package ships, constructed hermetically:
placeholder credentials, a recording transport in place of the network, and a
scratch directory for the file-backed toolsets. Nothing here reaches a real
service; the transport answers every request itself.
"""

# pyright: strict

from __future__ import annotations

import importlib
import inspect
import json
import pkgutil
import typing
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, cast

import maivn_tools
from maivn_tools.core.backends import TOOLSET_ATTR
from maivn_tools.runtime.http import HttpRequest, HttpResponse, HttpTransport

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# Placeholder credential values are recognisable and constant, so a recorded
# Authorization header pins the auth scheme without carrying a secret.
PLACEHOLDER = 'placeholder'


def _never_called(*_args: object, **_kwargs: object) -> object:
    message = 'the snapshot harness never opens a database or mail connection'
    raise AssertionError(message)


# Constructor arguments for connectors whose credentials are all optional but
# one of them is required (or that validate a combination). Keyed by class
# name; values are added to the generic placeholders.
CONSTRUCTOR_OVERRIDES: dict[str, dict[str, object]] = {
    'BitbucketToolSet': {'token': f'{PLACEHOLDER}-token'},
    'CustomerIOToolSet': {
        'track_site_id': f'{PLACEHOLDER}-site',
        'track_api_key': f'{PLACEHOLDER}-track-key',
        'app_api_key': f'{PLACEHOLDER}-app-key',
    },
    # URL settings must be https URLs on a valid host (U06-D5).
    'GrafanaToolSet': {'base_url': 'https://grafana.example.test'},
    'IMAPToolSet': {'client_factory': _never_called},
    'KubernetesToolSet': {'api_server': 'https://k8s.example.test'},
    'LookerToolSet': {'base_url': 'https://looker.example.test'},
    'MetabaseToolSet': {'base_url': 'https://metabase.example.test'},
    'OktaToolSet': {'org_url': 'https://acme.okta.example.test'},
    'WorkdayToolSet': {'tenant_url': 'https://wd.example.test'},
    'MySQLToolSet': {'connection_factory': _never_called},
    'PostgresToolSet': {'connection_factory': _never_called},
    'PostmarkToolSet': {
        'server_token': f'{PLACEHOLDER}-server-token',
        'account_token': f'{PLACEHOLDER}-account-token',
    },
    'SMTPToolSet': {'client_factory': _never_called, 'sender': 'sender@example.test'},
    'SQLServerToolSet': {'connection_factory': _never_called},
    'SegmentToolSet': {
        'write_key': f'{PLACEHOLDER}-write-key',
        'public_api_token': f'{PLACEHOLDER}-public-token',
    },
    'ZendeskToolSet': {'subdomain': f'{PLACEHOLDER}-subdomain'},
}


def walk_modules() -> list[str]:
    """Import and return every module of the package, in walk order."""
    names = ['maivn_tools']
    for info in pkgutil.walk_packages(maivn_tools.__path__, 'maivn_tools.'):
        importlib.import_module(info.name)
        names.append(info.name)
    return names


def discover_toolset_classes() -> dict[str, type[object]]:
    """Return every ``@toolset`` class defined anywhere in the package, by path."""
    found: dict[str, type[object]] = {}
    for module_name in walk_modules():
        module = importlib.import_module(module_name)
        for value in vars(module).values():
            if (
                inspect.isclass(value)
                and value.__module__ == module_name
                and TOOLSET_ATTR in vars(value)
            ):
                found[f'{module_name}:{value.__qualname__}'] = value
    return dict(sorted(found.items()))


def _placeholder_for(name: str, annotation: object, scratch: Path) -> object:
    text = str(annotation)
    if 'PathLike' in text or 'Path' in text:
        target = scratch / name
        target.mkdir(parents=True, exist_ok=True)
        return target
    if annotation is int:
        return 1
    if annotation is float:
        return 1.0
    if annotation is bool:
        return False
    return f'{PLACEHOLDER}-{name.replace("_", "-")}'


def constructor_kwargs(
    cls: type[object],
    scratch: Path,
    transport: HttpTransport | None,
) -> dict[str, object]:
    """Return placeholders for every required constructor argument, plus the transport."""
    init = cast('Callable[..., object]', cls.__init__)
    signature = inspect.signature(init)
    hints = typing.get_type_hints(init)
    kwargs: dict[str, object] = {}
    for name, parameter in signature.parameters.items():
        if name == 'self' or parameter.kind in (
            inspect.Parameter.VAR_POSITIONAL,
            inspect.Parameter.VAR_KEYWORD,
        ):
            continue
        if parameter.default is inspect.Parameter.empty:
            kwargs[name] = _placeholder_for(name, hints.get(name, parameter.annotation), scratch)
    if transport is not None and 'transport' in signature.parameters:
        kwargs['transport'] = transport
    kwargs.update(CONSTRUCTOR_OVERRIDES.get(cls.__name__, {}))
    return kwargs


@dataclass
class RecordingTransport(HttpTransport):
    """Answer every request with one canned response and remember the request."""

    status: int = 200
    body: bytes = b'{}'
    headers: dict[str, str] = field(default_factory=lambda: {'Content-Type': 'application/json'})
    requests: list[HttpRequest] = field(default_factory=lambda: cast('list[HttpRequest]', []))

    def send(self, request: HttpRequest) -> HttpResponse:
        self.requests.append(
            HttpRequest(
                method=request.method,
                url=request.url,
                headers=dict(request.headers),
                params=dict(request.params),
                json=_copy_json(request.json),
                data=request.data,
                timeout=request.timeout,
            )
        )
        return HttpResponse(
            status=self.status, headers=dict(self.headers), body=self.body, url=request.url
        )


def _copy_json(value: Any) -> Any:
    if value is None:
        return None
    try:
        return json.loads(json.dumps(value))
    except (TypeError, ValueError):
        return value
