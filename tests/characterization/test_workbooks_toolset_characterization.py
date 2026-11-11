"""Characterize the stepwise workbook toolset's validation, ordering and readback limits."""

from __future__ import annotations

import base64
import hashlib
from pathlib import Path
from typing import Any, cast

import pytest
from openpyxl import load_workbook

from maivn_tools import CompositionDependencyError, WorkbooksToolSet
from maivn_tools.connectors.workbooks.models import (
    CellValue,
    RangeFormat,
    WorkbookHandle,
    WorkbookPosition,
)
from maivn_tools.connectors.workbooks.toolset import WorkbookRangeOverlapError

_END: WorkbookPosition = {'anchor': 'end'}


def _tools(tmp_path: Path) -> tuple[WorkbooksToolSet, WorkbookHandle]:
    tools = WorkbooksToolSet(tmp_path)
    return tools, tools.create_workbook('book.xlsx')


def _state(tools: WorkbooksToolSet, handle: WorkbookHandle) -> dict[str, Any]:
    return cast('dict[str, Any]', tools.read_workbook(handle))


def _sheet_ids(tools: WorkbooksToolSet, handle: WorkbookHandle) -> list[str]:
    return [sheet['sheet_id'] for sheet in _state(tools, handle)['sheets']]


def _row(value: CellValue = 1) -> Any:
    return {'kind': 'row', 'values': [value]}


def _scalar() -> Any:
    return {'kind': 'scalar', 'value': 'x'}


def _manifest_text(tmp_path: Path, handle: WorkbookHandle) -> str:
    return (tmp_path / '.maivn-workbooks' / f'{handle["workbook_id"]}.json').read_text('utf-8')


def test_sdk_private_workspace_is_false_without_a_vault_private_handle(tmp_path: Path) -> None:
    tools, handle = _tools(tmp_path)

    assert tools.sdk_private_workspace({}) is False
    assert tools.sdk_private_workspace({'workbook': 'book.xlsx'}) is False
    assert tools.sdk_private_workspace({'workbook': None}) is False
    assert tools.sdk_private_workspace({'workbook': dict(handle)}) is False
    assert tools.authorized_generated_file_roots() == (tmp_path.resolve(),)


def test_blank_composition_id_is_refused_without_saving(tmp_path: Path) -> None:
    tools, handle = _tools(tmp_path)

    with pytest.raises(ValueError, match='composition_id must be a non-empty string'):
        tools.compose_artifact(handle, '   ', _scalar())

    assert _state(tools, handle)['compositions'] == []


def test_compose_artifact_replaces_content_in_place_and_reports_reference(tmp_path: Path) -> None:
    tools, handle = _tools(tmp_path)

    first = tools.compose_artifact(handle, 'b', {'kind': 'scalar', 'value': 1})
    tools.compose_artifact(handle, 'a', {'kind': 'scalar', 'value': 2})
    tools.compose_artifact(handle, 'b', {'kind': 'scalar', 'value': 3})

    assert first == {'workbook_id': handle['workbook_id'], 'composition_id': 'b'}
    states = _state(tools, handle)['compositions']
    assert [(item['composition_id'], item['content']['value']) for item in states] == [
        ('a', 2),
        ('b', 3),
    ]


@pytest.mark.parametrize(
    ('sheet_id', 'name'),
    [
        ('', 'Data'),
        ('  ', 'Data'),
        ('data', ''),
        ('data', '   '),
        ('data', 'x' * 32),
        ('data', 'Bad[name'),
        ('data', 'Bad]name'),
        ('data', 'Bad:name'),
        ('data', 'Bad*name'),
        ('data', 'Bad?name'),
        ('data', 'Bad/name'),
        ('data', 'Bad\\name'),
    ],
)
def test_put_sheet_refuses_invalid_ids_and_excel_names(
    tmp_path: Path, sheet_id: str, name: str
) -> None:
    tools, handle = _tools(tmp_path)

    with pytest.raises(ValueError, match='sheet_id and Excel sheet name must be valid'):
        tools.put_sheet(handle, sheet_id, name, _END)

    assert _state(tools, handle)['sheets'] == []


