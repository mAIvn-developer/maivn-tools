"""A parameter pydantic cannot render falls back instead of breaking registration (U06-D29)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from maivn import toolify, toolset

from maivn_tools.core.backends import public_tool_members


@toolset(prefix='odd')
class _OddToolSet:
    @toolify
    def run(self, callback: Callable[[int], int], target: NotImportable, count: int = 1) -> Any:  # noqa: F821  # type: ignore[name-defined]
        return None


def test_unrenderable_parameters_fall_back_and_the_rest_still_render() -> None:
    (member,) = public_tool_members(_OddToolSet())

    properties = member.input_schema['properties']
    assert properties['callback'] == {'description': 'callback'}
    assert properties['target'] == {'description': 'target'}
    assert 'count' in properties
    assert member.input_schema['required'] == ['callback', 'target']
