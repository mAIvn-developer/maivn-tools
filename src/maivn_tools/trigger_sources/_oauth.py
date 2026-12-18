"""One local authorization-code flow per connection. Tokens never go to mAIvn."""

from __future__ import annotations

import os
import secrets
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

from maivn_tools.auth import OAuth2EndpointConfig, OAuth2Flow, OAuth2Token, generate_pkce_challenge

from ._http import GRAPH, json_get
from ._state import Grant, Journal, Profile, SourceError

_GOOGLE_AUTH = OAuth2EndpointConfig(
    authorize_url='https://accounts.google.com/o/oauth2/v2/auth',
    token_url='https://oauth2.googleapis.com/token',
)
_MS_AUTH = OAuth2EndpointConfig(
    authorize_url='https://login.microsoftonline.com/common/oauth2/v2.0/authorize',
    token_url='https://login.microsoftonline.com/common/oauth2/v2.0/token',
)
_SCOPES = {
    'google-drive': 'openid https://www.googleapis.com/auth/drive.metadata.readonly',
    'google-calendar': 'openid https://www.googleapis.com/auth/calendar.events.readonly',
    'onedrive': 'offline_access User.Read Files.Read',
    'outlook': 'offline_access User.Read Calendars.Read',
}
_HOST = '127.0.0.1'
_PORT = 48739
_REDIRECT = f'http://{_HOST}:{_PORT}/callback'


def _flow(source: str) -> tuple[str, OAuth2Flow]:
    google = source.startswith('google-')
    key = 'MAIVN_GOOGLE_CLIENT_ID' if google else 'MAIVN_MICROSOFT_CLIENT_ID'
    client_id = os.environ.get(key, '').strip()
    if not client_id:
        raise SourceError(f'Set {key} for this desktop application.')
    flow = OAuth2Flow(
        client_id=client_id,
        endpoints=_GOOGLE_AUTH if google else _MS_AUTH,
        client_secret=(os.environ.get('MAIVN_GOOGLE_CLIENT_SECRET', '').strip() or None)
        if google
        else None,
        token_auth_style='body',
    )
    return client_id, flow


def callback_code(path: str, *, host: str, state: str) -> str | None:
    if host != f'{_HOST}:{_PORT}' or not path.startswith('/callback?') or len(path) > 8192:
        return None
    params = parse_qs(urlsplit(path).query, keep_blank_values=True)
    candidate = params.get('state', [])
    codes = params.get('code', [])
    if (
        len(candidate) != 1
        or not candidate[0].isascii()
        or not secrets.compare_digest(candidate[0], state)
        or 'error' in params
        or len(codes) != 1
        or not codes[0]
    ):
        return None
    return codes[0]


def _authorize(flow: OAuth2Flow, source: str) -> OAuth2Token:
    challenge = generate_pkce_challenge()
    state = secrets.token_urlsafe(32)
    extra = {'prompt': 'select_account'}
    if source.startswith('google-'):
        extra = {'prompt': 'consent select_account', 'access_type': 'offline'}
    url = flow.authorization_url(
        redirect_uri=_REDIRECT, scope=_SCOPES[source], state=state, pkce=challenge, extra=extra
    )
    result: list[str] = []

    class Callback(BaseHTTPRequestHandler):
        timeout = 3

        def log_message(self, format: str, *args: object) -> None:
            pass  # Never record the code or callback URL.

        def do_GET(self) -> None:
            # One attempt. A rejected callback cannot be used to change the pending account.
            code = callback_code(self.path, host=self.headers.get('Host', ''), state=state)
            self.send_response(200 if code else 400)
            self.send_header('Content-Type', 'text/plain; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.end_headers()
            if code:
                result.append(code)
            _ = self.wfile.write(
                b'Return to the terminal to check sign-in.' if code else b'Sign-in refused.'
            )

    class Loopback(HTTPServer):
        allow_reuse_address = False

        def handle_error(self, request: object, client_address: object) -> None:
            pass  # No exception can include a code in a shared terminal.

    with Loopback((_HOST, _PORT), Callback) as server:
        server.timeout = 180
        sys.stderr.write(f'Open this sign-in link on this computer. Keep it private.\n{url}\n')
        server.handle_request()
    if len(result) != 1:
        raise SourceError('Sign-in cancelled, timed out or invalid. Start a new sign-in.')
    return flow.exchange_code(result[0], redirect_uri=_REDIRECT, pkce_verifier=challenge.verifier)


def _account(source: str, access: str) -> str:
    if source.startswith('google-'):
        value = json_get('https://openidconnect.googleapis.com/v1/userinfo', access).get('sub')
    else:
        value = json_get(f'{GRAPH}/me?$select=id', access).get('id')
    if not isinstance(value, str) or not value.strip():
        raise SourceError('Provider did not confirm the signed-in account.')
    return value


def _expires(token: OAuth2Token) -> float:
    return token.expires_at.timestamp() if token.expires_at is not None else 0


def sign_in(profile: Profile) -> None:
    if profile.source not in _SCOPES:
        raise SourceError('This source does not use provider sign-in.')
    client_id, flow = _flow(profile.source)
    try:
        token = _authorize(flow, profile.source)
    except SourceError:
        raise
    except Exception:
        raise SourceError(
            'Could not complete sign-in. Check the desktop client and callback.'
        ) from None
    if not token.refresh_token:
        raise SourceError('Provider did not grant offline access. Reconnect with offline consent.')
    account = _account(profile.source, token.access_token)
    if profile.grant and account != profile.grant.account:
        raise SourceError('This connection belongs to another account. Create a new connection.')
    profile.grant = Grant(
        client_id=client_id,
        account=account,
        refresh=token.refresh_token,
        access=token.access_token,
        expires=_expires(token),
    )


def access_token(journal: Journal, profile: Profile) -> str:
    grant = profile.grant
    if not grant:
        raise SourceError('Sign in to this connection first.')
    client_id, flow = _flow(profile.source)
    if client_id != grant.client_id:
        raise SourceError('OAuth client changed. Reconnect the same account before polling.')
    if not grant.access or grant.expires <= time.time() + 60:
        try:
            token = flow.refresh(grant.refresh)
        except Exception:
            raise SourceError(
                'Could not renew sign-in. Retry or reconnect the same account.'
            ) from None
        # Save a rotated refresh token before any other request can fail.
        grant.refresh = token.refresh_token or grant.refresh
        grant.access = token.access_token
        grant.expires = _expires(token)
        journal.save(profile)
    if _account(profile.source, grant.access) != grant.account:
        raise SourceError('Signed-in account changed. Poll stopped without advancing.')
    return grant.access
