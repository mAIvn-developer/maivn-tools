# pyright: strict
"""String enums behave the same on every supported interpreter (3.10 floor)."""

from __future__ import annotations

import enum
import json
import sys
from enum import auto
from typing import Any, cast

import pytest

from maivn_tools import AuthMode
from maivn_tools._compat import StrEnum
from maivn_tools.files.transfers import TransferStatus


class _Color(StrEnum):
    RED = 'red'
    DARK_BLUE = auto()


@pytest.mark.parametrize(
    ('member', 'text'),
    [
        (AuthMode.OAUTH2_PKCE, 'oauth2_pkce'),
        (TransferStatus.SUCCEEDED, 'succeeded'),
        (_Color.RED, 'red'),
        (_Color.DARK_BLUE, 'dark_blue'),
    ],
)
def test_str_format_fstring_json_equality_and_hash_use_the_plain_value(
    member: StrEnum, text: str
) -> None:
    assert str(member) == text
    assert format(member) == text
    assert format(member, '>20') == f'{text:>20}'
    assert f'{member}' == text
    assert f'{member!s}' == text
    assert '%s' % member == text  # noqa: UP031
    assert json.dumps({'value': member}) == json.dumps({'value': text})
    assert member == text
    assert hash(member) == hash(text)
    assert {text: 1}[member] == 1
    assert isinstance(member, str)
    assert member.value == text
    assert type(member.value) is str


def test_auto_generates_the_lower_cased_member_name() -> None:
    assert _Color.DARK_BLUE.value == 'dark_blue'
    assert _Color('dark_blue') is _Color.DARK_BLUE


def test_repr_names_the_member_and_its_value() -> None:
    assert repr(_Color.RED) == "<_Color.RED: 'red'>"


def test_lookup_by_value_and_unknown_value() -> None:
    assert _Color('red') is _Color.RED
    with pytest.raises(ValueError, match='is not a valid'):
        _Color('green')


def test_a_non_string_member_value_is_refused() -> None:
    with pytest.raises(TypeError, match='is not a string'):
        StrEnum('_Bad', cast('Any', {'ONE': 1}))


def test_the_standard_class_is_used_where_it_exists() -> None:
    if sys.version_info >= (3, 11):
        assert StrEnum is enum.StrEnum
    else:
        assert StrEnum.__module__ == 'maivn_tools._compat'
