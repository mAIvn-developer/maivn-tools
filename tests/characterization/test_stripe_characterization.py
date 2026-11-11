# pyright: strict
"""Characterization tests for the Stripe connector (U06 child B)."""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qsl

import pytest

from maivn_tools.connectors.stripe import StripeToolSet
from maivn_tools.connectors.stripe.connector import stripe_form_encode
from maivn_tools.testing import MockTransport, json_response
from maivn_tools.testing.transport import RecordedRequest

BASE = 'https://api.stripe.com'


def _form(request: RecordedRequest) -> dict[str, str]:
    """Return a POST's form-encoded body (U06-D8: the fields left the URL)."""
    assert request.params == {}
    assert request.headers['Content-Type'] == 'application/x-www-form-urlencoded'
    return dict(parse_qsl((request.data or b'').decode(), keep_blank_values=True))


def _stripe(*bodies: Any, **kwargs: Any) -> tuple[StripeToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return StripeToolSet(api_key='sk_test_fake', transport=transport, **kwargs), transport


# MARK: - Helpers


def test_form_encoding_flattens_nested_values() -> None:
    encoded = stripe_form_encode(
        {
            'email': 'a@example.test',
            'metadata': {'order': 7, 'flag': True, 'off': False, 'none': None},
            'items': [{'price': 'price_1', 'quantity': 2}, {'price': 'price_2'}],
        }
    )
    assert encoded == {
        'email': 'a@example.test',
        'metadata[order]': '7',
        'metadata[flag]': 'true',
        'metadata[off]': 'false',
        'metadata[none]': '',
        'items[0][price]': 'price_1',
        'items[0][quantity]': '2',
        'items[1][price]': 'price_2',
    }


def test_form_encoding_collects_repeated_keys_into_lists() -> None:
    two = stripe_form_encode({'a[b]': 1, 'c': 'x', 'a': {'b': 2}})
    assert two == {'a[b]': ['1', '2'], 'c': 'x'}
    three = stripe_form_encode({'p[q][r]': 1, 'p[q]': {'r': 2}, 'p': {'q': {'r': 3}}})
    assert three == {'p[q][r]': ['1', '2', '3']}


@pytest.mark.parametrize(
    ('amount', 'currency', 'expected'),
    [
        (1234, 'usd', '12.34 USD'),
        ('500', 'eur', '5.00 EUR'),
        (99, None, '0.99'),
        (None, 'usd', ''),
        ('abc', 'usd', ''),
        ([], 'usd', ''),
    ],
)
def test_amounts_are_formatted_in_major_units(amount: Any, currency: Any, expected: str) -> None:
    stripe, _ = _stripe({'data': [{'amount': amount, 'currency': currency}]})
    assert stripe.list_charges()['charges'][0]['amount'] == expected


def test_customer_balance_is_formatted_only_for_integers() -> None:
    stripe, _ = _stripe(
        {'data': [{'balance': 1234, 'currency': 'usd'}, {'balance': '1234', 'currency': 'usd'}]}
    )
    first, second = stripe.list_customers()['customers']
    assert first['balance'] == '12.34 USD'
    assert 'balance' not in second


@pytest.mark.parametrize(
    ('candidate', 'expected'),
    [
        ('cus_raw', 'cus_raw'),
        ({'id': 'cus_1'}, 'cus_1'),
        ({'id': 'sub_1', 'customer_id': 'cus_9'}, 'cus_9'),
        ({'meta': {'inner': [{'id': 'cus_deep'}]}}, 'cus_deep'),
        ([{'id': 'in_1'}, {'id': 'cus_2'}], 'cus_2'),
        (('cus_tuple',), 'cus_tuple'),
        ('not-prefixed', 'not-prefixed'),
    ],
)
def test_id_resolution_accepts_strings_dicts_and_lists(candidate: Any, expected: str) -> None:
    stripe, transport = _stripe({'deleted': True})
    stripe.delete_customer(candidate)
    assert transport.requests[0].url == f'{BASE}/v1/customers/{expected}'


@pytest.mark.parametrize(
    'candidate',
    ['', {}, {'id': 'sub_1'}, ['x', {'id': 5}], 7, None, [[], {}], {'a': {'id': 'in_1'}}],
)
def test_id_resolution_failure_makes_no_request(candidate: Any) -> None:
    stripe, transport = _stripe()
    with pytest.raises(ValueError, match='could not resolve a Stripe ID'):
        stripe.delete_customer(candidate)
    assert transport.requests == []


# MARK: - Construction


def test_constructor_headers_and_version_pinning() -> None:
    stripe, transport = _stripe({'available': []})
    stripe.get_balance()
    request = transport.requests[0]
    assert request.url == f'{BASE}/v1/balance'
    assert request.headers['Authorization'] == 'Bearer sk_test_fake'
    assert request.headers['Stripe-Version'] == '2025-03-31.basil'
    unpinned, unpinned_transport = _stripe({}, api_version=None, base_url='https://stripe.test/')
    unpinned.get_balance()
    assert 'Stripe-Version' not in unpinned_transport.requests[0].headers
    assert unpinned_transport.requests[0].url == 'https://stripe.test/v1/balance'
    assert unpinned.client.auth is not None
    with pytest.raises(ValueError, match='api_key is required'):
        StripeToolSet(api_key='')


# MARK: - Customers


def test_list_customers_summaries() -> None:
    stripe, transport = _stripe(
        {
            'data': [
                {
                    'id': 'cus_1',
                    'name': 'Ann',
                    'email': 'ann@example.test',
                    'currency': 'usd',
                    'delinquent': 1,
                    'balance': -250,
                    'created': 17,
                },
                'junk',
                {'id': 'cus_3'},
            ],
            'has_more': True,
        }
    )
    result = stripe.list_customers(
        email='ann@example.test',
        limit=5,
        starting_after='cus_0',
        ending_before='cus_9',
        include_ids=True,
    )
    request = transport.requests[0]
    assert request.url == f'{BASE}/v1/customers'
    assert request.params == {
        'limit': 5,
        'email': 'ann@example.test',
        'starting_after': 'cus_0',
        'ending_before': 'cus_9',
    }
    first, second = result['customers']
    assert first == {
        'customer_ref': 'customer_1',
        'name': 'Ann',
        'email': 'ann@example.test',
        'description': '',
        'currency': 'USD',
        'delinquent': True,
        'created': 17,
        'balance': '-2.50 USD',
        'customer_id': 'cus_1',
    }
    assert second['customer_ref'] == 'customer_3'
    assert 'balance' not in second
    assert result['has_more'] is True
    assert result['next_cursor'] == 'cus_3'


def test_list_customers_defaults_hide_ids_and_empty_cursor() -> None:
    stripe, transport = _stripe({'data': [{'id': 'cus_1'}]}, {'data': []}, {'data': ['junk']})
    result = stripe.list_customers()
    assert transport.requests[0].params == {'limit': 10}
    assert 'customer_id' not in result['customers'][0]
    assert result['has_more'] is False
    assert stripe.list_customers() == {'customers': [], 'has_more': False, 'next_cursor': None}
    assert stripe.list_customers()['next_cursor'] is None
    for bad in (0, 101):
        with pytest.raises(ValueError, match='between 1 and 100'):
            stripe.list_customers(limit=bad)


def test_customer_crud_requests() -> None:
    stripe, transport = _stripe(
        {'id': 'cus_1'}, {'id': 'cus_new'}, {'id': 'cus_1'}, {'deleted': True}
    )
    stripe.get_customer('cus_1')
    stripe.create_customer(email='a@example.test', metadata={'k': 'v'})
    stripe.update_customer({'id': 'cus_1'}, name='New')
    assert stripe.delete_customer({'customer_id': 'cus_1'}) == {'deleted': True}
    get, create, update, delete = transport.requests
    assert (get.method, get.url) == ('GET', f'{BASE}/v1/customers/cus_1')
    assert (create.method, create.url) == ('POST', f'{BASE}/v1/customers')
    assert _form(create) == {'email': 'a@example.test', 'metadata[k]': 'v'}
    assert create.json_body is None
    assert (update.method, update.url, _form(update)) == (
        'POST',
        f'{BASE}/v1/customers/cus_1',
        {'name': 'New'},
    )
    assert (delete.method, delete.url) == ('DELETE', f'{BASE}/v1/customers/cus_1')


def test_customer_validation() -> None:
    stripe, transport = _stripe()
    with pytest.raises(ValueError, match='customer_id'):
        stripe.get_customer('')
    with pytest.raises(ValueError, match='at least one field'):
        stripe.create_customer()
    with pytest.raises(ValueError, match='at least one field'):
        stripe.update_customer('cus_1')
    with pytest.raises(ValueError, match='could not resolve'):
        stripe.update_customer({}, name='x')
    with pytest.raises(ValueError, match='could not resolve'):
        stripe.delete_customer({'id': 'sub_1'})
    assert transport.requests == []


# MARK: - Subscriptions


def test_list_subscriptions_summaries_with_basil_item_periods() -> None:
    stripe, transport = _stripe(
        {
            'data': [
                {
                    'id': 'sub_1',
                    'customer': 'cus_1',
                    'status': 'active',
                    'cancel_at_period_end': 1,
                    'current_period_start': 1,
                    'current_period_end': 2,
                    'items': {
                        'data': [
                            {
                                'quantity': 3,
                                'current_period_start': 100,
                                'current_period_end': 200,
                                'price': {'unit_amount': 1500, 'currency': 'usd'},
                            },
                            'junk',
                            {'quantity': 1, 'price': {'unit_amount': 500, 'currency': 'usd'}},
                            {'price': 'not-a-dict'},
                        ]
                    },
                },
                'junk',
                {
                    'id': 'sub_legacy',
                    'current_period_start': 5,
                    'current_period_end': 6,
                    'items': 'x',
                },
            ],
            'has_more': True,
        }
    )
    result = stripe.list_subscriptions(customer='cus_1', status='active', limit=2, include_ids=True)
    request = transport.requests[0]
    assert request.url == f'{BASE}/v1/subscriptions'
    assert request.params == {'limit': 2, 'customer': 'cus_1', 'status': 'active'}
    first, legacy = result['subscriptions']
    assert first == {
        'subscription_ref': 'subscription_1',
        'status': 'active',
        'currency': 'USD',
        'pricing': '15.00 USD x3; 5.00 USD',
        'current_period_start': 100,
        'current_period_end': 200,
        'cancel_at_period_end': True,
        'subscription_id': 'sub_1',
        'customer_id': 'cus_1',
    }
    assert legacy['subscription_ref'] == 'subscription_3'
    assert legacy['current_period_start'] == 5
    assert legacy['current_period_end'] == 6
    assert legacy['pricing'] == ''
    assert legacy['currency'] == ''
    assert result['has_more'] is True
    assert result['next_cursor'] == 'sub_legacy'


def test_list_subscriptions_defaults_and_validation() -> None:
    stripe, transport = _stripe({'data': [{'id': 'sub_1', 'items': {}}]}, {'data': ['junk']})
    result = stripe.list_subscriptions()
    assert transport.requests[0].params == {'limit': 10}
    assert 'subscription_id' not in result['subscriptions'][0]
    assert result['subscriptions'][0]['current_period_end'] is None
    assert stripe.list_subscriptions()['next_cursor'] is None
    for bad in (0, 101):
        with pytest.raises(ValueError, match='between 1 and 100'):
            stripe.list_subscriptions(limit=bad)


def test_create_and_cancel_subscription() -> None:
    stripe, transport = _stripe({'id': 'sub_new'}, {'id': 'sub_1'}, {'id': 'sub_1'})
    stripe.create_subscription(
        customer='cus_1', items=[{'price': 'price_1', 'quantity': 2}], trial_period_days=7
    )
    stripe.cancel_subscription({'subscription_id': 'sub_1'}, invoice_now=True, prorate=False)
    stripe.cancel_subscription('sub_1')
    create, cancel, bare = transport.requests
    assert _form(create) == {
        'customer': 'cus_1',
        'items[0][price]': 'price_1',
        'items[0][quantity]': '2',
        'trial_period_days': '7',
    }
    assert (cancel.method, cancel.url) == ('DELETE', f'{BASE}/v1/subscriptions/sub_1')
    assert cancel.params == {'invoice_now': 'true', 'prorate': 'false'}
    assert bare.params == {}
    with pytest.raises(ValueError, match='customer and items'):
        stripe.create_subscription(customer='', items=[{'price': 'p'}])
    with pytest.raises(ValueError, match='customer and items'):
        stripe.create_subscription(customer='cus_1', items=[])
    with pytest.raises(ValueError, match='could not resolve'):
        stripe.cancel_subscription({'id': 'cus_1'})


# MARK: - Invoices


def test_list_invoices_summaries() -> None:
    stripe, transport = _stripe(
        {
            'data': [
                {
                    'id': 'in_1',
                    'number': 'A-001',
                    'status': 'open',
                    'total': 1000,
                    'amount_due': 400,
                    'amount_paid': 600,
                    'currency': 'usd',
                    'customer': 'cus_1',
                    'customer_email': 'ann@example.test',
                    'due_date': 9,
                    'created': 1,
                },
                'junk',
                {'id': 'in_3'},
            ],
            'has_more': True,
        }
    )
    result = stripe.list_invoices(customer='cus_1', status='open', limit=3, include_ids=True)
    assert transport.requests[0].url == f'{BASE}/v1/invoices'
    assert transport.requests[0].params == {'limit': 3, 'customer': 'cus_1', 'status': 'open'}
    first, second = result['invoices']
    assert first == {
        'invoice_ref': 'invoice_1',
        'number': 'A-001',
        'status': 'open',
        'total': '10.00 USD',
        'amount_due': '4.00 USD',
        'amount_paid': '6.00 USD',
        'currency': 'USD',
        'customer_email': 'ann@example.test',
        'due_date': 9,
        'created': 1,
        'invoice_id': 'in_1',
        'customer_id': 'cus_1',
    }
    assert second['invoice_ref'] == 'invoice_3'
    assert second['total'] == ''
    assert result['has_more'] is True
    assert result['next_cursor'] == 'in_3'


def test_list_invoices_defaults_and_validation() -> None:
    stripe, transport = _stripe({'data': [{'id': 'in_1'}]}, {'data': []})
    result = stripe.list_invoices()
    assert transport.requests[0].params == {'limit': 10}
    assert 'invoice_id' not in result['invoices'][0]
    assert stripe.list_invoices()['next_cursor'] is None
    for bad in (0, 101):
        with pytest.raises(ValueError, match='between 1 and 100'):
            stripe.list_invoices(limit=bad)


def test_create_and_finalize_invoice() -> None:
    stripe, transport = _stripe({'id': 'in_1'}, {'id': 'in_1'})
    stripe.create_invoice(customer='cus_1', auto_advance=False)
    stripe.finalize_invoice({'invoice_id': 'in_1'})
    create, finalize = transport.requests
    assert _form(create) == {'customer': 'cus_1', 'auto_advance': 'false'}
    assert (finalize.method, finalize.url) == ('POST', f'{BASE}/v1/invoices/in_1/finalize')
    with pytest.raises(ValueError, match='customer'):
        stripe.create_invoice(customer='')
    with pytest.raises(ValueError, match='could not resolve'):
        stripe.finalize_invoice({'id': 'cus_1'})


# MARK: - Payment intents and refunds


def test_payment_intent_body_idempotency_and_optional_fields() -> None:
    stripe, transport = _stripe({'id': 'pi_1'}, {'id': 'pi_2'})
    stripe.create_payment_intent(
        amount=2500,
        currency='usd',
        customer='cus_1',
        payment_method='pm_1',
        confirm=True,
        idempotency_key='idem-1',
        metadata={'order': 'A'},
    )
    stripe.create_payment_intent(amount=1, currency='eur')
    full, bare = transport.requests
    assert (full.method, full.url) == ('POST', f'{BASE}/v1/payment_intents')
    assert _form(full) == {
        'amount': '2500',
        'currency': 'usd',
        'metadata[order]': 'A',
        'customer': 'cus_1',
        'payment_method': 'pm_1',
        'confirm': 'true',
    }
    assert full.headers['Idempotency-Key'] == 'idem-1'
    assert _form(bare) == {'amount': '1', 'currency': 'eur'}
    assert 'Idempotency-Key' not in bare.headers


def test_payment_intent_validation_and_confirm() -> None:
    stripe, transport = _stripe({'id': 'pi_1'})
    with pytest.raises(ValueError, match='amount must be > 0'):
        stripe.create_payment_intent(amount=0, currency='usd')
    with pytest.raises(ValueError, match='currency must be non-empty'):
        stripe.create_payment_intent(amount=5, currency='')
    with pytest.raises(ValueError, match='payment_intent_id'):
        stripe.confirm_payment_intent('')
    assert transport.requests == []
    stripe.confirm_payment_intent('pi_1', payment_method='pm_1')
    assert transport.requests[0].url == f'{BASE}/v1/payment_intents/pi_1/confirm'
    assert _form(transport.requests[0]) == {'payment_method': 'pm_1'}


def test_refund_charge_variants() -> None:
    stripe, transport = _stripe({'id': 're_1'}, {'id': 're_2'}, {'id': 're_3'})
    stripe.refund_charge(
        charge={'id': 'ch_1'}, amount=500, reason='duplicate', idempotency_key='k1'
    )
    stripe.refund_charge(payment_intent='pi_1')
    stripe.refund_charge(charge='ch_1', payment_intent={'payment_intent_id': 'pi_2'})
    by_charge, by_intent, both = transport.requests
    assert (by_charge.method, by_charge.url) == ('POST', f'{BASE}/v1/refunds')
    assert _form(by_charge) == {'charge': 'ch_1', 'amount': '500', 'reason': 'duplicate'}
    assert by_charge.headers['Idempotency-Key'] == 'k1'
    assert _form(by_intent) == {'payment_intent': 'pi_1'}
    assert 'Idempotency-Key' not in by_intent.headers
    assert _form(both) == {'charge': 'ch_1', 'payment_intent': 'pi_2'}
    with pytest.raises(ValueError, match='provide charge or payment_intent'):
        stripe.refund_charge()
    with pytest.raises(ValueError, match='could not resolve'):
        stripe.refund_charge(charge={'id': 'pi_1'})


# MARK: - Charges, disputes, catalog, balance


def test_list_charges_summaries() -> None:
    stripe, transport = _stripe(
        {
            'data': [
                {
                    'id': 'ch_1',
                    'amount': 1000,
                    'amount_refunded': 250,
                    'currency': 'usd',
                    'status': 'succeeded',
                    'captured': True,
                    'refunded': False,
                    'description': 'desc',
                    'receipt_email': 'r@example.test',
                    'created': 4,
                    'customer': 'cus_1',
                    'payment_intent': 'pi_1',
                },
                'junk',
                {'id': 'ch_3'},
            ],
            'has_more': True,
        }
    )
    result = stripe.list_charges(customer='cus_1', limit=2, include_ids=True)
    assert transport.requests[0].url == f'{BASE}/v1/charges'
    assert transport.requests[0].params == {'limit': 2, 'customer': 'cus_1'}
    first, second = result['charges']
    assert first == {
        'charge_ref': 'charge_1',
        'amount': '10.00 USD',
        'amount_refunded': '2.50 USD',
        'currency': 'USD',
        'status': 'succeeded',
        'captured': True,
        'refunded': False,
        'description': 'desc',
        'receipt_email': 'r@example.test',
        'created': 4,
        'charge_id': 'ch_1',
        'customer_id': 'cus_1',
        'payment_intent_id': 'pi_1',
    }
    assert second['charge_ref'] == 'charge_3'
    assert second['captured'] is False
    assert result['has_more'] is True
    assert result['next_cursor'] == 'ch_3'


def test_list_charges_defaults_and_validation() -> None:
    stripe, transport = _stripe({'data': [{'id': 'ch_1'}]}, {'data': []})
    result = stripe.list_charges()
    assert transport.requests[0].params == {'limit': 10}
    assert 'charge_id' not in result['charges'][0]
    assert stripe.list_charges()['next_cursor'] is None
    for bad in (0, 101):
        with pytest.raises(ValueError, match='between 1 and 100'):
            stripe.list_charges(limit=bad)


def test_list_disputes() -> None:
    stripe, transport = _stripe(
        {
            'data': [
                {
                    'amount': 700,
                    'currency': 'usd',
                    'status': 'needs_response',
                    'reason': 'fraudulent',
                    'evidence_details': {'due_by': 123},
                    'is_charge_refundable': True,
                    'created': 5,
                },
                'junk',
                {'evidence_details': 'bad'},
            ],
            'has_more': True,
        }
    )
    result = stripe.list_disputes(limit=4)
    assert transport.requests[0].url == f'{BASE}/v1/disputes'
    assert transport.requests[0].params == {'limit': 4}
    first, second = result['disputes']
    assert first == {
        'dispute_ref': 'dispute_1',
        'amount': '7.00 USD',
        'currency': 'USD',
        'status': 'needs_response',
        'reason': 'fraudulent',
        'evidence_due_by': 123,
        'is_charge_refundable': True,
        'created': 5,
    }
    assert second['dispute_ref'] == 'dispute_3'
    assert second['evidence_due_by'] is None
    assert result['has_more'] is True
    for bad in (0, 101):
        with pytest.raises(ValueError, match='between 1 and 100'):
            stripe.list_disputes(limit=bad)


def test_update_dispute_and_checkout_session() -> None:
    stripe, transport = _stripe({'id': 'dp_1'}, {'url': 'https://checkout.example.test'})
    stripe.update_dispute('dp_1', evidence={'customer_name': 'Ann'}, submit=True)
    stripe.create_checkout_session(mode='payment', line_items=[{'price': 'price_1', 'quantity': 1}])
    dispute, checkout = transport.requests
    assert dispute.url == f'{BASE}/v1/disputes/dp_1'
    assert _form(dispute) == {'evidence[customer_name]': 'Ann', 'submit': 'true'}
    assert checkout.url == f'{BASE}/v1/checkout/sessions'
    assert _form(checkout) == {
        'mode': 'payment',
        'line_items[0][price]': 'price_1',
        'line_items[0][quantity]': '1',
    }
    with pytest.raises(ValueError, match='dispute_id'):
        stripe.update_dispute('')
    with pytest.raises(ValueError, match='at least one field'):
        stripe.create_checkout_session()


def test_list_products_prices_and_balance() -> None:
    stripe, transport = _stripe(
        {'data': []}, {'data': []}, {'data': []}, {'data': []}, {'available': []}
    )
    stripe.list_products(active=True, limit=5)
    stripe.list_products()
    stripe.list_prices(product='prod_1', limit=3)
    stripe.list_prices()
    assert stripe.get_balance() == {'available': []}
    products, products_bare, prices, prices_bare, balance = transport.requests
    assert products.url == f'{BASE}/v1/products'
    assert products.params == {'limit': 5, 'active': 'true'}
    assert products_bare.params == {'limit': 10}
    assert prices.url == f'{BASE}/v1/prices'
    assert prices.params == {'limit': 3, 'product': 'prod_1'}
    assert prices_bare.params == {'limit': 10}
    assert balance.url == f'{BASE}/v1/balance'
    for bad in (0, 101):
        with pytest.raises(ValueError, match='between 1 and 100'):
            stripe.list_products(limit=bad)
        with pytest.raises(ValueError, match='between 1 and 100'):
            stripe.list_prices(limit=bad)
