"""Request-building helpers shared by every connector.

Connectors send optional arguments only when the caller supplied them, and
reject missing required arguments with one message shape. These helpers are
the single implementation of both.
"""

# pyright: strict

from __future__ import annotations

from typing import TYPE_CHECKING, Any, TypeVar, cast
from urllib.parse import urlencode

if TYPE_CHECKING:
    from collections.abc import Mapping


_V = TypeVar('_V')


def without_none(values: Mapping[str, _V | None]) -> dict[str, _V]:
    """Return ``values`` without the ``None`` entries, in their original order."""
    return {key: value for key, value in values.items() if value is not None}


FORM_CONTENT_TYPE = 'application/x-www-form-urlencoded'


def form_body(fields: Mapping[str, object]) -> bytes:
    """Encode ``fields`` as an ``application/x-www-form-urlencoded`` body.

    Sequence values repeat their key, as form encoding does for lists.
    """
    return urlencode(fields, doseq=True).encode('utf-8')


def require(**values: object) -> None:
    """Raise ``ValueError`` naming every argument when any of them is empty.

    The message lists all the arguments, not only the empty ones:
    ``'a is required'``, ``'a and b are required'``, ``'a, b, and c are required'``.
    """
    if all(values.values()):
        return
    names = list(values)
    if len(names) == 1:
        message = f'{names[0]} is required'
    elif len(names) == 2:
        message = f'{names[0]} and {names[1]} are required'
    else:
        message = f'{", ".join(names[:-1])}, and {names[-1]} are required'
    raise ValueError(message)


def dict_items(value: object) -> list[dict[str, Any]]:
    """Return the JSON-object entries of ``value`` when it is a list, else ``[]``."""
    if not isinstance(value, list):
        return []
    return [
        cast('dict[str, Any]', item)
        for item in cast('list[object]', value)
        if isinstance(item, dict)
    ]


def as_dict(value: Any) -> dict[str, Any]:
    """Return ``value`` as a JSON object when it is a ``dict``, else ``{}``."""
    return cast('dict[str, Any]', value) if isinstance(value, dict) else {}


def as_list(value: Any) -> list[Any]:
    """Return ``value`` as a JSON array when it is a ``list``, else ``[]``."""
    return cast('list[Any]', value) if isinstance(value, list) else []
