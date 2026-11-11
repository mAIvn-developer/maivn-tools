# pyright: strict
"""Characterization tests for the Gmail OAuth descriptor.

The descriptor carries only public facts (endpoints, scopes, consent
parameters, env-var names). These tests pin the full contract, its registry
entry, and the authorization URL a host builds from it.
"""

from __future__ import annotations

import dataclasses
from urllib.parse import parse_qs, urlsplit

import pytest

import maivn_tools.auth.oauth_descriptor as descriptor_module
from maivn_tools.auth import (
    OAuth2ConnectorDescriptor,
    OAuth2EndpointConfig,
    OAuth2Flow,
    get_oauth_connector_descriptor,
    register_oauth_connector_descriptor,
)
from maivn_tools.connectors.google_workspace import GMAIL_OAUTH_DESCRIPTOR
from maivn_tools.connectors.google_workspace.oauth import (
    GMAIL_OAUTH_DESCRIPTOR as MODULE_DESCRIPTOR,
)
from maivn_tools.testing import MockTransport


def test_descriptor_is_the_complete_expected_value() -> None:
    assert GMAIL_OAUTH_DESCRIPTOR is MODULE_DESCRIPTOR
    assert (
        OAuth2ConnectorDescriptor(
            connector_id='gmail',
            provider='google',
            client_id_env='GMAIL_OAUTH_CLIENT_ID',
            client_secret_env='GMAIL_OAUTH_CLIENT_SECRET',
            endpoints=OAuth2EndpointConfig(
                authorize_url='https://accounts.google.com/o/oauth2/v2/auth',
                token_url='https://oauth2.googleapis.com/token',
                device_authorization_url=None,
            ),
            default_scopes=('https://www.googleapis.com/auth/gmail.readonly',),
            authorization_params=(('access_type', 'offline'), ('prompt', 'consent')),
            requires_refresh_token=True,
        )
        == GMAIL_OAUTH_DESCRIPTOR
    )


def test_descriptor_holds_env_names_not_credentials() -> None:
    fields = {f.name for f in dataclasses.fields(GMAIL_OAUTH_DESCRIPTOR)}
    assert 'client_id' not in fields
    assert 'client_secret' not in fields
    assert GMAIL_OAUTH_DESCRIPTOR.client_id_env.isupper()
    assert GMAIL_OAUTH_DESCRIPTOR.client_secret_env is not None
    assert GMAIL_OAUTH_DESCRIPTOR.client_secret_env.isupper()


def test_descriptor_is_immutable() -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        GMAIL_OAUTH_DESCRIPTOR.connector_id = 'other'  # pyright: ignore[reportAttributeAccessIssue]


def test_descriptor_is_registered_under_gmail() -> None:
    assert get_oauth_connector_descriptor('gmail') is GMAIL_OAUTH_DESCRIPTOR


def test_reregistration_rules_for_gmail(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(descriptor_module, '_DESCRIPTORS', {'gmail': GMAIL_OAUTH_DESCRIPTOR})
    same = dataclasses.replace(GMAIL_OAUTH_DESCRIPTOR)
    assert register_oauth_connector_descriptor(same) is same
    widened = dataclasses.replace(
        GMAIL_OAUTH_DESCRIPTOR,
        default_scopes=('https://mail.google.com/',),
    )
    with pytest.raises(ValueError, match='OAuth descriptor already registered: gmail'):
        register_oauth_connector_descriptor(widened)


def test_authorization_url_built_from_descriptor() -> None:
    descriptor = GMAIL_OAUTH_DESCRIPTOR
    flow = OAuth2Flow(
        client_id='1234-fake.apps.googleusercontent.com',
        endpoints=descriptor.endpoints,
        transport=MockTransport(),
    )
    url = flow.authorization_url(
        redirect_uri='https://app.example.test/oauth/callback',
        scope=' '.join(descriptor.default_scopes),
        state='state-xyz',
        extra=dict(descriptor.authorization_params),
    )
    parts = urlsplit(url)
    assert f'{parts.scheme}://{parts.netloc}{parts.path}' == descriptor.endpoints.authorize_url
    assert parse_qs(parts.query) == {
        'response_type': ['code'],
        'client_id': ['1234-fake.apps.googleusercontent.com'],
        'redirect_uri': ['https://app.example.test/oauth/callback'],
        'scope': ['https://www.googleapis.com/auth/gmail.readonly'],
        'state': ['state-xyz'],
        'access_type': ['offline'],
        'prompt': ['consent'],
    }