def test_put_sheet_accepts_a_thirty_one_character_name(tmp_path: Path) -> None:
    tools, handle = _tools(tmp_path)

    result = tools.put_sheet(handle, 'long', 'x' * 31, _END)

    assert result == {'workbook': handle, 'sheet_id': 'long', 'created': True}
    assert _state(tools, handle)['sheets'][0]['name'] == 'x' * 31


@pytest.mark.parametrize('percent', [49, 101, -5])
def test_put_sheet_refuses_print_scale_outside_fifty_to_hundred(
    tmp_path: Path, percent: int
) -> None:
    tools, handle = _tools(tmp_path)

    with pytest.raises(ValueError, match='minimum_scale_percent must be between 50 and 100'):
        tools.put_sheet(
            handle,
            'data',
            'Data',
            _END,
            print_settings={'mode': 'fit_width', 'minimum_scale_percent': percent},
        )

    assert _state(tools, handle)['sheets'] == []


@pytest.mark.parametrize('percent', [50, 100])
def test_put_sheet_keeps_print_scale_at_both_inclusive_bounds(tmp_path: Path, percent: int) -> None:
    tools, handle = _tools(tmp_path)

    tools.put_sheet(
        handle,
        'data',
        'Data',
        _END,
        print_settings={'mode': 'fit_width', 'minimum_scale_percent': percent},
    )

    assert _state(tools, handle)['sheets'][0]['print_settings'] == {
        'mode': 'fit_width',
        'minimum_scale_percent': percent,
    }


def test_put_sheet_defaults_to_auto_print_and_no_freeze_panes(tmp_path: Path) -> None:
    tools, handle = _tools(tmp_path)

    tools.put_sheet(handle, 'data', 'Data', _END)

    entry = _state(tools, handle)['sheets'][0]
    assert entry == {
        'sheet_id': 'data',
        'name': 'Data',
        'position': {'anchor': 'end'},
        'freeze_panes': None,
        'ranges': [],
        'print_settings': {'mode': 'auto'},
    }


@pytest.mark.parametrize('freeze', ['A0', 'AAAA1', '1A', 'A', '', 'XFE1', 'A1048577'])
def test_put_sheet_refuses_invalid_freeze_panes(tmp_path: Path, freeze: str) -> None:
    tools, handle = _tools(tmp_path)

    with pytest.raises(ValueError, match=r'worksheet coordinate'):
        tools.put_sheet(handle, 'data', 'Data', _END, freeze_panes=freeze)

    assert _state(tools, handle)['sheets'] == []


def test_put_sheet_refuses_a_name_used_by_another_sheet(tmp_path: Path) -> None:
    tools, handle = _tools(tmp_path)
    tools.put_sheet(handle, 'one', 'Summary', _END)

    with pytest.raises(ValueError, match="duplicate sheet name 'Summary'"):
        tools.put_sheet(handle, 'two', 'Summary', _END)

    assert _sheet_ids(tools, handle) == ['one']


def test_put_sheet_update_keeps_ranges_and_print_settings_and_reports_not_created(
    tmp_path: Path,
) -> None:
    tools, handle = _tools(tmp_path)
    tools.put_sheet(
        handle,
        'one',
        'Summary',
        _END,
        print_settings={'mode': 'actual_size', 'orientation': 'landscape'},
    )
    ref = tools.compose_artifact(handle, 'c', _row())
    tools.put_range(handle, 'r', 'one', 'A1', ref, {})

    result = tools.put_sheet(handle, 'one', 'Totals', _END, freeze_panes='B2')

    assert result['created'] is False
    entry = _state(tools, handle)['sheets'][0]
    assert entry['name'] == 'Totals'
    assert entry['freeze_panes'] == 'B2'
    assert [item['range_id'] for item in entry['ranges']] == ['r']
    assert entry['print_settings'] == {'mode': 'actual_size', 'orientation': 'landscape'}


def test_put_sheet_update_replaces_print_settings_when_supplied(tmp_path: Path) -> None:
    tools, handle = _tools(tmp_path)
    tools.put_sheet(handle, 'one', 'Summary', _END, print_settings={'mode': 'actual_size'})

    tools.put_sheet(handle, 'one', 'Summary', _END, print_settings={'mode': 'fit_width'})

    assert _state(tools, handle)['sheets'][0]['print_settings'] == {'mode': 'fit_width'}


