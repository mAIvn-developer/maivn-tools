# pyright: strict
"""Characterization tests for the QuickBooks Online connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.quickbooks import QuickBooksToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://quickbooks.api.intuit.com/v3/company/9130'


def _qb(*bodies: Any, **kwargs: Any) -> tuple[QuickBooksToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return (
        QuickBooksToolSet(access_token='qb-fake', realm_id='9130', transport=transport, **kwargs),
        transport,
    )


def _rows(entity: str, *rows: Any) -> dict[str, Any]:
    return {'QueryResponse': {entity: list(rows)}}


def test_constructor_auth_minor_version_and_validation() -> None:
    qb, transport = _qb({'QueryResponse': {}}, minor_version=75)
    qb.query('SELECT * FROM Customer')
    request = transport.requests[0]
    assert request.url == f'{BASE}/query'
    assert request.params == {'minorversion': 75, 'query': 'SELECT * FROM Customer'}
    assert request.headers['Authorization'] == 'Bearer qb-fake'
    assert qb.client.auth is not None
    with pytest.raises(ValueError, match='access_token and realm_id are required'):
        QuickBooksToolSet(access_token='', realm_id='1')
    with pytest.raises(ValueError, match='access_token and realm_id are required'):
        QuickBooksToolSet(access_token='t', realm_id='')


# MARK: - Generic entity tools


def test_query_passes_the_statement_as_a_single_query_parameter() -> None:
    qb, transport = _qb({'QueryResponse': {}})
    statement = "SELECT * FROM Customer WHERE DisplayName = 'O''Brien' & x=1"
    qb.query(statement)
    assert transport.requests[0].params == {'query': statement}
    with pytest.raises(ValueError, match='query must be a non-empty string'):
        qb.query('')


def test_entity_crud_requests() -> None:
    qb, transport = _qb({}, {}, {}, {}, {}, {})
    qb.get_entity('Customer', '58')
    qb.create_entity('Customer', {'DisplayName': 'Ann'})
    qb.update_entity('Customer', {'Id': '58', 'SyncToken': '2', 'DisplayName': 'Anna'})
    qb.delete_entity('Invoice', {'Id': '7', 'SyncToken': '0'})
    qb.create_invoice({'Line': []})
    qb.create_payment({'TotalAmt': 5})
    get, create, update, delete, invoice, payment = transport.requests
    assert (get.method, get.url, get.params) == ('GET', f'{BASE}/customer/58', {})
    assert (create.method, create.url, create.json_body) == (
        'POST',
        f'{BASE}/customer',
        {'DisplayName': 'Ann'},
    )
    assert (update.url, update.params) == (f'{BASE}/customer', {'operation': 'update'})
    assert update.json_body['SyncToken'] == '2'
    assert (delete.url, delete.params) == (f'{BASE}/invoice', {'operation': 'delete'})
    assert invoice.url == f'{BASE}/invoice'
    assert payment.url == f'{BASE}/payment'


def test_entity_validation() -> None:
    qb, transport = _qb()
    with pytest.raises(ValueError, match='entity and entity_id must be non-empty'):
        qb.get_entity('', '1')
    with pytest.raises(ValueError, match='entity and entity_id must be non-empty'):
        qb.get_entity('Customer', '')
    with pytest.raises(ValueError, match='entity and payload must be non-empty'):
        qb.create_entity('', {'a': 1})
    with pytest.raises(ValueError, match='entity and payload must be non-empty'):
        qb.create_entity('Customer', {})
    for call in (qb.update_entity, qb.delete_entity):
        with pytest.raises(ValueError, match='entity and payload Id\\+SyncToken are required'):
            call('', {'Id': '1', 'SyncToken': '0'})
        with pytest.raises(ValueError, match='entity and payload Id\\+SyncToken are required'):
            call('Customer', {'SyncToken': '0'})
        with pytest.raises(ValueError, match='entity and payload Id\\+SyncToken are required'):
            call('Customer', {'Id': '1'})
    assert transport.requests == []


def test_company_info_uses_the_realm_id() -> None:
    qb, transport = _qb({'CompanyInfo': {}})
    qb.get_company_info()
    assert transport.requests[0].url == f'{BASE}/companyinfo/9130'


# MARK: - Listing shortcuts


def test_list_customers_summaries() -> None:
    qb, transport = _qb(
        _rows(
            'Customer',
            {
                'Id': '1',
                'SyncToken': '0',
                'DisplayName': 'Ann',
                'CompanyName': 'Acme',
                'PrimaryEmailAddr': {'Address': 'ann@example.test'},
                'PrimaryPhone': {'FreeFormNumber': '555-0100'},
                'Balance': 12.5,
                'CurrencyRef': {'value': 'usd'},
                'Active': False,
            },
            'junk',
            {'Id': '3', 'PrimaryEmailAddr': 'bad', 'PrimaryPhone': 'bad', 'Balance': 'abc'},
        ),
        {'QueryResponse': {'Customer': 'bad'}},
        'oops',
        {'QueryResponse': 'bad'},
    )
    result = qb.list_customers(max_results=50, include_ids=True)
    assert transport.requests[0].params == {'query': 'SELECT * FROM Customer MAXRESULTS 50'}
    assert result['max_results'] == 50
    assert result['customers'][0] == {
        'customer_ref': 'customer_1',
        'display_name': 'Ann',
        'company': 'Acme',
        'email': 'ann@example.test',
        'phone': '555-0100',
        'balance': '12.50 USD',
        'active': False,
        'customer_id': '1',
        'sync_token': '0',
    }
    assert result['customers'][1]['customer_ref'] == 'customer_3'
    assert result['customers'][1]['email'] == ''
    assert result['customers'][1]['balance'] == ''
    assert result['customers'][1]['active'] is True
    assert qb.list_customers()['customers'] == []
    assert qb.list_customers()['customers'] == []
    assert qb.list_customers()['customers'] == []
    assert transport.requests[1].params == {'query': 'SELECT * FROM Customer MAXRESULTS 25'}


def test_customer_summaries_hide_ids_by_default() -> None:
    qb, _ = _qb(_rows('Customer', {'Id': '1', 'SyncToken': '4'}))
    summary = qb.list_customers()['customers'][0]
    assert 'customer_id' not in summary
    assert 'sync_token' not in summary


def test_list_invoices_summaries_and_paid_status() -> None:
    qb, transport = _qb(
        _rows(
            'Invoice',
            {
                'Id': '10',
                'SyncToken': '1',
                'DocNumber': 'INV-1',
                'CustomerRef': {'value': '1', 'name': 'Ann'},
                'TotalAmt': 100,
                'Balance': 0,
                'CurrencyRef': {'value': 'eur'},
                'TxnDate': '2026-01-01',
                'DueDate': '2026-02-01',
            },
            'junk',
            {'Id': '12', 'CustomerRef': 'bad', 'TotalAmt': 50.5, 'Balance': 50.5},
            {'Id': '13'},
            {'Id': '14', 'Balance': None},
        ),
        {'QueryResponse': {}},
    )
    result = qb.list_invoices(max_results=10, include_ids=True)
    assert transport.requests[0].params == {'query': 'SELECT * FROM Invoice MAXRESULTS 10'}
    paid, open_invoice, no_balance, null_balance = result['invoices']
    assert paid == {
        'invoice_ref': 'invoice_1',
        'doc_number': 'INV-1',
        'customer_name': 'Ann',
        'total': '100.00 EUR',
        'balance': '0.00 EUR',
        'txn_date': '2026-01-01',
        'due_date': '2026-02-01',
        'status': 'paid',
        'invoice_id': '10',
        'sync_token': '1',
        'customer_id': '1',
    }
    assert open_invoice['invoice_ref'] == 'invoice_3'
    assert open_invoice['status'] == 'open'
    assert open_invoice['balance'] == '50.50'
    assert open_invoice['customer_name'] == ''
    assert no_balance['status'] == 'open'
    assert null_balance['status'] == 'open'


def test_list_bills_summaries_and_paid_status() -> None:
    qb, transport = _qb(
        _rows(
            'Bill',
            {
                'Id': '20',
                'SyncToken': '3',
                'DocNumber': 'B-1',
                'VendorRef': {'value': 'v1', 'name': 'Supplies Inc'},
                'TotalAmt': 75,
                'Balance': 0.0,
                'CurrencyRef': {'value': 'usd'},
                'TxnDate': 't',
                'DueDate': 'd',
            },
            'junk',
            {'Id': '22', 'VendorRef': 'bad', 'Balance': 10},
        ),
        _rows('Bill', {'Id': '1'}),
    )
    result = qb.list_bills(max_results=5, include_ids=True)
    assert transport.requests[0].params == {'query': 'SELECT * FROM Bill MAXRESULTS 5'}
    paid, open_bill = result['bills']
    assert paid == {
        'bill_ref': 'bill_1',
        'doc_number': 'B-1',
        'vendor_name': 'Supplies Inc',
        'total': '75.00 USD',
        'balance': '0.00 USD',
        'txn_date': 't',
        'due_date': 'd',
        'status': 'paid',
        'bill_id': '20',
        'sync_token': '3',
        'vendor_id': 'v1',
    }
    assert open_bill['bill_ref'] == 'bill_3'
    assert open_bill['status'] == 'open'
    assert open_bill['vendor_name'] == ''
    plain = qb.list_bills()['bills'][0]
    assert 'bill_id' not in plain
    assert 'vendor_id' not in plain


def test_invoice_summaries_hide_ids_by_default() -> None:
    qb, _ = _qb(_rows('Invoice', {'Id': '1', 'SyncToken': '2', 'CustomerRef': {'value': 'c'}}))
    summary = qb.list_invoices()['invoices'][0]
    assert 'invoice_id' not in summary
    assert 'sync_token' not in summary
    assert 'customer_id' not in summary


def test_listing_range_validation_precedes_any_request() -> None:
    qb, transport = _qb()
    for call in (qb.list_customers, qb.list_invoices, qb.list_bills):
        for bad in (0, 1001):
            with pytest.raises(ValueError, match='max_results must be between 1 and 1000'):
                call(max_results=bad)
    assert transport.requests == []
