"""Characterize cached formula values and chart caches written into an XLSX package."""

# pyright: reportUnknownMemberType=false

from __future__ import annotations

import io
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.worksheet.worksheet import Worksheet

from maivn_tools.connectors.workbooks.cached_results import cache_results

_S = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
_C = '{http://schemas.openxmlformats.org/drawingml/2006/chart}'


def _package(workbook: Workbook) -> bytes:
    stream = io.BytesIO()
    workbook.save(stream)
    return stream.getvalue()


def _member(data: bytes, name: str) -> bytes:
    with ZipFile(io.BytesIO(data)) as archive:
        return archive.read(name)


def _repack(data: bytes, name: str, transform: tuple[bytes, bytes]) -> bytes:
    output = io.BytesIO()
    with ZipFile(io.BytesIO(data)) as source, ZipFile(output, 'w') as destination:
        for entry in source.infolist():
            content = source.read(entry.filename)
            if entry.filename == name:
                assert transform[0] in content
                content = content.replace(*transform)
            destination.writestr(entry, content)
    return output.getvalue()


def _cells(data: bytes, name: str = 'xl/worksheets/sheet1.xml') -> dict[str, ET.Element]:
    root = ET.fromstring(_member(data, name))  # noqa: S314 - generated test XML.
    return {cell.attrib['r']: cell for cell in root.iter(f'{_S}c')}


def _sheet() -> tuple[Workbook, Worksheet]:
    workbook = Workbook()
    sheet = workbook.active
    assert isinstance(sheet, Worksheet)
    sheet.title = 'Data'
    return workbook, sheet


def test_formula_cells_get_typed_cached_values_and_keep_their_formulas() -> None:
    workbook, sheet = _sheet()
    sheet['A1'] = 5
    sheet['B1'] = '=A1*2'
    sheet['B3'] = '=A3'
    sheet['B4'] = '=1/0'
    sheet['A2'] = 'label'
    sheet['B6'] = '=A2'
    sheet['B7'] = '=Missing!A1'
    sheet['A3'] = True
    sheet['B8'] = '=A4'

    data = _package(workbook)
    before = _cells(data)
    cells = _cells(cache_results(data, workbook))

    def cached(address: str) -> tuple[str | None, str | None, str | None]:
        cell = cells[address]
        value = cell.find(f'{_S}v')
        formula = cell.find(f'{_S}f')
        return (
            cell.get('t'),
            None if value is None else value.text,
            None if formula is None else formula.text,
        )

    assert cached('B1') == ('n', '10.0', 'A1*2')
    assert cached('B3') == ('b', '1', 'A3')
    assert cached('B4') == ('e', '#DIV/0!', '1/0')
    assert cached('B6') == ('str', 'label', 'A2')
    assert cached('B7') == ('e', '#REF!', 'Missing!A1')
    assert cached('B8') == ('n', '0', 'A4')
    literals = [address for address, cell in before.items() if cell.find(f'{_S}f') is None]
    assert literals == ['A1', 'A2', 'A3']
    for address in literals:
        assert ET.tostring(cells[address]) == ET.tostring(before[address])


def test_formula_cell_without_a_value_element_gets_one() -> None:
    workbook, sheet = _sheet()
    sheet['A1'] = '=2+3'
    data = _repack(_package(workbook), 'xl/worksheets/sheet1.xml', (b'<v></v>', b''))
    assert _cells(data)['A1'].find(f'{_S}v') is None

    cell = _cells(cache_results(data, workbook))['A1']

    assert cell.get('t') == 'n'
    assert cell.find(f'{_S}v').text == '5.0'  # type: ignore[union-attr]
    assert cell.find(f'{_S}f').text == '2+3'  # type: ignore[union-attr]


def test_formula_cell_missing_from_the_workbook_is_cached_as_zero() -> None:
    workbook, sheet = _sheet()
    sheet['A1'] = '=2+3'
    data = _package(workbook)
    sheet['A1'] = None

    cell = _cells(cache_results(data, workbook))['A1']

    assert cell.get('t') == 'n'
    assert cell.find(f'{_S}v').text == '0'  # type: ignore[union-attr]
    assert cell.find(f'{_S}f').text == '2+3'  # type: ignore[union-attr]


def test_uncalculable_cells_stay_uncached_while_their_neighbours_are_filled() -> None:
    workbook, sheet = _sheet()
    sheet['A1'], sheet['A2'] = '=A2', '=A1'
    sheet['B1'] = '=1+1'

    cells = _cells(cache_results(_package(workbook), workbook))

    assert cells['A1'].get('t') is None
    assert cells['A1'].find(f'{_S}v').text is None  # type: ignore[union-attr]
    assert cells['A2'].get('t') is None
    assert cells['B1'].get('t') == 'n'
    assert cells['B1'].find(f'{_S}v').text == '2.0'  # type: ignore[union-attr]


def _chart_workbook() -> tuple[Workbook, bytes]:
    workbook, sheet = _sheet()
    sheet['A1'], sheet['A2'], sheet['A3'] = 'Month', 'Jan', 'Feb'
    sheet['B1'], sheet['B2'], sheet['B3'] = 'Rev', 10, '=B2*2'
    sheet['B4'], sheet['B6'], sheet['B7'] = '=1/0', 'text', True
    chart = BarChart()
    chart.add_data(Reference(sheet, min_col=2, min_row=1, max_row=7), titles_from_data=True)
    chart.set_categories(Reference(sheet, min_col=1, min_row=2, max_row=3))
    sheet.add_chart(chart, 'D2')
    return workbook, _package(workbook)


