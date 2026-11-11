"""``dict_items`` keeps the JSON-object entries of a list and nothing else."""

from __future__ import annotations

import pytest

from maivn_tools.runtime._payloads import dict_items


def test_keeps_only_object_entries_in_order() -> None:
    assert dict_items([{'a': 1}, 'x', None, 3, [1], {'b': 2}]) == [{'a': 1}, {'b': 2}]


@pytest.mark.parametrize('value', [None, 'text', 7, {'a': 1}, ({'a': 1},), {'a'}])
def test_non_list_gives_empty_list(value: object) -> None:
    assert dict_items(value) == []
