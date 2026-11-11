# pyright: strict
"""Webhook verification fixes (U06-D22, D23, D24, D36)."""

from __future__ import annotations

import hashlib
import hmac

import pytest

from maivn_tools.events.webhooks import (
    SignatureMismatchError,
    WebhookVerifier,
    verify_hmac_signature,
)

SECRET = 'shared-secret'
BODY = b'{"event":"ping"}'


def _hex(content: bytes) -> str:
    return hmac.new(SECRET.encode(), content, hashlib.sha256).hexdigest()


# MARK: - U06-D23: a non-finite timestamp never passes the freshness check


@pytest.mark.parametrize('stamp', ['nan', 'NaN', 'inf', '-inf', 'infinity'])
def test_non_finite_timestamps_are_refused(stamp: str) -> None:
    verifier = WebhookVerifier(secret=SECRET, timestamp_header='X-Timestamp')

    with pytest.raises(SignatureMismatchError, match='Timestamp'):
        verifier.verify({'X-Maivn-Signature': _hex(BODY), 'X-Timestamp': stamp}, BODY, now=1000.0)


# MARK: - U06-D24: a non-ASCII signature is a mismatch, not a crash


@pytest.mark.parametrize('signature', ['é' * 64, 'sig\u2028nature'])
def test_non_ascii_hex_signatures_are_a_mismatch(signature: str) -> None:
    with pytest.raises(SignatureMismatchError):
        verify_hmac_signature(SECRET, BODY, signature)


# MARK: - U06-D36: hex digests compare case-insensitively


def test_upper_case_hex_signatures_verify() -> None:
    verify_hmac_signature(SECRET, BODY, _hex(BODY).upper())


def test_a_wrong_upper_case_signature_still_fails() -> None:
    with pytest.raises(SignatureMismatchError):
        verify_hmac_signature(SECRET, BODY, ('0' * 64).upper())


# MARK: - U06-D22: the timestamp is signed where the provider's scheme signs it

# Slack's published example ("Verifying requests from Slack"): signing secret,
# request timestamp, raw body and the resulting X-Slack-Signature.
SLACK_SECRET = '8f742231b10e8888abcd99yyyzzz85a5'
SLACK_TIMESTAMP = '1531420618'
SLACK_BODY = (
    b'token=xyzz0WbapA4vBCDEFasx0q6G&team_id=T1DC2JH3J&team_domain=testteamnow'
    b'&channel_id=G8PSS9T3V&channel_name=foobar&user_id=U2CERLKJA&user_name=roadrunner'
    b'&command=%2Fwebhook-collect&text=&response_url=https%3A%2F%2Fhooks.slack.com'
    b'%2Fcommands%2FT1DC2JH3J%2F397700885554%2F96rGlfmibIGlgcZRskXaIFfN'
    b'&trigger_id=398738663015.47445629121.803a0bc887a14d10d2c447fce8b6703c'
)
SLACK_SIGNATURE = 'v0=a2114d57b48eac39b9ad189dd8316235a7b4a8d21a10bd27519666489c69b503'


def _slack_verifier() -> WebhookVerifier:
    return WebhookVerifier(
        secret=SLACK_SECRET,
        signature_header='X-Slack-Signature',
        timestamp_header='X-Slack-Request-Timestamp',
        signed_content='v0:{timestamp}:{body}',
        signature_prefix='v0=',
    )


def _slack_headers(
    timestamp: str = SLACK_TIMESTAMP, signature: str = SLACK_SIGNATURE
) -> dict[str, str]:
    return {'X-Slack-Signature': signature, 'X-Slack-Request-Timestamp': timestamp}


def test_slack_published_example_verifies() -> None:
    _slack_verifier().verify(_slack_headers(), SLACK_BODY, now=float(SLACK_TIMESTAMP) + 10)


def test_a_replay_with_a_refreshed_timestamp_is_refused() -> None:
    later = str(int(SLACK_TIMESTAMP) + 3600)

    with pytest.raises(SignatureMismatchError, match='does not match'):
        _slack_verifier().verify(_slack_headers(timestamp=later), SLACK_BODY, now=float(later))


def test_a_signature_without_the_scheme_prefix_is_refused() -> None:
    bare = SLACK_SIGNATURE.removeprefix('v0=')

    with pytest.raises(SignatureMismatchError):
        _slack_verifier().verify(
            _slack_headers(signature=bare), SLACK_BODY, now=float(SLACK_TIMESTAMP)
        )


@pytest.mark.parametrize(
    ('template', 'timestamp_header'),
    [
        ('v0:{timestamp}:{body}', None),
        ('{timestamp}', 'X-Timestamp'),
        ('{body}', 'X-Timestamp'),
        ('{timestamp}{body}{body}', 'X-Timestamp'),
    ],
)
def test_signed_content_templates_are_validated(
    template: str, timestamp_header: str | None
) -> None:
    with pytest.raises(ValueError, match='signed_content'):
        WebhookVerifier(secret=SECRET, timestamp_header=timestamp_header, signed_content=template)


def test_body_only_verification_is_unchanged() -> None:
    verifier = WebhookVerifier(secret=SECRET, timestamp_header='X-Timestamp')

    verifier.verify({'X-Maivn-Signature': _hex(BODY), 'X-Timestamp': '1000'}, BODY, now=1000.0)
