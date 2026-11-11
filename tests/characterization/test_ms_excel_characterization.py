# pyright: strict
"""Characterization of the Microsoft Excel (Graph) tools."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.ms_excel import MicrosoftExcelToolSet
from maivn_tools.testing import MockTransport, json_response

GRAPH = 'https://graph.microsoft.com/v1.0'


def _xl(drive_id: str | None = None) -> tuple[Any, MockTransport]:
    transport = MockTransport()
    return MicrosoftExcelToolSet(token='at-fake', drive_id=drive_id, transport=transport), transport


# MARK: - Excel


def test_excel_item_ids_roots_and_worksheets() -> None:
    xl, transport = _xl()
    shared, shared_transport = _xl('b!drive1')
    for _ in range(9):
        transport.enqueue(json_response({'value': []}))
    shared_transport.enqueue(json_response({'value': []}))
    xl.list_worksheets('wb-1')
    xl.list_worksheets({'item_id': 'wb-2', 'workbook_id': 'ignored'})
    xl.list_worksheets({'file_id': 'wb-3'})
    xl.list_worksheets({'workbook_id': 'wb-4'})
    xl.list_worksheets({'id': 'wb-5'})
    xl.get_worksheet('wb-1', 'Sheet1')
    xl.add_worksheet('wb-1')
    xl.add_worksheet('wb-1', name='Summary')
    xl.delete_worksheet('wb-1', 'Sheet1')
    shared.list_worksheets('wb-6')
    urls = [r.url.removeprefix(GRAPH) for r in transport.requests]
    assert urls[:5] == [f'/me/drive/items/wb-{n}/workbook/worksheets' for n in range(1, 6)]
    assert urls[5] == '/me/drive/items/wb-1/workbook/worksheets/Sheet1'
    assert urls[6] == '/me/drive/items/wb-1/workbook/worksheets/add'
    assert transport.requests[6].json_body == {}
    assert transport.requests[7].json_body == {'name': 'Summary'}
    assert (transport.requests[8].method, transport.requests[8].url.rsplit('/', 1)[1]) == (
        'DELETE',
        'Sheet1',
    )
    assert shared_transport.requests[0].url == (
        f'{GRAPH}/drives/b!drive1/items/wb-6/workbook/worksheets'
    )
    assert xl.client is xl.client
    with pytest.raises(ValueError, match='name must be a non-empty string'):
        xl.get_worksheet('wb-1', '')
    with pytest.raises(ValueError, match='name must be a non-empty string'):
        xl.delete_worksheet('wb-1', '')


def test_excel_item_id_errors() -> None:
    xl, transport = _xl()
    with pytest.raises(ValueError, match='item_id must be a non-empty string'):
        xl.list_worksheets('')
    with pytest.raises(ValueError, match='no Excel item id'):
        xl.list_worksheets({'name': 'x'})
    with pytest.raises(ValueError, match='item_id must be a string or an item dict'):
        xl.list_worksheets(7)
    assert transport.requests == []


def test_excel_ranges() -> None:
    xl, transport = _xl()
    for _ in range(7):
        transport.enqueue(json_response({'values': [[1]]}))
    xl.get_range('wb', worksheet='Sheet1', address='A1:B2')
    xl.get_used_range('wb', worksheet='Sheet1')
    xl.get_used_range('wb', worksheet='Sheet1', values_only=True)
    xl.update_range('wb', worksheet='Sheet1', address='A1', values=[[1, 2]])
    xl.update_range(
        'wb',
        worksheet='Sheet1',
        address='A1',
        values=[[1]],
        formulas=[['=A1']],
        number_format=[['0.00']],
    )
    xl.clear_range('wb', worksheet='Sheet1', address='A1:B2')
    xl.clear_range('wb', worksheet='Sheet1', address='A1:B2', apply_to='Formats')
    base = f'{GRAPH}/me/drive/items/wb/workbook/worksheets/Sheet1'
    get, used, used_values, update, update_full, clear, clear_formats = transport.requests
    assert get.url == f"{base}/range(address='A1%3AB2')"
    assert used.url == f'{base}/usedRange'
    assert used_values.url == f'{base}/usedRange(valuesOnly=true)'
    assert (update.method, update.json_body) == ('PATCH', {'values': [[1, 2]]})
    assert update_full.json_body == {
        'values': [[1]],
        'formulas': [['=A1']],
        'numberFormat': [['0.00']],
    }
    assert clear.url == f"{base}/range(address='A1%3AB2')/clear"
    assert clear.json_body == {'applyTo': 'All'}
    assert clear_formats.json_body == {'applyTo': 'Formats'}
    for call in (xl.get_range, xl.update_range):
        with pytest.raises(ValueError, match='worksheet and address must be non-empty'):
            call(
                'wb',
                worksheet='',
                address='A1',
                **({'values': [[1]]} if call == xl.update_range else {}),
            )
        with pytest.raises(ValueError, match='worksheet and address must be non-empty'):
            call(
                'wb',
                worksheet='S',
                address='',
                **({'values': [[1]]} if call == xl.update_range else {}),
            )
    with pytest.raises(ValueError, match='apply_to must be All/Formats/Contents'):
        xl.clear_range('wb', worksheet='S', address='A1', apply_to='Everything')


def test_excel_tables_and_sessions() -> None:
    xl, transport = _xl()
    for _ in range(9):
        transport.enqueue(json_response({'value': []}))
    xl.list_tables('wb')
    xl.list_tables('wb', worksheet='Sheet1')
    xl.add_table('wb', worksheet='Sheet1', address='A1:C3')
    xl.add_table('wb', worksheet='Sheet1', address='A1:C3', has_headers=False)
    xl.add_table_rows('wb', table_name='Table1', values=[['a', 1]])
    xl.add_table_rows('wb', table_name='Table1', values=[['b', 2]], index=0)
    xl.get_table_rows('wb', 'Table1')
    xl.delete_table('wb', 'Table1')
    xl.create_session('wb')
    base = f'{GRAPH}/me/drive/items/wb/workbook'
    requests = transport.requests
    assert requests[0].url == f'{base}/tables'
    assert requests[1].url == f'{base}/worksheets/Sheet1/tables'
    assert requests[2].url == f'{base}/worksheets/Sheet1/tables/add'
    assert requests[2].json_body == {'address': 'A1:C3', 'hasHeaders': True}
    assert requests[3].json_body == {'address': 'A1:C3', 'hasHeaders': False}
    assert requests[4].url == f'{base}/tables/Table1/rows/add'
    assert requests[4].json_body == {'values': [['a', 1]]}
    assert requests[5].json_body == {'values': [['b', 2]], 'index': 0}
    assert requests[6].url == f'{base}/tables/Table1/rows'
    assert (requests[7].method, requests[7].url) == ('DELETE', f'{base}/tables/Table1')
    assert requests[8].url == f'{base}/createSession'
    assert requests[8].json_body == {'persistChanges': True}
    with pytest.raises(ValueError, match='worksheet and address must be non-empty'):
        xl.add_table('wb', worksheet='', address='A1')
    with pytest.raises(ValueError, match='table_name and values must be non-empty'):
        xl.add_table_rows('wb', table_name='', values=[['a']])
    with pytest.raises(ValueError, match='table_name and values must be non-empty'):
        xl.add_table_rows('wb', table_name='T', values=[])
    with pytest.raises(ValueError, match='table_name must be a non-empty string'):
        xl.get_table_rows('wb', '')
    with pytest.raises(ValueError, match='table_name must be a non-empty string'):
        xl.delete_table('wb', '')


def test_excel_session_lifecycle() -> None:
    xl, transport = _xl()
    transport.enqueue(json_response({'id': 'session-1'}))
    transport.enqueue(json_response({}, status=204))
    xl.create_session('wb', persist_changes=False)
    closed = xl.close_session('wb', workbook_session_id='session-1')
    create, close = transport.requests
    assert create.json_body == {'persistChanges': False}
    assert close.url == f'{GRAPH}/me/drive/items/wb/workbook/closeSession'
    assert close.headers['Workbook-Session-Id'] == 'session-1'
    assert closed == {'session_id': 'session-1', 'closed': True, 'status': 204}
    with pytest.raises(ValueError, match='workbook_session_id must be a non-empty string'):
        xl.close_session('wb', workbook_session_id='')
