# pyright: strict
"""Characterization tests for the Xero connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.xero import XeroToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://api.xero.com'


def _xero(*bodies: Any) -> tuple[XeroToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return XeroToolSet(
        access_token='xero-fake', tenant_id='tenant-1', transport=transport
    ), transport


def test_constructor_headers_and_validation() -> None:
    xero, transport = _xero({'Organisations': []})
    xero.get_organisation()
    request = transport.requests[0]
    assert request.url == f'{BASE}/api.xro/2.0/Organisation'
    assert request.headers['Authorization'] == 'Bearer xero-fake'
    assert request.headers['Xero-Tenant-Id'] == 'tenant-1'
    assert xero.client.auth is not None
    with pytest.raises(ValueError, match='access_token and tenant_id are required'):
        XeroToolSet(access_token='', tenant_id='t')
    with pytest.raises(ValueError, match='access_token and tenant_id are required'):
        XeroToolSet(access_token='a', tenant_id='')


# MARK: - Contacts


def test_list_connections_and_contacts() -> None:
    xero, transport = _xero(
        [{'tenantId': 't1'}],
        {
            'Contacts': [
                {
                    'ContactID': 'c1',
                    'Name': 'Ann',
                    'EmailAddress': 'ann@example.test',
                    'ContactStatus': 'ACTIVE',
                    'IsCustomer': True,
                    'UpdatedDateUTC': 't',
                },
                'junk',
                {'ContactID': 'c3'},
            ]
        },
        {'Contacts': 'bad'},
    )
    assert xero.list_connections() == [{'tenantId': 't1'}]
    assert transport.requests[0].url == f'{BASE}/connections'
    result = xero.list_contacts(where='IsCustomer==true', order='Name', page=2, include_ids=True)
    request = transport.requests[1]
    assert request.url == f'{BASE}/api.xro/2.0/Contacts'
    assert request.params == {'page': 2, 'where': 'IsCustomer==true', 'order': 'Name'}
    assert result['page'] == 2
    assert result['contacts'][0] == {
        'contact_ref': 'contact_1',
        'name': 'Ann',
        'email': 'ann@example.test',
        'status': 'ACTIVE',
        'is_customer': True,
        'is_supplier': False,
        'updated_at': 't',
        'contact_id': 'c1',
    }
    assert result['contacts'][1]['contact_ref'] == 'contact_3'
    assert result['contacts'][1]['is_customer'] is False
    assert xero.list_contacts() == {'contacts': [], 'page': 1}
    assert transport.requests[2].params == {'page': 1}
    with pytest.raises(ValueError, match='page must be >= 1'):
        xero.list_contacts(page=0)


def test_contact_summaries_hide_ids_by_default() -> None:
    xero, _ = _xero({'Contacts': [{'ContactID': 'c1'}]})
    assert 'contact_id' not in xero.list_contacts()['contacts'][0]


def test_get_and_upsert_contacts() -> None:
    xero, transport = _xero({'Contacts': []}, {'Contacts': []})
    xero.get_contact('c1')
    xero.upsert_contacts([{'Name': 'Ann'}])
    assert transport.requests[0].url == f'{BASE}/api.xro/2.0/Contacts/c1'
    assert (transport.requests[1].method, transport.requests[1].json_body) == (
        'POST',
        {'Contacts': [{'Name': 'Ann'}]},
    )
    with pytest.raises(ValueError, match='contact_id must be a non-empty string'):
        xero.get_contact('')
    with pytest.raises(ValueError, match='contacts must be non-empty'):
        xero.upsert_contacts([])


# MARK: - Invoices


def test_list_invoices_summaries() -> None:
    xero, transport = _xero(
        {
            'Invoices': [
                {
                    'InvoiceID': 'i1',
                    'InvoiceNumber': 'INV-1',
                    'Type': 'ACCREC',
                    'Contact': {'Name': 'Ann', 'ContactID': 'c1'},
                    'CurrencyCode': 'nzd',
                    'Total': 115,
                    'AmountDue': '15.5',
                    'AmountPaid': 'abc',
                    'DateString': '2026-01-01',
                    'DueDateString': '2026-02-01',
                    'Status': 'AUTHORISED',
                },
                'junk',
                {'InvoiceID': 'i3', 'Contact': 'bad', 'Date': 'd', 'DueDate': 'dd'},
            ]
        },
        {'Invoices': None},
        {'Invoices': 'bad'},
    )
    result = xero.list_invoices(status='AUTHORISED', where='Total>100', page=3, include_ids=True)
    request = transport.requests[0]
    assert request.url == f'{BASE}/api.xro/2.0/Invoices'
    assert request.params == {'page': 3, 'Statuses': 'AUTHORISED', 'where': 'Total>100'}
    assert result['page'] == 3
    assert result['invoices'][0] == {
        'invoice_ref': 'invoice_1',
        'number': 'INV-1',
        'type': 'ACCREC',
        'contact_name': 'Ann',
        'total': '115.00 NZD',
        'amount_due': '15.50 NZD',
        'amount_paid': '',
        'currency': 'NZD',
        'date': '2026-01-01',
        'due_date': '2026-02-01',
        'status': 'AUTHORISED',
        'invoice_id': 'i1',
        'contact_id': 'c1',
    }
    assert result['invoices'][1]['invoice_ref'] == 'invoice_3'
    assert result['invoices'][1]['contact_name'] == ''
    assert result['invoices'][1]['date'] == 'd'
    assert result['invoices'][1]['due_date'] == 'dd'
    assert result['invoices'][1]['total'] == ''
    assert xero.list_invoices() == {'invoices': [], 'page': 1}
    assert transport.requests[1].params == {'page': 1}
    assert xero.list_invoices()['invoices'] == []
    with pytest.raises(ValueError, match='page must be >= 1'):
        xero.list_invoices(page=0)


def test_invoice_summaries_hide_ids_by_default() -> None:
    xero, _ = _xero({'Invoices': [{'InvoiceID': 'i1', 'Contact': {'ContactID': 'c1'}}]})
    summary = xero.list_invoices()['invoices'][0]
    assert 'invoice_id' not in summary
    assert 'contact_id' not in summary


def test_upsert_invoices_and_payments() -> None:
    xero, transport = _xero({'Invoices': []}, {'Payments': []})
    xero.upsert_invoices([{'Type': 'ACCREC'}])
    xero.upsert_payments([{'Amount': 5}])
    invoices, payments = transport.requests
    assert (invoices.url, invoices.json_body) == (
        f'{BASE}/api.xro/2.0/Invoices',
        {'Invoices': [{'Type': 'ACCREC'}]},
    )
    assert (payments.url, payments.json_body) == (
        f'{BASE}/api.xro/2.0/Payments',
        {'Payments': [{'Amount': 5}]},
    )
    with pytest.raises(ValueError, match='invoices must be non-empty'):
        xero.upsert_invoices([])
    with pytest.raises(ValueError, match='payments must be non-empty'):
        xero.upsert_payments([])


# MARK: - Payments, bank transactions, accounts


def test_list_payments_summaries() -> None:
    xero, transport = _xero(
        {
            'Payments': [
                {
                    'PaymentID': 'p1',
                    'Amount': 50,
                    'DateString': '2026-01-05',
                    'Status': 'AUTHORISED',
                    'Invoice': {'InvoiceNumber': 'INV-1', 'InvoiceID': 'i1', 'CurrencyCode': 'usd'},
                    'Account': {'Name': 'Bank', 'AccountID': 'a1'},
                },
                'junk',
                {'PaymentID': 'p3', 'Invoice': 'bad', 'Account': 'bad', 'Date': 'd'},
            ]
        },
        {'Payments': None},
        {'Payments': 'bad'},
    )
    result = xero.list_payments(where='Amount>1', order='Date', page=2, include_ids=True)
    request = transport.requests[0]
    assert request.url == f'{BASE}/api.xro/2.0/Payments'
    assert request.params == {'page': 2, 'where': 'Amount>1', 'order': 'Date'}
    assert result['payments'][0] == {
        'payment_ref': 'payment_1',
        'amount': '50.00 USD',
        'date': '2026-01-05',
        'status': 'AUTHORISED',
        'invoice_number': 'INV-1',
        'account_name': 'Bank',
        'payment_id': 'p1',
        'invoice_id': 'i1',
        'account_id': 'a1',
    }
    assert result['payments'][1]['payment_ref'] == 'payment_3'
    assert result['payments'][1]['date'] == 'd'
    assert result['payments'][1]['account_name'] == ''
    assert xero.list_payments() == {'payments': [], 'page': 1}
    assert xero.list_payments()['payments'] == []
    with pytest.raises(ValueError, match='page must be >= 1'):
        xero.list_payments(page=0)


def test_payment_summaries_hide_ids_by_default() -> None:
    xero, _ = _xero({'Payments': [{'PaymentID': 'p1'}]})
    summary = xero.list_payments()['payments'][0]
    assert 'payment_id' not in summary
    assert 'account_id' not in summary


def test_bank_transactions_and_accounts() -> None:
    xero, transport = _xero({}, {}, {}, {})
    xero.list_bank_transactions(where='Type=="SPEND"', page=2)
    xero.list_bank_transactions()
    xero.list_accounts(where='Type=="BANK"')
    xero.list_accounts()
    bank, bank_bare, accounts, accounts_bare = transport.requests
    assert bank.url == f'{BASE}/api.xro/2.0/BankTransactions'
    assert bank.params == {'page': 2, 'where': 'Type=="SPEND"'}
    assert bank_bare.params == {'page': 1}
    assert accounts.url == f'{BASE}/api.xro/2.0/Accounts'
    assert accounts.params == {'where': 'Type=="BANK"'}
    assert accounts_bare.params == {}
    with pytest.raises(ValueError, match='page must be >= 1'):
        xero.list_bank_transactions(page=0)
