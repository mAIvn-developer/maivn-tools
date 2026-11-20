"""Persisted manifest workspace used by local file generators."""

# pyright: strict

from __future__ import annotations

import json
import hashlib
import os
import re
import threading
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

from ._atomic import read_text_with_retry, replace_with_retry, retry_permission_errors

_PROCESS_LOCK_GUARD = threading.Lock()
__all__ = [
    'ManifestWorkspace',
    'assert_process_owner',
    'process_lock_for',
    'record_manifest_write',
    'ManifestInspectionStamp',
]
_PROCESS_LOCKS: dict[Path, threading.RLock] = {}
_WRITE_GENERATIONS: dict[Path, int] = {}
_REGISTRY_EPOCH = uuid.uuid4().hex
_PROCESS_BOUNDARY_ERROR = (
    'manifest workspace requires single-process-per-workspace ownership; '
    'create a separate workspace per process'
)
_HANDLE_ID_PATTERN = re.compile(r'[0-9a-f]{32}')


def process_lock_for(workspace_dir: Path) -> threading.RLock:
    """Return the process-local lock for one manifest workspace.

    The lock deliberately coordinates threads only. Exactly one OS process must
    own a workspace directory; there is no file-lock protocol. If multi-process
    workspace sharing becomes a supported runtime topology, this seam must gain
    an inter-process lock and recovery design before that topology is enabled.
    """
    workspace_dir = workspace_dir.resolve()
    with _PROCESS_LOCK_GUARD:
        return _PROCESS_LOCKS.setdefault(workspace_dir, threading.RLock())


def record_manifest_write(path: Path) -> None:
    """Record a successful owned replacement/discard, including edit/revert ABA."""
    with _PROCESS_LOCK_GUARD:
        canonical = path.resolve()
        _WRITE_GENERATIONS[canonical] = _WRITE_GENERATIONS.get(canonical, 0) + 1


@dataclass(frozen=True, slots=True)
class ManifestInspectionStamp:
    path: Path = field(repr=False)
    process_id: int
    epoch: str = field(repr=False)
    generation: int
    digest: str = field(repr=False)
    file_identity: tuple[int, int, int, int] = field(repr=False)


def assert_process_owner(owner_process_id: int) -> None:
    if os.getpid() != owner_process_id:
        raise RuntimeError(_PROCESS_BOUNDARY_ERROR)


class ManifestWorkspace:
    """Atomic JSON manifests beneath an output directory with isolated handles."""

    def __init__(
        self,
        output_dir: str | os.PathLike[str],
        *,
        workspace_name: str,
        id_field: str,
        extension: str,
    ) -> None:
        self.output_dir = Path(output_dir).expanduser().resolve()
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.workspace_dir = self.output_dir / f'.maivn-{workspace_name}'
        self.workspace_dir.mkdir(exist_ok=True)
        self.id_field = id_field
        self.extension = extension
        self._owner_process_id = os.getpid()
        self.lock = process_lock_for(self.workspace_dir)

    def create(self, filename: str, initial: Mapping[str, object]) -> dict[str, str]:
        assert_process_owner(self._owner_process_id)
        self.safe_output_path(filename)
        artifact_id = uuid.uuid4().hex
        handle = {self.id_field: artifact_id, 'filename': filename}
        manifest = {
            'version': 1,
            self.id_field: artifact_id,
            'filename': filename,
            **dict(initial),
        }
        self.write(artifact_id, manifest)
        return handle

    def load(self, handle: Mapping[str, object]) -> dict[str, object]:
        assert_process_owner(self._owner_process_id)
        artifact_id = handle.get(self.id_field)
        filename = handle.get('filename')
        if not isinstance(artifact_id, str) or _HANDLE_ID_PATTERN.fullmatch(artifact_id) is None:
            raise ValueError(f'invalid {self.id_field} handle')
        if not isinstance(filename, str):
            raise ValueError(f'invalid {self.id_field} handle')
        path = self.workspace_dir / f'{artifact_id}.json'
        if not path.is_file():
            raise ValueError(f'unknown {self.id_field}: {artifact_id}')
        manifest = cast('dict[str, object]', json.loads(read_text_with_retry(path)))
        if manifest.get('version') != 1:
            raise ValueError('unsupported manifest version')
        if manifest.get(self.id_field) != artifact_id or filename not in (
            manifest.get('filename'),
            manifest.get('private_handle_filename'),
        ):
            raise ValueError(f'{self.id_field} handle does not match its persisted workspace')
        return manifest

    def write(self, artifact_id: str, manifest: Mapping[str, object]) -> None:
        assert_process_owner(self._owner_process_id)
        with self.lock:
            self._write_locked(artifact_id, manifest)

    def _write_locked(self, artifact_id: str, manifest: Mapping[str, object]) -> None:
        target = self.workspace_dir / f'{artifact_id}.json'
        temporary = self.workspace_dir / f'.{artifact_id}.{uuid.uuid4().hex}.tmp'
        try:
            temporary.write_text(
                json.dumps(
                    dict(manifest), ensure_ascii=False, sort_keys=True, separators=(',', ':')
                )
                + '\n',
                encoding='utf-8',
            )
            replace_with_retry(temporary, target)
            record_manifest_write(target)
        finally:
            temporary.unlink(missing_ok=True)

    def discard(self, handle: Mapping[str, object]) -> None:
        assert_process_owner(self._owner_process_id)
        artifact_id = handle.get(self.id_field)
        if isinstance(artifact_id, str) and _HANDLE_ID_PATTERN.fullmatch(artifact_id):
            with self.lock:
                path = self.workspace_dir / f'{artifact_id}.json'
                if path.exists():
                    path.unlink()
                    record_manifest_write(path)

    def _inspection_stamp(self, handle: Mapping[str, object]) -> ManifestInspectionStamp:
        """Read a process-local source stamp while holding the workspace lock."""
        assert_process_owner(self._owner_process_id)
        with self.lock:
            self.load(handle)
            path = (self.workspace_dir / f'{handle[self.id_field]}.json').resolve()
            manifest = json.loads(retry_permission_errors(path.read_bytes))
            encoded = json.dumps(
                manifest, ensure_ascii=False, sort_keys=True, separators=(',', ':')
            ).encode()
            stat = path.stat()
            with _PROCESS_LOCK_GUARD:
                generation = _WRITE_GENERATIONS.get(path, 0)
            return ManifestInspectionStamp(
                path,
                os.getpid(),
                _REGISTRY_EPOCH,
                generation,
                hashlib.sha256(encoded).hexdigest(),
                (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns),
            )

    def safe_output_path(self, filename: str) -> Path:
        assert_process_owner(self._owner_process_id)
        target = (self.output_dir / filename).resolve()
        if target.parent != self.output_dir or target.suffix.lower() != self.extension:
            raise ValueError(
                f'filename must be a {self.extension} file directly beneath output_dir'
            )
        return target

    def write_output(self, filename: str, raw: bytes, *, overwrite: bool) -> Path:
        assert_process_owner(self._owner_process_id)
        target = self.safe_output_path(filename)
        if overwrite:
            temporary = self.output_dir / f'.{target.name}.{uuid.uuid4().hex}.tmp'
            try:
                temporary.write_bytes(raw)
                replace_with_retry(temporary, target)
            finally:
                temporary.unlink(missing_ok=True)
        else:
            with target.open('xb') as stream:
                stream.write(raw)
        return target
