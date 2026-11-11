"""Characterization tests for ``maivn_tools.events.webhooks`` signature verification.

Digest vectors are the published RFC 4231 (SHA-256/512) and RFC 2202 (SHA-1)
HMAC test case 2: key ``Jefe``, data ``what do ya want for nothing?``.
"""

# pyright: strict
from __future__ import annotations

import base64
import hashlib
import hmac

import pytest

import maivn_tools.events.webhooks as webhooks_module
from maivn_tools.events.webhooks import (
    SignatureAlgorithm,
    SignatureMismatchError,
    WebhookVerifier,
    verify_hmac_signature,
)

KEY = 'Jefe'
DATA = b'what do ya want for nothing?'
RFC_DIGESTS = {
    SignatureAlgorithm.HMAC_SHA1: 'effcdf6ae5eb2fa2d27416d5f184df9c259a7c79',
    SignatureAlgorithm.HMAC_SHA256: (
        '5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843'
    ),
    SignatureAlgorithm.HMAC_SHA512: (
        '164b7a7bfcf819e2e395fbe73b56e0a387bd64222e831fd610270cd7ea250554'
        '9758bf75c05a994a6d034f65f8f0e6fdcaeab1a34d4a6b4b636e070a38bce737'
    ),
}
SECRET = 'whsec-characterization-3c1e'
BODY = b'{"event":"invoice.paid","id":"evt_1"}'
NOW = 1_800_000_000.0


def _hex(secret: str = SECRET, body: bytes = BODY) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def _b64(secret: str = SECRET, body: bytes = BODY) -> str:
    return base64.b64encode(hmac.new(secret.encode(), body, hashlib.sha256).digest()).decode()


# MARK: verify_hmac_signature


@pytest.mark.parametrize('algorithm', list(SignatureAlgorithm))
def test_rfc_vectors_verify_in_hex_and_base64(algorithm: SignatureAlgorithm) -> None:
    digest_hex = RFC_DIGESTS[algorithm]
    verify_hmac_signature(KEY, DATA, digest_hex, algorithm=algorithm)
    verify_hmac_signature(KEY.encode(), DATA, f'  {digest_hex}\n', algorithm=algorithm)
    digest_b64 = base64.b64encode(bytes.fromhex(digest_hex)).decode()
    verify_hmac_signature(KEY, DATA, f' {digest_b64} ', algorithm=algorithm, encoding='base64')


@pytest.mark.parametrize('algorithm', list(SignatureAlgorithm))
def test_digest_of_another_algorithm_is_rejected(algorithm: SignatureAlgorithm) -> None:
    for other, digest in RFC_DIGESTS.items():
        if other is algorithm:
            continue
        with pytest.raises(SignatureMismatchError, match='does not match payload'):
            verify_hmac_signature(KEY, DATA, digest, algorithm=algorithm)


def test_default_algorithm_is_sha256_hex() -> None:
    verify_hmac_signature(KEY, DATA, RFC_DIGESTS[SignatureAlgorithm.HMAC_SHA256])
    with pytest.raises(SignatureMismatchError):
        verify_hmac_signature(KEY, DATA, RFC_DIGESTS[SignatureAlgorithm.HMAC_SHA1])


def test_tampered_payload_or_wrong_secret_is_rejected() -> None:
    signature = _hex()
    with pytest.raises(SignatureMismatchError, match='does not match payload'):
        verify_hmac_signature(SECRET, BODY + b' ', signature)
    with pytest.raises(SignatureMismatchError, match='does not match payload'):
        verify_hmac_signature('other-secret', BODY, signature)
    with pytest.raises(SignatureMismatchError, match='does not match payload'):
        verify_hmac_signature(SECRET, BODY, signature[:-1])


def test_base64_mismatch_and_malformed_base64() -> None:
    wrong = _b64(secret='other-secret')
    with pytest.raises(SignatureMismatchError, match='does not match payload') as mismatch:
        verify_hmac_signature(SECRET, BODY, wrong, encoding='base64')
    assert _b64() not in str(mismatch.value)
    with pytest.raises(SignatureMismatchError, match='not valid base64') as malformed:
        verify_hmac_signature(SECRET, BODY, 'not*base64!', encoding='base64')
    assert malformed.value.__cause__ is not None
    # A hex digest is valid base64 text, so it decodes and then fails the comparison.
    with pytest.raises(SignatureMismatchError, match='does not match payload'):
        verify_hmac_signature(SECRET, BODY, _hex(), encoding='base64')
    with pytest.raises(SignatureMismatchError, match='not valid base64'):
        verify_hmac_signature(SECRET, BODY, _b64()[:-2], encoding='base64')


def test_empty_signature_is_rejected_before_hashing() -> None:
    with pytest.raises(SignatureMismatchError, match='Signature header is empty'):
        verify_hmac_signature(SECRET, BODY, '')


def test_unsupported_encoding_raises_plain_value_error() -> None:
    with pytest.raises(ValueError, match="Unsupported signature encoding: 'base32'") as caught:
        verify_hmac_signature(SECRET, BODY, _hex(), encoding='base32')
    assert not isinstance(caught.value, SignatureMismatchError)


def test_mismatch_messages_never_reveal_secret_or_expected_digest() -> None:
    with pytest.raises(SignatureMismatchError) as caught:
        verify_hmac_signature(SECRET, BODY, '00' * 32)
    assert SECRET not in str(caught.value)
    assert _hex() not in str(caught.value)