def test_put_sheet_positions_sheets_relative_to_each_other(tmp_path: Path) -> None:
    tools, handle = _tools(tmp_path)
    tools.put_sheet(handle, 'b', 'B', _END)
    tools.put_sheet(handle, 'a', 'A', {'anchor': 'start'})
    tools.put_sheet(handle, 'c', 'C', _END)
    tools.put_sheet(handle, 'before-c', 'BeforeC', {'anchor': 'before', 'sheet_id': 'c'})
    tools.put_sheet(handle, 'after-a', 'AfterA', {'anchor': 'after', 'sheet_id': 'a'})

    assert _sheet_ids(tools, handle) == ['a', 'after-a', 'b', 'before-c', 'c']


def test_put_sheet_move_recomputes_position_after_removing_itself(tmp_path: Path) -> None:
    tools, handle = _tools(tmp_path)
    for sheet_id in ('a', 'b', 'c'):
        tools.put_sheet(handle, sheet_id, sheet_id.upper(), _END)

    tools.put_sheet(handle, 'a', 'A', {'anchor': 'after', 'sheet_id': 'c'})

    assert _sheet_ids(tools, handle) == ['b', 'c', 'a']


@pytest.mark.parametrize('anchor', ['before', 'after'])
def test_put_sheet_relative_position_needs_a_known_anchor_sheet(
    tmp_path: Path, anchor: str
) -> None:
    tools, handle = _tools(tmp_path)
    tools.put_sheet(handle, 'a', 'A', _END)
    missing = cast('WorkbookPosition', {'anchor': anchor})
    unknown = cast('WorkbookPosition', {'anchor': anchor, 'sheet_id': 'ghost'})

    with pytest.raises(ValueError, match=f"position anchor '{anchor}' requires sheet_id"):
        tools.put_sheet(handle, 'b', 'B', missing)
    with pytest.raises(ValueError, match="position references unknown sheet_id 'ghost'"):
        tools.put_sheet(handle, 'b', 'B', unknown)

    assert _sheet_ids(tools, handle) == ['a']


def test_put_range_refuses_blank_range_id_and_unknown_sheet(tmp_path: Path) -> None:
    tools, handle = _tools(tmp_path)
    tools.put_sheet(handle, 'one', 'One', _END)
    ref = tools.compose_artifact(handle, 'c', _row())

    with pytest.raises(ValueError, match='range_id must be a non-empty string'):
        tools.put_range(handle, ' ', 'one', 'A1', ref, {})
    with pytest.raises(ValueError, match="unknown sheet_id 'ghost'"):
        tools.put_range(handle, 'r', 'ghost', 'A1', ref, {})

    assert _state(tools, handle)['sheets'][0]['ranges'] == []


@pytest.mark.parametrize(
    ('start', 'message'),
    [
        ('A0', "invalid worksheet coordinate 'A0'"),
        ('AAAA1', "invalid worksheet coordinate 'AAAA1'"),
        ('A01', "invalid worksheet coordinate 'A01'"),
        ('XFE1', 'worksheet coordinate exceeds XLSX bounds'),
        ('A1048577', 'worksheet coordinate exceeds XLSX bounds'),
    ],
)
def test_put_range_refuses_invalid_start_cells(tmp_path: Path, start: str, message: str) -> None:
    tools, handle = _tools(tmp_path)
    tools.put_sheet(handle, 'one', 'One', _END)
    ref = tools.compose_artifact(handle, 'c', _row())

    with pytest.raises(ValueError, match=message):
        tools.put_range(handle, 'r', 'one', start, ref, {})

    assert _state(tools, handle)['sheets'][0]['ranges'] == []


