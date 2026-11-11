# pyright: strict
"""Characterization tests for the Bill (bill.com) connector."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.billcom import BillToolSet
from maivn_tools.testing import MockTransport, json_response

_BASE = 'https://bill.example.test'


def _bill(*bodies: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return BillToolSet(
        api_key='session-secret', dev_key='dev-secret', base_url=_BASE + '/', transport=transport
    ), transport


def test_constructor_and_headers() -> None:
    with pytest.raises(ValueError, match='api_key is required'):
        BillToolSet(api_key='', dev_key='d')
    with pytest.raises(ValueError, match='dev_key is required'):
        BillToolSet(api_key='k', dev_key='')
    tool, transport = _bill({'results': []})
    tool.list_vendors()
    request = transport.requests[0]
    assert request.url == f'{_BASE}/connect/v3/vendors'
    assert request.headers['sessionId'] == 'session-secret'
    assert request.headers['devKey'] == 'dev-secret'
    assert 'Authorization' not in request.headers
    assert tool.client is tool.client
    default = MockTransport()
    default.enqueue(json_response({}))
    BillToolSet(api_key='k', dev_key='d', transport=default).list_vendors()
    assert default.requests[0].url == 'https://gateway.prod.bill.com/connect/v3/vendors'


_LISTS: list[tuple[str, str, str, dict[str, Any], dict[str, Any], dict[str, Any]]] = [
    (
        'list_vendors',
        'vendors',
        'vendors',
        {'id': 'v1', 'name': 'ACME', 'email': 'ap@example.test', 'phone': '555', 'isActive': False},
        {
            'vendor_ref': 'vendor_1',
            'name': 'ACME',
            'email': 'ap@example.test',
            'phone': '555',
            'active': False,
        },
        {'vendor_id': 'v1'},
    ),
    (
        'list_bills',
        'bills',
        'bills',
        {
            'id': 'b1',
            'vendorId': 'v1',
            'invoiceNumber': 'INV-1',
            'amount': 120.5,
            'balance': '20',
            'currency': 'eur',
            'dueDate': '2026-02-01',
            'invoiceDate': '2026-01-01',
            'approvalStatus': 'APPROVED',
            'paymentStatus': 'OPEN',
        },
        {
            'bill_ref': 'bill_1',
            'invoice_number': 'INV-1',
            'amount': '120.50 EUR',
            'balance': '20.00 EUR',
            'due_date': '2026-02-01',
            'invoice_date': '2026-01-01',
            'approval_status': 'APPROVED',
            'payment_status': 'OPEN',
        },
        {'bill_id': 'b1', 'vendor_id': 'v1'},
    ),
    (
        'list_invoices',
        'invoices',
        'invoices',
        {
            'id': 'i1',
            'customerId': 'c1',
            'invoiceNumber': 'S-1',
            'amount': 10,
            'amountDue': 5,
            'invoiceDate': 'd1',
            'dueDate': 'd2',
            'status': 'SENT',
        },
        {
            'invoice_ref': 'invoice_1',
            'invoice_number': 'S-1',
            'amount': '10.00 USD',
            'balance': '5.00 USD',
            'invoice_date': 'd1',
            'due_date': 'd2',
            'status': 'SENT',
        },
        {'invoice_id': 'i1', 'customer_id': 'c1'},
    ),
    (
        'list_payments',
        'payments',
        'payments',
        {
            'id': 'p1',
            'vendorId': 'v1',
            'billId': 'b1',
            'amount': 99.999,
            'currency': 'USD',
            'processDate': '2026-01-05',
            'paymentDate': 'ignored',
            'status': 'PAID',
            'paymentMethod': 'ACH',
            'method': 'ignored',
        },
        {
            'payment_ref': 'payment_1',
            'amount': '100.00 USD',
            'payment_date': '2026-01-05',
            'status': 'PAID',
            'method': 'ACH',
        },
        {'payment_id': 'p1', 'vendor_id': 'v1', 'bill_id': 'b1'},
    ),
    (
        'list_customers',
        'customers',
        'customers',
        {
            'id': 'c1',
            'name': 'Globex',
            'email': 'ar@example.test',
            'phone': '555',
            'balance': 7,
            'isActive': True,
        },
        {
            'customer_ref': 'customer_1',
            'name': 'Globex',
            'email': 'ar@example.test',
            'phone': '555',
            'balance': '7.00 USD',
            'active': True,
        },
        {'customer_id': 'c1'},
    ),
]


@pytest.mark.parametrize(('method', 'path', 'key', 'item', 'expected', 'ids'), _LISTS)
def test_list_tools_params_summary_and_pagination(  # noqa: PLR0913
    method: str,
    path: str,
    key: str,
    item: dict[str, Any],
    expected: dict[str, Any],
    ids: dict[str, Any],
) -> None:
    tool, transport = _bill(
        {'results': [item, 'junk'], 'nextPage': 'tok'},
        {'data': [item]},
        {'results': [item]},
        {'results': 'oops'},
        [1],
    )
    result = getattr(tool, method)(max_results=5, page='p1', include_ids=True)
    request = transport.requests[0]
    assert request.url == f'{_BASE}/connect/v3/{path}'
    assert request.params == {'max': 5, 'page': 'p1'}
    assert result == {key: [{**expected, **ids}], 'next_page': 'tok'}
    from_data = getattr(tool, method)()
    assert transport.requests[1].params == {'max': 25}
    assert from_data == {key: [expected], 'next_page': None}
    assert getattr(tool, method)(page='') == {key: [expected], 'next_page': None}
    assert transport.requests[2].params == {'max': 25}
    assert getattr(tool, method)() == {key: [], 'next_page': None}
    assert getattr(tool, method)() == {key: [], 'next_page': None}


@pytest.mark.parametrize(
    'method',
    ['list_vendors', 'list_bills', 'list_invoices', 'list_payments', 'list_customers'],
)
def test_list_tools_max_results_boundaries(method: str) -> None:
    tool, transport = _bill({'results': []}, {'results': []})
    for bad in (0, 201):
        with pytest.raises(ValueError, match='max_results must be between 1 and 200'):
            getattr(tool, method)(max_results=bad)
    assert transport.requests == []
    getattr(tool, method)(max_results=1)
    getattr(tool, method)(max_results=200)
    assert [r.params['max'] for r in transport.requests] == [1, 200]


def test_summary_defaults_for_sparse_rows() -> None:
    tool, _ = _bill(
        {'results': [{}]},
        {'results': [{'amount': 'abc', 'balance': None, 'currency': None}]},
        {'results': [{'amount': 3, 'amountDue': 1}]},
        {'results': [{'paymentDate': 'pd', 'method': 'check'}]},
        {'results': [{'balance': 2, 'currency': 'gbp'}]},
    )
    assert tool.list_vendors(include_ids=True)['vendors'][0] == {
        'vendor_ref': 'vendor_1',
        'name': '',
        'email': '',
        'phone': '',
        'active': True,
        'vendor_id': '',
    }
    bill = tool.list_bills()['bills'][0]
    assert (bill['amount'], bill['balance']) == ('', '')
    invoice = tool.list_invoices()['invoices'][0]
    assert (invoice['amount'], invoice['balance']) == ('3.00 USD', '1.00 USD')
    payment = tool.list_payments()['payments'][0]
    assert (payment['payment_date'], payment['method'], payment['amount']) == ('pd', 'check', '')
    assert tool.list_customers()['customers'][0]['balance'] == '2.00 GBP'


def test_create_and_get_requests() -> None:
    tool, transport = _bill(*[{'id': 'x'}] * 5)
    tool.create_vendor({'name': 'ACME'})
    tool.get_vendor('v1')
    tool.create_bill({'vendorId': 'v1', 'amount': 5})
    tool.create_invoice({'customerId': 'c1', 'amount': 5})
    tool.create_payment({'billId': 'b1', 'amount': 5})
    got = [(r.method, r.url.removeprefix(_BASE), r.json_body) for r in transport.requests]
    assert got == [
        ('POST', '/connect/v3/vendors', {'name': 'ACME'}),
        ('GET', '/connect/v3/vendors/v1', None),
        ('POST', '/connect/v3/bills', {'vendorId': 'v1', 'amount': 5}),
        ('POST', '/connect/v3/invoices', {'customerId': 'c1', 'amount': 5}),
        ('POST', '/connect/v3/payments', {'billId': 'b1', 'amount': 5}),
    ]


def test_validation_errors() -> None:
    tool, transport = _bill()
    for method in ('create_vendor', 'create_bill', 'create_invoice', 'create_payment'):
        with pytest.raises(ValueError, match='payload must be non-empty'):
            getattr(tool, method)({})
    with pytest.raises(ValueError, match='vendor_id must be a non-empty string'):
        tool.get_vendor('')
    assert transport.requests == []


def test_results_key_wins_over_data_key() -> None:
    tool, _ = _bill({'results': [{'name': 'from-results'}], 'data': [{'name': 'from-data'}]})
    assert [v['name'] for v in tool.list_vendors()['vendors']] == ['from-results']