# MARK: WebhookVerifier


def test_verifier_defaults() -> None:
    verifier = WebhookVerifier(secret=SECRET)
    assert verifier.signature_header == 'X-Maivn-Signature'
    assert verifier.algorithm is SignatureAlgorithm.HMAC_SHA256
    assert verifier.encoding == 'hex'
    assert verifier.timestamp_header is None
    assert verifier.tolerance_seconds == 300
    verifier.verify({'x-maivn-signature': _hex()}, BODY)


def test_verifier_header_lookup_is_case_insensitive_and_configurable() -> None:
    verifier = WebhookVerifier(
        secret=SECRET,
        signature_header='X-Hub-Signature',
        encoding='base64',
        algorithm=SignatureAlgorithm.HMAC_SHA256,
    )
    verifier.verify({'Content-Type': 'application/json', 'X-HUB-SIGNATURE': _b64()}, BODY)
    with pytest.raises(SignatureMismatchError, match="Missing signature header 'X-Hub-Signature'"):
        verifier.verify({'X-Maivn-Signature': _hex()}, BODY)


def test_verifier_rejects_bad_signature() -> None:
    verifier = WebhookVerifier(secret=SECRET)
    with pytest.raises(SignatureMismatchError, match='does not match payload'):
        verifier.verify({'X-Maivn-Signature': _hex(secret='attacker')}, BODY)


def test_verifier_without_timestamp_header_ignores_timestamps() -> None:
    verifier = WebhookVerifier(secret=SECRET)
    verifier.verify({'X-Maivn-Signature': _hex(), 'X-Timestamp': '0'}, BODY, now=NOW)


def _ts_verifier(tolerance: int = 300) -> WebhookVerifier:
    return WebhookVerifier(
        secret=SECRET, timestamp_header='X-Timestamp', tolerance_seconds=tolerance
    )


@pytest.mark.parametrize('skew', [0.0, 300.0, -300.0, 299.5])
def test_timestamp_within_tolerance_is_accepted(skew: float) -> None:
    headers = {'X-Maivn-Signature': _hex(), 'x-timestamp': str(NOW + skew)}
    _ts_verifier().verify(headers, BODY, now=NOW)


@pytest.mark.parametrize('skew', [300.001, -300.001, 86_400.0])
def test_timestamp_outside_tolerance_is_rejected(skew: float) -> None:
    headers = {'X-Maivn-Signature': _hex(), 'X-Timestamp': str(NOW + skew)}
    with pytest.raises(SignatureMismatchError, match='possible replay'):
        _ts_verifier().verify(headers, BODY, now=NOW)


def test_timestamp_tolerance_is_configurable() -> None:
    headers = {'X-Maivn-Signature': _hex(), 'X-Timestamp': str(NOW - 10)}
    _ts_verifier(tolerance=10).verify(headers, BODY, now=NOW)
    with pytest.raises(SignatureMismatchError, match='possible replay'):
        _ts_verifier(tolerance=9).verify(headers, BODY, now=NOW)


def test_timestamp_defaults_to_wall_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(webhooks_module.time, 'time', lambda: NOW)
    fresh = {'X-Maivn-Signature': _hex(), 'X-Timestamp': str(int(NOW) - 5)}
    _ts_verifier().verify(fresh, BODY)
    stale = {'X-Maivn-Signature': _hex(), 'X-Timestamp': str(int(NOW) - 301)}
    with pytest.raises(SignatureMismatchError, match='possible replay'):
        _ts_verifier().verify(stale, BODY)


def test_missing_or_non_numeric_timestamp_is_rejected() -> None:
    with pytest.raises(SignatureMismatchError, match="Missing timestamp header 'X-Timestamp'"):
        _ts_verifier().verify({'X-Maivn-Signature': _hex()}, BODY, now=NOW)
    with pytest.raises(SignatureMismatchError, match='Timestamp header is not numeric') as caught:
        _ts_verifier().verify(
            {'X-Maivn-Signature': _hex(), 'X-Timestamp': '2026-10-10T00:00:00Z'}, BODY, now=NOW
        )
    assert isinstance(caught.value.__cause__, ValueError)


def test_check_order_signature_presence_then_timestamp_then_digest() -> None:
    verifier = _ts_verifier()
    with pytest.raises(SignatureMismatchError, match='Missing signature header'):
        verifier.verify({'X-Timestamp': 'junk'}, BODY, now=NOW)
    with pytest.raises(SignatureMismatchError, match='possible replay'):
        verifier.verify({'X-Maivn-Signature': 'bad', 'X-Timestamp': '0'}, BODY, now=NOW)
    with pytest.raises(SignatureMismatchError, match='does not match payload'):
        verifier.verify({'X-Maivn-Signature': 'bad', 'X-Timestamp': str(NOW)}, BODY, now=NOW)


def test_base64_decoding_is_strict_about_foreign_characters() -> None:
    signature = _b64()
    verify_hmac_signature(SECRET, BODY, signature, encoding='base64')
    smuggled = signature[:10] + '*' + signature[10:]
    with pytest.raises(SignatureMismatchError, match='not valid base64'):
        verify_hmac_signature(SECRET, BODY, smuggled, encoding='base64')