def test_put_range_accepts_the_last_worksheet_cell_but_refuses_overflow(tmp_path: Path) -> None:
    tools, handle = _tools(tmp_path)
    tools.put_sheet(handle, 'one', 'One', _END)
    single = tools.compose_artifact(handle, 'single', _scalar())
    wide = tools.compose_artifact(handle, 'wide', {'kind': 'row', 'values': [1, 2]})
    tall = tools.compose_artifact(handle, 'tall', {'kind': 'matrix', 'values': [[1], [2]]})

    tools.put_range(handle, 'last', 'one', 'XFD1048576', single, {})
    with pytest.raises(ValueError, match='range exceeds XLSX worksheet bounds'):
        tools.put_range(handle, 'wide', 'one', 'XFD1', wide, {})
    with pytest.raises(ValueError, match='range exceeds XLSX worksheet bounds'):
        tools.put_range(handle, 'tall', 'one', 'A1048576', tall, {})

    placed = _state(tools, handle)['sheets'][0]['ranges']
    assert [(item['range_id'], item['bounds']) for item in placed] == [
        ('last', [1_048_576, 16_384, 1_048_576, 16_384])
    ]


@pytest.mark.parametrize(
    ('format_', 'message'),
    [
        ({'merge': 'B2:A1'}, 'merge must end at or after its starting cell'),
        ({'merge': 'B1:A2'}, 'merge must end at or after its starting cell'),
        ({'merge': 'A2:B1'}, 'merge must end at or after its starting cell'),
        (
            {'chart': {'type': 'bar', 'title': 'T', 'anchor': 'D2', 'source_range': 'A1:A5'}},
            'chart source needs headers, categories and numeric data',
        ),
        (
            {'chart': {'type': 'bar', 'title': 'T', 'anchor': 'D2', 'source_range': 'A1:B1'}},
            'chart source needs headers, categories and numeric data',
        ),
        (
            {'chart': {'type': 'bar', 'title': 'T', 'anchor': 'D2', 'source_range': 'B2:A5'}},
            'chart source needs headers, categories and numeric data',
        ),
    ],
)
def test_put_range_refuses_degenerate_merge_and_chart_source(
    tmp_path: Path, format_: dict[str, object], message: str
) -> None:
    tools, handle = _tools(tmp_path)
    tools.put_sheet(handle, 'one', 'One', _END)
    ref = tools.compose_artifact(handle, 'c', _row())

    with pytest.raises(ValueError, match=message):
        tools.put_range(handle, 'r', 'one', 'A1', ref, cast('RangeFormat', format_))

    assert _state(tools, handle)['sheets'][0]['ranges'] == []


def test_put_range_accepts_single_cell_merge_and_two_by_two_chart_source(tmp_path: Path) -> None:
    tools, handle = _tools(tmp_path)
    tools.put_sheet(handle, 'one', 'One', _END)
    ref = tools.compose_artifact(handle, 'c', {'kind': 'matrix', 'values': [['k', 'v'], ['a', 1]]})

    result = tools.put_range(
        handle,
        'r',
        'one',
        'A1',
        ref,
        {
            'merge': 'A1:A1',
            'chart': {'type': 'line', 'title': 'T', 'anchor': 'D2', 'source_range': 'A1:B2'},
        },
    )

    assert result == {'workbook': handle, 'range_id': 'r', 'created': True}


def test_put_range_overlap_names_the_blocking_range_but_allows_touching_edges(
    tmp_path: Path,
) -> None:
    tools, handle = _tools(tmp_path)
    tools.put_sheet(handle, 'one', 'One', _END)
    block = tools.compose_artifact(handle, 'block', {'kind': 'matrix', 'values': [[1, 2], [3, 4]]})
    tools.put_range(handle, 'first', 'one', 'B2', block, {})

    for start in ('A1', 'B2', 'C3', 'A2', 'C2', 'B1', 'B3'):
        with pytest.raises(WorkbookRangeOverlapError, match="range 'second' would overlap 'first'"):
            tools.put_range(handle, 'second', 'one', start, block, {})
    for start in ('D2', 'B4', 'D4'):
        tools.put_range(handle, f'ok-{start}', 'one', start, block, {})

    ids = [item['range_id'] for item in _state(tools, handle)['sheets'][0]['ranges']]
    assert sorted(ids) == ['first', 'ok-B4', 'ok-D2', 'ok-D4']


