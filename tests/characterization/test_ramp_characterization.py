# pyright: strict
"""Characterization tests for the Ramp connector."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

import maivn_tools.connectors.ramp.connector as ramp_module
from maivn_tools.connectors.ramp import RampToolSet
from maivn_tools.testing import MockTransport, json_response

_BASE = 'https://ramp.example.test'


def _rp(*bodies: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return RampToolSet(
        access_token='ramp-secret', base_url=_BASE + '/', transport=transport
    ), transport


def _vals(*values: Any) -> list[Any]:
    return list(values)


def test_constructor_and_headers() -> None:
    with pytest.raises(ValueError, match='access_token is required'):
        RampToolSet(access_token='')
    tool, transport = _rp({'data': []})
    tool.list_transactions()
    request = transport.requests[0]
    assert request.url == f'{_BASE}/developer/v1/transactions'
    assert request.headers['Authorization'] == 'Bearer ramp-secret'
    assert tool.client is tool.client
    default = MockTransport()
    default.enqueue(json_response({}))
    RampToolSet(access_token='t', transport=default).list_departments()
    assert default.requests[0].url == 'https://api.ramp.com/developer/v1/departments'


def test_list_transactions_params_summary_and_odd_payloads() -> None:
    txn = {
        'id': 't1',
        'card_id': 'c1',
        'merchant_name': 'ACME',
        'merchant_descriptor': 'ignored',
        'amount': 12.5,
        'currency_code': 'usd',
        'user_transaction_time': 'ut',
        'settlement_date': 'ignored',
        'card_holder': {'first_name': 'Ada', 'last_name': 'Lovelace'},
        'state': 'CLEARED',
        'sk_category_name': 'Travel',
    }
    fallback = {
        'merchant_descriptor': 'DESC',
        'settlement_date': 'sd',
        'card_holder': 'odd',
        'amount': 'abc',
    }
    tool, transport = _rp(
        {'data': [txn, 'junk', fallback], 'page': {'next': 'n'}},
        {'data': [txn]},
        ['not', 'a', 'dict'],
    )
    result = tool.list_transactions(
        from_date='2026-01-01', to_date='2026-01-31', page_size=5, start='cursor', include_ids=True
    )
    request = transport.requests[0]
    assert request.params == {
        'page_size': 5,
        'from_date': '2026-01-01',
        'to_date': '2026-01-31',
        'start': 'cursor',
    }
    assert result['page'] == {'next': 'n'}
    assert result['transactions'][0] == {
        'transaction_ref': 'transaction_1',
        'merchant': 'ACME',
        'amount': '12.50 USD',
        'date': 'ut',
        'card_holder': 'Ada Lovelace',
        'state': 'CLEARED',
        'category': 'Travel',
        'transaction_id': 't1',
        'card_id': 'c1',
    }
    assert result['transactions'][1] == {
        'transaction_ref': 'transaction_3',
        'merchant': 'DESC',
        'amount': '',
        'date': 'sd',
        'card_holder': '',
        'state': '',
        'category': '',
        'transaction_id': '',
        'card_id': '',
    }
    plain = tool.list_transactions()
    assert transport.requests[1].params == {'page_size': 25}
    assert 'transaction_id' not in plain['transactions'][0]
    assert tool.list_transactions() == {'transactions': [], 'page': None}


def test_amount_formatting() -> None:
    def item(amount: Any, currency: Any = None) -> dict[str, Any]:
        return {'amount': amount, 'currency_code': currency}

    tool, _ = _rp(
        {'data': [item(5, 'eur'), item(5), item(None, 'usd'), item('x', 'usd'), item(0, 'gbp')]},
    )
    assert [t['amount'] for t in tool.list_transactions()['transactions']] == [
        '5.00 EUR',
        '5.00',
        '',
        '',
        '0.00 GBP',
    ]


def test_page_size_boundaries_start_at_two() -> None:
    tool, transport = _rp(*[{'data': []}] * 5)
    methods = [
        tool.list_transactions,
        tool.list_cards,
        tool.list_users,
        tool.list_reimbursements,
        tool.list_vendors,
    ]
    for method in methods:
        for bad in (1, 101):
            with pytest.raises(ValueError, match='page_size must be between 2 and 100'):
                method(page_size=bad)
    assert transport.requests == []
    for method in methods:
        method(page_size=2)
    assert [r.params['page_size'] for r in transport.requests] == [2, 2, 2, 2, 2]
    tool2, transport2 = _rp({}, {})
    tool2.list_cards(page_size=100)
    tool2.list_vendors(page_size=100)
    assert [r.params['page_size'] for r in transport2.requests] == [100, 100]


def test_simple_reads() -> None:
    tool, transport = _rp(*[{'ok': True}] * 7)
    tool.get_transaction('t1')
    tool.list_cards()
    tool.list_users()
    tool.list_reimbursements()
    tool.list_vendors()
    tool.list_departments()
    got = [(r.method, r.url.removeprefix(_BASE), r.params) for r in transport.requests[:6]]
    assert got == [
        ('GET', '/developer/v1/transactions/t1', {}),
        ('GET', '/developer/v1/cards', {'page_size': 25}),
        ('GET', '/developer/v1/users', {'page_size': 25}),
        ('GET', '/developer/v1/reimbursements', {'page_size': 25}),
        ('GET', '/developer/v1/vendors', {'page_size': 25}),
        ('GET', '/developer/v1/departments', {}),
    ]


def test_create_card_idempotency_and_card_types(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ramp_module, 'uuid', SimpleNamespace(uuid4=lambda: 'fixed-uuid'))
    tool, transport = _rp({'id': 'c1'}, {'id': 'c2'}, {'id': 'c3'})
    tool.create_card({'user_id': 'u1', 'card_program_id': 'p1'})
    tool.create_card(
        {'user_id': 'u1', 'spending_restrictions': {'amount': 100}, 'idempotency_key': 'mine'},
        card_type='physical',
    )
    tool.create_card({'user_id': 'u1', 'card_program_id': 'p1', 'display_name': 'Ops'})
    first, second, third = transport.requests
    assert (first.method, first.url) == ('POST', f'{_BASE}/developer/v1/cards/deferred/virtual')
    assert first.json_body == {
        'user_id': 'u1',
        'card_program_id': 'p1',
        'idempotency_key': 'fixed-uuid',
    }
    assert second.url == f'{_BASE}/developer/v1/cards/deferred/physical'
    assert second.json_body['idempotency_key'] == 'mine'
    assert third.json_body['display_name'] == 'Ops'


def test_create_card_does_not_mutate_the_callers_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ramp_module, 'uuid', SimpleNamespace(uuid4=lambda: 'fixed-uuid'))
    tool, _ = _rp({})
    payload = {'user_id': 'u1', 'card_program_id': 'p1'}
    tool.create_card(payload)
    assert payload == {'user_id': 'u1', 'card_program_id': 'p1'}


def test_create_card_validation() -> None:
    tool, transport = _rp()
    with pytest.raises(ValueError, match='payload must be non-empty'):
        tool.create_card({})
    with pytest.raises(ValueError, match="card_type must be 'virtual' or 'physical'"):
        tool.create_card({'user_id': 'u'}, card_type='metal')
    with pytest.raises(ValueError, match="payload must include 'user_id'"):
        tool.create_card({'card_program_id': 'p'})
    with pytest.raises(ValueError, match="payload must include one of 'spending_restrictions'"):
        tool.create_card({'user_id': 'u'})
    assert transport.requests == []


def test_terminate_card_resolution_and_idempotency(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ramp_module, 'uuid', SimpleNamespace(uuid4=lambda: 'fixed-uuid'))
    tool, transport = _rp({}, {}, {}, {}, {})
    tool.terminate_card('c1')
    tool.terminate_card({'card_id': 'c2', 'id': 'ignored'})
    tool.terminate_card({'transaction_id': 'c3'})
    tool.terminate_card({'id': 'c4'})
    tool.terminate_card([{'x': 1}, {'wrap': {'id': 'c5'}}])
    assert [(r.method, r.url.removeprefix(_BASE), r.json_body) for r in transport.requests] == [
        (
            'POST',
            f'/developer/v1/cards/c{n}/deferred/termination',
            {'idempotency_key': 'fixed-uuid'},
        )
        for n in range(1, 6)
    ]
    for bad in _vals('', None, 5, {}, {'x': 1}, {'x': {'y': 1}}, [], [{}]):
        with pytest.raises(ValueError, match='could not resolve a Ramp ID'):
            tool.terminate_card(bad)
    with pytest.raises(ValueError, match='transaction_id must be a non-empty string'):
        tool.get_transaction('')
    assert len(transport.requests) == 5
