# pyright: strict
"""Token, PKCE-verifier and device-code reprs carry no secrets (U06-D25)."""

from __future__ import annotations

from maivn_tools.auth.oauth import OAuth2Token
from maivn_tools.auth.oauth_flow import DeviceCodeGrant, PKCEChallenge


def test_token_repr_hides_access_and_refresh_tokens() -> None:
    token = OAuth2Token(access_token='at-secret', scopes=('read',), refresh_token='rt-secret')

    text = repr(token)

    assert 'at-secret' not in text
    assert 'rt-secret' not in text
    assert "scopes=('read',)" in text


def test_pkce_repr_hides_the_verifier_but_shows_the_public_challenge() -> None:
    text = repr(PKCEChallenge(verifier='verifier-secret', challenge='public-challenge'))

    assert 'verifier-secret' not in text
    assert 'public-challenge' in text


def test_device_grant_repr_hides_the_device_code_but_shows_the_user_code() -> None:
    grant = DeviceCodeGrant(
        device_code='device-secret',
        user_code='ABCD-EFGH',
        verification_uri='https://example.test/device',
        verification_uri_complete=None,
        expires_in=600,
        interval=5,
    )

    text = repr(grant)

    assert 'device-secret' not in text
    assert 'ABCD-EFGH' in text


def test_hidden_fields_still_compare_and_read() -> None:
    assert OAuth2Token(access_token='a') != OAuth2Token(access_token='b')
    assert OAuth2Token(access_token='a').access_token == 'a'