def test_put_range_replacing_its_own_id_moves_it_and_keeps_placement_order(
    tmp_path: Path,
) -> None:
    tools, handle = _tools(tmp_path)
    tools.put_sheet(handle, 'one', 'One', _END)
    ref = tools.compose_artifact(handle, 'c', _row())
    tools.put_range(handle, 'z', 'one', 'A1', ref, {})
    tools.put_range(handle, 'm', 'one', 'C1', ref, {})

    moved = tools.put_range(handle, 'z', 'one', 'E1', ref, {'style': 'total'})

    assert moved['created'] is False
    placed = _state(tools, handle)['sheets'][0]['ranges']
    assert [(item['range_id'], item['start_cell']) for item in placed] == [
        ('m', 'C1'),
        ('z', 'E1'),
    ]
    assert placed[1]['format'] == {'style': 'total'}
    assert placed[1]['bounds'] == [1, 5, 1, 5]


def test_put_range_sorts_by_row_then_column_then_id(tmp_path: Path) -> None:
    tools, handle = _tools(tmp_path)
    tools.put_sheet(handle, 'one', 'One', _END)
    ref = tools.compose_artifact(handle, 'c', _row())
    tools.put_range(handle, 'r3', 'one', 'C2', ref, {})
    tools.put_range(handle, 'r2', 'one', 'A2', ref, {})
    tools.put_range(handle, 'r1', 'one', 'B1', ref, {})

    placed = _state(tools, handle)['sheets'][0]['ranges']

    assert [item['range_id'] for item in placed] == ['r1', 'r2', 'r3']


def test_composition_resize_past_the_worksheet_edge_is_refused_without_saving(
    tmp_path: Path,
) -> None:
    tools, handle = _tools(tmp_path)
    tools.put_sheet(handle, 'one', 'One', _END)
    ref = tools.compose_artifact(handle, 'c', _scalar())
    tools.put_range(handle, 'r', 'one', 'XFD1048576', ref, {})
    before = _manifest_text(tmp_path, handle)

    with pytest.raises(ValueError, match='range exceeds XLSX worksheet bounds'):
        tools.compose_artifact(handle, 'c', {'kind': 'row', 'values': [1, 2]})
    with pytest.raises(ValueError, match='range exceeds XLSX worksheet bounds'):
        tools.compose_artifact(handle, 'c', {'kind': 'matrix', 'values': [[1], [2]]})

    assert _manifest_text(tmp_path, handle) == before


def test_composition_resize_up_to_the_worksheet_edge_is_accepted(tmp_path: Path) -> None:
    tools, handle = _tools(tmp_path)
    tools.put_sheet(handle, 'one', 'One', _END)
    wide = tools.compose_artifact(handle, 'wide', _scalar())
    tall = tools.compose_artifact(handle, 'tall', _scalar())
    tools.put_range(handle, 'wide', 'one', 'XFC1', wide, {})
    tools.put_range(handle, 'tall', 'one', 'A1048575', tall, {})

    tools.compose_artifact(handle, 'wide', {'kind': 'row', 'values': [1, 2]})
    tools.compose_artifact(handle, 'tall', {'kind': 'matrix', 'values': [[1], [2]]})

    bounds = {
        item['range_id']: item['bounds'] for item in _state(tools, handle)['sheets'][0]['ranges']
    }
    assert bounds == {
        'wide': [1, 16_383, 1, 16_384],
        'tall': [1_048_575, 1, 1_048_576, 1],
    }


def test_put_range_may_move_onto_cells_it_already_occupies(tmp_path: Path) -> None:
    tools, handle = _tools(tmp_path)
    tools.put_sheet(handle, 'one', 'One', _END)
    block = tools.compose_artifact(handle, 'block', {'kind': 'matrix', 'values': [[1, 2], [3, 4]]})
    tools.put_range(handle, 'r', 'one', 'B2', block, {})

    moved = tools.put_range(handle, 'r', 'one', 'C3', block, {})

    assert moved['created'] is False
    (placed,) = _state(tools, handle)['sheets'][0]['ranges']
    assert (placed['start_cell'], placed['bounds']) == ('C3', [3, 3, 4, 4])


