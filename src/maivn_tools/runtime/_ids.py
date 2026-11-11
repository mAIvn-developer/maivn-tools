"""Identifier selection shared by connectors whose write tools accept an ID or a record."""

# pyright: strict

from __future__ import annotations

from typing import Any, cast


def select_id_from_value(value: Any, keys: tuple[str, ...]) -> str | None:
    """Return the first usable ID found in a string, integer, dict or list.

    Write tools accept either a raw ID or the record a list/get tool returned.
    Strings are stripped, a non-zero integer becomes its text, a dict is tried
    by ``keys`` first and then by its nested containers, and a list by items.
    Empty strings and zero are rejected. Returns ``None`` when nothing matches.
    """
    if isinstance(value, str):
        text = value.strip()
        return text or None
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value) if value else None
    if isinstance(value, dict):
        mapping = cast('dict[Any, Any]', value)
        for key in keys:
            resolved = select_id_from_value(mapping.get(key), keys)
            if resolved is not None:
                return resolved
        for nested in mapping.values():
            if isinstance(nested, dict | list | tuple):
                resolved = select_id_from_value(nested, keys)
                if resolved is not None:
                    return resolved
        return None
    if isinstance(value, list | tuple):
        for item in cast('list[Any] | tuple[Any, ...]', value):
            resolved = select_id_from_value(item, keys)
            if resolved is not None:
                return resolved
    return None


def coerce_resource_id(candidate: Any, *, field: str) -> str | int:
    """Return a non-empty ID from a raw string/integer or a record's ``field`` or ``id``.

    Raises ``ValueError('<field> is required (got: <type>)')`` otherwise.
    """
    if isinstance(candidate, dict):
        mapping = cast('dict[str, Any]', candidate)
        for key in (field, 'id'):
            value: Any = mapping.get(key)
            if isinstance(value, str | int) and value:
                return value
    if isinstance(candidate, str | int) and candidate:
        return candidate
    type_name = type(cast('object', candidate)).__name__
    raise ValueError(f'{field} is required (got: {type_name})')


def coerce_sku(candidate: Any) -> str:
    """Return a non-empty SKU from a raw string or a record's ``sku``/``product_sku``.

    Raises ``ValueError('sku is required (got: <type>)')`` otherwise.
    """
    if isinstance(candidate, dict):
        mapping = cast('dict[str, Any]', candidate)
        for key in ('sku', 'product_sku'):
            value: Any = mapping.get(key)
            if isinstance(value, str) and value:
                return value
    if isinstance(candidate, str) and candidate:
        return candidate
    type_name = type(cast('object', candidate)).__name__
    raise ValueError(f'sku is required (got: {type_name})')


def coerce_string_id(candidate: Any, *, field: str) -> str:
    """Return a non-empty string ID from text, a record's ``field``/``id`` or a list's head."""
    if isinstance(candidate, str):
        if not candidate:
            raise ValueError(f'{field} is required')
        return candidate
    if isinstance(candidate, dict):
        mapping = cast('dict[str, Any]', candidate)
        for key in (field, 'id'):
            value: Any = mapping.get(key)
            if isinstance(value, str) and value:
                return value
    if isinstance(candidate, list) and candidate:
        return coerce_string_id(cast('list[Any]', candidate)[0], field=field)
    raise ValueError(f'{field} must be a non-empty string (or a resource dict)')


def extract_calendar_id(candidate: Any) -> str:
    """Return a calendar ID from text or a calendar record's ``calendar_id``/``id``."""
    return text_id_from(
        candidate,
        ('calendar_id', 'id'),
        'calendar_id must be a string or dict with an id',
        empty='calendar_id must be a non-empty string',
        missing="calendar dict must contain a non-empty 'calendar_id' or 'id'",
    )


def resolve_text_id(candidate: Any, *, keys: tuple[str, ...], provider: str) -> str:
    """Return the first non-empty string ID in text, a record or a list, depth first.

    A record is tried by ``keys`` and then by its nested containers, a list or
    tuple by items. Raises ``ValueError('could not resolve a <provider> ID ...')``.
    """
    if isinstance(candidate, str) and candidate:
        return candidate
    if isinstance(candidate, dict):
        mapping = cast('dict[str, Any]', candidate)
        for key in keys:
            value: Any = mapping.get(key)
            if isinstance(value, str) and value:
                return value
        for nested in mapping.values():
            if isinstance(nested, dict | list | tuple):
                try:
                    return resolve_text_id(nested, keys=keys, provider=provider)
                except ValueError:
                    continue
    if isinstance(candidate, list | tuple):
        for item in cast('list[Any] | tuple[Any, ...]', candidate):
            try:
                return resolve_text_id(item, keys=keys, provider=provider)
            except ValueError:
                continue
    raise ValueError(f'could not resolve a {provider} ID from the given input')


def text_id_from(
    candidate: Any,
    keys: tuple[str, ...],
    error: str,
    *,
    empty: str | None = None,
    missing: str | None = None,
) -> str:
    """Return a non-empty string ID given as text or under a record's first usable key.

    Raises ``ValueError(empty)`` for ``''``, ``ValueError(missing)`` for a
    record without a non-empty string under ``keys`` and ``ValueError(error)``
    for anything else; ``empty`` and ``missing`` default to ``error``.
    """
    if isinstance(candidate, str):
        if not candidate:
            raise ValueError(error if empty is None else empty)
        return candidate
    if isinstance(candidate, dict):
        mapping = cast('dict[str, Any]', candidate)
        for key in keys:
            value: Any = mapping.get(key)
            if isinstance(value, str) and value:
                return value
        raise ValueError(error if missing is None else missing)
    raise ValueError(error)
