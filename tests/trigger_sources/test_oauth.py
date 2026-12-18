from __future__ import annotations

from unittest.mock import Mock

import pytest

from maivn_tools.auth import OAuth2Flow, OAuth2Token
from maivn_tools.trigger_sources import _http as http
from maivn_tools.trigger_sources import _oauth as oauth
from maivn_tools.trigger_sources._state import Grant, Journal, Profile, Source, SourceError

HOST = '127.0.0.1:48739'


def test_loopback_callback_requires_exact_path_host_and_single_state_and_code() -> None:
    path = '/callback?state=one&code=two'
    assert oauth.callback_code(path, host=HOST, state='one') == 'two'
    assert oauth.callback_code(path, host='evil.invalid', state='one') is None
    for request in [
        path + '&code=other',
        path + '&state=one',
        path + '&error=denied',
        path.replace('one', 'other'),
        path.replace('callback', 'other'),
        path.replace('two', ''),
    ]:
        assert oauth.callback_code(request, host=HOST, state='one') is None


@pytest.mark.parametrize('source', ['google-drive', 'google-calendar', 'onedrive', 'outlook'])
def test_same_account_reconnect_only(monkeypatch: pytest.MonkeyPatch, source: Source) -> None:
    monkeypatch.setenv('MAIVN_GOOGLE_CLIENT_ID', 'test')
    monkeypatch.setenv('MAIVN_MICROSOFT_CLIENT_ID', 'test')
    monkeypatch.delenv('MAIVN_GOOGLE_CLIENT_SECRET', raising=False)
    profile = Profile(binding='key', source=source, options={})
    monkeypatch.setattr(
        oauth, '_authorize', Mock(return_value=OAuth2Token('private', refresh_token='old'))
    )
    fake = Mock(side_effect=[{'id': 'a', 'sub': 'a'}, {'id': 'b', 'sub': 'b'}])
    monkeypatch.setattr(oauth, 'json_get', fake)
    oauth.sign_in(profile)
    assert profile.grant and profile.grant.account == 'a'
    assert 'private' not in repr(profile)
    with pytest.raises(SourceError, match='another account'):
        oauth.sign_in(profile)
    assert profile.grant.account == 'a'
    assert fake.call_args.args[0] == (
        'https://openidconnect.googleapis.com/v1/userinfo'
        if source.startswith('google-')
        else http.GRAPH + '/me?$select=id'
    )


def test_refresh_is_preserved_before_identity_check_and_never_used_for_another_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv('MAIVN_MICROSOFT_CLIENT_ID', 'test')
    profile = Profile(
        binding='key',
        source='onedrive',
        options={},
        grant=Grant(client_id='test', account='a', refresh='old', access='access', expires=1),
    )
    journal = Mock(spec=Journal)
    refresh = Mock(return_value=OAuth2Token('new-access', refresh_token='rotated'))
    monkeypatch.setattr(OAuth2Flow, 'refresh', refresh)
    monkeypatch.setattr(oauth, 'json_get', Mock(return_value={'id': 'b'}))
    with pytest.raises(SourceError, match='changed'):
        oauth.access_token(journal, profile)
    journal.save.assert_called_once_with(profile)
    assert profile.grant and profile.grant.refresh == 'rotated'
    monkeypatch.setenv('MAIVN_MICROSOFT_CLIENT_ID', 'other')
    with pytest.raises(SourceError, match='client changed'):
        oauth.access_token(journal, profile)
    refresh.assert_called_once_with('old')


@pytest.mark.parametrize(
    'url',
    [
        'https://other.invalid/',
        http.NASA,
        'http://www.googleapis.com/',
        'https://graph.microsoft.com@other.invalid/',
        http.GRAPH + '/me#fragment',
    ],
)
def test_credentials_limited_to_provider_hosts(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    client = Mock()
    monkeypatch.setattr(http.http.client, 'HTTPSConnection', client)
    with pytest.raises(SourceError):
        http.json_get(url, 'test')
    client.assert_not_called()


@pytest.mark.parametrize('status', [301, 401, 403, 410, 429, 500])
def test_no_redirects_and_no_body_in_errors(monkeypatch: pytest.MonkeyPatch, status: int) -> None:
    client = Mock()
    response = client.return_value.getresponse.return_value
    response.status = status
    monkeypatch.setattr(http.http.client, 'HTTPSConnection', client)
    with pytest.raises(SourceError) as err:
        http.json_get(http.GRAPH + '/me?$select=id', 'test-credential')
    assert 'test-credential' not in str(err.value)
    response.read.assert_not_called()
    client.return_value.close.assert_called_once()


def test_retry_after_is_bounded_to_operational_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(http, 'time', Mock(time=Mock(return_value=0)))
    assert http.retry_delay('90') == 90
    assert http.retry_delay('Thu, 01 Jan 1970 00:02:00 GMT') == 120
    assert http.retry_delay(None) == http.retry_delay('invalid') == 60


@pytest.mark.parametrize(
    ('error_body', 'limited'),
    [
        (b'{"error":{"errors":[{"reason":"userRateLimitExceeded"}]}}', True),
        (b'{"error":{"errors":[{"reason":"rateLimitExceeded"}]}}', True),
        (b'{"error":{"message":"rateLimitExceeded","errors":[{"reason":"forbidden"}]}}', False),
        (b'{"error":{"errors":[{"reason":[]}]}}', False),
        (b'untrusted provider message', False),
    ],
)
def test_google_forbidden_is_not_always_a_revoked_grant(
    monkeypatch: pytest.MonkeyPatch, error_body: bytes, limited: bool
) -> None:
    client = Mock()
    response = client.return_value.getresponse.return_value
    response.status = 403
    response.read.return_value = error_body
    response.getheader.return_value = '90'
    monkeypatch.setattr(http.http.client, 'HTTPSConnection', client)
    with pytest.raises(SourceError) as caught:
        http.json_get(http.GOOGLE + '/drive/v3/changes', 'test-credential')
    assert isinstance(caught.value, http.RateLimitedError) == limited
    assert ('90 seconds' in str(caught.value)) == limited
    assert 'test-credential' not in str(caught.value)
    assert 'rateLimitExceeded' not in str(caught.value)
    response.read.assert_called_once_with(8192)
    client.return_value.close.assert_called_once()
