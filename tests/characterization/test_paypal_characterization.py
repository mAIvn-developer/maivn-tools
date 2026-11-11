# pyright: strict
"""Characterization tests for the PayPal connector."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.paypal import PayPalToolSet
from maivn_tools.testing import MockTransport, json_response

_BASE = 'https://paypal.example.test'


def _pp(*bodies: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return PayPalToolSet(
        access_token='pp-secret', base_url=_BASE + '/', transport=transport
    ), transport


def _vals(*values: Any) -> list[Any]:
    return list(values)


def test_constructor_and_headers() -> None:
    with pytest.raises(ValueError, match='access_token is required'):
        PayPalToolSet(access_token='')
    tool, transport = _pp({'id': 'o1'})
    tool.get_order('o1')
    request = transport.requests[0]
    assert request.url == f'{_BASE}/v2/checkout/orders/o1'
    assert request.headers['Authorization'] == 'Bearer pp-secret'
    assert tool.client is tool.client
    default = MockTransport()
    default.enqueue(json_response({}))
    PayPalToolSet(access_token='t', transport=default).get_order('o1')
    assert default.requests[0].url == 'https://api-m.paypal.com/v2/checkout/orders/o1'


_UNITS = [{'amount': {'currency_code': 'USD', 'value': '10.00'}}]


def test_create_order_bodies_and_validation() -> None:
    tool, transport = _pp({'id': 'o1'}, {'id': 'o2'}, {'id': 'o3'})
    tool.create_order(purchase_units=_UNITS)
    tool.create_order(
        intent='AUTHORIZE',
        purchase_units=_UNITS,
        application_context={'brand_name': 'Acme'},
        payment_source={'paypal': {}},
    )
    assert (transport.requests[0].method, transport.requests[0].url) == (
        'POST',
        f'{_BASE}/v2/checkout/orders',
    )
    assert transport.requests[0].json_body == {'intent': 'CAPTURE', 'purchase_units': _UNITS}
    assert transport.requests[1].json_body == {
        'intent': 'AUTHORIZE',
        'purchase_units': _UNITS,
        'application_context': {'brand_name': 'Acme'},
        'payment_source': {'paypal': {}},
    }
    with pytest.raises(ValueError, match='intent must be CAPTURE or AUTHORIZE'):
        tool.create_order(intent='SALE', purchase_units=_UNITS)
    with pytest.raises(ValueError, match='purchase_units must be non-empty'):
        tool.create_order(purchase_units=[])
    assert len(transport.requests) == 2


def test_order_and_payment_requests() -> None:
    tool, transport = _pp(*[{'ok': True}] * 6)
    tool.capture_order('o1')
    tool.authorize_order('o1')
    tool.get_capture('c1')
    tool.get_authorization('a1')
    tool.get_subscription('s1')
    tool.get_dispute('d1')
    got = [(r.method, r.url.removeprefix(_BASE), r.json_body) for r in transport.requests]
    assert got == [
        ('POST', '/v2/checkout/orders/o1/capture', {}),
        ('POST', '/v2/checkout/orders/o1/authorize', {}),
        ('GET', '/v2/payments/captures/c1', None),
        ('GET', '/v2/payments/authorizations/a1', None),
        ('GET', '/v1/billing/subscriptions/s1', None),
        ('GET', '/v1/customer/disputes/d1', None),
    ]


def test_refund_capture_resolution_and_bodies() -> None:
    tool, transport = _pp(*[{'status': 'COMPLETED'}] * 4)
    tool.refund_capture('c1')
    tool.refund_capture(
        {'capture_id': 'c2', 'id': 'ignored'},
        amount={'value': '5.00', 'currency_code': 'USD'},
        note_to_payer='sorry',
        invoice_id='INV-1',
    )
    tool.refund_capture({'id': 'c3'})
    tool.refund_capture([{'x': 1}, {'wrap': {'id': 'c4'}}])
    assert [(r.url.removeprefix(_BASE), r.json_body) for r in transport.requests] == [
        ('/v2/payments/captures/c1/refund', {}),
        (
            '/v2/payments/captures/c2/refund',
            {
                'amount': {'value': '5.00', 'currency_code': 'USD'},
                'note_to_payer': 'sorry',
                'invoice_id': 'INV-1',
            },
        ),
        ('/v2/payments/captures/c3/refund', {}),
        ('/v2/payments/captures/c4/refund', {}),
    ]


def test_void_cancel_and_suspend_report_status() -> None:
    tool, transport = _pp({}, {}, {}, {}, {})
    assert tool.void_authorization('a1') == {'id': 'a1', 'voided': True, 'status': 200}
    assert tool.cancel_subscription('s1') == {'id': 's1', 'cancelled': True, 'status': 200}
    tool.cancel_subscription({'subscription_id': 's2'}, reason='Too expensive')
    assert tool.suspend_subscription({'id': 's3'}) == {'id': 's3', 'suspended': True, 'status': 200}
    tool.suspend_subscription('s4', reason='Vacation')
    got = [(r.url.removeprefix(_BASE), r.json_body) for r in transport.requests]
    assert got == [
        ('/v2/payments/authorizations/a1/void', {}),
        ('/v1/billing/subscriptions/s1/cancel', {'reason': 'User canceled'}),
        ('/v1/billing/subscriptions/s2/cancel', {'reason': 'Too expensive'}),
        ('/v1/billing/subscriptions/s3/suspend', {'reason': 'Paused'}),
        ('/v1/billing/subscriptions/s4/suspend', {'reason': 'Vacation'}),
    ]


def test_create_subscription_bodies() -> None:
    tool, transport = _pp({}, {})
    tool.create_subscription(plan_id='P-1')
    tool.create_subscription(
        plan_id='P-1',
        subscriber={'email_address': 'a@example.test'},
        application_context={'locale': 'en-US'},
    )
    assert transport.requests[0].url == f'{_BASE}/v1/billing/subscriptions'
    assert transport.requests[0].json_body == {'plan_id': 'P-1'}
    assert transport.requests[1].json_body == {
        'plan_id': 'P-1',
        'subscriber': {'email_address': 'a@example.test'},
        'application_context': {'locale': 'en-US'},
    }


def test_list_disputes_params_summary_and_odd_payloads() -> None:
    dispute = {
        'dispute_id': 'PP-D-1',
        'dispute_amount': {'value': '25.00', 'currency_code': 'USD'},
        'status': 'OPEN',
        'dispute_state': 'REQUIRED_ACTION',
        'reason': 'ITEM_NOT_RECEIVED',
        'create_time': 'c',
        'update_time': 'u',
    }
    tool, transport = _pp(
        {'items': [dispute, 'junk', {}], 'links': [{'rel': 'next'}]},
        {'items': [dispute]},
        ['not', 'a', 'dict'],
        {'links': None},
    )
    result = tool.list_disputes(page_size=5, status='OPEN', include_ids=True)
    request = transport.requests[0]
    assert request.url == f'{_BASE}/v1/customer/disputes'
    assert request.params == {'page_size': 5, 'dispute_state': 'OPEN'}
    assert result['links'] == [{'rel': 'next'}]
    assert result['disputes'][0] == {
        'dispute_ref': 'dispute_1',
        'amount': '25.00 USD',
        'status': 'OPEN',
        'state': 'REQUIRED_ACTION',
        'reason': 'ITEM_NOT_RECEIVED',
        'create_time': 'c',
        'update_time': 'u',
        'dispute_id': 'PP-D-1',
    }
    assert result['disputes'][1]['amount'] == ''
    assert result['disputes'][1]['dispute_id'] == ''
    plain = tool.list_disputes()
    assert transport.requests[1].params == {'page_size': 10}
    assert 'dispute_id' not in plain['disputes'][0]
    assert tool.list_disputes() == {'disputes': [], 'links': None}
    assert tool.list_disputes() == {'disputes': [], 'links': None}
    for bad in (0, 51):
        with pytest.raises(ValueError, match='page_size must be between 1 and 50'):
            tool.list_disputes(page_size=bad)


def test_amount_formatting_edge_cases() -> None:
    def item(amount: Any) -> dict[str, Any]:
        return {'dispute_amount': amount}

    tool, _ = _pp(
        {
            'items': [
                item({'value': '1.00'}),
                item({'currency_code': 'USD'}),
                item('x'),
                item(None),
                item({}),
            ]
        }
    )
    assert [d['amount'] for d in tool.list_disputes()['disputes']] == ['1.00', 'USD', '', '', '']


def test_validation_errors_and_id_resolution() -> None:
    tool, transport = _pp()
    calls = [
        (lambda: tool.get_order(''), 'order_id must be a non-empty string'),
        (lambda: tool.capture_order(''), 'order_id must be a non-empty string'),
        (lambda: tool.authorize_order(''), 'order_id must be a non-empty string'),
        (lambda: tool.get_capture(''), 'capture_id must be a non-empty string'),
        (lambda: tool.get_authorization(''), 'authorization_id must be a non-empty string'),
        (lambda: tool.create_subscription(plan_id=''), 'plan_id must be a non-empty string'),
        (lambda: tool.get_subscription(''), 'subscription_id must be a non-empty string'),
        (lambda: tool.get_dispute(''), 'dispute_id must be a non-empty string'),
    ]
    for call, match in calls:
        with pytest.raises(ValueError, match=match):
            call()
    for bad in _vals('', None, 5, {}, {'x': 1}, {'x': {'y': 1}}, [], [{}]):
        for method in (
            'refund_capture',
            'void_authorization',
            'cancel_subscription',
            'suspend_subscription',
        ):
            with pytest.raises(ValueError, match='could not resolve a PayPal ID'):
                getattr(tool, method)(bad)
    assert transport.requests == []
