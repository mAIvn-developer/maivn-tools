# pyright: strict
"""Shared summary and payload coercions that replaced per-connector copies (U06)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.runtime._payloads import as_dict, as_list
from maivn_tools.runtime._summaries import format_amount, format_money_object, short_sha


@pytest.mark.parametrize(
    ('amount', 'currency', 'expected'),
    [
        (12.5, 'usd', '12.50 USD'),
        ('3', 'eur', '3.00 EUR'),
        (5, None, '5.00'),
        (5, '', '5.00'),
        (-1.005, 'gbp', '-1.00 GBP'),
        (0, 'jpy', '0.00 JPY'),
        (None, 'usd', ''),
        ('abc', 'usd', ''),
        (object(), 'usd', ''),
    ],
)
def test_format_amount(amount: Any, currency: Any, expected: str) -> None:
    assert format_amount(amount, currency) == expected


def test_short_sha_truncates_text_and_rejects_everything_else() -> None:
    sha = '0123456789abcdef'
    assert short_sha(sha) == '0123456'
    assert short_sha(sha, 8) == '01234567'
    assert short_sha('abc') == 'abc'
    assert short_sha('') == ''
    assert short_sha(None) == ''
    assert short_sha(1234567890) == ''


def test_as_dict_and_as_list_keep_only_their_own_type() -> None:
    mapping = {'a': 1}
    items = [1, 2]
    assert as_dict(mapping) is mapping
    assert as_list(items) is items
    for other in (None, 'x', 1, (1,), items):
        assert as_dict(other) == {}
    for other in (None, 'x', 1, (1,), mapping):
        assert as_list(other) == []


@pytest.mark.parametrize(
    ('money', 'expected'),
    [
        ({'amount': 1234, 'currency': 'USD'}, '12.34 USD'),
        ({'amount': '-5', 'currency': 'EUR'}, '-0.05 EUR'),
        ({'amount': 100}, '1.00'),
        ({'amount': 100, 'currency': None}, '1.00'),
        ({'amount': None, 'currency': 'USD'}, ''),
        ({'amount': '1.5', 'currency': 'USD'}, ''),
        ({'currency': 'USD'}, ''),
        ('12.34 USD', ''),
        (None, ''),
    ],
)
def test_format_money_object(money: object, expected: str) -> None:
    assert format_money_object(money) == expected