def test_remove_range_deletes_only_the_named_range_and_reports_absence(tmp_path: Path) -> None:
    tools, handle = _tools(tmp_path)
    tools.put_sheet(handle, 'one', 'One', _END)
    tools.put_sheet(handle, 'two', 'Two', _END)
    ref = tools.compose_artifact(handle, 'c', _row())
    tools.put_range(handle, 'keep', 'one', 'A1', ref, {})
    tools.put_range(handle, 'drop', 'two', 'A1', ref, {})
    manifest = tmp_path / '.maivn-workbooks' / f'{handle["workbook_id"]}.json'
    before = manifest.stat().st_mtime_ns

    missing = tools.remove_range(handle, 'ghost')

    assert missing == {'workbook': handle, 'range_id': 'ghost', 'removed': False}
    assert manifest.stat().st_mtime_ns == before
    removed = tools.remove_range(handle, 'drop')
    assert removed == {'workbook': handle, 'range_id': 'drop', 'removed': True}
    sheets = _state(tools, handle)['sheets']
    assert [item['range_id'] for item in sheets[0]['ranges']] == ['keep']
    assert sheets[1]['ranges'] == []
    assert _state(tools, handle)['readback']['unplaced_composition_count'] == 0


def test_read_workbook_reports_output_file_existence(tmp_path: Path) -> None:
    tools, handle = _tools(tmp_path)

    assert _state(tools, handle)['output_file_exists'] is False
    (tmp_path / 'book.xlsx').write_bytes(b'existing')
    assert _state(tools, handle)['output_file_exists'] is True


def test_render_needs_a_sheet_and_then_placed_content(tmp_path: Path) -> None:
    tools, handle = _tools(tmp_path)

    with pytest.raises(ValueError, match='workbook must contain at least one sheet'):
        tools.render_workbook(handle)
    tools.put_sheet(handle, 'one', 'One', _END)
    with pytest.raises(ValueError, match='workbook needs placed content'):
        tools.render_workbook(handle)

    assert not (tmp_path / 'book.xlsx').exists()


def test_render_refuses_existing_output_unless_overwrite_and_embeds_bytes_on_request(
    tmp_path: Path,
) -> None:
    tools, handle = _tools(tmp_path)
    tools.put_sheet(handle, 'one', 'One', _END)
    ref = tools.compose_artifact(handle, 'c', _row(7))
    tools.put_range(handle, 'r', 'one', 'A1', ref, {})
    plain = tools.render_workbook(handle)
    assert plain.content_base64 is None

    with pytest.raises(FileExistsError):
        tools.render_workbook(handle)
    again = tools.render_workbook(handle, overwrite=True, include_bytes=True)

    assert again.sha256 == plain.sha256
    raw = base64.b64decode(cast('str', again.content_base64))
    assert hashlib.sha256(raw).hexdigest() == again.sha256
    assert again.size_bytes == len(raw)
    assert again.filename == 'book.xlsx'
    assert again.custody == 'ordinary'
    assert again.workspace is not None
    assert again.workspace['workbook_id'] == handle['workbook_id']
    assert again.workspace['filename'] == 'book.xlsx'
    assert again.mime_type == 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    assert again.artifact_kind == 'spreadsheet'
    assert load_workbook(again.path)['One']['A1'].value == 7


def test_create_xlsx_refuses_an_existing_file_before_creating_a_workbook(tmp_path: Path) -> None:
    tools = WorkbooksToolSet(tmp_path)
    (tmp_path / 'out.xlsx').write_bytes(b'precious')
    document: Any = {
        'sheets': [
            {
                'sheet_id': 's',
                'name': 'S',
                'ranges': [{'range_id': 'r', 'start_cell': 'A1', 'content': _row()}],
            }
        ]
    }

    with pytest.raises(FileExistsError):
        tools.create_xlsx('out.xlsx', document)

    assert (tmp_path / 'out.xlsx').read_bytes() == b'precious'
    assert list((tmp_path / '.maivn-workbooks').glob('*.json')) == []

    replaced = tools.create_xlsx('out.xlsx', document, overwrite=True, include_bytes=True)

    assert load_workbook(replaced.path)['S']['A1'].value == 1
    assert replaced.content_base64 is not None


