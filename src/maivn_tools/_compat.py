"""Standard string enums and the two typing aliases needed on Python 3.11.

Pydantic needs typing_extensions.TypedDict before Python 3.12, when the
standard library also added TypeAliasType.
"""

# pyright: strict

from __future__ import annotations

import sys
from enum import StrEnum

__all__ = ['StrEnum', 'TypeAliasType', 'TypedDict']

if sys.version_info >= (3, 12):
    from typing import TypeAliasType, TypedDict
else:
    from typing_extensions import TypeAliasType, TypedDict