def _points(root: ET.Element, container: str, kind: str) -> list[tuple[str, str]]:
    cache = root.find(f'.//{_C}{container}/{_C}{kind}Ref/{_C}{kind}Cache')
    assert cache is not None
    return [
        (point.attrib['idx'], point.findtext(f'{_C}v') or '') for point in cache.iter(f'{_C}pt')
    ]


def test_chart_references_get_typed_caches_that_skip_blanks_errors_and_text() -> None:
    workbook, data = _chart_workbook()

    root = ET.fromstring(  # noqa: S314 - generated test XML.
        _member(cache_results(data, workbook), 'xl/charts/chart1.xml')
    )

    assert _points(root, 'val', 'num') == [('0', '10'), ('1', '20.0')]
    values = root.find(f'.//{_C}val/{_C}numRef/{_C}numCache')
    assert values is not None
    assert values.find(f'{_C}formatCode').text == 'General'  # type: ignore[union-attr]
    assert values.find(f'{_C}ptCount').attrib['val'] == '6'  # type: ignore[union-attr]
    assert _points(root, 'cat', 'str') == [('0', 'Jan'), ('1', 'Feb')]
    categories = root.find(f'.//{_C}cat/{_C}strRef/{_C}strCache')
    assert categories is not None
    assert categories.find(f'{_C}formatCode') is None
    assert categories.find(f'{_C}ptCount').attrib['val'] == '2'  # type: ignore[union-attr]
    assert root.find(f'.//{_C}cat/{_C}numRef') is None
    assert _points(root, 'tx', 'str') == [('0', 'Rev')]
    assert root.find(f'.//{_C}tx/{_C}strRef/{_C}f').text == "'Data'!B1"  # type: ignore[union-attr]


def test_numeric_categories_stay_numeric_and_stale_caches_are_replaced() -> None:
    workbook, sheet = _sheet()
    sheet['A1'], sheet['A2'], sheet['A3'] = 'Year', 2024, 2025
    sheet['B1'], sheet['B2'], sheet['B3'] = 'Rev', 1, 2
    chart = BarChart()
    chart.add_data(Reference(sheet, min_col=2, min_row=1, max_row=3), titles_from_data=True)
    chart.set_categories(Reference(sheet, min_col=1, min_row=2, max_row=3))
    sheet.add_chart(chart, 'D2')
    stale = _repack(
        _package(workbook),
        'xl/charts/chart1.xml',
        (
            b"<f>'Data'!$B$2:$B$3</f>",
            b'<f>\'Data\'!$B$2:$B$3</f><numCache><ptCount val="9"/>'
            b'<pt idx="8"><v>999</v></pt></numCache>',
        ),
    )

    root = ET.fromstring(  # noqa: S314 - generated test XML.
        _member(cache_results(stale, workbook), 'xl/charts/chart1.xml')
    )

    assert _points(root, 'cat', 'num') == [('0', '2024'), ('1', '2025')]
    assert _points(root, 'val', 'num') == [('0', '1'), ('1', '2')]
    reference = root.find(f'.//{_C}val/{_C}numRef')
    assert reference is not None
    assert [child.tag for child in reference] == [f'{_C}f', f'{_C}numCache']
    assert reference.find(f'{_C}numCache/{_C}ptCount').attrib['val'] == '2'  # type: ignore[union-attr]


def test_chart_references_that_cannot_be_calculated_are_left_untouched() -> None:
    workbook, data = _chart_workbook()
    huge = _repack(
        data,
        'xl/charts/chart1.xml',
        (b"<f>'Data'!$B$2:$B$7</f>", b"<f>'Data'!$A$1:$XFD$1048576</f>"),
    )
    empty = _repack(huge, 'xl/charts/chart1.xml', (b"<f>'Data'!$A$2:$A$3</f>", b'<f></f>'))

    root = ET.fromstring(  # noqa: S314 - generated test XML.
        _member(cache_results(empty, workbook), 'xl/charts/chart1.xml')
    )

    assert root.find(f'.//{_C}val/{_C}numRef/{_C}numCache') is None
    assert root.find(f'.//{_C}val/{_C}numRef/{_C}f').text == "'Data'!$A$1:$XFD$1048576"  # type: ignore[union-attr]
    assert root.find(f'.//{_C}cat/{_C}numRef/{_C}numCache') is None
    assert root.find(f'.//{_C}cat/{_C}numRef/{_C}strCache') is None
    assert root.find(f'.//{_C}tx/{_C}strRef/{_C}strCache') is not None


def test_other_package_members_are_copied_byte_for_byte_in_order() -> None:
    workbook, data = _chart_workbook()

    cached = cache_results(data, workbook)

    with ZipFile(io.BytesIO(data)) as before, ZipFile(io.BytesIO(cached)) as after:
        assert after.namelist() == before.namelist()
        for name in before.namelist():
            if name not in {'xl/worksheets/sheet1.xml', 'xl/charts/chart1.xml'}:
                assert after.read(name) == before.read(name)
        assert after.read('xl/charts/chart1.xml') != before.read('xl/charts/chart1.xml')
