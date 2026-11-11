"""Characterization tests for the runtime retry, rate-limit, pagination and error helpers."""

# pyright: strict
from __future__ import annotations

import random
from typing import Any

import pytest

from maivn_tools.runtime import (
    AuthError,
    ConnectorError,
    NotFoundError,
    OffsetPaginator,
    PermissionDeniedError,
    ProviderError,
    RateLimitError,
    RateLimitPolicy,
    RetryableError,
    RetryPolicy,
    TokenBucket,
    TransportError,
    ValidationError,
    normalize_status_error,
)

# MARK: RetryPolicy


@pytest.mark.parametrize(
    ('kwargs', 'message'),
    [
        ({'max_attempts': 0}, 'max_attempts must be at least 1'),
        ({'initial_backoff_seconds': -0.1}, 'initial_backoff_seconds must be non-negative'),
        ({'max_backoff_seconds': -1.0}, 'max_backoff_seconds must be non-negative'),
        ({'backoff_multiplier': 0.0}, 'backoff_multiplier must be positive'),
        ({'backoff_multiplier': -2.0}, 'backoff_multiplier must be positive'),
    ],
)
def test_retry_policy_rejects_invalid_configuration(kwargs: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        RetryPolicy(**kwargs)


def test_retry_policy_accepts_boundary_values() -> None:
    policy = RetryPolicy(max_attempts=1, initial_backoff_seconds=0.0, max_backoff_seconds=0.0)
    assert policy.backoff_seconds(1) == 0.0
    assert policy.should_retry(1, RetryableError('x')) is False


def test_retry_policy_defaults() -> None:
    policy = RetryPolicy()
    assert policy.max_attempts == 3
    assert policy.initial_backoff_seconds == 0.5
    assert policy.max_backoff_seconds == 30.0
    assert policy.backoff_multiplier == 2.0
    assert policy.jitter is True
    assert policy.retry_on == (RetryableError, RateLimitError, TransportError)


def test_retry_policy_should_retry_respects_budget_and_types() -> None:
    policy = RetryPolicy(max_attempts=3)
    assert policy.should_retry(1, RetryableError('x')) is True
    assert policy.should_retry(2, RateLimitError('x')) is True
    assert policy.should_retry(2, TransportError('x')) is True
    assert policy.should_retry(3, RetryableError('x')) is False
    assert policy.should_retry(1, AuthError('x')) is False
    assert policy.should_retry(1, ConnectorError('x')) is False
    assert policy.should_retry(1, ValueError('x')) is False


def test_retry_policy_custom_retry_on() -> None:
    policy = RetryPolicy(max_attempts=2, retry_on=(NotFoundError,))
    assert policy.should_retry(1, NotFoundError('x')) is True
    assert policy.should_retry(1, RetryableError('x')) is False


def test_retry_policy_exponential_backoff_without_jitter() -> None:
    policy = RetryPolicy(
        initial_backoff_seconds=0.5, backoff_multiplier=3.0, max_backoff_seconds=10, jitter=False
    )
    assert [policy.backoff_seconds(a) for a in (0, 1, 2, 3, 4)] == [0.5, 0.5, 1.5, 4.5, 10]


def test_retry_policy_retry_after_overrides_and_is_capped() -> None:
    policy = RetryPolicy(initial_backoff_seconds=2, max_backoff_seconds=5, jitter=True)
    assert policy.backoff_seconds(1, retry_after_seconds=3.0) == 3.0
    assert policy.backoff_seconds(1, retry_after_seconds=0.0) == 0.0
    assert policy.backoff_seconds(1, retry_after_seconds=60.0) == 5
    no_jitter = RetryPolicy(initial_backoff_seconds=2, jitter=False)
    assert no_jitter.backoff_seconds(1, retry_after_seconds=-1.0) == 2


def test_retry_policy_full_jitter_uses_supplied_rng() -> None:
    policy = RetryPolicy(initial_backoff_seconds=1.0, max_backoff_seconds=3.0)
    expected = random.Random(7).uniform(0.0, 3.0)  # noqa: S311 - deterministic test rng
    assert policy.backoff_seconds(3, rng=random.Random(7)) == expected  # noqa: S311
    expected_low = random.Random(7).uniform(0.0, 1.0)  # noqa: S311
    assert policy.backoff_seconds(1, rng=random.Random(7)) == expected_low  # noqa: S311


def test_retry_policy_jitter_without_rng_stays_within_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[float, float]] = []

    def fake_uniform(low: float, high: float) -> float:
        calls.append((low, high))
        return high / 2

    monkeypatch.setattr(random, 'uniform', fake_uniform)
    policy = RetryPolicy(initial_backoff_seconds=4.0, max_backoff_seconds=6.0)
    assert policy.backoff_seconds(2) == 3.0
    assert calls == [(0.0, 6.0)]


# MARK: RateLimitPolicy / TokenBucket


