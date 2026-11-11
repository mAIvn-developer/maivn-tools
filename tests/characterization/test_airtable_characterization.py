# pyright: strict
"""Characterization tests for the Airtable connector."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.airtable import AirtableToolSet
from maivn_tools.testing import MockTransport, json_response

_BASE = 'https://api.airtable.test'


def _at(*bodies: Any) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return AirtableToolSet(
        access_token='pat-secret', base_url=_BASE + '/', transport=transport
    ), transport


def test_constructor_and_headers() -> None:
    with pytest.raises(ValueError, match='access_token is required'):
        AirtableToolSet(access_token='')
    tool, transport = _at({'bases': []})
    tool.list_bases()
    request = transport.requests[0]
    assert request.url == f'{_BASE}/v0/meta/bases'
    assert request.headers['Authorization'] == 'Bearer pat-secret'
    assert tool.client is tool.client
    default = MockTransport()
    default.enqueue(json_response({}))
    AirtableToolSet(access_token='t', transport=default).get_current_user()
    assert default.requests[0].url == 'https://api.airtable.com/v0/meta/whoami'


# (method, kwargs, http method, path, params, json body)
_CASES: list[tuple[str, dict[str, Any], str, str, dict[str, Any], Any]] = [
    ('list_bases', {}, 'GET', '/v0/meta/bases', {}, None),
    ('list_bases', {'offset': 'o1'}, 'GET', '/v0/meta/bases', {'offset': 'o1'}, None),
    ('get_current_user', {}, 'GET', '/v0/meta/whoami', {}, None),
    (
        'create_table',
        {'base_id': 'app1', 'name': 'T', 'fields': [{'name': 'F', 'type': 'singleLineText'}]},
        'POST',
        '/v0/meta/bases/app1/tables',
        {},
        {'name': 'T', 'fields': [{'name': 'F', 'type': 'singleLineText'}]},
    ),
    (
        'create_table',
        {'base_id': 'app1', 'name': 'T', 'fields': [{'name': 'F'}], 'description': 'D'},
        'POST',
        '/v0/meta/bases/app1/tables',
        {},
        {'name': 'T', 'fields': [{'name': 'F'}], 'description': 'D'},
    ),
    (
        'create_field',
        {'base_id': 'app1', 'table_id': 'tbl1', 'name': 'F', 'field_type': 'number'},
        'POST',
        '/v0/meta/bases/app1/tables/tbl1/fields',
        {},
        {'name': 'F', 'type': 'number'},
    ),
    (
        'create_field',
        {
            'base_id': 'app1',
            'table_id': 'tbl1',
            'name': 'F',
            'field_type': 'number',
            'options': {'precision': 2},
            'description': 'D',
        },
        'POST',
        '/v0/meta/bases/app1/tables/tbl1/fields',
        {},
        {'name': 'F', 'type': 'number', 'options': {'precision': 2}, 'description': 'D'},
    ),
    (
        'get_record',
        {'base_id': 'app1', 'table_id_or_name': 'My Table/2', 'record_id': 'rec1'},
        'GET',
        '/v0/app1/My%20Table%2F2/rec1',
        {},
        None,
    ),
    (
        'create_records',
        {'base_id': 'app1', 'table_id_or_name': 'Tasks', 'records': [{'fields': {'A': 1}}]},
        'POST',
        '/v0/app1/Tasks',
        {},
        {'records': [{'fields': {'A': 1}}], 'typecast': False, 'returnFieldsByFieldId': False},
    ),
    (
        'create_records',
        {
            'base_id': 'app1',
            'table_id_or_name': 'Tasks',
            'records': [{'fields': {'A': 1}}],
            'typecast': True,
            'return_fields_by_field_id': True,
        },
        'POST',
        '/v0/app1/Tasks',
        {},
        {'records': [{'fields': {'A': 1}}], 'typecast': True, 'returnFieldsByFieldId': True},
    ),
    (
        'update_records',
        {'base_id': 'app1', 'table_id_or_name': 'Tasks', 'records': [{'id': 'rec1', 'fields': {}}]},
        'PATCH',
        '/v0/app1/Tasks',
        {},
        {'records': [{'id': 'rec1', 'fields': {}}], 'typecast': False},
    ),
    (
        'update_records',
        {
            'base_id': 'app1',
            'table_id_or_name': 'Tasks',
            'records': [{'id': 'rec1', 'fields': {}}],
            'replace': True,
            'typecast': True,
            'perform_upsert': {'fieldsToMergeOn': ['Name']},
        },
        'PUT',
        '/v0/app1/Tasks',
        {},
        {
            'records': [{'id': 'rec1', 'fields': {}}],
            'typecast': True,
            'performUpsert': {'fieldsToMergeOn': ['Name']},
        },
    ),
    (
        'delete_records',
        {
            'base_id': 'app1',
            'table_id_or_name': 'Tasks',
            'record_ids': [
                'rec1',
                {'id': 'rec2'},
                {'record_id': 'rec3'},
                {'wrap': {'id': 'rec4'}},
                ['x', 'rec5'],
            ],
        },
        'DELETE',
        '/v0/app1/Tasks',
        {'records[]': ['rec1', 'rec2', 'rec3', 'rec4', 'x']},
        None,
    ),
    (
        'list_comments',
        {'base_id': 'app1', 'table_id_or_name': 'Tasks', 'record_id': 'rec1'},
        'GET',
        '/v0/app1/Tasks/rec1/comments',
        {'pageSize': 100},
        None,
    ),
    (
        'list_comments',
        {
            'base_id': 'app1',
            'table_id_or_name': 'Tasks',
            'record_id': 'rec1',
            'page_size': 5,
            'offset': 'o',
        },
        'GET',
        '/v0/app1/Tasks/rec1/comments',
        {'pageSize': 5, 'offset': 'o'},
        None,
    ),
    (
        'create_comment',
        {'base_id': 'app1', 'table_id_or_name': 'Tasks', 'record_id': 'rec1', 'text': 'hello'},
        'POST',
        '/v0/app1/Tasks/rec1/comments',
        {},
        {'text': 'hello'},
    ),
    ('list_webhooks', {'base_id': 'app1'}, 'GET', '/v0/bases/app1/webhooks', {}, None),
    (
        'create_webhook',
        {
            'base_id': 'app1',
            'notification_url': 'https://hooks.example.test/in',
            'specification': {'options': {'filters': {}}},
        },
        'POST',
        '/v0/bases/app1/webhooks',
        {},
        {
            'notificationUrl': 'https://hooks.example.test/in',
            'specification': {'options': {'filters': {}}},
        },
    ),
    (
        'list_webhook_payloads',
        {'base_id': 'app1', 'webhook_id': 'ach1'},
        'GET',
        '/v0/bases/app1/webhooks/ach1/payloads',
        {},
        None,
    ),
    (
        'list_webhook_payloads',
        {'base_id': 'app1', 'webhook_id': 'ach1', 'cursor': 4, 'limit': 10},
        'GET',
        '/v0/bases/app1/webhooks/ach1/payloads',
        {'cursor': 4, 'limit': 10},
        None,
    ),
]


@pytest.mark.parametrize(('method', 'kwargs', 'verb', 'path', 'params', 'body'), _CASES)
def test_request_shapes(  # noqa: PLR0913
    method: str, kwargs: dict[str, Any], verb: str, path: str, params: dict[str, Any], body: Any
) -> None:
    tool, transport = _at({'ok': True})
    getattr(tool, method)(**kwargs)
    request = transport.requests[0]
    assert (request.method, request.url, request.params, request.json_body) == (
        verb,
        _BASE + path,
        params,
        body,
    )


def test_get_base_schema_include_param() -> None:
    tool, transport = _at({}, {})
    tool.get_base_schema('app1')
    tool.get_base_schema('app1', include=['visibleFieldIds'])
    assert transport.requests[0].url == f'{_BASE}/v0/meta/bases/app1/tables'
    assert transport.requests[0].params == {}
    assert transport.requests[1].params == {'include': ['visibleFieldIds']}


def test_list_records_default_params_and_summary() -> None:
    record = {'id': 'rec1', 'createdTime': 't', 'fields': {'Name': 'A'}}
    tool, transport = _at({'records': [record, 'junk', {'id': 'rec2'}], 'offset': 'next'})
    result = tool.list_records(base_id='app1', table_id_or_name='Tasks', include_ids=True)
    request = transport.requests[0]
    assert request.url == f'{_BASE}/v0/app1/Tasks'
    assert request.params == {
        'pageSize': 100,
        'cellFormat': 'json',
        'returnFieldsByFieldId': 'false',
    }
    assert result == {
        'records': [
            {
                'record_ref': 'record_1',
                'fields': {'Name': 'A'},
                'created_time': 't',
                'record_id': 'rec1',
            },
            {'record_ref': 'record_3', 'fields': {}, 'created_time': '', 'record_id': 'rec2'},
        ],
        'offset': 'next',
    }


def test_list_records_all_options_are_serialized() -> None:
    tool, transport = _at({'records': []})
    tool.list_records(
        base_id='app1',
        table_id_or_name='Tasks',
        view='Grid',
        fields=['Name', 'Status'],
        filter_by_formula='{Done}',
        sort=[{'field': 'Name', 'direction': 'asc'}, {'field': 'Due'}, {'direction': 'desc'}],
        max_records=50,
        page_size=20,
        offset='o',
        cell_format='string',
        time_zone='UTC',
        user_locale='en',
        return_fields_by_field_id=True,
    )
    assert transport.requests[0].params == {
        'pageSize': 20,
        'cellFormat': 'string',
        'returnFieldsByFieldId': 'true',
        'view': 'Grid',
        'fields[]': ['Name', 'Status'],
        'filterByFormula': '{Done}',
        'sort[0][field]': 'Name',
        'sort[0][direction]': 'asc',
        'sort[1][field]': 'Due',
        'sort[2][direction]': 'desc',
        'maxRecords': 50,
        'offset': 'o',
        'timeZone': 'UTC',
        'userLocale': 'en',
    }


def test_list_records_raw_and_empty_payloads() -> None:
    tool, _ = _at({'raw': 1}, {'records': None}, {'records': [{'id': 'r'}]})
    assert tool.list_records(base_id='a', table_id_or_name='t', include_metadata=False) == {
        'raw': 1
    }
    assert tool.list_records(base_id='a', table_id_or_name='t') == {'records': []}
    plain = tool.list_records(base_id='a', table_id_or_name='t')
    assert 'record_id' not in plain['records'][0]
    assert 'offset' not in plain


_VALIDATION: list[tuple[str, dict[str, Any], str]] = [
    ('get_base_schema', {'base_id': ''}, 'base_id is required'),
    ('create_table', {'base_id': '', 'name': 'n', 'fields': [{}]}, 'are required'),
    ('create_table', {'base_id': 'b', 'name': '', 'fields': [{}]}, 'are required'),
    ('create_table', {'base_id': 'b', 'name': 'n', 'fields': []}, 'are required'),
    (
        'create_field',
        {'base_id': '', 'table_id': 't', 'name': 'n', 'field_type': 'x'},
        'are required',
    ),
    (
        'create_field',
        {'base_id': 'b', 'table_id': '', 'name': 'n', 'field_type': 'x'},
        'are required',
    ),
    (
        'create_field',
        {'base_id': 'b', 'table_id': 't', 'name': '', 'field_type': 'x'},
        'are required',
    ),
    (
        'create_field',
        {'base_id': 'b', 'table_id': 't', 'name': 'n', 'field_type': ''},
        'are required',
    ),
    (
        'list_records',
        {'base_id': '', 'table_id_or_name': 't'},
        'base_id and table_id_or_name are required',
    ),
    ('list_records', {'base_id': 'b', 'table_id_or_name': ''}, 'are required'),
    (
        'list_records',
        {'base_id': 'b', 'table_id_or_name': 't', 'cell_format': 'html'},
        'cell_format must be json or string',
    ),
    (
        'list_records',
        {'base_id': 'b', 'table_id_or_name': 't', 'cell_format': 'string'},
        'time_zone and user_locale are required',
    ),
    (
        'list_records',
        {'base_id': 'b', 'table_id_or_name': 't', 'cell_format': 'string', 'time_zone': 'UTC'},
        'time_zone and user_locale are required',
    ),
    (
        'list_records',
        {'base_id': 'b', 'table_id_or_name': 't', 'cell_format': 'string', 'user_locale': 'en'},
        'time_zone and user_locale are required',
    ),
    ('get_record', {'base_id': 'b', 'table_id_or_name': 't', 'record_id': ''}, 'are required'),
    ('create_records', {'base_id': 'b', 'table_id_or_name': 't', 'records': []}, 'are required'),
    (
        'create_records',
        {'base_id': 'b', 'table_id_or_name': 't', 'records': [{}] * 11},
        'at most 10 records per create',
    ),
    ('update_records', {'base_id': 'b', 'table_id_or_name': 't', 'records': []}, 'are required'),
    (
        'update_records',
        {'base_id': 'b', 'table_id_or_name': 't', 'records': [{}] * 11},
        'at most 10 records per update',
    ),
    ('delete_records', {'base_id': 'b', 'table_id_or_name': 't', 'record_ids': []}, 'are required'),
    (
        'delete_records',
        {'base_id': 'b', 'table_id_or_name': 't', 'record_ids': ['r'] * 11},
        'at most 10 record IDs',
    ),
    (
        'delete_records',
        {'base_id': 'b', 'table_id_or_name': 't', 'record_ids': ['']},
        'record id must be a non-empty string',
    ),
    (
        'delete_records',
        {'base_id': 'b', 'table_id_or_name': 't', 'record_ids': [5]},
        'could not extract Airtable record id',
    ),
    (
        'delete_records',
        {'base_id': 'b', 'table_id_or_name': 't', 'record_ids': [{'x': {'y': 1}}]},
        'could not extract',
    ),
    (
        'delete_records',
        {'base_id': 'b', 'table_id_or_name': 't', 'record_ids': [['', {'x': 1}]]},
        'could not extract',
    ),
    ('list_comments', {'base_id': 'b', 'table_id_or_name': 't', 'record_id': ''}, 'are required'),
    (
        'create_comment',
        {'base_id': 'b', 'table_id_or_name': 't', 'record_id': 'r', 'text': ''},
        'are required',
    ),
    (
        'delete_comment',
        {'base_id': 'b', 'table_id_or_name': 't', 'record_id': 'r', 'comment_id': ''},
        'are required',
    ),
    ('list_webhooks', {'base_id': ''}, 'base_id is required'),
    (
        'create_webhook',
        {'base_id': 'b', 'notification_url': '', 'specification': {'a': 1}},
        'are required',
    ),
    (
        'create_webhook',
        {'base_id': 'b', 'notification_url': 'u', 'specification': {}},
        'are required',
    ),
    ('delete_webhook', {'base_id': 'b', 'webhook_id': ''}, 'are required'),
    ('list_webhook_payloads', {'base_id': 'b', 'webhook_id': ''}, 'are required'),
]


@pytest.mark.parametrize(('method', 'kwargs', 'match'), _VALIDATION)
def test_validation_errors_are_raised_before_any_request(
    method: str, kwargs: dict[str, Any], match: str
) -> None:
    tool, transport = _at()
    with pytest.raises(ValueError, match=match):
        getattr(tool, method)(**kwargs)
    assert transport.requests == []


def test_ten_record_batches_are_allowed() -> None:
    tool, transport = _at({}, {}, {})
    tool.create_records(base_id='b', table_id_or_name='t', records=[{}] * 10)
    tool.update_records(base_id='b', table_id_or_name='t', records=[{}] * 10)
    tool.delete_records(base_id='b', table_id_or_name='t', record_ids=['r'] * 10)
    assert len(transport.requests) == 3


def test_delete_comment_and_webhook_report_status() -> None:
    tool, transport = _at({}, {})
    assert tool.delete_comment(
        base_id='app1', table_id_or_name='My Table/2', record_id='rec1', comment_id='com1'
    ) == {'comment_id': 'com1', 'deleted': True, 'status': 200}
    assert tool.delete_webhook(base_id='app1', webhook_id='ach1') == {
        'webhook_id': 'ach1',
        'deleted': True,
        'status': 200,
    }
    assert transport.requests[0].url == f'{_BASE}/v0/app1/My%20Table%2F2/rec1/comments/com1'
    assert transport.requests[0].method == 'DELETE'
    assert transport.requests[1].url == f'{_BASE}/v0/bases/app1/webhooks/ach1'
