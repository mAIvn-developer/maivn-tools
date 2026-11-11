"""Atomic file replacement shared by the artifact and document workspaces."""

# pyright: strict

from __future__ import annotations

import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

# Six attempts back off over ~310ms total. Empirically (R5, 2026-08-26): the
# prior 4-attempt/~70ms budget survived a foreign handle held 60ms but lost to
# one held 150ms - scanners and indexers routinely exceed 70ms on larger files.
ATOMIC_REPLACE_ATTEMPTS = 6
ATOMIC_REPLACE_INITIAL_DELAY_SECONDS = 0.01


def replace_with_retry(source: Path, target: Path) -> None:
    """Atomically replace a file, tolerating brief Windows handle locks.

    On Windows, os.replace onto a destination another handle still holds open
    raises PermissionError where POSIX rename succeeds; concurrent handles and
    scanners are expected, so brief contention is retried with doubling delay.
    """
    for attempt in range(ATOMIC_REPLACE_ATTEMPTS):
        try:
            source.replace(target)
            return
        except PermissionError:
            if attempt == ATOMIC_REPLACE_ATTEMPTS - 1:
                raise
            time.sleep(ATOMIC_REPLACE_INITIAL_DELAY_SECONDS * (2**attempt))
