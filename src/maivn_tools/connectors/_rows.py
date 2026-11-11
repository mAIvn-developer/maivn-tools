"""Row shaping shared by the SQL database and warehouse connectors."""

# pyright: strict

from __future__ import annotations

from typing import Any, cast


def row_as_tuple(row: Any) -> tuple[Any, ...]:
    """Return a driver row (tuple, list, mapping or other iterable) as a tuple of values."""
    if isinstance(row, tuple):
        return cast('tuple[Any, ...]', row)
    if isinstance(row, list):
        return tuple(cast('list[Any]', row))
    if isinstance(row, dict):
        return tuple(cast('dict[Any, Any]', row).values())
    return tuple(row)


def paginate_summary(
    rows: list[dict[str, Any]],
    *,
    key: str,
    ref_prefix: str,
    max_results: int,
    summary_keys: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Wrap a row list into the standard summary envelope.

    Each summary carries a synthetic ``<ref_prefix>_ref`` and the row, or only
    the ``summary_keys`` the row has when they are given.
    """
    total = len(rows)
    summaries: list[dict[str, Any]] = []
    for index, row in enumerate(rows[:max_results], start=1):
        payload = row if summary_keys is None else {k: row[k] for k in summary_keys if k in row}
        summaries.append({f'{ref_prefix}_ref': f'{ref_prefix}_{index}', **payload})
    return {
        key: summaries,
        'returned': len(summaries),
        'total': total,
        'truncated': total > len(summaries),
    }