def test_create_xlsx_discards_its_workbook_and_reraises_when_a_step_fails(tmp_path: Path) -> None:
    tools = WorkbooksToolSet(tmp_path)
    document: Any = {
        'sheets': [
            {
                'sheet_id': 's',
                'name': 'S',
                'ranges': [
                    {'range_id': 'r', 'start_cell': 'A1', 'content': _row()},
                    {'range_id': 'r', 'start_cell': 'XFE1', 'content': _row()},
                ],
            }
        ]
    }

    with pytest.raises(ValueError, match='worksheet coordinate exceeds XLSX bounds'):
        tools.create_xlsx('out.xlsx', document)

    assert list((tmp_path / '.maivn-workbooks').glob('*.json')) == []
    assert not (tmp_path / 'out.xlsx').exists()


def test_create_xlsx_applies_sheet_options_and_defaults_range_format_to_body(
    tmp_path: Path,
) -> None:
    tools = WorkbooksToolSet(tmp_path)
    document = cast(
        'Any',
        {
            'sheets': [
                {
                    'sheet_id': 'one',
                    'name': 'One',
                    'freeze_panes': 'A2',
                    'print_settings': {'mode': 'actual_size'},
                    'ranges': [
                        {'range_id': 'plain', 'start_cell': 'A1', 'content': _row('a')},
                        {
                            'range_id': 'fmt',
                            'start_cell': 'A3',
                            'content': _row(5),
                            'format': {'style': 'total'},
                        },
                    ],
                },
                {'sheet_id': 'two', 'name': 'Two', 'ranges': []},
            ]
        },
    )

    generated = tools.create_xlsx('shaped.xlsx', document)

    workbook = cast('dict[str, str]', generated.workspace)
    handle = cast(
        'WorkbookHandle', {'workbook_id': workbook['workbook_id'], 'filename': 'shaped.xlsx'}
    )
    sheets = _state(tools, handle)['sheets']
    assert [sheet['sheet_id'] for sheet in sheets] == ['one', 'two']
    assert sheets[0]['freeze_panes'] == 'A2'
    assert sheets[0]['print_settings'] == {'mode': 'actual_size'}
    assert sheets[1]['freeze_panes'] is None
    assert {item['range_id']: item['format'] for item in sheets[0]['ranges']} == {
        'plain': {'style': 'body'},
        'fmt': {'style': 'total'},
    }
    assert [item['composition']['composition_id'] for item in sheets[0]['ranges']] == [
        'one-plain-content',
        'one-fmt-content',
    ]


@pytest.mark.parametrize(
    ('document', 'reference', 'message'),
    [
        ('doc', {'workbook_id': 'x', 'composition_id': 'c'}, "argument 'composition'"),
        ({'workbook_id': 'x'}, 'ref', "argument 'composition'"),
        (
            {'workbook_id': 'x'},
            {'workbook_id': 'y', 'composition_id': 'c'},
            "argument 'composition' requires a reference returned by WORKBOOKS_compose_artifact",
        ),
        (
            {'workbook_id': 'x'},
            {'workbook_id': 'x', 'composition_id': 5},
            "argument 'composition' requires a reference returned by WORKBOOKS_compose_artifact",
        ),
        (
            {'workbook_id': 'x'},
            {'workbook_id': 'x'},
            "argument 'composition' requires a reference returned by WORKBOOKS_compose_artifact",
        ),
    ],
)
def test_composition_reference_validation_requires_a_reference_from_the_same_workbook(
    tmp_path: Path, document: object, reference: object, message: str
) -> None:
    tools = WorkbooksToolSet(tmp_path)

    with pytest.raises(CompositionDependencyError, match=message):
        tools.validate_composition_reference(document, reference, 'composition')


def test_composition_reference_validation_names_unknown_compositions(tmp_path: Path) -> None:
    tools, handle = _tools(tmp_path)
    known = tools.compose_artifact(handle, 'known', _scalar())

    tools.validate_composition_reference(dict(handle), dict(known), 'composition')
    with pytest.raises(CompositionDependencyError) as failure:
        tools.validate_composition_reference(
            dict(handle),
            {'workbook_id': handle['workbook_id'], 'composition_id': 'ghost'},
            'composition',
        )

    assert (
        "argument 'composition' references unknown composition 'ghost'; "
        'call WORKBOOKS_compose_artifact first'
    ) in str(failure.value)


