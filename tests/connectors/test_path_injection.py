# pyright: strict
"""No caller-supplied value can change which endpoint a tool calls (U06-D2).

Every tool of each connector listed below is driven through the request
recorder of ``tests/contract/tool_surface`` with one string argument at a time
replaced by a hostile value. A request whose path gains a ``.``/``..``
segment, or whose query gains the injected parameter, fails the test; a tool
that refuses the value with ``ValueError`` passes. Every discovered toolset is
checked, so a new connector is covered without being listed.
"""

from __future__ import annotations

import functools
import urllib.parse
from pathlib import Path

import pytest

from maivn_tools.core.backends import public_tool_members
from tests.contract.tool_surface import test_tool_requests_snapshot as recorder
from tests.contract.tool_surface.arguments import CONSTRUCTOR_SETTINGS, RESPONSE_BODIES
from tests.contract.tool_surface.harness import constructor_kwargs, discover_toolset_classes

# Every HTTP toolset; the recorder's NOT_DRIVEN ones make no requests to check.
TOOLSETS = sorted(
    cls.__name__
    for cls in discover_toolset_classes().values()
    if cls.__name__ not in recorder.NOT_DRIVEN
)
HOSTILE = ('../../admin?injected=1#f', 'a/../../b', '..')

# The recorder's helpers are module-private; this test is their second user.
_Clock = recorder._Clock  # pyright: ignore[reportPrivateUsage]  # noqa: SLF001
_BudgetTransport = recorder._BudgetTransport  # pyright: ignore[reportPrivateUsage]  # noqa: SLF001
_tool_arguments = recorder._tool_arguments  # pyright: ignore[reportPrivateUsage]  # noqa: SLF001
_outcome = recorder._outcome  # pyright: ignore[reportPrivateUsage]  # noqa: SLF001


def _dot_segment(path: str) -> bool:
    return any(part in {'.', '..'} for part in path.split('/'))


@pytest.mark.parametrize('name', TOOLSETS)
def test_hostile_ids_never_change_the_endpoint(
    name: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (cls,) = [cls for cls in discover_toolset_classes().values() if cls.__name__ == name]
    monkeypatch.chdir(tmp_path)
    clock = _Clock()
    monkeypatch.setattr(recorder.time, 'sleep', clock.sleep)
    transport = _BudgetTransport(body=RESPONSE_BODIES.get(name, b'{}'))
    toolset = cls(
        **{**constructor_kwargs(cls, tmp_path, transport), **CONSTRUCTOR_SETTINGS.get(name, {})}
    )
    escapes: list[str] = []
    for member in public_tool_members(toolset):
        function = getattr(toolset, member.method_name)
        baseline = _tool_arguments(name, member.method_name, member.input_schema, full=True)
        for argument, value in baseline.items():
            if not isinstance(value, str):
                continue
            for hostile in HOSTILE:
                transport.requests.clear()
                clock.reset()
                _outcome(functools.partial(function, **{**baseline, argument: hostile}))
                for request in transport.requests:
                    parts = urllib.parse.urlsplit(request.url)
                    if _dot_segment(parts.path) or 'injected' in parts.query or parts.fragment:
                        escapes.append(
                            f'{member.method_name}({argument}={hostile!r}) -> {request.url}'
                        )
    assert escapes == []
