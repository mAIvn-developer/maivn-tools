"""Interpreter-version compatibility shims for the Python 3.10 floor.

``enum.StrEnum`` arrived in Python 3.11. This package supports 3.10, so every
string enum imports :class:`StrEnum` from here. On 3.11 and newer the name is the
standard library class itself; on 3.10 it is a small backport with the same
``__str__``, ``__format__``, ``auto()`` and construction rules, so ``str(member)``,
``format(member)``, f-strings, JSON output, equality and hashing give the same
results on every supported interpreter.

Pydantic needs ``typing_extensions.TypedDict`` for a typed dictionary used in a model
on Python before 3.12, and ``type X = ...`` needs 3.12. :class:`TypedDict` and
:class:`TypeAliasType` are the ``typing`` classes from 3.12, so interpreters that have
them keep exactly those objects, and the ``typing_extensions`` backports serve the rest.
"""

# pyright: strict

from __future__ import annotations

import sys

__all__ = ['StrEnum', 'TypeAliasType', 'TypedDict']

if sys.version_info >= (3, 12):
    from typing import TypeAliasType, TypedDict
else:
    from typing_extensions import TypeAliasType, TypedDict

if sys.version_info >= (3, 11):
    from enum import StrEnum
else:
    from enum import Enum

    from typing_extensions import Self

    class StrEnum(str, Enum):  # noqa: UP042 - the stdlib class does not exist on 3.10
        """Backport of ``enum.StrEnum`` (Python 3.11) for Python 3.10."""

        def __new__(cls, *values: object) -> Self:
            """Create a member from a string, or from ``str()`` arguments."""
            if len(values) > 3:  # noqa: PLR2004 - str(object, encoding, errors)
                message = f'too many arguments for str(): {values!r}'
                raise TypeError(message)
            if len(values) == 1 and not isinstance(values[0], str):
                message = f'{values[0]!r} is not a string'
                raise TypeError(message)
            if len(values) >= 2 and not isinstance(values[1], str):  # noqa: PLR2004
                message = f'encoding must be a string, not {values[1]!r}'
                raise TypeError(message)
            if len(values) == 3 and not isinstance(values[2], str):  # noqa: PLR2004
                message = f'errors must be a string, not {values[2]!r}'
                raise TypeError(message)
            value = str(*values)
            member = str.__new__(cls, value)
            member._value_ = value
            return member

        def __str__(self) -> str:
            """Return the plain string value."""
            return str.__str__(self)

        def __format__(self, format_spec: str) -> str:
            """Format as the plain string value."""
            return str.__format__(str(self), format_spec)

        @staticmethod
        def _generate_next_value_(
            name: str,
            start: int,
            count: int,
            last_values: list[str],
        ) -> str:
            """Return the lower-cased member name for ``auto()``."""
            return name.lower()
