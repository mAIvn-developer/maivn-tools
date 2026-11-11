# pyright: strict
"""Characterization tests for the Salesforce connector."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.auth.oauth import OAuth2Token
from maivn_tools.connectors.salesforce import SalesforceToolSet
from maivn_tools.testing import MockTransport, json_response

_INSTANCE = 'https://acme.my.salesforce.test'
_V = '/services/data/v66.0'


def _sf(*bodies: Any, **kwargs: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    kwargs.setdefault('token', 'access-tok')
    tool = SalesforceToolSet(instance_url=_INSTANCE + '/', transport=transport, **kwargs)
    return tool, transport


def _vals(*values: Any) -> list[Any]:
    return list(values)


def test_constructor_validation_and_token_sources() -> None:
    with pytest.raises(ValueError, match='instance_url is required'):
        SalesforceToolSet(instance_url='', token='t')
    with pytest.raises(ValueError, match='api_version is required'):
        SalesforceToolSet(instance_url=_INSTANCE, token='t', api_version='')
    with pytest.raises(ValueError, match='Token string must be non-empty'):
        SalesforceToolSet(instance_url=_INSTANCE, token='')
    with pytest.raises(TypeError, match='OAuth2TokenProvider'):
        SalesforceToolSet(instance_url=_INSTANCE, token=42)  # pyright: ignore[reportArgumentType]
    for token, expected in (
        ('plain-token', 'Bearer plain-token'),
        (OAuth2Token(access_token='struct-token'), 'Bearer struct-token'),
        (lambda: OAuth2Token(access_token='provider-token'), 'Bearer provider-token'),
    ):
        tool, transport = _sf({'sobjects': []}, token=token)
        tool.describe_global()
        assert transport.requests[0].headers['Authorization'] == expected
    assert tool.client is tool.client


def test_provider_is_consulted_on_every_request() -> None:
    counter = {'n': 0}

    def provider() -> OAuth2Token:
        counter['n'] += 1
        return OAuth2Token(access_token=f'tok-{counter["n"]}')

    tool, transport = _sf({}, {}, token=provider)
    tool.describe_global()
    tool.describe_global()
    assert [r.headers['Authorization'] for r in transport.requests] == [
        'Bearer tok-1',
        'Bearer tok-2',
    ]


def test_api_version_is_configurable() -> None:
    tool, transport = _sf({}, api_version='v60.0')
    tool.describe_global()
    assert transport.requests[0].url == f'{_INSTANCE}/services/data/v60.0/sobjects'


# (method, args, kwargs, http method, path, params, json body)
_CASES: list[tuple[str, tuple[Any, ...], dict[str, Any], str, str, dict[str, Any], Any]] = [
    ('describe_global', (), {}, 'GET', f'{_V}/sobjects', {}, None),
    ('describe_object', ('Account',), {}, 'GET', f'{_V}/sobjects/Account/describe', {}, None),
    ('get_record', ('Account', '001A'), {}, 'GET', f'{_V}/sobjects/Account/001A', {}, None),
    (
        'get_record',
        ('Account', {'Id': '001B'}),
        {'fields': ['Name', 'Industry']},
        'GET',
        f'{_V}/sobjects/Account/001B',
        {'fields': 'Name,Industry'},
        None,
    ),
    (
        'create_record',
        ('Contact', {'LastName': 'Lovelace'}),
        {},
        'POST',
        f'{_V}/sobjects/Contact',
        {},
        {'LastName': 'Lovelace'},
    ),
    (
        'update_record',
        ('Contact', {'id': '003A'}, {'Phone': '555'}),
        {},
        'PATCH',
        f'{_V}/sobjects/Contact/003A',
        {},
        {'Phone': '555'},
    ),
    (
        'delete_record',
        ('Contact', ['', {'record_id': '003B'}]),
        {},
        'DELETE',
        f'{_V}/sobjects/Contact/003B',
        {},
        None,
    ),
    (
        'upsert_record',
        ('Account', 'External_Id__c', 'X-1', {'Name': 'N'}),
        {},
        'PATCH',
        f'{_V}/sobjects/Account/External_Id__c/X-1',
        {},
        {'Name': 'N'},
    ),
    (
        'query_more',
        (f'{_V}/query/01gD0000002HU6KIAW-2000',),
        {},
        'GET',
        f'{_V}/query/01gD0000002HU6KIAW-2000',
        {},
        None,
    ),
    (
        'query_more',
        (f'{_V}/queryAll/01gD0000002HU6KIAW-2000',),
        {},
        'GET',
        f'{_V}/queryAll/01gD0000002HU6KIAW-2000',
        {},
        None,
    ),
    (
        'query_all',
        ('  SELECT Id FROM Account',),
        {},
        'GET',
        f'{_V}/queryAll',
        {'q': '  SELECT Id FROM Account'},
        None,
    ),
    ('sosl_search', ('FIND {Ada}',), {}, 'GET', f'{_V}/search', {'q': 'FIND {Ada}'}, None),
    ('get_recent_items', (), {}, 'GET', f'{_V}/recent', {'limit': 50}, None),
    ('get_recent_items', (), {'limit': 200}, 'GET', f'{_V}/recent', {'limit': 200}, None),
    ('list_versions', (), {}, 'GET', '/services/data/', {}, None),
    ('list_limits', (), {}, 'GET', f'{_V}/limits', {}, None),
    ('get_user_info', (), {}, 'GET', f'{_V}/chatter/users/me', {}, None),
    ('list_reports', (), {}, 'GET', f'{_V}/analytics/reports', {}, None),
    ('get_report', ('00O1',), {}, 'GET', f'{_V}/analytics/reports/00O1', {}, None),
    (
        'run_report',
        ('00O1',),
        {},
        'GET',
        f'{_V}/analytics/reports/00O1',
        {'includeDetails': 'true'},
        None,
    ),
    (
        'run_report',
        ('00O1',),
        {'include_details': False},
        'GET',
        f'{_V}/analytics/reports/00O1',
        {'includeDetails': 'false'},
        None,
    ),
    ('list_dashboards', (), {}, 'GET', f'{_V}/analytics/dashboards', {}, None),
    (
        'composite_request',
        ({'compositeRequest': []},),
        {},
        'POST',
        f'{_V}/composite',
        {},
        {'compositeRequest': []},
    ),
    (
        'composite_sobjects_create',
        ([{'attributes': {'type': 'Account'}, 'Name': 'A'}],),
        {},
        'POST',
        f'{_V}/composite/sobjects',
        {},
        {'allOrNone': False, 'records': [{'attributes': {'type': 'Account'}, 'Name': 'A'}]},
    ),
    (
        'composite_sobjects_update',
        ([{'Id': '001A'}],),
        {'all_or_none': True},
        'PATCH',
        f'{_V}/composite/sobjects',
        {},
        {'allOrNone': True, 'records': [{'Id': '001A'}]},
    ),
    (
        'composite_sobjects_delete',
        (['001A', {'Id': '001B'}],),
        {},
        'DELETE',
        f'{_V}/composite/sobjects',
        {'ids': '001A,001B', 'allOrNone': 'false'},
        None,
    ),
    (
        'composite_sobjects_delete',
        (['001A'],),
        {'all_or_none': True},
        'DELETE',
        f'{_V}/composite/sobjects',
        {'ids': '001A', 'allOrNone': 'true'},
        None,
    ),
]


@pytest.mark.parametrize(('method', 'args', 'kwargs', 'verb', 'path', 'params', 'body'), _CASES)
def test_request_shapes(  # noqa: PLR0913
    method: str,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
    verb: str,
    path: str,
    params: dict[str, Any],
    body: Any,
) -> None:
    tool, transport = _sf({'ok': True})
    getattr(tool, method)(*args, **kwargs)
    request = transport.requests[0]
    assert (request.method, request.url, request.params, request.json_body) == (
        verb,
        _INSTANCE + path,
        params,
        body,
    )


def test_write_tools_report_ids_and_status() -> None:
    tool, _ = _sf({}, {})
    assert tool.update_record('Account', '001A', {'Name': 'N'}) == {
        'updated': True,
        'id': '001A',
        'status': 200,
    }
    assert tool.delete_record('Account', {'Id': '001A'}) == {
        'deleted': True,
        'id': '001A',
        'status': 200,
    }


_VALIDATION: list[tuple[str, tuple[Any, ...], dict[str, Any], str]] = [
    ('describe_object', ('',), {}, 'Invalid Salesforce sObject name'),
    ('describe_object', ('Account/../x',), {}, 'Invalid Salesforce sObject name'),
    ('describe_object', ('Account/Contact',), {}, 'Invalid Salesforce sObject name'),
    ('describe_object', ('1Account',), {}, 'Invalid Salesforce sObject name'),
    ('describe_object', ('Acc ount',), {}, 'Invalid Salesforce sObject name'),
    ('get_record', ('Account; DROP', 'id'), {}, 'Invalid Salesforce sObject name'),
    ('get_record', ('Account', ''), {}, 'record_id must be a non-empty string'),
    ('get_record', ('Account', None), {}, 'could not extract Salesforce record id'),
    ('get_record', ('Account', {'x': 1}), {}, 'could not extract Salesforce record id'),
    ('get_record', ('Account', []), {}, 'could not extract Salesforce record id'),
    ('create_record', ('Account', {}), {}, 'fields must be a non-empty dict'),
    ('create_record', ('../Account', {'a': 1}), {}, 'Invalid Salesforce sObject name'),
    ('update_record', ('Account', '001', {}), {}, 'fields must be a non-empty dict'),
    ('delete_record', ('Bad Name', '001'), {}, 'Invalid Salesforce sObject name'),
    ('upsert_record', ('Account', 'Ext Id', 'v', {'a': 1}), {}, 'Invalid Salesforce sObject name'),
    ('upsert_record', ('Account', 'Ext__c', '', {'a': 1}), {}, 'external_value and fields'),
    ('upsert_record', ('Account', 'Ext__c', 'v', {}), {}, 'external_value and fields'),
    ('soql_query', ('',), {}, 'query must be a non-empty string'),
    ('soql_query', ('DELETE FROM Account',), {}, 'only accepts SELECT or FIND'),
    ('soql_query', ('UPDATE Account SET Name = 1',), {}, 'only accepts SELECT or FIND'),
    (
        'query_more',
        ('https://evil.example.test/services/data/v66.0/query/abc',),
        {},
        'relative Salesforce query locator',
    ),
    (
        'query_more',
        ('//evil.example.test/services/data/v66.0/query/abc',),
        {},
        'relative Salesforce query locator',
    ),
    ('query_more', (f'{_V}/query/abc?x=1',), {}, 'relative Salesforce query locator'),
    ('query_more', (f'{_V}/query/abc/../../limits',), {}, 'relative Salesforce query locator'),
    (
        'query_more',
        ('/services/data/v66.0/sobjects/Account/describe',),
        {},
        'relative Salesforce query locator',
    ),
    ('query_more', ('',), {}, 'relative Salesforce query locator'),
    ('query_all', ('',), {}, 'query must be a non-empty string'),
    ('query_all', ('FIND {x}',), {}, 'only accepts SELECT'),
    ('sosl_search', ('',), {}, 'query must be a non-empty string'),
    ('sosl_search', ('SELECT Id FROM Account',), {}, 'expects a FIND statement'),
    ('get_recent_items', (), {'limit': 0}, 'limit must be between 1 and 200'),
    ('get_recent_items', (), {'limit': 201}, 'limit must be between 1 and 200'),
    ('get_report', ('',), {}, 'report_id'),
    ('run_report', ('',), {}, 'report_id'),
    ('composite_request', ({},), {}, 'payload must be a non-empty dict'),
    ('composite_sobjects_create', ([],), {}, 'at least one record'),
    ('composite_sobjects_create', ([{}] * 201,), {}, 'limits to 200 records'),
    ('composite_sobjects_update', ([],), {}, 'at least one record'),
    ('composite_sobjects_update', ([{}] * 201,), {}, 'limits to 200 records'),
    ('composite_sobjects_delete', ([],), {}, 'at least one id'),
    ('composite_sobjects_delete', ([''],), {}, 'record_id must be a non-empty string'),
]


@pytest.mark.parametrize(('method', 'args', 'kwargs', 'match'), _VALIDATION)
def test_validation_errors_are_raised_before_any_request(
    method: str, args: tuple[Any, ...], kwargs: dict[str, Any], match: str
) -> None:
    tool, transport = _sf()
    with pytest.raises(ValueError, match=match):
        getattr(tool, method)(*args, **kwargs)
    assert transport.requests == []


def test_limit_and_batch_boundaries_are_inclusive() -> None:
    tool, transport = _sf({}, {}, {})
    tool.get_recent_items(limit=1)
    tool.composite_sobjects_create([{}] * 200)
    tool.composite_sobjects_update([{}] * 200)
    assert len(transport.requests) == 3


def test_soql_query_accepts_select_and_find_case_insensitively() -> None:
    tool, transport = _sf({'records': []}, {'records': []}, {'records': []}, {'raw': True})
    tool.soql_query('select Id from Account')
    tool.soql_query('  FIND {Ada} IN ALL FIELDS')
    tool.soql_query('SELECT Id FROM Account', include_metadata=True)
    assert tool.soql_query('SELECT Id FROM Account', include_metadata=False) == {'raw': True}
    assert [r.params for r in transport.requests] == [
        {'q': 'select Id from Account'},
        {'q': '  FIND {Ada} IN ALL FIELDS'},
        {'q': 'SELECT Id FROM Account'},
        {'q': 'SELECT Id FROM Account'},
    ]
    assert transport.requests[0].url == f'{_INSTANCE}{_V}/query'


def test_soql_summary_selects_known_fields_and_pagination() -> None:
    payload = {
        'totalSize': 3,
        'done': False,
        'nextRecordsUrl': f'{_V}/query/01g-2000',
        'records': [
            {
                'attributes': {'type': 'Contact'},
                'Id': '003A',
                'FirstName': 'Ada',
                'LastName': 'Lovelace',
                'Email': 'ada@example.test',
                'Secret__c': 'hidden',
            },
            'junk',
            {'attributes': 'odd', 'Id': '003B', 'Name': 'Grace', 'Amount': 5},
        ],
    }
    tool, _ = _sf(payload, payload, {'records': [{}]}, {})
    result = tool.soql_query('SELECT Id FROM Contact', include_ids=True)
    assert result['totalSize'] == 3
    assert result['done'] is False
    assert result['nextRecordsUrl'] == f'{_V}/query/01g-2000'
    assert result['records'][0] == {
        'record_ref': 'record_1',
        'object_type': 'Contact',
        'FirstName': 'Ada',
        'LastName': 'Lovelace',
        'Email': 'ada@example.test',
        'record_id': '003A',
    }
    assert 'Secret__c' not in result['records'][0]
    assert result['records'][1] == {
        'record_ref': 'record_3',
        'object_type': '',
        'Name': 'Grace',
        'Amount': 5,
        'record_id': '003B',
    }
    plain = tool.soql_query('SELECT Id FROM Contact')
    assert 'record_id' not in plain['records'][0]
    bare = tool.soql_query('SELECT Id FROM Contact')
    assert bare['records'] == [{'record_ref': 'record_1', 'object_type': ''}]
    assert bare['totalSize'] == 1
    assert bare['done'] is True
    assert 'nextRecordsUrl' not in bare
    assert tool.soql_query('SELECT Id FROM Contact') == {
        'records': [],
        'totalSize': 0,
        'done': True,
    }


def test_record_id_extraction_shapes() -> None:
    tool, transport = _sf(*[{}] * 4)
    tool.get_record('Account', {'Id': '001A'})
    tool.get_record('Account', {'id': '001B'})
    tool.get_record('Account', ({'nothing': 1}, {'record_id': '001C'}))
    tool.get_record('Account', [{'nothing': 1}, '001D'])
    assert [r.url.rsplit('/', 1)[1] for r in transport.requests] == ['001A', '001B', '001C', '001D']
    for bad in _vals({'Id': ''}, [{'nothing': 1}, ''], 5):
        with pytest.raises(ValueError):
            tool.get_record('Account', bad)
