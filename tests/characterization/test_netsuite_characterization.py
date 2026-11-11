# pyright: strict, reportPrivateUsage=false
"""Characterization of the NetSuite tools: id coercion, SuiteQL, record CRUD, host derivation."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.auth.bearer import BearerTokenAuth
from maivn_tools.connectors.netsuite import NetSuiteToolSet
from maivn_tools.connectors.netsuite.connector import _coerce_id
from maivn_tools.testing import MockTransport, json_response

HOST = 'https://1234567-sb1.suitetalk.api.netsuite.com'
RECORDS = f'{HOST}/services/rest/record/v1'


def _ns(**kwargs: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return NetSuiteToolSet(account_id='1234567_SB1', transport=transport, **kwargs), transport


# MARK: - Helpers and construction


def test_record_id_coercion_shapes() -> None:
    assert _coerce_id('42') == '42'
    assert _coerce_id(42) == 42
    assert _coerce_id({'record_id': 'r', 'id': 'i', 'internalId': 'n'}) == 'r'
    assert _coerce_id({'id': 'i', 'internalId': 'n'}) == 'i'
    assert _coerce_id({'internalId': 7}) == 7
    assert _coerce_id({'id': '', 'internalId': 'n'}) == 'n'
    assert _coerce_id({'wrapper': {'id': 'deep'}}) == 'deep'
    assert _coerce_id({'skip': {}, 'wrapper': [{'id': 'later'}]}) == 'later'
    assert _coerce_id([{}, 'second']) == 'second'
    assert _coerce_id(({'id': 'tuple'},)) == 'tuple'
    unresolved: list[Any] = [{}, [], [{}], '', None, 1.5, {'id': ''}, {'a': 'plain'}]
    for bad in unresolved:
        with pytest.raises(ValueError, match='could not resolve a NetSuite record id'):
            _coerce_id(bad)


def test_constructor_host_derivation_and_auth() -> None:
    with pytest.raises(ValueError, match='account_id is required'):
        NetSuiteToolSet(account_id='')
    ns, transport = _ns()
    transport.enqueue(json_response({'items': []}))
    ns.list_records('customer')
    request = transport.requests[0]
    assert request.url == f'{RECORDS}/customer'
    assert 'Authorization' not in request.headers
    custom, custom_transport = _ns(
        base_url='https://ns.example.test/', auth=BearerTokenAuth('ns-fake')
    )
    custom_transport.enqueue(json_response({'items': []}))
    custom.list_records('customer')
    assert (
        custom_transport.requests[0].url
        == 'https://ns.example.test/services/rest/record/v1/customer'
    )
    assert custom_transport.requests[0].headers['Authorization'] == 'Bearer ns-fake'
    assert ns.client is ns.client


# MARK: - SuiteQL


def test_suiteql_request_and_bounds() -> None:
    ns, transport = _ns()
    transport.enqueue(json_response({'items': [{'id': '1'}]}))
    transport.enqueue(json_response({'items': []}))
    transport.enqueue(json_response({'items': []}))
    result = ns.suiteql('SELECT id FROM customer')
    ns.suiteql('SELECT 1', limit=1000, offset=50)
    ns.suiteql('SELECT 1', limit=1)
    default, bounded, minimum = transport.requests
    assert result == {'items': [{'id': '1'}]}
    assert (default.method, default.url) == ('POST', f'{HOST}/services/rest/query/v1/suiteql')
    assert default.params == {'limit': 100, 'offset': 0}
    assert default.headers['Prefer'] == 'transient'
    assert default.json_body == {'q': 'SELECT id FROM customer'}
    assert bounded.params == {'limit': 1000, 'offset': 50}
    assert minimum.params['limit'] == 1
    with pytest.raises(ValueError, match='query must be a non-empty string'):
        ns.suiteql('')
    for bad in (0, 1001):
        with pytest.raises(ValueError, match='limit must be between 1 and 1000'):
            ns.suiteql('SELECT 1', limit=bad)
    assert len(transport.requests) == 3


# MARK: - Records


def test_record_listing_summaries() -> None:
    ns, transport = _ns()
    body = {
        'items': [
            {
                'id': '10',
                'entityId': 'C-10',
                'companyName': 'Acme',
                'name': '',
                'email': 'a@example.test',
                'subsidiary': 3,
                'ignored': 'x',
            },
            'junk',
            {'id': '12', 'name': None, 'subsidiary': {'nested': 1}},
        ],
        'totalResults': 3,
        'count': 99,
        'hasMore': True,
        'offset': 25,
    }
    transport.enqueue(json_response(body))
    transport.enqueue(json_response(body))
    transport.enqueue(json_response({'count': 5}))
    transport.enqueue(json_response(['not', 'a', 'dict']))
    full = ns.list_records(
        'customer', limit=5, offset=10, q='email IS "a@example.test"', include_ids=True
    )
    plain = ns.list_records('customer')
    counted = ns.list_records('customer')
    odd = ns.list_records('customer')
    first, second = transport.requests[:2]
    assert first.url == f'{RECORDS}/customer'
    assert first.params == {'limit': 5, 'offset': 10, 'q': 'email IS "a@example.test"'}
    assert second.params == {'limit': 25, 'offset': 0}
    assert full['records'][0] == {
        'record_ref': 'customer_1',
        'record_type': 'customer',
        'entityId': 'C-10',
        'companyName': 'Acme',
        'email': 'a@example.test',
        'subsidiary': 3,
        'record_id': '10',
    }
    assert full['records'][1] == {
        'record_ref': 'customer_3',
        'record_type': 'customer',
        'record_id': '12',
    }
    assert (full['count'], full['has_more'], full['offset'], full['record_type']) == (
        3,
        True,
        25,
        'customer',
    )
    assert 'record_id' not in plain['records'][0]
    assert counted['count'] == 5
    assert (counted['has_more'], counted['offset'], counted['records']) == (False, None, [])
    assert odd == {
        'records': [],
        'record_type': 'customer',
        'count': None,
        'has_more': False,
        'offset': None,
    }
    with pytest.raises(ValueError, match='record_type must be a non-empty string'):
        ns.list_records('')
    for bad in (0, 1001):
        with pytest.raises(ValueError, match='limit must be between 1 and 1000'):
            ns.list_records('customer', limit=bad)


def test_record_reads_and_writes() -> None:
    ns, transport = _ns()
    for _ in range(5):
        transport.enqueue(json_response({'id': '5'}))
    ns.get_record('customer', 5)
    ns.get_record('customer', 'ext-5')
    ns.create_record('customer', {'companyName': 'New'})
    ns.update_record('customer', {'internalId': 5}, {'companyName': 'Renamed'})
    deleted = ns.delete_record('customer', {'id': '5'})
    got, got_str, created, updated, delete = transport.requests
    assert got.url == f'{RECORDS}/customer/5'
    assert got_str.url == f'{RECORDS}/customer/ext-5'
    assert (created.method, created.url, created.json_body) == (
        'POST',
        f'{RECORDS}/customer',
        {'companyName': 'New'},
    )
    assert (updated.method, updated.url, updated.json_body) == (
        'PATCH',
        f'{RECORDS}/customer/5',
        {'companyName': 'Renamed'},
    )
    assert (delete.method, delete.url) == ('DELETE', f'{RECORDS}/customer/5')
    assert deleted == {'type': 'customer', 'id': '5', 'deleted': True}


def test_record_argument_validation() -> None:
    ns, transport = _ns()
    with pytest.raises(ValueError, match='record_type and record_id must be non-empty'):
        ns.get_record('', 5)
    with pytest.raises(ValueError, match='record_type and record_id must be non-empty'):
        ns.get_record('customer', '')
    with pytest.raises(ValueError, match='record_type and payload must be non-empty'):
        ns.create_record('', {'a': 1})
    with pytest.raises(ValueError, match='record_type and payload must be non-empty'):
        ns.create_record('customer', {})
    with pytest.raises(ValueError, match='record_type and payload must be non-empty'):
        ns.update_record('', 5, {'a': 1})
    with pytest.raises(ValueError, match='record_type and payload must be non-empty'):
        ns.update_record('customer', 5, {})
    with pytest.raises(ValueError, match='could not resolve a NetSuite record id'):
        ns.update_record('customer', {}, {'a': 1})
    with pytest.raises(ValueError, match='record_type must be a non-empty string'):
        ns.delete_record('', 5)
    with pytest.raises(ValueError, match='could not resolve a NetSuite record id'):
        ns.delete_record('customer', [])
    assert transport.requests == []