def test_put_range_with_an_unknown_composition_is_a_dependency_error(tmp_path: Path) -> None:
    tools, handle = _tools(tmp_path)
    tools.put_sheet(handle, 'one', 'One', _END)

    with pytest.raises(CompositionDependencyError, match="unknown composition 'ghost'"):
        tools.put_range(
            handle,
            'r',
            'one',
            'A1',
            {'workbook_id': handle['workbook_id'], 'composition_id': 'ghost'},
            {},
        )


def test_readback_bounds_ranges_sheets_and_unplaced_compositions(tmp_path: Path) -> None:
    tools, handle = _tools(tmp_path)
    for index in range(51):
        tools.put_sheet(handle, f's{index:02d}', f'Sheet {index:02d}', _END)
    ref = tools.compose_artifact(handle, 'shared', _row())
    for index in range(101):
        tools.put_range(handle, f'r{index:03d}', 's00', f'A{index + 1}', ref, {})
    for index in range(101):
        tools.compose_artifact(handle, f'loose{index:03d}', {'kind': 'row', 'values': [1, 2, 3]})

    readback = _state(tools, handle)['readback']

    assert readback['sheet_count'] == 51
    assert len(readback['sheets']) == 50
    assert readback['sheets_truncated'] is True
    assert readback['sheets'][0] == {
        'sheet_id': 's00',
        'sheet_name': 'Sheet 00',
        'placed_range_count': 101,
        'covered_cell_count': 101,
        'formula_count': 0,
        'row_count': 101,
        'column_count': 1,
    }
    assert readback['sheets'][1]['row_count'] == 0
    assert readback['sheets'][1]['column_count'] == 0
    assert readback['placed_range_count'] == 101
    assert len(readback['placed_ranges']) == 100
    assert readback['placed_ranges_truncated'] is True
    assert readback['placed_ranges'][99]['range_id'] == 'r099'
    assert readback['unplaced_composition_count'] == 101
    assert len(readback['unplaced_compositions']) == 100
    assert readback['unplaced_compositions_truncated'] is True
    assert readback['unplaced_compositions'][0] == {
        'composition_id': 'loose000',
        'kind': 'row',
        'row_count': 1,
        'column_count': 3,
        'formula_count': 0,
    }


def test_readback_reports_extents_and_exactly_full_lists_without_truncation(
    tmp_path: Path,
) -> None:
    tools, handle = _tools(tmp_path)
    tools.put_sheet(handle, 'one', 'One', _END)
    grid = tools.compose_artifact(
        handle, 'grid', {'kind': 'matrix', 'values': [[1, None, 3], [4, 5, 6]]}
    )
    calc = tools.compose_artifact(
        handle, 'calc', {'kind': 'formulas', 'formulas': [['=1+1', None], [None, '=2*3']]}
    )
    tools.put_range(handle, 'grid', 'one', 'B2', grid, {})
    tools.put_range(handle, 'calc', 'one', 'F5', calc, {})

    readback = _state(tools, handle)['readback']

    assert readback['sheets'] == [
        {
            'sheet_id': 'one',
            'sheet_name': 'One',
            'placed_range_count': 2,
            'covered_cell_count': 10,
            'formula_count': 2,
            'row_count': 5,
            'column_count': 6,
        }
    ]
    assert readback['placed_ranges'][0] == {
        'sheet_id': 'one',
        'sheet_name': 'One',
        'range_id': 'grid',
        'composition_id': 'grid',
        'start_cell': 'B2',
        'end_cell': 'D3',
        'row_count': 2,
        'column_count': 3,
        'covered_cell_count': 6,
        'formula_count': 0,
    }
    assert readback['placed_ranges'][1]['end_cell'] == 'G6'
    assert readback['placed_formula_addresses'] == [
        {'sheet_id': 'one', 'range_id': 'calc', 'address': 'F5'},
        {'sheet_id': 'one', 'range_id': 'calc', 'address': 'G6'},
    ]
    assert readback['placed_formula_count'] == 2
    assert not readback['sheets_truncated']
    assert not readback['placed_ranges_truncated']
    assert not readback['placed_formula_addresses_truncated']
    assert readback['unplaced_composition_count'] == 0
    assert readback['unplaced_compositions'] == []
    assert not readback['unplaced_compositions_truncated']
