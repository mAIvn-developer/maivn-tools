"""Single-poll runner for a developer-owned connection, safe to call from a scheduler."""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path
from typing import NoReturn, cast, get_args

from ._oauth import access_token, sign_in
from ._sqs import consume, validate_queue
from ._state import CLOUD, Change, Journal, Page, Profile, RateLimitedError, Source, SourceError
from ._sync import next_page, validate_options

_MAX_SEND = 10
_OPTIONS = ('drive_id', 'folder_id', 'calendar_id', 'start', 'end', 'queue_url', 'fields')


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        # Never echo an unrecognized argument or its value.
        self.exit(2, 'Check the source command and arguments with --help.\n')


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog='python -m maivn_tools.trigger_sources', allow_abbrev=False, description=__doc__
    )
    parser.add_argument(
        'action',
        choices=['configure', 'reconnect', 'rebaseline', 'poll', 'status', 'pause', 'resume'],
    )
    parser.add_argument('--project-id', required=True)
    parser.add_argument('--connection-id', required=True)
    parser.add_argument('--base-url', required=True)
    parser.add_argument('--secret-file', required=True, type=Path)
    parser.add_argument('--source', choices=get_args(Source), help='Only used for configure.')
    for name in _OPTIONS:
        parser.add_argument('--' + name.replace('_', '-'))
    return parser


def _deliver(journal: Journal, source: Source, change: Change) -> None:
    publisher = journal.publisher
    if source == 'sqs':
        raise SourceError('Invalid local delivery state for an SQS connection.')
    try:
        if source in ('google-drive', 'onedrive'):
            _ = publisher.external_file(change.resource, change.item, change.version)
        elif source in ('google-calendar', 'outlook'):
            _ = publisher.calendar_event(
                change.resource,
                change.item,
                change.version,
                cancelled=change.cancelled,
                removed=change.removed,
            )
        elif source == 'nasa-news':
            _ = publisher.feed_change(change.resource, change.item, int(change.version))
    except Exception:
        raise SourceError(
            'Dispatch unconfirmed. Check the receiver and trigger, then retry this saved change.'
        ) from None


def _poll(journal: Journal, profile: Profile) -> int:
    if profile.paused:
        raise SourceError('This connection is paused. Resume it explicitly before polling.')
    remaining = math.ceil(profile.retry_at - time.time())
    if remaining > 0:
        raise SourceError(f'Provider rate limit active. Retry in {remaining} seconds.')
    if profile.source == 'sqs':
        validate_options(profile)
        return consume(profile.options, journal.publisher)
    if not profile.progress.pending:
        validate_options(profile)
    access = access_token(journal, profile) if profile.source in CLOUD else ''
    if not profile.progress.pending:
        profile.progress = next_page(profile, access)
        # Save the normalized events and exact successor together before sending.
        journal.save(profile)
    sent = 0
    while profile.progress.pending and sent < _MAX_SEND:
        _deliver(journal, profile.source, profile.progress.pending[0])
        _ = profile.progress.pending.pop(0)
        journal.save(profile)
        sent += 1
    return sent


def _rebaseline(profile: Profile, options: dict[str, str]) -> None:
    """Only reset a reviewed sync position. Never discard an undelivered change."""
    if not profile.paused or profile.source not in CLOUD:
        raise SourceError('Pause a configured drive or calendar before starting a new baseline.')
    if profile.progress.pending:
        raise SourceError('Deliver pending changes before starting a new baseline.')
    if options:
        if profile.source != 'outlook' or set(options) != {'start', 'end'}:
            raise SourceError('Only Outlook accepts a new --start and --end together.')
        profile.options = options
    validate_options(profile)
    profile.progress = Page()


def _execute(args: argparse.Namespace) -> dict[str, object]:
    journal = Journal(
        args.secret_file,
        project_id=args.project_id,
        connection_id=args.connection_id,
        base_url=args.base_url,
    )
    options = {
        name: cast('str', getattr(args, name))
        for name in _OPTIONS
        if getattr(args, name) is not None
    }
    sent = 0
    with journal.locked():
        profile = journal.read()
        if args.action == 'configure':
            if profile is not None:
                raise SourceError('Already configured. Use a new connection to change sources.')
            if not args.source:
                raise SourceError('Choose --source for this connection.')
            profile = Profile(binding=journal.binding, source=args.source, options=options)
            validate_options(profile)
            if profile.source in CLOUD:
                sign_in(profile)
            if profile.source == 'sqs':
                _ = validate_queue(profile.options)
            journal.save(profile)
        elif args.action == 'rebaseline' and profile is not None and not args.source:
            _rebaseline(profile, options)
            journal.save(profile)
        elif options or args.source:
            raise SourceError('Specify the source and its options only when configuring it.')
        elif profile is None:
            raise SourceError('Configure this connection first.')
        elif args.action == 'poll':
            try:
                sent = _poll(journal, profile)
            except RateLimitedError as exc:
                profile.retry_at = time.time() + exc.delay
                journal.save(profile)
                raise
        elif args.action == 'reconnect':
            sign_in(profile)
            journal.save(profile)
        elif args.action in ('pause', 'resume'):
            profile.paused = args.action == 'pause'
            journal.save(profile)
        return {
            'source': profile.source,
            'paused': profile.paused,
            'retry_after_seconds': max(0, math.ceil(profile.retry_at - time.time())),
            'dispatched': sent,
            'pending': len(profile.progress.pending),
            'more_pages': bool(profile.progress.page),
            'baseline_complete': bool(profile.progress.token) if profile.source != 'sqs' else None,
        }


def main(argv: list[str] | None = None) -> int:
    """Print counts only. Exceptions can contain provider data or signing credentials."""
    args = _parser().parse_args(argv)
    try:
        result = _execute(args)
    except SourceError as exc:
        sys.stderr.write(f'{exc}\n')
        return 1
    except Exception:
        sys.stderr.write('Check file permissions, lock and saved state before retrying.\n')
        return 1
    sys.stdout.write(json.dumps(result, sort_keys=True) + '\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
