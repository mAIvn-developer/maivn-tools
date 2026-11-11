# pyright: strict
"""IMAP mailbox names, search criteria and flags are quoted, never spliced raw."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from maivn_tools.connectors.email.imap import IMAPToolSet

Reply = tuple[str, list[object]]


class RecordingImap:
    """Accepts any IMAP verb, records the call and answers OK."""

    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []

    def __getattr__(self, name: str) -> Callable[..., Reply]:
        """Answer any attribute as an IMAP verb that records its call."""

        def call(*args: Any, **kwargs: Any) -> Reply:
            self.calls.append((name, *args, *kwargs.values()))
            return ('OK', [])

        return call

    def sent(self, verb: str) -> list[tuple[Any, ...]]:
        return [call for call in self.calls if call[0] == verb]


def _imap() -> tuple[IMAPToolSet, RecordingImap]:
    fake = RecordingImap()
    return IMAPToolSet(username='u', password='p', client_factory=lambda: fake), fake  # type: ignore[arg-type]


# MARK: - Mailbox names

HOSTILE_NAMES = ['evil\r\nA2 DELETE INBOX', 'evil\nx', 'evil\rx', 'nul\x00x']


@pytest.mark.parametrize(
    ('name', 'expected'),
    [
        ('INBOX', '"INBOX"'),
        ('My Folder', '"My Folder"'),
        ('Archive/2030', '"Archive/2030"'),
        ('say "hi"', r'"say \"hi\""'),
        ('back\\slash', r'"back\\slash"'),
        ('INBOX" A2 DELETE "INBOX', r'"INBOX\" A2 DELETE \"INBOX"'),
        ('trail\\', r'"trail\\"'),
    ],
)
def test_mailbox_names_are_sent_as_quoted_strings(name: str, expected: str) -> None:
    toolset, fake = _imap()

    toolset.search_messages(name)
    toolset.mailbox_status(name)
    toolset.create_mailbox(name)
    toolset.delete_mailbox(name)
    toolset.subscribe_mailbox(name)
    toolset.unsubscribe_mailbox(name)
    toolset.rename_mailbox(name, name)
    toolset.copy_message(1, name)
    toolset.append_message(name, 'Subject: x\r\n\r\nbody')

    assert fake.sent('select')[0][1] == expected
    assert fake.sent('status')[0][1] == expected
    assert fake.sent('create')[0][1] == expected
    assert fake.sent('delete')[0][1] == expected
    assert fake.sent('subscribe')[0][1] == expected
    assert fake.sent('unsubscribe')[0][1] == expected
    assert fake.sent('rename')[0][1:3] == (expected, expected)
    assert fake.sent('copy')[0][2] == expected
    assert fake.sent('append')[0][1] == expected


@pytest.mark.parametrize('name', HOSTILE_NAMES)
def test_mailbox_names_with_line_breaks_or_nul_are_refused(name: str) -> None:
    toolset, fake = _imap()
    calls: list[Callable[[], object]] = [
        lambda: toolset.search_messages(name),
        lambda: toolset.fetch_message(1, name),
        lambda: toolset.mailbox_status(name),
        lambda: toolset.set_flags(1, mailbox=name, add=[r'\Seen']),
        lambda: toolset.copy_message(1, name),
        lambda: toolset.copy_message(1, 'INBOX', mailbox=name),
        lambda: toolset.move_message(1, name),
        lambda: toolset.append_message(name, 'x'),
        lambda: toolset.create_mailbox(name),
        lambda: toolset.rename_mailbox('a', name),
        lambda: toolset.rename_mailbox(name, 'a'),
        lambda: toolset.subscribe_mailbox(name),
        lambda: toolset.unsubscribe_mailbox(name),
        lambda: toolset.delete_message(1, name),
        lambda: toolset.expunge(name),
        lambda: toolset.delete_mailbox(name),
        lambda: toolset.list_mailboxes(name),
    ]
    for call in calls:
        with pytest.raises(ValueError, match='mailbox'):
            call()
    assert fake.calls == []


def test_list_pattern_is_quoted() -> None:
    toolset, fake = _imap()

    toolset.list_mailboxes('Work "A"/*')

    assert fake.sent('list')[0][-1] == r'"Work \"A\"/*"'


# MARK: - Search criteria


@pytest.mark.parametrize(
    'criteria',
    [
        'ALL',
        'UNSEEN',
        'UNSEEN FROM "alice smith"',
        r'SUBJECT "say \"hi\""',
        r'SUBJECT "back\\slash"',
        '(OR FROM "a b" TO "c d")',
        'SINCE 1-Jan-2030 NOT DELETED',
        '1:* UNSEEN',
    ],
)
def test_well_formed_criteria_pass_through(criteria: str) -> None:
    toolset, fake = _imap()

    toolset.search_messages('INBOX', criteria, include_metadata=False)

    assert fake.sent('search') == [('search', None, criteria)]


@pytest.mark.parametrize(
    'criteria',
    [
        'ALL\r\nA2 DELETE INBOX',
        'ALL\nA2 LOGOUT',
        'ALL\rx',
        'ALL\x00',
        'FROM "unterminated',
        'FROM "ends with backslash\\',
        'FROM "bad "quote" here"',
        'FROM {10}',
        'FROM "x" {1}',
        'ALL) (OR',
        '(ALL',
        'ALL\\',
        'FROM x\\y',
        '',
        '   ',
    ],
)
def test_malformed_or_hostile_criteria_are_refused_before_any_command(criteria: str) -> None:
    toolset, fake = _imap()

    with pytest.raises(ValueError, match='criteria'):
        toolset.search_messages('INBOX', criteria)

    assert fake.calls == []


# MARK: - Flags


@pytest.mark.parametrize('flag', [r'\Seen) DELETE', 'a b', 'x\r\ny', '(', '"q"', ''])
def test_hostile_flags_are_refused(flag: str) -> None:
    toolset, fake = _imap()

    with pytest.raises(ValueError, match='flag'):
        toolset.set_flags(1, add=[flag])
    with pytest.raises(ValueError, match='flag'):
        toolset.append_message('INBOX', 'x', flags=[flag])

    assert fake.calls == []


def test_plain_and_system_flags_are_accepted() -> None:
    toolset, fake = _imap()

    toolset.set_flags(1, add=[r'\Seen', '$Important', 'Work-2030'])

    assert fake.sent('store')[0][-1] == r'(\Seen $Important Work-2030)'
