"""Display formatting shared by the compact summaries connectors return."""

# pyright: strict

from __future__ import annotations

from typing import Any, cast


def format_amount(amount: object, currency: object) -> str:
    """Format a decimal amount as ``"12.34 USD"``.

    ``None`` and non-numeric amounts give ``''``; a missing currency gives
    the bare number. The currency code is upper-cased.
    """
    if amount is None:
        return ''
    try:
        amount_float = float(cast('Any', amount))
    except (TypeError, ValueError):
        return ''
    code = str(currency or '').upper()
    return f'{amount_float:.2f} {code}'.strip()


def short_sha(sha: object, length: int = 7) -> str:
    """Return the first ``length`` characters of a commit SHA, or ``''`` when it is not text."""
    return sha[:length] if isinstance(sha, str) else ''


def format_money_object(money: object) -> str:
    """Format a ``{"amount": <minor units>, "currency": "USD"}`` object as ``"12.34 USD"``.

    Anything that is not such an object, or whose amount is not an integer, gives ``''``.
    """
    if not isinstance(money, dict):
        return ''
    mapping = cast('dict[str, Any]', money)
    amount: Any = mapping.get('amount')
    if amount is None:
        return ''
    currency: Any = mapping.get('currency') or ''
    try:
        amount_int = int(str(amount))
    except (TypeError, ValueError):
        return ''
    return f'{amount_int / 100:.2f} {currency}'.strip()
