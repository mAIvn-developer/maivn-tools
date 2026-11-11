"""Characterize the bounded internal calculator that fills workbook result caches."""

from __future__ import annotations

import inspect
import sys

import pytest
from openpyxl import Workbook
from openpyxl.worksheet.worksheet import Worksheet

from maivn_tools.connectors.workbooks.calculation import (
    CalculationUnavailableError,
    CellError,
    ReferenceValues,
    WorkbookCalculator,
)


def _book(title: str = 'Data') -> tuple[Workbook, Worksheet]:
    workbook = Workbook()
    sheet = workbook.active
    assert isinstance(sheet, Worksheet)
    sheet.title = title
    return workbook, sheet


def _calculate(formula: str, **cells: str | float | bool | None) -> object:
    workbook, sheet = _book()
    for address, value in cells.items():
        sheet[address] = value
    sheet['Z1'] = formula
    return WorkbookCalculator(workbook).cell('Data', 'Z1')


def test_literal_cells_are_returned_unchanged() -> None:
    workbook, sheet = _book()
    sheet['A1'], sheet['A2'], sheet['A3'] = 3.5, 'words', True
    calculator = WorkbookCalculator(workbook)

    assert calculator.cell('Data', 'A1') == 3.5
    assert calculator.cell('Data', 'A2') == 'words'
    assert calculator.cell('Data', 'A3') is True
    assert calculator.cell('Data', 'A4') is None


def test_cell_lookup_ignores_case_and_dollar_signs_and_rejects_unknown_sheets() -> None:
    workbook, sheet = _book()
    sheet['B2'] = 9
    calculator = WorkbookCalculator(workbook)

    assert calculator.cell('DATA', '$b$2') == 9
    assert calculator.cell('data', 'B2') == 9
    assert calculator.cell('Missing', 'B2') == CellError('#REF!')


def test_stored_error_values_become_cell_errors_and_propagate_through_arithmetic() -> None:
    workbook, sheet = _book()
    sheet['A1'] = '#N/A'
    sheet['A2'] = '=A1+1'
    sheet['A3'] = '=SUM(A1:A2)'
    sheet['A4'] = '=COUNT(A1:A3,5)'
    calculator = WorkbookCalculator(workbook)

    assert calculator.cell('Data', 'A1') == CellError('#N/A')
    assert calculator.cell('Data', 'A2') == CellError('#N/A')
    assert calculator.cell('Data', 'A3') == CellError('#N/A')
    assert calculator.cell('Data', 'A4') == 1


@pytest.mark.parametrize('text', ['inf', '-inf', 'nan', '1e999'])
def test_non_finite_text_is_not_a_number(text: str) -> None:
    assert _calculate('=A1+1', A1=text) == CellError('#VALUE!')


def test_numeric_text_is_coerced_in_arithmetic_but_ignored_by_aggregates() -> None:
    assert _calculate('=A1*2', A1='21') == 42
    assert _calculate('=SUM(A1:A2)', A1='21', A2=1) == 1


def test_arithmetic_overflow_is_a_num_error_not_an_exception() -> None:
    assert _calculate('=1E308*10') == CellError('#NUM!')
    assert _calculate('=10^400') == CellError('#NUM!')
    assert _calculate('=0^-1') == CellError('#NUM!')
    assert _calculate('=(-8)^(1/3)') == CellError('#NUM!')
    assert _calculate('=1E308+1E308') == CellError('#NUM!')


@pytest.mark.parametrize(
    ('formula', 'expected'),
    [
        ('=2-3-4', -5),
        ('=8/4/2', 1),
        ('=2*3+4', 10),
        ('=2+3*4', 14),
        ('=2*3^2', 18),
        ('=2*50%', 1),
        ('=200*50%+1', 101),
        ('=-A1+10', 6),
        ('=+A1', 4),
        ('=--A1', 4),
        ('=A1-(-A1)', 8),
        ('=COUNT(1,2,3)', 3),
        ('=AVERAGE(2,4)', 3),
        ('=MIN(5,A1)', 4),
        ('=MAX(A1:A2,100)', 100),
        ('=SUM(B2:A1)', 10),
        ('=SUM(A1:A1)', 4),
        ('=A1:A1+1', 5),
        ('=MIN(C1:C2)', 0),
        ('=MAX(C1:C2)', 0),
        ('=SUM(C1:C2)', 0),
        ('=COUNT(C1:C2)', 0),
        ('=SUM(A1:B2)', 10),
        ('=C1+5', 5),
        ('=C1*5', 0),
        ('=2^50%', 2**0.5),
        ('=SUM(D1:D3)', 3),
        ('=COUNT(D1:D3)', 2),
        ('=AVERAGE(D1:D3)', 1.5),
        ('=MAX(D1:D3)', 2),
    ],
)
def test_operator_precedence_and_aggregate_arguments(formula: str, expected: float) -> None:
    result = _calculate(formula, A1=4, A2=6, D1=1, D2=2, D3=True)

    assert result == pytest.approx(expected)


