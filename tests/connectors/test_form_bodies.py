# pyright: strict
"""Stripe and Chargebee send POST fields in a form body, not the URL (U06-D8)."""

from __future__ import annotations

from urllib.parse import parse_qs

from maivn_tools.connectors.chargebee import ChargebeeToolSet
from maivn_tools.connectors.stripe import StripeToolSet
from maivn_tools.testing import MockTransport, json_response

FORM = 'application/x-www-form-urlencoded'


def _transport() -> MockTransport:
    transport = MockTransport()
    transport.enqueue(json_response({'id': 'x'}))
    return transport


def _form(data: bytes | None) -> dict[str, list[str]]:
    assert data is not None
    return parse_qs(data.decode())


def test_stripe_fields_travel_in_the_body() -> None:
    transport = _transport()

    StripeToolSet(api_key='sk_test', transport=transport).create_customer(
        email='a@example.test', metadata={'tier': 'gold'}
    )

    request = transport.requests[0]
    assert request.params == {}
    assert request.headers['Content-Type'] == FORM
    assert _form(request.data) == {'email': ['a@example.test'], 'metadata[tier]': ['gold']}
    assert 'a@example.test' not in request.url


def test_stripe_payment_intents_keep_their_idempotency_key() -> None:
    transport = _transport()

    StripeToolSet(api_key='sk_test', transport=transport).create_payment_intent(
        amount=1000, currency='usd', idempotency_key='idem-1'
    )

    request = transport.requests[0]
    assert request.params == {}
    assert request.headers['Idempotency-Key'] == 'idem-1'
    assert _form(request.data) == {'amount': ['1000'], 'currency': ['usd']}


def test_chargebee_fields_travel_in_the_body() -> None:
    transport = _transport()

    ChargebeeToolSet(site='acme', api_key='k', transport=transport).create_customer(
        {'email': 'a@example.test', 'first_name': 'Ada'}
    )

    request = transport.requests[0]
    assert request.params == {}
    assert request.headers['Content-Type'] == FORM
    assert _form(request.data) == {'email': ['a@example.test'], 'first_name': ['Ada']}
