"""Atomic replacement and reads shared by the artifact and document workspaces."""

# pyright: strict

from __future__ import annotations

import time
from typing import TYPE_CHECKING, TypeVar

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

_T = TypeVar('_T')

# Six attempts back off over ~310ms total. Empirically (R5, 2026-08-26): the
# prior 4-attempt/~70ms budget survived a foreign handle held 60ms but lost to
# one held 150ms - scanners and indexers routinely exceed 70ms on larger files.
ATOMIC_REPLACE_ATTEMPTS = 6
ATOMIC_REPLACE_INITIAL_DELAY_SECONDS = 0.01


def retry_permission_errors(operation: Callable[[], _T]) -> _T:
    """Run a file operation, tolerating brief Windows handle locks.

    On Windows, a file another handle holds open or is replacing refuses the
    operation with PermissionError where POSIX succeeds; concurrent handles and
    scanners are expected, so brief contention is retried with doubling delay.
    """
    for attempt in range(ATOMIC_REPLACE_ATTEMPTS - 1):
        try:
            return operation()
        except PermissionError:
            time.sleep(ATOMIC_REPLACE_INITIAL_DELAY_SECONDS * (2**attempt))
    return operation()


def replace_with_retry(source: Path, target: Path) -> None:
    """Atomically replace a file, tolerating brief Windows handle locks.

    os.replace onto a destination another handle still holds open raises
    PermissionError on Windows.
    """
    retry_permission_errors(lambda: source.replace(target))


def read_text_with_retry(path: Path) -> str:
    """Read a manifest while another instance may be replacing it.

    A reader that opens the file in the instant a writer swaps it in is refused
    with PermissionError on Windows (a scanner holding the new file widens the
    window); the writer retries its side, so the reader retries too.
    """
    return retry_permission_errors(lambda: path.read_text(encoding='utf-8'))
