"""Offline tests exercise real private files, lock, command, SDK and retry identities."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock

import pytest
from maivn._internal.local_file_security import private_file
from maivn.connection_events import TriggerPublisher

from maivn_tools.trigger_sources import __main__ as cli
from maivn_tools.trigger_sources import _sync
from maivn_tools.trigger_sources._state import (
    Change,
    Grant,
    Journal,
    Page,
    Profile,
    RateLimitedError,
    SourceError,
)

from .support import ARGS, BASE, setup_file


def journal(path: Path) -> Journal:
    return Journal(path, project_id='A', connection_id='c1', base_url=BASE)


@pytest.mark.parametrize(
    ('key', 'value'),
    [
        ('project_id', 'B'),
        ('connection_id', 'c2'),
        ('callback_url', 'https://another.invalid/v1/connections/c1/events'),
        ('callback_url', BASE + '/v1/connections/c1/events?q=x'),
        ('setup_kind', 'email_inbox'),
        ('one_time_secret', ''),
    ],
)
def test_no_project_type_or_host_substitution(tmp_path: Path, key: str, value: str) -> None:
    path = setup_file(tmp_path, **{key: value})
    with pytest.raises(SourceError, match='does not match'):
        journal(path)


def test_corrupt_or_transplanted_state_cannot_reset_baseline(tmp_path: Path) -> None:
    store = journal(setup_file(tmp_path))
    store.save(Profile(binding=store.binding, source='nasa-news', options={}))
    private_file(store.path)
    with store.locked(), pytest.raises((ValueError, OSError, RuntimeError)), store.locked():
        pytest.fail('concurrent writer admitted')
    with store.locked():
        assert store.read() is not None
    store.path.write_bytes(b'{')
    with pytest.raises(SourceError, match='Invalid provider state'):
        store.read()
    store.path.write_text(
        Profile(binding='different', source='nasa-news', options={}).model_dump_json()
    )
    with pytest.raises(SourceError, match='another project'):
        store.read()


def test_news_restart_reuses_saved_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path = setup_file(tmp_path)
    args = [*ARGS, '--secret-file', str(path)]
    news = Mock(side_effect=[(b'first', 'tag1'), None, (b'first', 'tag2'), (b'second', 'tag3')])
    send = Mock(side_effect=[403, 202])
    monkeypatch.setattr(_sync, 'news', news)
    monkeypatch.setattr(TriggerPublisher, '_send', send)
    assert cli.main(['configure', *args, '--source', 'nasa-news']) == 0
    assert cli.main(['configure', *args, '--source', 'nasa-news']) == 1
    assert cli.main(['pause', *args]) == 0
    assert cli.main(['poll', *args]) == 1
    assert cli.main(['status', *args]) == 0
    news.assert_not_called()
    assert cli.main(['resume', *args]) == 0
    for _ in range(3):
        assert cli.main(['poll', *args]) == 0
    send.assert_not_called()
    assert cli.main(['poll', *args]) == 1
    assert [call.args[0] for call in news.call_args_list] == [None, 'tag1', 'tag1', 'tag2']
    after_failure = journal(path).read()
    assert after_failure and len(after_failure.progress.pending) == 1
    assert cli.main(['poll', *args]) == 0
    assert news.call_count == 4
    one, two = send.call_args_list
    assert one == two and one.kwargs['require_dispatch'] is True
    assert json.loads(one.args[0])['data']['revision'] == 1
    done = journal(path).read()
    assert done and done.progress.pending == [] and done.progress.revision == 1
    output = capsys.readouterr()
    for private in ('never-log-this', 'tag1', 'tag3', done.progress.token):
        assert private not in output.out + output.err


def test_recover_mid_page_without_skipping_or_refetching(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = setup_file(tmp_path)
    store = journal(path)
    store.save(Profile(binding=store.binding, source='google-drive', options={'folder_id': 'docs'}))
    page = Page(
        token='next',
        pending=[Change(resource='google-drive:docs', item=str(i), version='1') for i in range(12)],
    )
    auth = Mock(return_value='access')
    fetch = Mock(return_value=page)
    send = Mock(side_effect=[202, 403, *([202] * 11)])
    monkeypatch.setattr(cli, 'access_token', auth)
    monkeypatch.setattr(cli, 'next_page', fetch)
    monkeypatch.setattr(TriggerPublisher, '_send', send)
    args = ['poll', *ARGS, '--secret-file', str(path)]
    assert cli.main(args) == 1
    paused = store.read()
    assert paused and len(paused.progress.pending) == 11 and paused.progress.pending[0].item == '1'
    assert cli.main(args) == 0
    recovered = store.read()
    assert recovered and len(recovered.progress.pending) == 1
    assert cli.main(args) == 0
    assert auth.call_count == 3 and fetch.call_count == 1
    assert send.call_args_list[1] == send.call_args_list[2]
    assert len({c.args[0] for c in send.call_args_list}) == 12


def test_state_write_failure_before_first_send(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = setup_file(tmp_path)
    store = journal(path)
    store.save(
        Profile(binding=store.binding, source='nasa-news', options={}, progress=Page(token='old'))
    )
    monkeypatch.setattr(_sync, 'news', Mock(return_value=(b'updated', None)))
    monkeypatch.setattr(Journal, 'save', Mock(side_effect=OSError('simulated full disk')))
    send = Mock()
    monkeypatch.setattr(TriggerPublisher, '_send', send)
    assert cli.main(['poll', *ARGS, '--secret-file', str(path)]) == 1
    send.assert_not_called()
    profile = store.read()
    assert profile and profile.progress.token == 'old'


def test_new_baseline_preserves_binding_and_waits_for_delivery(tmp_path: Path) -> None:
    path = setup_file(tmp_path)
    args = [*ARGS, '--secret-file', str(path)]
    store = journal(path)
    profile = Profile(
        binding=store.binding,
        source='google-drive',
        options={'folder_id': 'docs'},
        grant=Grant(client_id='c', account='acct', refresh='refresh', access='access', expires=1.0),
        progress=Page(token='expired'),
    )
    store.save(profile)
    assert cli.main(['rebaseline', *args]) == 1
    profile.paused = True
    profile.progress.pending.append(Change(resource='google-drive:docs', item='1', version='2'))
    store.save(profile)
    assert cli.main(['rebaseline', *args]) == 1
    assert store.read() == profile
    profile.progress.pending.clear()
    store.save(profile)
    assert cli.main(['rebaseline', *args, '--folder-id', 'different']) == 1
    assert cli.main(['rebaseline', *args, '--source', 'onedrive']) == 1
    assert store.read() == profile
    assert cli.main(['rebaseline', *args]) == 0
    profile.progress = Page()
    assert store.read() == profile


def test_expired_outlook_window_can_roll_forward_on_the_same_connection(tmp_path: Path) -> None:
    path = setup_file(tmp_path)
    args = ['rebaseline', *ARGS, '--secret-file', str(path)]
    store = journal(path)
    now = datetime.now(UTC)
    profile = Profile(
        binding=store.binding,
        source='outlook',
        paused=True,
        progress=Page(token='old'),
        options={
            'start': (now - timedelta(days=2)).isoformat(),
            'end': (now - timedelta(days=1)).isoformat(),
        },
    )
    store.save(profile)
    begin, end = now.isoformat(), (now + timedelta(days=7)).isoformat()
    assert cli.main(args) == 1
    assert cli.main([*args, '--start', begin]) == 1
    assert cli.main([*args, '--start', end, '--end', begin]) == 1
    assert store.read() == profile
    assert cli.main([*args, '--start', begin, '--end', end]) == 0
    saved = store.read()
    assert saved and saved.paused and saved.options == {'start': begin, 'end': end}
    assert saved.progress == Page()


def test_rate_limit_survives_worker_restart_and_no_early_provider_read(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = setup_file(tmp_path)
    args = ['poll', *ARGS, '--secret-file', str(path)]
    store = journal(path)
    store.save(
        Profile(
            binding=store.binding,
            source='google-drive',
            options={'folder_id': 'docs'},
            progress=Page(token='safe'),
        )
    )
    access = Mock(return_value='token')
    read = Mock(side_effect=[RateLimitedError(300), Page(token='later')])
    clock = Mock(return_value=100.0)
    monkeypatch.setattr(cli, 'time', Mock(time=clock))
    monkeypatch.setattr(cli, 'access_token', access)
    monkeypatch.setattr(cli, 'next_page', read)
    assert cli.main(args) == 1
    clock.return_value = 399.5
    assert cli.main(args) == 1
    assert read.call_count == access.call_count == 1
    saved = store.read()
    assert saved and saved.progress.token == 'safe'
    clock.return_value = 400.0
    assert cli.main(args) == 0
    assert read.call_count == access.call_count == 2
