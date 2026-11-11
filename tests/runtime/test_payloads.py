# pyright: strict
from __future__ import annotations

import pytest

from maivn_tools.runtime._payloads import require, without_none


def test_without_none_drops_only_none_and_keeps_order() -> None:
    values: dict[str, object] = {'b': 0, 'a': None, 'c': '', 'd': False, 'e': [], 'f': 'x'}

    result = without_none(values)

    assert list(result.items()) == [('b', 0), ('c', ''), ('d', False), ('e', []), ('f', 'x')]


def test_without_none_returns_a_new_dict() -> None:
    values: dict[str, int | None] = {'a': 1}

    result = without_none(values)
    result['b'] = 2

    assert values == {'a': 1}


def test_require_accepts_truthy_values() -> None:
    require(a='x', b=[1], c=1)


@pytest.mark.parametrize(
    ('values', 'message'),
    [
        ({'base_id': ''}, 'base_id is required'),
        ({'base_id': 'b', 'name': None}, 'base_id and name are required'),
        ({'base_id': 'b', 'name': 'n', 'fields': []}, 'base_id, name, and fields are required'),
        ({'a': 0, 'b': 'x', 'c': 'y', 'd': 'z'}, 'a, b, c, and d are required'),
    ],
)
def test_require_names_every_argument_when_any_is_empty(
    values: dict[str, object], message: str
) -> None:
    with pytest.raises(ValueError, match=f'^{message}$'):
        require(**values)
