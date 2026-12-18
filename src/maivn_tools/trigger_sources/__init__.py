"""Developer-run trigger sources. No background polling or provider access on import."""

from __future__ import annotations

from pathlib import Path
from maivn.connection_events import TriggerPublisher
from ._state import Journal, SourceError

__all__ = ['SourceError', 'connection_publisher']


def connection_publisher(
    setup: Path, *, project_id: str, connection_id: str, base_url: str
) -> TriggerPublisher:
    """Read an owner-private setup receipt only after checking all destination identifiers."""
    return Journal(
        setup, project_id=project_id, connection_id=connection_id, base_url=base_url
    ).publisher
