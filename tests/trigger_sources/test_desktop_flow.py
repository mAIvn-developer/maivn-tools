from __future__ import annotations

import base64
import hashlib
from http.server import BaseHTTPRequestHandler
from io import BytesIO
from typing import Any, Self
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import pytest

from maivn_tools.runtime.http import HttpRequest, HttpResponse, UrllibTransport
from maivn_tools.trigger_sources import _oauth as oauth
from maivn_tools.trigger_sources._state import Profile, Source, SourceError


@pytest.mark.parametrize(
    ('source', 'permission'),
    [
        ('google-drive', 'https://www.googleapis.com/auth/drive.metadata.readonly'),
        ('google-calendar', 'https://www.googleapis.com/auth/calendar.events.readonly'),
        ('onedrive', 'Files.Read'),
        ('outlook', 'Calendars.Read'),
    ],
)
def test_desktop_authorization_binds_the_exact_client_and_pkce_exchange(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    source: Source,
    permission: str,
) -> None:
    """Exercise the actual HTTP callback parser and OAuth flow with no listener or network."""
    monkeypatch.setenv('MAIVN_GOOGLE_CLIENT_ID', 'google-test-app')
    monkeypatch.setenv('MAIVN_GOOGLE_CLIENT_SECRET', 'desktop-only')
    monkeypatch.setenv('MAIVN_MICROSOFT_CLIENT_ID', 'ms-test-app')
    google = source.startswith('google-')
    user = Mock(return_value={'sub': 'google-user', 'id': 'ms-user'})
    monkeypatch.setattr(oauth, 'json_get', user)
    links: list[dict[str, list[str]]] = []
    redirect = 'http://127.0.0.1:48739/callback'

    class LocalOnly:
        def __init__(self, address: tuple[str, int], handler: type[BaseHTTPRequestHandler]) -> None:
            assert address == ('127.0.0.1', 48739)
            self.handler = handler

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *args: object) -> None:
            pass

        def handle_request(self) -> None:
            link = capsys.readouterr().err.strip().splitlines()[-1]
            parts = urlsplit(link)
            assert parts.hostname == (
                'accounts.google.com' if google else 'login.microsoftonline.com'
            )
            fields = parse_qs(parts.query)
            links.append(fields)
            assert fields['redirect_uri'] == [redirect] and fields['response_type'] == ['code']
            assert fields['code_challenge_method'] == ['S256']
            assert fields['client_id'] == ['google-test-app' if google else 'ms-test-app']
            assert permission in fields['scope'][0].split()
            if google:
                assert fields['access_type'] == ['offline']
            else:
                assert 'offline_access' in fields['scope'][0].split()
            assert 'desktop-only' not in link
            request = Mock()
            request.makefile.return_value = BytesIO(
                (
                    f'GET /callback?state={fields["state"][0]}&code=synthetic-code HTTP/1.0\r\n'
                    'Host: 127.0.0.1:48739\r\n\r\n'
                ).encode()
            )
            fake_server: Any = self
            self.handler(request, ('127.0.0.1', 12345), fake_server)
            assert b'200 OK' in request.sendall.call_args_list[0].args[0]

    def exchange(_transport: UrllibTransport, request: HttpRequest) -> HttpResponse:
        assert request.method == 'POST' and request.data
        assert request.url == (
            'https://oauth2.googleapis.com/token'
            if google
            else 'https://login.microsoftonline.com/common/oauth2/v2.0/token'
        )
        body = parse_qs(request.data.decode())
        assert body['code'] == ['synthetic-code'] and body['redirect_uri'] == [redirect]
        assert body['client_id'] == links[-1]['client_id']
        assert body.get('client_secret') == (['desktop-only'] if google else None)
        verifier = body['code_verifier'][0]
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(
            b'='
        )
        assert challenge.decode() == links[-1]['code_challenge'][0]
        return HttpResponse(
            status=200,
            headers={},
            url=request.url,
            body=b'{"access_token":"test-access","expires_in":3600,"refresh_token":"test-refresh"}',
        )

    monkeypatch.setattr(oauth, 'HTTPServer', LocalOnly)
    monkeypatch.setattr(UrllibTransport, 'send', exchange)
    profile = Profile(binding='project', source=source, options={})
    oauth.sign_in(profile)
    assert profile.grant and profile.grant.account == ('google-user' if google else 'ms-user')
    assert profile.grant.refresh == 'test-refresh'
    first = profile.grant
    user.return_value = {'id': 'other', 'sub': 'other'}
    with pytest.raises(SourceError, match='another account'):
        oauth.sign_in(profile)
    assert profile.grant == first
    assert len(links) == 2 and links[0]['state'] != links[1]['state']
    assert links[0]['code_challenge'] != links[1]['code_challenge']
    assert not capsys.readouterr().err
