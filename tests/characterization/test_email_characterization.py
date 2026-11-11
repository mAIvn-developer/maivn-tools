# pyright: strict
"""Characterization tests for the IMAP and SMTP email connectors (U06 child B)."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from email.message import EmailMessage
from typing import Any, cast

import pytest

from maivn_tools.connectors.email import imap as imap_module
from maivn_tools.connectors.email import smtp as smtp_module
from maivn_tools.connectors.email.imap import IMAPToolSet
from maivn_tools.connectors.email.smtp import SMTPToolSet

Reply = tuple[str, Sequence[object]]


# MARK: - IMAP fake


class FakeImap:
    """Records calls and returns scripted ``(status, data)`` replies per command."""

    def __init__(self, **results: Any) -> None:
        self.results: dict[str, Any] = results
        self.calls: list[tuple[Any, ...]] = []
        self.logout_error: Exception | None = None

    def _reply(self, name: str, *args: Any) -> Reply:
        self.calls.append((name, *args))
        result: Any = self.results.get(name, ('OK', [b'done']))
        reply: Any = result(*args) if callable(result) else result
        return cast('Reply', reply)

    def names(self) -> list[str]:
        return [call[0] for call in self.calls]

    def login(self, user: str, password: str) -> Reply:
        return self._reply('login', user, password)

    def logout(self) -> Reply:
        self.calls.append(('logout',))
        if self.logout_error is not None:
            raise self.logout_error
        return ('BYE', [])

    def list(self, directory: str = '', pattern: str = '*') -> Reply:
        return self._reply('list', directory, pattern)

    def select(self, mailbox: str = 'INBOX', readonly: bool = True) -> Reply:
        return self._reply('select', mailbox, readonly)

    def search(self, charset: str | None, *criteria: str) -> Reply:
        return self._reply('search', charset, *criteria)

    def fetch(self, message_set: str, message_parts: str) -> Reply:
        return self._reply('fetch', message_set, message_parts)

    def status(self, mailbox: str, names: str) -> Reply:
        return self._reply('status', mailbox, names)

    def create(self, mailbox: str) -> Reply:
        return self._reply('create', mailbox)

    def delete(self, mailbox: str) -> Reply:
        return self._reply('delete', mailbox)

    def rename(self, oldmailbox: str, newmailbox: str) -> Reply:
        return self._reply('rename', oldmailbox, newmailbox)

    def subscribe(self, mailbox: str) -> Reply:
        return self._reply('subscribe', mailbox)

    def unsubscribe(self, mailbox: str) -> Reply:
        return self._reply('unsubscribe', mailbox)

    def store(self, message_set: str, command: str, flags: str) -> Reply:
        return self._reply('store', message_set, command, flags)

    def copy(self, message_set: str, new_mailbox: str) -> Reply:
        return self._reply('copy', message_set, new_mailbox)

    def append(self, mailbox: str, flags: str, date_time: Any, message: bytes) -> Reply:
        return self._reply('append', mailbox, flags, date_time, message)

    def expunge(self) -> Reply:
        return self._reply('expunge')

    def close(self) -> Reply:
        return self._reply('close')

    def noop(self) -> Reply:
        return self._reply('noop')

    def capability(self) -> Reply:
        return self._reply('capability')


def _imap(**results: Any) -> tuple[IMAPToolSet, FakeImap]:
    fake = FakeImap(**results)
    return IMAPToolSet(username='user', password='pw', client_factory=lambda: fake), fake


RAW_TEXT = b'From: Ann <ann@example.test>\r\nSubject: Hello\r\nTo: bob@example.test\r\n\r\nbody\r\n'


def _rfc822(raw: bytes) -> tuple[str, list[object]]:
    return ('OK', [(b'1 (RFC822 {n}', raw), b')'])


# MARK: - IMAP construction and session


def test_imap_requires_host_and_username_without_factory() -> None:
    with pytest.raises(ValueError, match='host, username, and password'):
        IMAPToolSet(host='h')
    with pytest.raises(ValueError, match='host, username, and password'):
        IMAPToolSet(username='u')


@pytest.mark.parametrize(('use_ssl', 'expected'), [(True, 'ssl'), (False, 'plain')])
def test_imap_default_factory_builds_ssl_or_plain_client(
    monkeypatch: pytest.MonkeyPatch, use_ssl: bool, expected: str
) -> None:
    built: list[tuple[str, str, int]] = []
    fake = FakeImap()

    def make(kind: str) -> Callable[..., FakeImap]:
        def factory(*, host: str, port: int) -> FakeImap:
            built.append((kind, host, port))
            return fake

        return factory

    monkeypatch.setattr(imap_module.imaplib, 'IMAP4_SSL', make('ssl'))
    monkeypatch.setattr(imap_module.imaplib, 'IMAP4', make('plain'))
    toolset = IMAPToolSet(
        host='mail.example.test', username='u', password='p', port=143, use_ssl=use_ssl
    )
    assert toolset.noop() == {'status': 'OK', 'info': ['done']}
    assert built == [(expected, 'mail.example.test', 143)]
    assert fake.calls[0] == ('login', 'u', 'p')


def test_imap_skips_login_without_username_and_always_logs_out() -> None:
    fake = FakeImap(noop=('NO', [b'busy']))
    toolset = IMAPToolSet(client_factory=lambda: fake)
    assert toolset.noop() == {'status': 'NO', 'info': ['busy']}
    assert fake.names() == ['noop', 'logout']


def test_imap_logout_failure_is_swallowed_and_error_still_propagates() -> None:
    toolset, fake = _imap(list=('NO', []))
    fake.logout_error = OSError('connection reset')
    with pytest.raises(RuntimeError, match='IMAP LIST failed: NO'):
        toolset.list_mailboxes()
    assert fake.names()[-1] == 'logout'


# MARK: - IMAP reads


def test_list_mailboxes_parses_entries_of_every_shape() -> None:
    toolset, fake = _imap(
        list=(
            'OK',
            [
                b'(\\HasNoChildren) "/" "INBOX"',
                None,
                '(\\HasChildren) "/" "Archive/Projects"',
                b'(\\Noselect) NIL Plain',
                42,
            ],
        )
    )
    assert toolset.list_mailboxes('Arch*') == ['INBOX', 'Archive/Projects', 'Plain', '42']
    assert fake.calls[1] == ('list', '', '"Arch*"')


def test_search_messages_returns_uids_without_metadata() -> None:
    toolset, fake = _imap(search=('OK', [b'3 5 8']))
    result = toolset.search_messages('Work', 'UNSEEN', limit=2, include_metadata=False)
    assert result == {'mailbox': 'Work', 'uids': [3, 5]}
    assert ('select', '"Work"', True) in fake.calls
    assert ('search', None, 'UNSEEN') in fake.calls
    assert 'fetch' not in fake.names()


@pytest.mark.parametrize('raw', [[], [None]])
def test_search_messages_with_no_hits(raw: list[object]) -> None:
    toolset, _ = _imap(search=('OK', raw))
    assert toolset.search_messages() == {'mailbox': 'INBOX', 'messages': []}
    assert toolset.search_messages(include_metadata=False) == {'mailbox': 'INBOX', 'uids': []}


@pytest.mark.parametrize('payload', ['7 9', 12345])
def test_search_messages_accepts_str_and_other_payloads(payload: object) -> None:
    toolset, _ = _imap(search=('OK', [payload]))
    expected = [7, 9] if payload == '7 9' else [12345]
    assert toolset.search_messages(include_metadata=False)['uids'] == expected


def test_search_messages_summaries_cap_at_ten_and_report_totals() -> None:
    def fetch(uid: str, parts: str) -> tuple[str, list[object]]:
        header = f'From: "Ann" <ann@example.test>\r\nSubject: S{uid}\r\nDate: Mon\r\n\r\n'.encode()
        return (
            'OK',
            [(f'{uid} (FLAGS (\\Seen \\Flagged) BODY[HEADER] {{9}}'.encode(), header), b')'],
        )

    ids = ' '.join(str(i) for i in range(1, 16))
    toolset, fake = _imap(search=('OK', [ids.encode()]), fetch=fetch)
    result = toolset.search_messages(limit=50)
    assert len(result['messages']) == 10
    assert result['totalMatched'] == 15
    assert result['requestedLimit'] == 50
    assert result['summaryLimit'] == 10
    first = result['messages'][0]
    assert first == {
        'message_ref': 'message_1',
        'uid': 1,
        'sender': 'Ann <ann@example.test>',
        'subject': 'S1',
        'received_at': 'Mon',
        'flags': ['\\Seen', '\\Flagged'],
    }
    assert ('fetch', '10', '(BODY.PEEK[HEADER] FLAGS)') in fake.calls


def test_search_messages_without_cap_note_when_limit_fits() -> None:
    toolset, _ = _imap(
        search=('OK', [b'1']),
        fetch=('OK', [(b'1 (BODY[HEADER] {5}', b'Subject: Only\r\n\r\n'), b' FLAGS (\\Seen))']),
    )
    result = toolset.search_messages(limit=5)
    assert 'requestedLimit' not in result
    assert result['messages'][0]['flags'] == ['\\Seen']
    assert result['messages'][0]['sender'] == ''


_ODD_FETCH_SHAPES: list[tuple[Reply, str]] = [
    (('OK', []), ''),
    (('OK', [b'only a flag line FLAGS (\\Seen)']), ''),
    (
        ('OK', [('1 (BODY[HEADER]', 'Subject: Str\r\nFrom: lone@example.test\r\n\r\n')]),
        'lone@example.test',
    ),
    (('OK', [(7, b'From: Name Only <>\r\nSubject: x\r\n\r\n')]), 'Name Only'),
    (('OK', [(b'1 (FLAGS (\\Seen)', 5)]), ''),
]


@pytest.mark.parametrize(('fetch_reply', 'expected'), _ODD_FETCH_SHAPES)
def test_search_summary_handles_odd_fetch_shapes(fetch_reply: Reply, expected: str) -> None:
    toolset, _ = _imap(search=('OK', [b'1']), fetch=fetch_reply)
    summary = toolset.search_messages()['messages'][0]
    assert summary['sender'] == expected
    assert summary['uid'] == 1


def test_search_summary_uses_first_trailing_flags_line_only() -> None:
    toolset, _ = _imap(
        search=('OK', [b'1']),
        fetch=(
            'OK',
            [
                (b'1 (BODY[HEADER] {5}', b'Subject: x\r\n\r\n'),
                b' FLAGS (\\Seen))',
                b' FLAGS (\\Deleted))',
            ],
        ),
    )
    assert toolset.search_messages()['messages'][0]['flags'] == ['\\Seen']


def test_command_info_accepts_non_bytes_entries() -> None:
    toolset, _ = _imap(create=('OK', ['created now', None, 7]))
    assert toolset.create_mailbox('New')['info'] == ['created', 'now', '7']


def test_search_summary_flag_text_without_parentheses_yields_no_flags() -> None:
    toolset, _ = _imap(
        search=('OK', [b'1']),
        fetch=('OK', [(b'1 (FLAGS BODY[HEADER] {5}', b'Subject: x\r\n\r\n')]),
    )
    assert toolset.search_messages()['messages'][0]['flags'] == []


def test_search_validation_and_error_statuses() -> None:
    toolset, _ = _imap(search=('NO', []))
    with pytest.raises(ValueError, match='limit'):
        toolset.search_messages(limit=0)
    with pytest.raises(RuntimeError, match='IMAP SEARCH failed: NO'):
        toolset.search_messages()
    toolset, _ = _imap(search=('OK', [b'1']), fetch=('NO', []))
    with pytest.raises(RuntimeError, match=r'IMAP FETCH \(header\) failed: NO'):
        toolset.search_messages()


def test_fetch_message_parses_plain_message() -> None:
    toolset, fake = _imap(fetch=_rfc822(RAW_TEXT))
    result = toolset.fetch_message({'uid': 1}, mailbox='Work')
    assert result['uid'] == 1
    assert result['subject'] == 'Hello'
    assert result['from_name'] == 'Ann'
    assert result['from_address'] == 'ann@example.test'
    assert result['to'] == 'bob@example.test'
    assert result['cc'] is None
    assert result['body_text'] == 'body\r\n'
    assert result['body_html'] is None
    assert result['attachments'] == []
    assert result['headers']['Subject'] == 'Hello'
    assert ('select', '"Work"', True) in fake.calls
    assert ('fetch', '1', '(RFC822)') in fake.calls


def test_fetch_message_without_from_header_gives_none_name_and_address() -> None:
    toolset, _ = _imap(fetch=_rfc822(b'Subject: x\r\n\r\nhi'))
    result = toolset.fetch_message(2)
    assert result['from_name'] is None
    assert result['from_address'] is None


def test_fetch_message_multipart_collects_text_html_and_attachments() -> None:
    message = EmailMessage()
    message['Subject'] = 'Multi'
    message.set_content('plain body')
    message.add_alternative('<p>html body</p>', subtype='html')
    message.add_attachment(b'12345', maintype='application', subtype='pdf', filename='a.pdf')
    message.add_attachment(
        b'xyz', maintype='application', subtype='octet-stream', disposition='attachment'
    )
    toolset, _ = _imap(fetch=_rfc822(message.as_bytes()))
    result = toolset.fetch_message('7')
    assert result['body_text'].strip() == 'plain body'
    assert result['body_html'].strip() == '<p>html body</p>'
    assert result['attachments'] == [
        {'filename': 'a.pdf', 'content_type': 'application/pdf', 'size': 5},
        {'filename': None, 'content_type': 'application/octet-stream', 'size': 3},
    ]


def test_fetch_message_multipart_keeps_first_text_and_first_html_only() -> None:
    raw = (
        b'Content-Type: multipart/mixed; boundary=B\r\n\r\n'
        b'--B\r\nContent-Type: text/plain\r\n\r\nfirst\r\n'
        b'--B\r\nContent-Type: text/plain\r\n\r\nsecond\r\n'
        b'--B\r\nContent-Type: text/html\r\n\r\n<b>one</b>\r\n'
        b'--B\r\nContent-Type: text/html\r\n\r\n<b>two</b>\r\n'
        b'--B\r\nContent-Type: image/png\r\nContent-Transfer-Encoding: base64\r\n\r\nQQ==\r\n'
        b'--B--\r\n'
    )
    toolset, _ = _imap(fetch=_rfc822(raw))
    result = toolset.fetch_message(1)
    assert result['body_text'] == 'first'
    assert result['body_html'] == '<b>one</b>'
    assert result['attachments'] == []


@pytest.mark.parametrize(
    ('content_type', 'field'),
    [('text/html', 'body_html'), ('application/json', 'body_text'), ('text/plain', 'body_text')],
)
def test_fetch_message_single_part_routes_by_content_type(content_type: str, field: str) -> None:
    raw = f'Content-Type: {content_type}; charset=latin-1\r\n\r\ncaf\xe9'.encode('latin-1')
    toolset, _ = _imap(fetch=_rfc822(raw))
    assert toolset.fetch_message(1)[field] == 'caf\xe9'


def test_fetch_message_attached_message_has_unknown_size() -> None:
    raw = (
        b'Content-Type: multipart/mixed; boundary=B\r\n\r\n'
        b'--B\r\nContent-Type: message/rfc822\r\n'
        b'Content-Disposition: attachment; filename="fwd.eml"\r\n\r\n'
        b'Subject: inner\r\n\r\ninner body\r\n--B--\r\n'
    )
    toolset, _ = _imap(fetch=_rfc822(raw))
    result = toolset.fetch_message(1)
    assert result['attachments'] == [
        {'filename': 'fwd.eml', 'content_type': 'message/rfc822', 'size': None}
    ]


def test_fetch_message_accepts_str_body_tuple_and_reports_missing_messages() -> None:
    toolset, _ = _imap(fetch=('OK', [(b'1 (RFC822', 'Subject: S\r\n\r\ntext')]))
    assert toolset.fetch_message(1)['subject'] == 'S'
    missing: list[Reply] = [('OK', []), ('OK', [b')']), ('OK', [(b'x',)]), ('OK', [(b'x', 5)])]
    for reply in missing:
        toolset, _ = _imap(fetch=reply)
        with pytest.raises(LookupError, match="Message 4 not found in 'INBOX'"):
            toolset.fetch_message(4)
    toolset, _ = _imap(fetch=('BAD', []))
    with pytest.raises(RuntimeError, match='IMAP FETCH failed: BAD'):
        toolset.fetch_message(1)


@pytest.mark.parametrize(
    ('uid', 'expected'),
    [
        (5, 5),
        ('12', 12),
        ({'uid': 3}, 3),
        ({'uid': '4'}, 4),
        ({'uid': 'x', 'id': 9}, 9),
        ({'uid': True, 'id': '8'}, 8),
        (['bad', {'x': 1}, 6], 6),
    ],
)
def test_uid_extraction(uid: Any, expected: int) -> None:
    toolset, fake = _imap(fetch=_rfc822(RAW_TEXT))
    toolset.fetch_message(uid)
    assert ('fetch', str(expected), '(RFC822)') in fake.calls


@pytest.mark.parametrize(
    ('uid', 'message'),
    [
        (True, 'integer or message dict'),
        ('', 'non-empty string'),
        ('abc', "numeric, got 'abc'"),
        ({'uid': 'x'}, "numeric 'uid' or 'id'"),
        (['x', ''], 'no valid uid found in list'),
        (1.5, 'integer, numeric string, or message dict'),
    ],
)
def test_uid_rejections_open_no_session(uid: Any, message: str) -> None:
    toolset, fake = _imap()
    with pytest.raises(ValueError, match=message):
        toolset.fetch_message(uid)
    assert fake.calls == []


def test_mailbox_status_parses_counters_and_validates_items() -> None:
    toolset, fake = _imap(
        status=('OK', [b'INBOX (MESSAGES 4 UNSEEN x UIDNEXT 9)', 'garbage', b'(X 1', b')'])
    )
    result = toolset.mailbox_status(items=['MESSAGES', 'UNSEEN', 'UIDNEXT'])
    assert result == {
        'mailbox': 'INBOX',
        'counters': {'MESSAGES': 4, 'UNSEEN': -1, 'UIDNEXT': 9},
    }
    assert ('status', '"INBOX"', '(MESSAGES UNSEEN UIDNEXT)') in fake.calls
    toolset.mailbox_status('Work')
    status_calls = [call for call in fake.calls if call[0] == 'status']
    assert status_calls[-1] == (
        'status',
        '"Work"',
        '(MESSAGES RECENT UNSEEN UIDNEXT UIDVALIDITY)',
    )
    with pytest.raises(ValueError, match="Invalid status item: 'BAD ITEM'"):
        toolset.mailbox_status(items=['BAD ITEM'])
    with pytest.raises(ValueError, match='Invalid status item'):
        toolset.mailbox_status(items=['MESSAGES) (X'])


def test_mailbox_status_empty_and_error() -> None:
    toolset, _ = _imap(status=('OK', []))
    assert toolset.mailbox_status() == {'mailbox': 'INBOX', 'counters': {}}
    toolset, _ = _imap(status=('NO', []))
    with pytest.raises(RuntimeError, match='IMAP STATUS failed: NO'):
        toolset.mailbox_status()


def test_capability_and_noop() -> None:
    toolset, _ = _imap(capability=('OK', [b'IMAP4rev1 IDLE', None]), noop=('OK', []))
    assert toolset.capability() == ['IMAP4rev1', 'IDLE']
    assert toolset.noop() == {'status': 'OK', 'info': []}
    toolset, _ = _imap(capability=('NO', []))
    with pytest.raises(RuntimeError, match='IMAP CAPABILITY failed: NO'):
        toolset.capability()


# MARK: - IMAP writes


def test_set_flags_add_remove_replace() -> None:
    toolset, fake = _imap(store=('OK', [b'stored']))
    result = toolset.set_flags(3, mailbox='Work', add=['\\Seen'], remove=['\\Flagged'])
    assert result == {
        'uid': 3,
        'mailbox': 'Work',
        'applied': [
            {'command': '+FLAGS', 'flags': ['\\Seen'], 'info': ['stored']},
            {'command': '-FLAGS', 'flags': ['\\Flagged'], 'info': ['stored']},
        ],
    }
    assert ('select', '"Work"', False) in fake.calls
    assert ('store', '3', '+FLAGS', '(\\Seen)') in fake.calls
    replaced = toolset.set_flags(3, replace=['\\Seen', '\\Answered'])
    assert replaced['applied'][0]['command'] == 'FLAGS'
    assert ('store', '3', 'FLAGS', '(\\Seen \\Answered)') in fake.calls


def test_set_flags_validation_and_store_failure() -> None:
    toolset, fake = _imap(store=('NO', []))
    with pytest.raises(ValueError, match='at least one'):
        toolset.set_flags(1)
    with pytest.raises(ValueError, match='mutually exclusive'):
        toolset.set_flags(1, replace=['\\Seen'], add=['\\Flagged'])
    assert fake.calls == []
    with pytest.raises(RuntimeError, match=r'IMAP STORE \+FLAGS failed: NO'):
        toolset.set_flags(1, add=['\\Seen'])


def test_mark_read_and_unread() -> None:
    toolset, fake = _imap()
    toolset.mark_read({'uid': 2})
    toolset.mark_unread(2, 'Work')
    stores = [call for call in fake.calls if call[0] == 'store']
    assert stores == [
        ('store', '2', '+FLAGS', '(\\Seen)'),
        ('store', '2', '-FLAGS', '(\\Seen)'),
    ]


def test_copy_and_move_message() -> None:
    toolset, fake = _imap(copy=('OK', [b'[COPYUID 1 2 3]']))
    assert toolset.copy_message(7, 'Archive', mailbox='Work') == {
        'uid': 7,
        'from': 'Work',
        'to': 'Archive',
        'info': ['[COPYUID', '1', '2', '3]'],
    }
    assert ('copy', '7', '"Archive"') in fake.calls
    fake.calls.clear()
    moved = toolset.move_message(7, 'Archive')
    assert moved['to'] == 'Archive'
    assert [n for n in fake.names() if n in {'copy', 'store', 'expunge'}] == [
        'copy',
        'store',
        'expunge',
    ]
    assert ('store', '7', '+FLAGS', '(\\Deleted)') in fake.calls


def test_copy_and_move_failures_do_not_delete_the_source() -> None:
    toolset, fake = _imap(copy=('NO', []))
    with pytest.raises(RuntimeError, match='IMAP COPY failed: NO'):
        toolset.copy_message(1, 'X')
    with pytest.raises(RuntimeError, match='IMAP COPY failed: NO'):
        toolset.move_message(1, 'X')
    assert 'store' not in fake.names()
    assert 'expunge' not in fake.names()
    toolset, _ = _imap(expunge=('NO', []))
    with pytest.raises(RuntimeError, match='IMAP EXPUNGE failed: NO'):
        toolset.move_message(1, 'X')


def test_append_message_encodes_strings_and_joins_flags() -> None:
    toolset, fake = _imap(append=('OK', [b'APPENDUID 1 2']))
    result = toolset.append_message('Drafts', 'Subject: x\r\n\r\nbody', flags=['\\Draft', '\\Seen'])
    assert result == {'mailbox': 'Drafts', 'bytes': 18, 'info': ['APPENDUID', '1', '2']}
    assert ('append', '"Drafts"', '\\Draft \\Seen', None, b'Subject: x\r\n\r\nbody') in fake.calls
    toolset.append_message('Drafts', b'raw')
    assert fake.calls[-2][2] == ''
    with pytest.raises(ValueError, match='raw_message'):
        toolset.append_message('Drafts', '')
    toolset, _ = _imap(append=('NO', []))
    with pytest.raises(RuntimeError, match='IMAP APPEND failed: NO'):
        toolset.append_message('Drafts', 'x')


@pytest.mark.parametrize(
    ('method', 'args', 'command', 'call_args', 'label'),
    [
        ('create_mailbox', ('New',), 'create', ('"New"',), 'CREATE'),
        ('rename_mailbox', ('Old', 'New'), 'rename', ('"Old"', '"New"'), 'RENAME'),
        ('subscribe_mailbox', ('News',), 'subscribe', ('"News"',), 'SUBSCRIBE'),
        ('unsubscribe_mailbox', ('News',), 'unsubscribe', ('"News"',), 'UNSUBSCRIBE'),
        ('delete_mailbox', ('Old',), 'delete', ('"Old"',), 'DELETE'),
    ],
)
def test_mailbox_management_commands(
    method: str, args: tuple[str, ...], command: str, call_args: tuple[str, ...], label: str
) -> None:
    toolset, fake = _imap()
    result = getattr(toolset, method)(*args)
    assert result['info'] == ['done']
    assert (command, *call_args) in fake.calls
    failing, _ = _imap(**{command: ('NO', [])})
    with pytest.raises(RuntimeError, match=f'IMAP {label} failed: NO'):
        getattr(failing, method)(*args)


@pytest.mark.parametrize(
    ('method', 'args'),
    [
        ('create_mailbox', ('',)),
        ('rename_mailbox', ('', 'x')),
        ('rename_mailbox', ('x', '')),
        ('subscribe_mailbox', ('',)),
        ('unsubscribe_mailbox', ('',)),
        ('delete_mailbox', ('',)),
    ],
)
def test_mailbox_management_rejects_empty_names(method: str, args: tuple[str, ...]) -> None:
    toolset, fake = _imap()
    with pytest.raises(ValueError, match=r'must be non-empty|non-empty string'):
        getattr(toolset, method)(*args)
    assert fake.calls == []


def test_delete_message_and_expunge() -> None:
    toolset, fake = _imap(expunge=('OK', [b'1 EXPUNGE']))
    result = toolset.delete_message({'uid': 5}, mailbox='Work')
    assert result == {'uid': 5, 'mailbox': 'Work', 'info': ['1', 'EXPUNGE']}
    assert ('store', '5', '+FLAGS', '(\\Deleted)') in fake.calls
    assert ('select', '"Work"', False) in fake.calls
    assert toolset.expunge('Work') == {'mailbox': 'Work', 'info': ['1', 'EXPUNGE']}
    failing, _ = _imap(expunge=('NO', []))
    with pytest.raises(RuntimeError, match='IMAP EXPUNGE failed: NO'):
        failing.delete_message(1)
    with pytest.raises(RuntimeError, match='IMAP EXPUNGE failed: NO'):
        failing.expunge()


# MARK: - SMTP fake


class FakeSmtp:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []
        self.sent: list[EmailMessage] = []
        self.refused: dict[str, tuple[int, bytes]] = {}
        self.fail: set[str] = set()
        self.ehlo_reply: tuple[int, bytes] = (250, b'mail.example.test hello')
        self.noop_reply: tuple[int, bytes] = (250, b'OK')

    def _maybe_fail(self, name: str) -> None:
        self.calls.append((name,))
        if name in self.fail:
            message = f'{name} failed'
            raise OSError(message)

    def starttls(self, *args: Any, **kwargs: Any) -> tuple[int, bytes]:
        self._maybe_fail('starttls')
        return (220, b'ready')

    def login(self, user: str, password: str) -> tuple[int, bytes]:
        self._maybe_fail('login')
        self.calls[-1] = ('login', user, password)
        return (235, b'ok')

    def send_message(
        self,
        msg: EmailMessage,
        from_addr: str | None = None,
        to_addrs: Iterable[str] | None = None,
    ) -> dict[str, tuple[int, bytes]]:
        self._maybe_fail('send_message')
        self.calls[-1] = ('send_message', from_addr, list(to_addrs or []))
        self.sent.append(msg)
        return self.refused

    def sendmail(
        self, from_addr: str, to_addrs: Iterable[str], msg: bytes | str
    ) -> dict[str, tuple[int, bytes]]:
        self._maybe_fail('sendmail')
        self.calls[-1] = ('sendmail', from_addr, list(to_addrs), msg)
        return self.refused

    def noop(self) -> tuple[int, bytes]:
        self._maybe_fail('noop')
        return self.noop_reply

    def ehlo(self, name: str | None = None) -> tuple[int, bytes]:
        self._maybe_fail('ehlo')
        return self.ehlo_reply

    def helo(self, name: str | None = None) -> tuple[int, bytes]:
        self._maybe_fail('helo')
        return (250, b'helo reply')

    def quit(self) -> tuple[int, bytes]:
        self._maybe_fail('quit')
        return (221, b'bye')


def _smtp(**kwargs: Any) -> tuple[SMTPToolSet, FakeSmtp]:
    fake = FakeSmtp()
    options: dict[str, Any] = {
        'sender': 'me@example.test',
        'username': 'user',
        'password': 'pw',
        'client_factory': lambda: fake,
    }
    options.update(kwargs)
    return SMTPToolSet(**options), fake


# MARK: - SMTP construction


def test_smtp_constructor_validation() -> None:
    with pytest.raises(ValueError, match='exactly one'):
        SMTPToolSet(sender='a@b.c', use_ssl=True, starttls=True, client_factory=FakeSmtp)
    with pytest.raises(ValueError, match='host is required'):
        SMTPToolSet(sender='a@b.c')
    with pytest.raises(ValueError, match='sender is required'):
        SMTPToolSet(host='h')
    with pytest.raises(ValueError, match='sender is required'):
        SMTPToolSet(client_factory=FakeSmtp)


@pytest.mark.parametrize(('use_ssl', 'expected'), [(True, 'ssl'), (False, 'plain')])
def test_smtp_default_factory_builds_ssl_or_plain_client(
    monkeypatch: pytest.MonkeyPatch, use_ssl: bool, expected: str
) -> None:
    built: list[tuple[str, str, int]] = []
    fake = FakeSmtp()

    def make(kind: str) -> Callable[..., FakeSmtp]:
        def factory(*, host: str, port: int) -> FakeSmtp:
            built.append((kind, host, port))
            return fake

        return factory

    monkeypatch.setattr(smtp_module.smtplib, 'SMTP_SSL', make('ssl'))
    monkeypatch.setattr(smtp_module.smtplib, 'SMTP', make('plain'))
    toolset = SMTPToolSet(
        host='smtp.example.test',
        sender='me@example.test',
        port=2525,
        use_ssl=use_ssl,
    )
    toolset.send_raw_email('Subject: x\r\n\r\nbody', ['a@example.test'])
    assert built == [(expected, 'smtp.example.test', 2525)]
    assert ('login',) not in fake.calls


# MARK: - SMTP validate_connection


def test_validate_connection_reports_server_state() -> None:
    toolset, fake = _smtp(starttls=True, use_ssl=False)
    assert toolset.validate_connection() == {
        'ok': True,
        'ehlo': {'code': 250, 'message': 'mail.example.test hello'},
        'noop': {'code': 250, 'message': 'OK'},
        'sender': 'me@example.test',
        'authenticated': True,
    }
    assert [c[0] for c in fake.calls] == ['starttls', 'ehlo', 'login', 'noop', 'quit']


def test_validate_connection_falls_back_to_helo_and_tolerates_missing_noop() -> None:
    toolset, fake = _smtp(username='')
    fake.fail = {'ehlo', 'noop'}
    result = toolset.validate_connection()
    assert result['ehlo'] == {'code': 250, 'message': 'helo reply'}
    assert result['noop'] is None
    assert result['authenticated'] is False
    assert 'login' not in [c[0] for c in fake.calls]


def test_validate_connection_tolerates_total_helo_failure_and_quit_failure() -> None:
    toolset, fake = _smtp()
    fake.fail = {'ehlo', 'helo', 'quit'}
    result = toolset.validate_connection()
    assert result['ok'] is True
    assert result['ehlo'] is None


def test_validate_connection_login_failure_propagates_and_quits() -> None:
    toolset, fake = _smtp()
    fake.fail = {'login'}
    with pytest.raises(OSError, match='login failed'):
        toolset.validate_connection()
    assert fake.calls[-1] == ('quit',)


def test_smtp_reply_message_is_decoded_with_replacement() -> None:
    toolset, fake = _smtp()
    fake.ehlo_reply = (250, b'bad \xff byte')
    assert toolset.validate_connection()['ehlo'] == {'code': 250, 'message': 'bad � byte'}


# MARK: - SMTP send_raw_email


def test_send_raw_email_reports_accepted_and_refused() -> None:
    toolset, fake = _smtp(starttls=True, use_ssl=False)
    fake.refused = {'bad@example.test': (550, b'no such user')}
    result = toolset.send_raw_email(
        b'raw bytes', ['ok@example.test', 'bad@example.test'], sender='other@example.test'
    )
    assert result == {
        'accepted': ['ok@example.test'],
        'refused': {'bad@example.test': (550, b'no such user')},
        'sender': 'other@example.test',
    }
    assert (
        'sendmail',
        'other@example.test',
        ['ok@example.test', 'bad@example.test'],
        b'raw bytes',
    ) in (fake.calls)
    assert [c[0] for c in fake.calls] == ['starttls', 'login', 'sendmail', 'quit']


def test_send_raw_email_defaults_sender_and_skips_login_without_username() -> None:
    toolset, fake = _smtp(username='')
    result = toolset.send_raw_email('text', ['a@example.test'])
    assert result['sender'] == 'me@example.test'
    assert 'login' not in [c[0] for c in fake.calls]


def test_send_raw_email_validation_and_cleanup() -> None:
    toolset, fake = _smtp()
    with pytest.raises(ValueError, match='recipients'):
        toolset.send_raw_email('x', [])
    with pytest.raises(ValueError, match='raw_message'):
        toolset.send_raw_email('', ['a@example.test'])
    assert fake.calls == []
    fake.fail = {'sendmail', 'quit'}
    with pytest.raises(OSError, match='sendmail failed'):
        toolset.send_raw_email('x', ['a@example.test'])
    assert fake.calls[-1] == ('quit',)


def test_send_raw_email_requires_some_sender() -> None:
    toolset, _ = _smtp()
    toolset._sender = ''  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    with pytest.raises(ValueError, match='sender is required'):
        toolset.send_raw_email('x', ['a@example.test'])


# MARK: - SMTP send_email


def test_send_email_builds_message_and_reports_recipients() -> None:
    toolset, fake = _smtp()
    fake.refused = {'c@example.test': (450, b'try later')}
    result = toolset.send_email(
        ['a@example.test', 'b@example.test'],
        'Hi',
        'text part',
        body_html='<p>html part</p>',
        cc=['c@example.test'],
        bcc=['d@example.test'],
        reply_to='r@example.test',
    )
    assert result == {
        'accepted': ['a@example.test', 'b@example.test', 'd@example.test'],
        'refused': {'c@example.test': (450, b'try later')},
        'subject': 'Hi',
        'to': ['a@example.test', 'b@example.test'],
    }
    message = fake.sent[0]
    assert message['From'] == 'me@example.test'
    assert message['To'] == 'a@example.test, b@example.test'
    assert message['Cc'] == 'c@example.test'
    assert message['Bcc'] == 'd@example.test'
    assert message['Reply-To'] == 'r@example.test'
    assert message.get_content_type() == 'multipart/alternative'
    assert fake.calls[-2] == (
        'send_message',
        None,
        ['a@example.test', 'b@example.test', 'c@example.test', 'd@example.test'],
    )
    assert fake.calls[0] == ('login', 'user', 'pw')


def test_send_email_html_only_uses_empty_text_and_sender_override() -> None:
    toolset, fake = _smtp(username='', starttls=True, use_ssl=False)
    toolset.send_email(['a@example.test'], 'S', body_html='<b>x</b>', sender='alt@example.test')
    message = fake.sent[0]
    assert message['From'] == 'alt@example.test'
    for header in ('Cc', 'Bcc', 'Reply-To'):
        assert message[header] is None
    assert message.get_body(preferencelist=('plain',)).get_content().strip() == ''  # type: ignore[union-attr]
    assert [c[0] for c in fake.calls] == ['starttls', 'send_message', 'quit']


def test_send_email_attachments_resolve_content_types() -> None:
    toolset, fake = _smtp()
    toolset.send_email(
        ['a@example.test'],
        'S',
        'body',
        attachments=[
            {'filename': 'report.pdf', 'content': b'%PDF'},
            {'filename': 'notes.txt', 'content': 'text content', 'content_type': 'text/markdown'},
            {'filename': 'blob.zzzunknown', 'content': bytearray(b'\x00\x01')},
            {'filename': 'weird', 'content': b'x', 'content_type': 'justmain'},
        ],
    )
    parts = list(fake.sent[0].iter_attachments())
    assert [(p.get_filename(), p.get_content_type()) for p in parts] == [
        ('report.pdf', 'application/pdf'),
        ('notes.txt', 'text/markdown'),
        ('blob.zzzunknown', 'application/octet-stream'),
        ('weird', 'justmain/octet-stream'),
    ]
    assert parts[0].get_payload(decode=True) == b'%PDF'
    assert parts[1].get_payload(decode=True) == b'text content'
    assert parts[2].get_payload(decode=True) == b'\x00\x01'


def test_send_email_keeps_attachment_filename_as_header_value_only() -> None:
    toolset, fake = _smtp()
    toolset.send_email(
        ['a@example.test'],
        'S',
        'body',
        attachments=[{'filename': '../../etc/passwd', 'content': b'x'}],
    )
    part = next(fake.sent[0].iter_attachments())
    # The name is carried verbatim as metadata; nothing is read from or written to disk.
    assert part.get_filename() == '../../etc/passwd'


def test_send_email_rejects_bad_attachment_content_before_connecting() -> None:
    toolset, fake = _smtp()
    with pytest.raises(TypeError, match="Attachment 'x' content must be bytes or string"):
        toolset.send_email(
            ['a@example.test'], 'S', 'body', attachments=[{'filename': 'x', 'content': 5}]
        )
    assert fake.calls == []


def test_send_email_validation() -> None:
    toolset, fake = _smtp()
    with pytest.raises(ValueError, match='at least one recipient'):
        toolset.send_email([], 'S', 'b')
    with pytest.raises(ValueError, match='body_text or body_html'):
        toolset.send_email(['a@example.test'], 'S')
    assert fake.calls == []


@pytest.mark.parametrize(
    'kwargs',
    [
        {'subject': 'Hi\r\nBcc: evil@example.test'},
        {'to': ['a@example.test\r\nBcc: evil@example.test']},
        {'reply_to': 'r@example.test\nX-Injected: 1'},
    ],
)
def test_send_email_refuses_header_injection(kwargs: dict[str, Any]) -> None:
    toolset, fake = _smtp()
    arguments: dict[str, Any] = {'to': ['a@example.test'], 'subject': 'S', 'body_text': 'b'}
    arguments.update(kwargs)
    with pytest.raises(ValueError, match=r'linefeed|carriage return|newline'):
        toolset.send_email(**arguments)
    assert fake.calls == []


def test_send_email_quit_failure_is_swallowed() -> None:
    toolset, fake = _smtp()
    fake.fail = {'quit'}
    assert toolset.send_email(['a@example.test'], 'S', 'b')['accepted'] == ['a@example.test']
