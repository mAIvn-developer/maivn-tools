# pyright: strict
"""Characterization tests for the Google Sheets connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.google_sheets import GoogleSheetsToolSet
from maivn_tools.testing import MockTransport, json_response

BASE = 'https://sheets.googleapis.com/v4/spreadsheets'


def _sheets(*bodies: Any) -> tuple[GoogleSheetsToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(json_response(body))
    return GoogleSheetsToolSet(token='sheets-token', transport=transport), transport


def test_bearer_auth_and_custom_base_url() -> None:
    sheets, transport = _sheets({'spreadsheetId': 's1'})
    sheets.get_spreadsheet('s1')
    assert transport.requests[0].headers['Authorization'] == 'Bearer sheets-token'
    assert sheets.client.auth is not None
    custom = MockTransport()
    custom.enqueue(json_response({}))
    GoogleSheetsToolSet(
        token='t', base_url='https://sheets.test/', transport=custom
    ).get_spreadsheet('s1')
    assert custom.requests[0].url == 'https://sheets.test/v4/spreadsheets/s1'


_IDS: list[tuple[Any, str]] = [
    ('s1', 's1'),
    ({'sheet_ref_id': 'a'}, 'a'),
    ({'spreadsheet_id': 'b'}, 'b'),
    ({'spreadsheetId': 'c'}, 'c'),
    ({'file_id': 'd'}, 'd'),
    ({'id': 'e'}, 'e'),
    ({'spreadsheet_id': '', 'id': 'f'}, 'f'),
]


@pytest.mark.parametrize(('candidate', 'expected'), _IDS)
def test_spreadsheet_id_resolution(candidate: Any, expected: str) -> None:
    sheets, transport = _sheets({})
    sheets.get_spreadsheet(candidate)
    assert transport.requests[0].url == f'{BASE}/{expected}'


_BAD_IDS: list[tuple[Any, str]] = [
    ('', 'spreadsheet_id must be a non-empty string'),
    ({}, 'dict candidate has no spreadsheet id'),
    ({'id': 5}, 'dict candidate has no spreadsheet id'),
    ([], 'string or a spreadsheet dict'),
    (None, 'string or a spreadsheet dict'),
    (7, 'string or a spreadsheet dict'),
]


@pytest.mark.parametrize(('candidate', 'message'), _BAD_IDS)
def test_spreadsheet_id_failures_make_no_request(candidate: Any, message: str) -> None:
    sheets, transport = _sheets()
    with pytest.raises(ValueError, match=message):
        sheets.get_spreadsheet(candidate)
    assert transport.requests == []


# MARK: - Spreadsheets


def test_get_and_create_spreadsheet() -> None:
    sheets, transport = _sheets({}, {}, {}, {})
    sheets.get_spreadsheet('s1', include_grid_data=True, ranges=['Sheet1!A1:B2', 'Sheet2!C3'])
    sheets.get_spreadsheet('s1')
    sheets.create_spreadsheet(title='Budget', sheets=[{'properties': {'title': 'Q1'}}])
    sheets.create_spreadsheet(title='Plain')
    get, get_bare, create, create_bare = transport.requests
    assert get.params == {'includeGridData': 'true', 'ranges': ['Sheet1!A1:B2', 'Sheet2!C3']}
    assert get_bare.params == {}
    assert (create.method, create.url) == ('POST', BASE)
    assert create.json_body == {
        'properties': {'title': 'Budget'},
        'sheets': [{'properties': {'title': 'Q1'}}],
    }
    assert create_bare.json_body == {'properties': {'title': 'Plain'}}
    with pytest.raises(ValueError, match='title must be a non-empty string'):
        sheets.create_spreadsheet(title='')


# MARK: - Values


def test_get_values_and_batch_get() -> None:
    sheets, transport = _sheets({}, {}, {}, {})
    sheets.get_values(
        'wb',
        'Sheet1!A1:B2',
        major_dimension='COLUMNS',
        value_render_option='FORMULA',
        date_time_render_option='FORMATTED_STRING',
    )
    sheets.get_values('wb', 'Sheet1!A1')
    sheets.batch_get_values(
        'wb',
        ['Sheet1!A1', 'Sheet2!B2'],
        major_dimension='COLUMNS',
        value_render_option='UNFORMATTED_VALUE',
    )
    sheets.batch_get_values('wb', ['Sheet1!A1'])
    values, values_bare, batch, batch_bare = transport.requests
    assert values.url == f'{BASE}/wb/values/Sheet1%21A1%3AB2'
    assert values.params == {
        'majorDimension': 'COLUMNS',
        'valueRenderOption': 'FORMULA',
        'dateTimeRenderOption': 'FORMATTED_STRING',
    }
    assert values_bare.params == {'majorDimension': 'ROWS'}
    assert batch.url == f'{BASE}/wb/values:batchGet'
    assert batch.params == {
        'ranges': ['Sheet1!A1', 'Sheet2!B2'],
        'majorDimension': 'COLUMNS',
        'valueRenderOption': 'UNFORMATTED_VALUE',
    }
    assert batch_bare.params == {'ranges': ['Sheet1!A1'], 'majorDimension': 'ROWS'}
    with pytest.raises(ValueError, match='range must be non-empty'):
        sheets.get_values('wb', '')
    with pytest.raises(ValueError, match='ranges must be non-empty'):
        sheets.batch_get_values('wb', [])


def test_update_append_and_clear_values() -> None:
    sheets, transport = _sheets({}, {}, {}, {}, {})
    sheets.update_values('wb', 'Sheet1!A1:B2', values=[['a', 1], ['b', 2]])
    sheets.update_values('wb', 'Sheet1!A1', values=[['x']], value_input_option='RAW')
    sheets.append_values(
        'wb',
        'Sheet1!A:B',
        values=[['c', 3]],
        value_input_option='RAW',
        insert_data_option='OVERWRITE',
    )
    sheets.append_values('wb', 'Sheet1!A:B', values=[['d', 4]])
    assert sheets.clear_values({'id': 'wb'}, 'Sheet1!A1:B2') == {}
    update, update_raw, append, append_default, clear = transport.requests
    assert (update.method, update.url) == ('PUT', f'{BASE}/wb/values/Sheet1%21A1%3AB2')
    assert update.params == {'valueInputOption': 'USER_ENTERED'}
    assert update.json_body == {
        'range': 'Sheet1!A1:B2',
        'values': [['a', 1], ['b', 2]],
        'majorDimension': 'ROWS',
    }
    assert update_raw.params == {'valueInputOption': 'RAW'}
    assert (append.method, append.url) == ('POST', f'{BASE}/wb/values/Sheet1%21A%3AB:append')
    assert append.params == {'valueInputOption': 'RAW', 'insertDataOption': 'OVERWRITE'}
    assert append.json_body == {'values': [['c', 3]]}
    assert append_default.params == {
        'valueInputOption': 'USER_ENTERED',
        'insertDataOption': 'INSERT_ROWS',
    }
    assert (clear.method, clear.url, clear.json_body) == (
        'POST',
        f'{BASE}/wb/values/Sheet1%21A1%3AB2:clear',
        {},
    )
    with pytest.raises(ValueError, match='range must be non-empty'):
        sheets.update_values('wb', '', values=[['x']])
    with pytest.raises(ValueError, match='value_input_option must be RAW or USER_ENTERED'):
        sheets.update_values('wb', 'A1', values=[['x']], value_input_option='FORMULA')
    with pytest.raises(ValueError, match='range must be non-empty'):
        sheets.append_values('wb', '', values=[['x']])
    with pytest.raises(ValueError, match='range must be non-empty'):
        sheets.clear_values('wb', '')


# MARK: - Structure


def test_batch_update_add_and_delete_sheet() -> None:
    sheets, transport = _sheets({}, {}, {}, {})
    requests: list[dict[str, Any]] = [{'updateSheetProperties': {'properties': {'sheetId': 0}}}]
    sheets.batch_update('wb', requests)
    sheets.add_sheet('wb', title='Summary', row_count=50, column_count=5)
    sheets.add_sheet('wb', title='Defaults')
    sheets.delete_sheet('wb', sheet_id=123)
    batch, add, add_default, delete = transport.requests
    assert (batch.method, batch.url, batch.json_body) == (
        'POST',
        f'{BASE}/wb:batchUpdate',
        {'requests': requests},
    )
    assert add.json_body == {
        'requests': [
            {
                'addSheet': {
                    'properties': {
                        'title': 'Summary',
                        'gridProperties': {'rowCount': 50, 'columnCount': 5},
                    }
                }
            }
        ]
    }
    grid = add_default.json_body['requests'][0]['addSheet']['properties']['gridProperties']
    assert grid == {'rowCount': 1000, 'columnCount': 26}
    assert delete.json_body == {'requests': [{'deleteSheet': {'sheetId': 123}}]}
    with pytest.raises(ValueError, match='requests must be non-empty'):
        sheets.batch_update('wb', [])
    with pytest.raises(ValueError, match='title must be a non-empty string'):
        sheets.add_sheet('wb', title='')
