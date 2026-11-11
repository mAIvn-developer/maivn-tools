# pyright: strict
"""Duo requests are signed over Duo's documented canonical string (U06-D16)."""

from __future__ import annotations

import base64
import hashlib
import hmac
from typing import Any
from urllib.parse import quote

import pytest

from maivn_tools.connectors.duo import DuoToolSet
from maivn_tools.connectors.duo import connector as duo_module
from maivn_tools.testing import MockTransport, json_response

DATE = 'Tue, 21 Aug 2012 17:29:18 -0000'
HOST = 'api-xxxxxxxx.duosecurity.com'


def _frozen_date(**_kwargs: object) -> str:
    return DATE


def _expected_authorization(method: str, path: str, params: dict[str, str]) -> str:
    # Duo Admin API "Authentication": RFC 3986 encoding of each key and value
    # (space as %20, '~' unreserved), sorted by key, joined with '&'.
    query = '&'.join(
        f'{quote(key, "~")}={quote(value, "~")}' for key, value in sorted(params.items())
    )
    canonical = f'{DATE}\n{method}\n{HOST}\n{path}\n{query}'
    digest = hmac.new(b'skey-secret', canonical.encode(), hashlib.sha512).hexdigest()
    return 'Basic ' + base64.b64encode(f'DIXXXXXXXXXXXXXXXXXX:{digest}'.encode()).decode()


def test_spaces_and_tildes_are_signed_the_way_duo_canonicalizes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(duo_module.email.utils, 'formatdate', _frozen_date)
    transport = MockTransport()
    transport.enqueue(json_response({'stat': 'OK', 'response': {}}))
    duo = DuoToolSet(
        ikey='DIXXXXXXXXXXXXXXXXXX', skey='skey-secret', api_host=HOST, transport=transport
    )

    duo.create_user(username='ada~l', realname='Ada Lovelace')

    request = transport.requests[0]
    params: dict[str, Any] = {key: str(value) for key, value in request.params.items()}
    assert request.headers['Authorization'] == _expected_authorization(
        request.method, '/admin/v1/users', params
    )
