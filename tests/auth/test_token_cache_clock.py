# pyright: strict
"""TokenCache uses the clock it is given (U06-D29)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from maivn_tools.auth.oauth import OAuth2Token
from maivn_tools.auth.oauth_flow import TokenCache


def test_an_injected_clock_decides_expiry() -> None:
    now = datetime.now(tz=timezone.utc)
    fresh = OAuth2Token(access_token='fresh', expires_at=now + timedelta(minutes=10))
    refreshed = OAuth2Token(access_token='refreshed', expires_at=now + timedelta(hours=2))
    one_hour_later = (now + timedelta(hours=1)).timestamp()
    cache = TokenCache(lambda: refreshed, clock=lambda: one_hour_later)
    cache.set(fresh)

    assert cache().access_token == 'refreshed'


def test_the_default_clock_keeps_a_fresh_token() -> None:
    fresh = OAuth2Token(
        access_token='fresh', expires_at=datetime.now(tz=timezone.utc) + timedelta(minutes=10)
    )
    cache = TokenCache(lambda: OAuth2Token(access_token='refreshed'))
    cache.set(fresh)

    assert cache().access_token == 'fresh'
