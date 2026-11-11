# pyright: strict, reportPrivateUsage=false
"""Characterization of the Plaid tools: credentials in the body, version pin, transactions."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.plaid import PlaidToolSet
from maivn_tools.connectors.plaid.connector import DEFAULT_PLAID_VERSION
from maivn_tools.runtime._summaries import format_amount as _format_amount
from maivn_tools.testing import MockTransport, json_response

CREDS = {'client_id': 'cid-fake', 'secret': 'sec-fake'}


def _plaid(**kwargs: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    toolset = PlaidToolSet(client_id='cid-fake', secret='sec-fake', transport=transport, **kwargs)
    return toolset, transport


# MARK: - Helpers and construction


def test_amount_formatting() -> None:
    assert _format_amount(12.5, 'usd') == '12.50 USD'
    assert _format_amount('3', 'eur') == '3.00 EUR'
    assert _format_amount(5, None) == '5.00'
    assert _format_amount(5, '') == '5.00'
    assert _format_amount(-1.005, 'gbp') == '-1.00 GBP'
    assert _format_amount(None, 'usd') == ''
    assert _format_amount('abc', 'usd') == ''
    assert _format_amount(object(), 'usd') == ''


def test_constructor_environments_and_version_header() -> None:
    with pytest.raises(ValueError, match='client_id and secret are required'):
        PlaidToolSet(client_id='', secret='s')
    with pytest.raises(ValueError, match='client_id and secret are required'):
        PlaidToolSet(client_id='c', secret='')
    with pytest.raises(ValueError, match='environment must be sandbox or production'):
        PlaidToolSet(client_id='c', secret='s', environment='development')
    production, production_transport = _plaid()
    sandbox, sandbox_transport = _plaid(environment='sandbox', plaid_version='2099-01-01')
    production_transport.enqueue(json_response({}))
    sandbox_transport.enqueue(json_response({}))
    production.get_identity('tok')
    sandbox.get_identity('tok')
    prod_request = production_transport.requests[0]
    assert prod_request.url == 'https://production.plaid.com/identity/get'
    assert prod_request.headers['Plaid-Version'] == DEFAULT_PLAID_VERSION == '2020-09-14'
    assert 'Authorization' not in prod_request.headers
    assert sandbox_transport.requests[0].url == 'https://sandbox.plaid.com/identity/get'
    assert sandbox_transport.requests[0].headers['Plaid-Version'] == '2099-01-01'
    assert production.client is production.client


# MARK: - Link and token exchange


def test_link_token_creation() -> None:
    plaid, transport = _plaid()
    transport.enqueue(json_response({'link_token': 'lt'}))
    transport.enqueue(json_response({'link_token': 'lt'}))
    plaid.create_link_token(
        client_user_id='u1', client_name='Acme', products=['transactions'], country_codes=['US']
    )
    plaid.create_link_token(
        client_user_id='u1',
        client_name='Acme',
        products=['auth'],
        country_codes=['US', 'CA'],
        language='fr',
        webhook='https://hooks.example.test/plaid',
    )
    plain, full = transport.requests
    assert plain.url == 'https://production.plaid.com/link/token/create'
    assert plain.json_body == {
        **CREDS,
        'user': {'client_user_id': 'u1'},
        'client_name': 'Acme',
        'products': ['transactions'],
        'country_codes': ['US'],
        'language': 'en',
    }
    assert full.json_body['language'] == 'fr'
    assert full.json_body['webhook'] == 'https://hooks.example.test/plaid'
    bad_calls: list[dict[str, Any]] = [
        {'client_user_id': '', 'products': ['a'], 'country_codes': ['US']},
        {'client_user_id': 'u', 'products': [], 'country_codes': ['US']},
        {'client_user_id': 'u', 'products': ['a'], 'country_codes': []},
    ]
    for kwargs in bad_calls:
        with pytest.raises(ValueError, match='client_user_id, products, and country_codes'):
            plaid.create_link_token(client_name='Acme', **kwargs)
    assert len(transport.requests) == 2


def test_public_token_exchange() -> None:
    plaid, transport = _plaid()
    transport.enqueue(json_response({'access_token': 'at'}))
    plaid.exchange_public_token(public_token='public-fake')
    request = transport.requests[0]
    assert request.url == 'https://production.plaid.com/item/public_token/exchange'
    assert request.json_body == {**CREDS, 'public_token': 'public-fake'}
    with pytest.raises(ValueError, match='public_token must be a non-empty string'):
        plaid.exchange_public_token(public_token='')


# MARK: - Access-token reads


_TOKEN_TOOLS: list[tuple[str, str]] = [
    ('get_accounts', '/accounts/get'),
    ('get_balance', '/accounts/balance/get'),
    ('get_identity', '/identity/get'),
    ('get_liabilities', '/liabilities/get'),
    ('remove_item', '/item/remove'),
]


@pytest.mark.parametrize(('tool', 'path'), _TOKEN_TOOLS)
def test_access_token_tools(tool: str, path: str) -> None:
    plaid, transport = _plaid()
    transport.enqueue(json_response({'ok': True}))
    call = getattr(plaid, tool)
    result = call('access-fake')
    request = transport.requests[0]
    assert request.method == 'POST'
    assert request.url == f'https://production.plaid.com{path}'
    assert request.json_body == {**CREDS, 'access_token': 'access-fake'}
    assert result == {'ok': True}
    with pytest.raises(ValueError, match='access_token must be a non-empty string'):
        call('')
    assert len(transport.requests) == 1


# MARK: - Transactions


def test_transaction_listing_summaries() -> None:
    plaid, transport = _plaid()
    body = {
        'transactions': [
            {
                'transaction_id': 't1',
                'account_id': 'a1',
                'name': 'Coffee',
                'merchant_name': 'Cafe',
                'amount': 4.5,
                'iso_currency_code': 'usd',
                'date': '2026-05-01',
                'category': ['Food', 'Coffee'],
                'pending': True,
            },
            'junk',
            {'name': 'Bare', 'category': None, 'merchant_name': None},
        ],
        'total_transactions': 3,
    }
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response({'transactions': None}))
    full = plaid.get_transactions(
        access_token='at',
        start_date='2026-05-01',
        end_date='2026-05-31',
        count=10,
        offset=5,
        include_ids=True,
    )
    plain = plaid.get_transactions(
        access_token='at', start_date='2026-05-01', end_date='2026-05-31'
    )
    empty = plaid.get_transactions(
        access_token='at', start_date='2026-05-01', end_date='2026-05-31'
    )
    first, second, _ = transport.requests
    assert first.url == 'https://production.plaid.com/transactions/get'
    assert first.json_body == {
        **CREDS,
        'access_token': 'at',
        'start_date': '2026-05-01',
        'end_date': '2026-05-31',
        'options': {'count': 10, 'offset': 5},
    }
    assert second.json_body['options'] == {'count': 25, 'offset': 0}
    assert full['total_transactions'] == 3
    assert full['transactions'][0] == {
        'transaction_ref': 'transaction_1',
        'name': 'Coffee',
        'merchant': 'Cafe',
        'amount': '4.50 USD',
        'date': '2026-05-01',
        'category': 'Food > Coffee',
        'pending': True,
        'transaction_id': 't1',
        'account_id': 'a1',
    }
    bare = full['transactions'][1]
    assert bare['transaction_ref'] == 'transaction_3'
    assert (bare['merchant'], bare['amount'], bare['category'], bare['pending']) == (
        '',
        '',
        '',
        False,
    )
    assert bare['transaction_id'] == ''
    assert 'transaction_id' not in plain['transactions'][0]
    assert empty == {'transactions': [], 'total_transactions': None}


def test_transaction_argument_validation() -> None:
    plaid, transport = _plaid()
    for missing in ({'access_token': ''}, {'start_date': ''}, {'end_date': ''}):
        kwargs: dict[str, Any] = {
            'access_token': 'at',
            'start_date': '2026-05-01',
            'end_date': '2026-05-31',
            **missing,
        }
        with pytest.raises(ValueError, match='access_token, start_date, and end_date'):
            plaid.get_transactions(**kwargs)
    for bad_count in (0, 501):
        with pytest.raises(ValueError, match='count must be between 1 and 500'):
            plaid.get_transactions(
                access_token='at', start_date='2026-05-01', end_date='2026-05-31', count=bad_count
            )
        with pytest.raises(ValueError, match='count must be between 1 and 500'):
            plaid.sync_transactions(access_token='at', count=bad_count)
    with pytest.raises(ValueError, match='access_token must be a non-empty string'):
        plaid.sync_transactions(access_token='')
    assert transport.requests == []


def test_transaction_sync_bounds() -> None:
    plaid, transport = _plaid()
    for _ in range(4):
        transport.enqueue(json_response({'added': []}))
    plaid.sync_transactions(access_token='at')
    plaid.sync_transactions(access_token='at', cursor='cur', count=500)
    plaid.sync_transactions(access_token='at', count=1)
    plaid.get_transactions(
        access_token='at', start_date='2026-05-01', end_date='2026-05-31', count=500
    )
    plain, with_cursor, minimum, maximum = transport.requests
    assert plain.url == 'https://production.plaid.com/transactions/sync'
    assert plain.json_body == {**CREDS, 'access_token': 'at', 'count': 100}
    assert with_cursor.json_body == {**CREDS, 'access_token': 'at', 'count': 500, 'cursor': 'cur'}
    assert minimum.json_body['count'] == 1
    assert maximum.json_body['options']['count'] == 500


# MARK: - Institutions


def test_institution_requests() -> None:
    plaid, transport = _plaid()
    for _ in range(3):
        transport.enqueue(json_response({'institution': {}}))
    plaid.get_institution('ins_1', country_codes=['US'])
    plaid.search_institutions(query='chase', country_codes=['US'])
    plaid.search_institutions(query='chase', products=['auth'], country_codes=['US'])
    by_id, search, filtered = transport.requests
    assert by_id.url == 'https://production.plaid.com/institutions/get_by_id'
    assert by_id.json_body == {**CREDS, 'institution_id': 'ins_1', 'country_codes': ['US']}
    assert search.url == 'https://production.plaid.com/institutions/search'
    assert search.json_body == {**CREDS, 'query': 'chase', 'country_codes': ['US']}
    assert filtered.json_body['products'] == ['auth']
    with pytest.raises(ValueError, match='institution_id and country_codes must be non-empty'):
        plaid.get_institution('', country_codes=['US'])
    with pytest.raises(ValueError, match='institution_id and country_codes must be non-empty'):
        plaid.get_institution('ins_1', country_codes=[])
    with pytest.raises(ValueError, match='query and country_codes must be non-empty'):
        plaid.search_institutions(query='', country_codes=['US'])
    with pytest.raises(ValueError, match='query and country_codes must be non-empty'):
        plaid.search_institutions(query='chase', country_codes=[])