def test_multi_cell_reference_in_scalar_position_is_left_to_the_client_engine() -> None:
    with pytest.raises(CalculationUnavailableError):
        _calculate('=A1:A2+1', A1=1, A2=2)
    with pytest.raises(CalculationUnavailableError):
        _calculate('=A1:A2%', A1=1, A2=2)


def test_quoted_sheet_names_with_apostrophes_and_other_sheets_resolve() -> None:
    workbook, sheet = _book()
    workbook.create_sheet("It's here")['A1'] = 7
    sheet['A1'] = "='It''s here'!A1*2"
    sheet['A2'] = "=SUM('It''s here'!A1:A2)"
    calculator = WorkbookCalculator(workbook)

    assert calculator.cell('Data', 'A1') == 14
    assert calculator.cell('Data', 'A2') == 7
    assert calculator.reference("'It''s here'!A1:A2", '').values == (7, None)
    assert calculator.reference('Nowhere!A1', 'Data') == ReferenceValues((CellError('#REF!'),))


def test_reference_without_a_sheet_uses_the_current_sheet_and_reads_row_major() -> None:
    workbook, sheet = _book()
    sheet['A1'], sheet['B1'], sheet['A2'], sheet['B2'] = 1, 2, 3, 4
    calculator = WorkbookCalculator(workbook)

    assert calculator.reference('$A$1:$B$2', 'Data').values == (1, 2, 3, 4)
    assert calculator.reference('b2:a1', 'Data').values == (1, 2, 3, 4)


def test_results_are_memoized_per_cell() -> None:
    workbook, sheet = _book()
    sheet['A1'] = '=1+1'
    calculator = WorkbookCalculator(workbook)

    first = calculator.cell('Data', 'A1')
    sheet['A1'] = 99
    assert calculator.cell('Data', 'a1') == first == 2


def test_calculation_budget_bounds_formula_cells_and_reference_rectangles() -> None:
    workbook, sheet = _book()
    for row in range(1, 5):
        sheet.cell(row, 1, row)
    sheet['B1'] = '=SUM(A1:A4)'

    enough = WorkbookCalculator(workbook)
    enough.remaining = 5
    assert enough.cell('Data', 'B1') == 10

    tight = WorkbookCalculator(workbook)
    tight.remaining = 4
    with pytest.raises(CalculationUnavailableError):
        tight.cell('Data', 'B1')

    exhausted = WorkbookCalculator(workbook)
    exhausted.remaining = 0
    with pytest.raises(CalculationUnavailableError):
        exhausted.cell('Data', 'A1')


def test_long_dependency_chains_resolve_but_runaway_depth_is_deferred() -> None:
    workbook, sheet = _book()
    for row in range(1, 30):
        sheet.cell(row, 1, f'=A{row + 1}+1')
    sheet['A30'] = 0
    assert WorkbookCalculator(workbook).cell('Data', 'A1') == 29

    deep_book, deep = _book()
    for row in range(1, 400):
        deep.cell(row, 1, f'=A{row + 1}+1')
    with pytest.raises(CalculationUnavailableError):
        WorkbookCalculator(deep_book).cell('Data', 'A1')


def test_dependency_depth_is_bounded_at_128_active_cells() -> None:
    def chain(length: int) -> Workbook:
        workbook, sheet = _book()
        for row in range(1, length + 1):
            sheet.cell(row, 1, f'=A{row + 1}+1')
        sheet.cell(length + 1, 1, 0)
        return workbook

    assert WorkbookCalculator(chain(127)).cell('Data', 'A1') == 127
    with pytest.raises(CalculationUnavailableError):
        WorkbookCalculator(chain(128)).cell('Data', 'A1')


def test_formulas_over_512_tokens_are_left_to_the_client_engine() -> None:
    at_limit = '=-1' + '+1' * 255
    over_limit = '=1' + '+1' * 256

    assert _calculate(at_limit) == pytest.approx(254)
    with pytest.raises(CalculationUnavailableError):
        _calculate(over_limit)


def test_deep_python_recursion_defers_instead_of_raising_recursion_error() -> None:
    workbook, sheet = _book()
    sheet['A1'] = '=' + '-' * 300 + '1'
    calculator = WorkbookCalculator(workbook)
    depth = 0
    frame = inspect.currentframe()
    while frame is not None:
        depth += 1
        frame = frame.f_back
    previous = sys.getrecursionlimit()
    sys.setrecursionlimit(depth + 120)
    try:
        with pytest.raises(CalculationUnavailableError):
            calculator.cell('Data', 'A1')
    finally:
        sys.setrecursionlimit(previous)


def test_a_failed_calculation_leaves_the_cell_retryable() -> None:
    workbook, sheet = _book()
    sheet['A1'], sheet['A2'] = '=A2', '=A1'
    calculator = WorkbookCalculator(workbook)

    for _ in range(2):
        with pytest.raises(CalculationUnavailableError):
            calculator.cell('Data', 'A1')
    assert calculator.active == set()
    assert calculator.results == {}
