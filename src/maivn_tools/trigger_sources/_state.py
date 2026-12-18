"""Private, single-writer state for one developer-run connection."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Literal, Self, cast
from urllib.parse import urlsplit

from maivn._internal.local_file_security import StateLock, is_link, private_directory, private_file
from maivn.connection_events import TriggerPublisher
from pydantic import BaseModel, ConfigDict, Field, ValidationError

Source = Literal['google-drive', 'onedrive', 'google-calendar', 'outlook', 'nasa-news', 'sqs']
CLOUD = ('google-drive', 'google-calendar', 'onedrive', 'outlook')
MAX_PAGE = 100
_MAX_FILE = 2 * 1024 * 1024


class SourceError(RuntimeError):
    """A safe, actionable refusal without provider content or credentials."""


class RateLimitedError(SourceError):
    """A provider asked the worker to avoid all reads until the next permitted poll."""

    def __init__(self, delay: int) -> None:
        self.delay = delay
        super().__init__(f'Provider rate limit reached. Retry in {delay} seconds.')


class Record(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, validate_assignment=True)


class Grant(Record):
    client_id: str = Field(repr=False, min_length=1)
    account: str = Field(repr=False, min_length=1)
    refresh: str = Field(repr=False, min_length=1)
    access: str = Field(repr=False)
    expires: float


class Change(Record):
    resource: str = Field(min_length=1, max_length=512)
    item: str = Field(min_length=1, max_length=512)
    version: str = Field(min_length=1, max_length=512)
    cancelled: bool = False
    removed: bool = False


class Page(Record):
    """One provider page, including where to continue once its deliveries settle."""

    token: str = Field(default='', repr=False, max_length=16384)
    page: str = Field(default='', repr=False, max_length=16384)
    revision: int = Field(default=0, ge=0)
    etag: str | None = Field(default=None, repr=False, max_length=1024)
    known: dict[str, str] = Field(default_factory=dict, repr=False, max_length=5000)
    pending: list[Change] = Field(default_factory=list, repr=False, max_length=MAX_PAGE)


class Profile(Record):
    binding: str
    source: Source
    options: dict[str, str] = Field(repr=False)
    grant: Grant | None = Field(default=None, repr=False)
    paused: bool = False
    retry_at: float = Field(default=0.0, ge=0, allow_inf_nan=False)
    progress: Page = Field(default_factory=Page, repr=False)


def _private(path: Path) -> None:
    for part in (path, *path.parents):
        if is_link(part.lstat()):
            raise SourceError('Use an owner-only directory without links or junctions.')
    private_directory(path.parent)
    private_file(path)
    if path.stat().st_nlink != 1 or path.stat().st_size > _MAX_FILE:
        raise SourceError('Expected one private file within the size limit.')


def read_setup(
    path: Path, project_id: str, connection_id: str, base_url: str, kind: str
) -> dict[str, str]:
    """Read the exact result of connections create, with an independent destination pin."""
    _private(path)
    try:
        raw: object = json.loads(path.read_bytes())
    except (UnicodeError, ValueError, RecursionError):
        raise SourceError('Invalid connection file.') from None
    if not isinstance(raw, dict):
        raise SourceError('Invalid connection file.')
    receipt = cast('dict[str, str]', raw)
    origin = base_url.rstrip('/')
    parsed = urlsplit(origin)
    callback = f'{origin}/v1/connections/{connection_id}/events'
    if (
        (
            parsed.scheme != 'https'
            and not (
                parsed.scheme == 'http' and parsed.hostname in ('localhost', '127.0.0.1', '::1')
            )
        )
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path
        or parsed.query
        or parsed.fragment
    ):
        raise SourceError('Use an explicit HTTPS platform origin or a loopback test origin.')
    if (
        not project_id
        or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,199}', connection_id)
        or receipt.get('project_id') != project_id
        or receipt.get('connection_id') != connection_id
        or receipt.get('setup_kind') != kind
        or receipt.get('callback_url') != callback
        or not isinstance(receipt.get('one_time_secret'), str)
        or not receipt['one_time_secret']
    ):
        raise SourceError('The saved connection does not match this project, type and callback.')
    return receipt


class Journal:
    """Hold the OS lock during page fetch, acknowledgement and cursor changes."""

    def __init__(self, setup: Path, *, project_id: str, connection_id: str, base_url: str) -> None:
        setup = setup.expanduser().absolute()
        receipt = read_setup(setup, project_id, connection_id, base_url, 'incoming_webhook')
        self.publisher = TriggerPublisher(
            receiver_url=receipt['callback_url'],
            connection_id=connection_id,
            secret=receipt['one_time_secret'],
        )
        self.binding = hashlib.sha256(
            json.dumps([project_id, receipt['callback_url']]).encode()
        ).hexdigest()
        self.path = setup.with_name(f'source-{self.binding}.json')

    @contextmanager
    def locked(self) -> Generator[Self, None, None]:
        lock = StateLock(self.path.with_suffix('.lock'))
        try:
            yield self
        finally:
            lock.close()

    def read(self) -> Profile | None:
        if not self.path.exists() and not self.path.is_symlink():
            return None
        _private(self.path)
        try:
            result = Profile.model_validate_json(self.path.read_bytes())
        except ValidationError:
            raise SourceError(
                'Invalid provider state. Restore the private state file before retrying.'
            ) from None
        if result.binding != self.binding:
            raise SourceError('This provider state belongs to another project or connection.')
        return result

    def save(self, profile: Profile) -> None:
        if profile.binding != self.binding:
            raise SourceError('Wrong connection for this provider state.')
        encoded = profile.model_dump_json().encode()
        if len(encoded) > _MAX_FILE:
            raise SourceError('Provider state exceeds the size limit.')
        fd, name = tempfile.mkstemp(dir=self.path.parent, prefix='.source-')
        tmp = Path(name)
        try:
            with os.fdopen(fd, 'wb') as stream:
                private_file(tmp, created=True)
                _ = stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            tmp.replace(self.path)
            if os.name == 'posix':
                directory = os.open(self.path.parent, os.O_RDONLY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
        finally:
            tmp.unlink(missing_ok=True)