@pytest.mark.parametrize(
    ('kwargs', 'message'),
    [
        ({'requests_per_second': 0, 'burst': 1}, 'requests_per_second must be positive'),
        ({'requests_per_second': 1, 'burst': 0}, 'burst must be at least 1'),
        ({'requests_per_second': 1, 'burst': 1, 'scope': ''}, 'scope must be a non-empty'),
    ],
)
def test_rate_limit_policy_validation(kwargs: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        RateLimitPolicy(**kwargs)


def test_rate_limit_policy_default_scope() -> None:
    assert RateLimitPolicy(requests_per_second=1, burst=1).scope == 'per_connection'


class _Clock:
    def __init__(self, start: float = 50.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now


def test_token_bucket_exposes_policy_and_starts_full() -> None:
    policy = RateLimitPolicy(requests_per_second=2, burst=3)
    bucket = TokenBucket(policy, now=_Clock())
    assert bucket.policy is policy
    assert bucket.available_tokens() == 3.0


def test_token_bucket_multi_token_acquire_and_wait() -> None:
    clock = _Clock()
    bucket = TokenBucket(RateLimitPolicy(requests_per_second=2, burst=3), now=clock)
    assert bucket.try_acquire(3) is True
    assert bucket.available_tokens() == 0.0
    assert bucket.try_acquire() is False
    assert bucket.time_until_available(2) == 1.0
    clock.now += 0.5
    assert bucket.available_tokens() == 1.0
    assert bucket.time_until_available() == 0.0
    assert bucket.try_acquire(2) is False
    clock.now += 0.5
    assert bucket.try_acquire(2) is True


def test_token_bucket_refill_is_capped_at_burst_and_ignores_clock_regression() -> None:
    clock = _Clock()
    bucket = TokenBucket(RateLimitPolicy(requests_per_second=10, burst=2), now=clock)
    assert bucket.try_acquire(2) is True
    clock.now += 100
    assert bucket.available_tokens() == 2.0
    assert bucket.try_acquire(2) is True
    clock.now -= 50
    assert bucket.available_tokens() == 0.0
    clock.now += 0.1
    assert bucket.available_tokens() == 0.0


@pytest.mark.parametrize('tokens', [0, -1])
def test_token_bucket_rejects_non_positive_token_counts(tokens: int) -> None:
    bucket = TokenBucket(RateLimitPolicy(requests_per_second=1, burst=1), now=_Clock())
    with pytest.raises(ValueError, match='tokens must be at least 1'):
        bucket.try_acquire(tokens)
    with pytest.raises(ValueError, match='tokens must be at least 1'):
        bucket.time_until_available(tokens)


# MARK: OffsetPaginator


@pytest.mark.parametrize('size', [0, -5])
def test_offset_paginator_rejects_non_positive_page_size(size: int) -> None:
    with pytest.raises(ValueError, match='page_size must be at least 1'):
        OffsetPaginator(lambda _offset, _limit: {}, page_size=size)


def test_offset_paginator_accepts_page_size_one() -> None:
    pages: list[dict[str, Any]] = [{'items': [1]}, {'items': []}]
    calls: list[tuple[int, int]] = []

    def fetch(offset: int, limit: int) -> dict[str, Any]:
        calls.append((offset, limit))
        return pages[len(calls) - 1]

    assert list(OffsetPaginator(fetch, page_size=1).iter_items()) == [1]
    assert calls == [(0, 1), (1, 1)]


# MARK: Errors


def test_connector_error_detail_is_copied_and_public_message_matches() -> None:
    detail = {'url': 'https://api.example.test/x'}
    err = ConnectorError('boom', detail=detail, status=418)
    detail['url'] = 'mutated'
    assert err.detail == {'url': 'https://api.example.test/x'}
    assert err.status == 418
    assert err.public_message() == 'boom'
    assert ConnectorError('plain').detail == {}
    assert ConnectorError('plain').status is None


@pytest.mark.parametrize(
    ('status', 'expected'),
    [
        (400, ValidationError),
        (401, AuthError),
        (403, PermissionDeniedError),
        (404, NotFoundError),
        (409, ValidationError),
        (422, ValidationError),
        (429, RateLimitError),
        (500, RetryableError),
        (599, RetryableError),
        (600, ProviderError),
        (418, ProviderError),
        (499, ProviderError),
    ],
)
def test_normalize_status_error_mapping(status: int, expected: type[ProviderError]) -> None:
    err = normalize_status_error(status, 'msg', detail={'k': 'v'}, retry_after_seconds=4.0)
    assert type(err) is expected
    assert err.status == status
    assert err.detail == {'k': 'v'}
    assert str(err) == 'msg'


def test_normalize_status_error_only_rate_limit_keeps_retry_after() -> None:
    err = normalize_status_error(429, 'slow down', retry_after_seconds=4.0)
    assert isinstance(err, RateLimitError)
    assert err.retry_after_seconds == 4.0
