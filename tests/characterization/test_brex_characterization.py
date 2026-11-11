# pyright: strict
"""Characterization tests for the Brex connector."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.brex import BrexToolSet
from maivn_tools.testing import MockTransport, json_response

_BASE = 'https://brex.example.test'


def _brex(*bodies: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return BrexToolSet(
        access_token='brex-secret', base_url=_BASE + '/', transport=transport
    ), transport


def _vals(*values: Any) -> list[Any]:
    return list(values)


def test_constructor_and_headers() -> None:
    with pytest.raises(ValueError, match='access_token is required'):
        BrexToolSet(access_token='')
    tool, transport = _brex({'items': []})
    tool.list_cash_accounts()
    request = transport.requests[0]
    assert request.url == f'{_BASE}/v2/accounts/cash'
    assert request.headers['Authorization'] == 'Bearer brex-secret'
    assert tool.client is tool.client
    default = MockTransport()
    default.enqueue(json_response({}))
    BrexToolSet(access_token='t', transport=default).list_card_accounts()
    assert default.requests[0].url == 'https://api.brex.com/v2/accounts/card'


def test_simple_requests() -> None:
    tool, transport = _brex(*[{}] * 8)
    tool.list_card_accounts()
    tool.get_expense('exp_1')
    tool.update_expense('exp_1', {'memo': 'lunch'})
    tool.update_expense({'expense_id': 'exp_2'}, {'memo': 'x'})
    tool.issue_card({'owner': {'type': 'USER'}, 'card_name': 'Ops'})
    tool.list_users()
    tool.list_users(cursor='c', limit=5)
    tool.list_vendors(cursor='c2', limit=7)
    got = [(r.method, r.url.removeprefix(_BASE), r.params, r.json_body) for r in transport.requests]
    assert got == [
        ('GET', '/v2/accounts/card', {}, None),
        ('GET', '/v1/expenses/exp_1', {}, None),
        ('PUT', '/v1/expenses/card/exp_1', {}, {'memo': 'lunch'}),
        ('PUT', '/v1/expenses/card/exp_2', {}, {'memo': 'x'}),
        ('POST', '/v2/cards', {}, {'owner': {'type': 'USER'}, 'card_name': 'Ops'}),
        ('GET', '/v2/users', {'limit': 25}, None),
        ('GET', '/v2/users', {'limit': 5, 'cursor': 'c'}, None),
        ('GET', '/v1/vendors', {'limit': 7, 'cursor': 'c2'}, None),
    ]


def test_list_vendors_default_limit() -> None:
    tool, transport = _brex({})
    tool.list_vendors()
    assert transport.requests[0].params == {'limit': 25}


def test_terminate_card_resolves_ids_and_reports_status() -> None:
    tool, transport = _brex({}, {}, {})
    assert tool.terminate_card('card_1') == {'id': 'card_1', 'terminated': True, 'status': 200}
    tool.terminate_card({'card_id': 'card_2', 'id': 'ignored'})
    tool.terminate_card([{'junk': 1}, {'wrap': {'id': 'card_3'}}])
    assert [(r.method, r.url.removeprefix(_BASE)) for r in transport.requests] == [
        ('POST', '/v2/cards/card_1/terminate'),
        ('POST', '/v2/cards/card_2/terminate'),
        ('POST', '/v2/cards/card_3/terminate'),
    ]


def test_id_resolution_errors() -> None:
    tool, transport = _brex()
    for bad in _vals('', None, 5, {}, {'x': 1}, {'x': {'y': 1}}, [], [{}], ({'k': 1},)):
        with pytest.raises(ValueError, match='could not resolve a Brex ID'):
            tool.terminate_card(bad)
        with pytest.raises(ValueError, match='could not resolve a Brex ID'):
            tool.update_expense(bad, {'memo': 'x'})
    assert transport.requests == []


def test_payload_validation() -> None:
    tool, transport = _brex()
    with pytest.raises(ValueError, match='expense_id must be a non-empty string'):
        tool.get_expense('')
    with pytest.raises(ValueError, match='fields must be non-empty'):
        tool.update_expense('exp_1', {})
    with pytest.raises(ValueError, match='payload must be non-empty'):
        tool.issue_card({})
    assert transport.requests == []


@pytest.mark.parametrize(
    'method', ['list_transactions', 'list_expenses', 'list_cards', 'list_users', 'list_vendors']
)
def test_limit_boundaries(method: str) -> None:
    tool, transport = _brex({'items': []}, {'items': []})
    for bad in (0, 101):
        with pytest.raises(ValueError, match='limit must be between 1 and 100'):
            getattr(tool, method)(limit=bad)
    assert transport.requests == []
    getattr(tool, method)(limit=1)
    getattr(tool, method)(limit=100)
    assert [r.params['limit'] for r in transport.requests] == [1, 100]


def test_list_transactions_summary_and_filters() -> None:
    txn = {
        'id': 'txn_1',
        'card_id': 'card_1',
        'description': 'Coffee',
        'amount': {'amount': 450, 'currency': 'USD'},
        'type': 'PURCHASE',
        'initiated_at_date': '2026-01-01',
        'posted_at_date': '2026-01-02',
    }
    tool, transport = _brex(
        {'items': [txn, 'junk', {}], 'next_cursor': 'cur-2'},
        {'items': [txn]},
        'not-a-dict',
        {'items': 'oops'},
    )
    result = tool.list_transactions(cursor='cur-1', limit=5, account_id='acc_1', include_ids=True)
    request = transport.requests[0]
    assert request.url == f'{_BASE}/v2/transactions/card/primary'
    assert request.params == {'limit': 5, 'cursor': 'cur-1', 'account_id': 'acc_1'}
    assert result['next_cursor'] == 'cur-2'
    assert result['transactions'][0] == {
        'transaction_ref': 'transaction_1',
        'description': 'Coffee',
        'amount': '4.50 USD',
        'type': 'PURCHASE',
        'initiated_at': '2026-01-01',
        'posted_at': '2026-01-02',
        'transaction_id': 'txn_1',
        'card_id': 'card_1',
    }
    assert result['transactions'][1]['amount'] == ''
    assert result['transactions'][1]['transaction_ref'] == 'transaction_3'
    plain = tool.list_transactions()
    assert transport.requests[1].params == {'limit': 25}
    assert 'transaction_id' not in plain['transactions'][0]
    assert plain['next_cursor'] is None
    assert tool.list_transactions() == {'transactions': [], 'next_cursor': None}
    assert tool.list_transactions() == {'transactions': [], 'next_cursor': None}


def test_list_expenses_summary_and_params() -> None:
    expense = {
        'id': 'exp_1',
        'card_id': 'card_1',
        'merchant': {'raw_descriptor': 'ACME'},
        'original_amount': {'amount': '12345', 'currency': 'EUR'},
        'status': 'APPROVED',
        'category': 'TRAVEL',
        'memo': 'm',
        'purchased_at': 't',
    }
    tool, transport = _brex(
        {'items': [expense, 'junk', {'merchant': 'odd'}], 'next_cursor': 'n'}, {'items': [expense]}
    )
    result = tool.list_expenses(cursor='c', limit=3, include_ids=True)
    request = transport.requests[0]
    assert request.url == f'{_BASE}/v1/expenses'
    assert request.params == {'limit': 3, 'expense_type': 'CARD', 'cursor': 'c'}
    assert result['expenses'][0] == {
        'expense_ref': 'expense_1',
        'merchant': 'ACME',
        'amount': '123.45 EUR',
        'status': 'APPROVED',
        'category': 'TRAVEL',
        'memo': 'm',
        'purchased_at': 't',
        'expense_id': 'exp_1',
        'card_id': 'card_1',
    }
    assert result['expenses'][1]['merchant'] == ''
    assert result['next_cursor'] == 'n'
    plain = tool.list_expenses()
    assert transport.requests[1].params == {'limit': 25, 'expense_type': 'CARD'}
    assert 'expense_id' not in plain['expenses'][0]


def test_list_cards_summary_and_params() -> None:
    card = {
        'id': 'card_1',
        'last_four': '4242',
        'card_type': 'VIRTUAL',
        'status': 'ACTIVE',
        'owner': {'name': 'Ada'},
        'limit': {'amount': 100000, 'currency': 'USD'},
    }
    tool, transport = _brex(
        {'items': [card, 'junk', {'owner': 'odd'}], 'next_cursor': 'n'}, {'items': [card]}
    )
    result = tool.list_cards(cursor='c', limit=2, include_ids=True)
    assert transport.requests[0].url == f'{_BASE}/v2/cards'
    assert transport.requests[0].params == {'limit': 2, 'cursor': 'c'}
    assert result['cards'][0] == {
        'card_ref': 'card_1',
        'last_four': '4242',
        'card_type': 'VIRTUAL',
        'status': 'ACTIVE',
        'owner_name': 'Ada',
        'limit': '1000.00 USD',
        'card_id': 'card_1',
    }
    assert result['cards'][1]['owner_name'] == ''
    assert result['next_cursor'] == 'n'
    plain = tool.list_cards()
    assert transport.requests[1].params == {'limit': 25}
    assert 'card_id' not in plain['cards'][0]


def test_money_formatting_edge_cases() -> None:
    def amount(value: Any) -> Any:
        return {'description': 'x', 'amount': value}

    tool, _ = _brex(
        {
            'items': [
                amount({'amount': 5, 'currency': 'USD'}),
                amount({'amount': 5}),
                amount({'amount': 'abc', 'currency': 'USD'}),
                amount({'currency': 'USD'}),
                amount('5'),
                amount({'amount': None, 'currency': 'USD'}),
                amount({'amount': -250, 'currency': 'GBP'}),
            ]
        }
    )
    assert [t['amount'] for t in tool.list_transactions()['transactions']] == [
        '0.05 USD',
        '0.05',
        '',
        '',
        '',
        '',
        '-2.50 GBP',
    ]
