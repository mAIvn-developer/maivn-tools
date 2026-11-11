"""Characterize the internal workbook formula grammar accepted by validate_formula."""

from __future__ import annotations

import pytest

from maivn_tools.connectors.workbooks.formulas import validate_formula

_MESSAGE = 'formula is outside the supported internal calculation grammar'


@pytest.mark.parametrize(
    'formula',
    [
        '=1',
        '=A1',
        '=a1',
        '=$A$1+b2',
        '=a$1',
        '=$a1',
        '=A1:B2',
        '=A1:A1',
        '=SUM(A1:B2)',
        '=sum(a1:b2, 3)',
        '=AVERAGE(A1,B2)',
        '=MIN(1,2,3)',
        '=MAX(A1:A3)',
        '=COUNT(A1:A3)',
        '=SUM(A1,SUM(B1,2))',
        '=SUM(A1:B2) + 1',
        '=A1:B2 ',
        '= 1 + 2',
        '=-A1',
        '=+A1',
        '=--1',
        '=1--1',
        '=A1^-1',
        '=2^3',
        '=(1+2)*3',
        '=1/2',
        '=A1%',
        '=1%%',
        '=1.5E3',
        '=1E+5',
        '=.5',
        '=5.',
        "='My Sheet'!A1",
        '=Sheet1!A1:B2',
        '=Sheet.1!A1',
        '=_x!A1',
        "='It''s'!A1",
        "='" + 'x' * 31 + "'!A1",
        "='" + "''" * 31 + "'!A1",
        '=XFD1',
        '=XFD1048576',
        '=A1048576',
        '=' + '(' * 64 + '1' + ')' * 64,
        '=1' + '+1' * 4095,
        '=1' + ' ' * 8190,
    ],
)
def test_supported_grammar_is_accepted(formula: str) -> None:
    assert validate_formula(formula) is None


@pytest.mark.parametrize(
    'formula',
    [
        '',
        '=',
        '1+2',
        ' =1',
        'SUM(A1:A2)',
        '=1' + '+1' * 4096,
        '=1' + ' ' * 8191,
        '=' + '1' * 8191,
        '=' + '(' * 65 + '1' + ')' * 65,
        '=1e999',
        '=1E',
        '=1.2.3',
        '="x"',
        '="open',
        '=TRUE',
        '=#REF!',
        '={1,2}',
        '=Name',
        '=FOO(1)',
        '=IF(1,2,3)',
        '=SUM()',
        '=SUM(1,)',
        '=SUM(,1)',
        '=SUM(1;2)',
        '=SUM(1,2',
        '=SUM((1,2))',
        '=(1,2)',
        '=1,2',
        '=(1',
        '=1)',
        '=1+',
        '=-',
        '=*1',
        '=%1',
        '=1&2',
        '=1=2',
        '=1<2',
        '=A1 A2',
        '=1 2',
        '=A1 : B2',
        '=(1)(2)',
        '=1()',
        '=(1)()',
        '=SUM(1)()',
        '=A1:B2:C3',
        '=A0',
        '=A01',
        '=AAAA1',
        '=A1048577',
        '=XFE1',
        '=ZZZ1',
        '=A1:XFE1',
        '=!A1',
        "=''!A1",
        "='x'A1",
        '=1x!A1',
        '=Sheet 1!A1',
        '=Sheet1!A1:B2:C3',
        "='" + 'x' * 32 + "'!A1",
        "='" + "''" * 32 + "'!A1",
        "='a:b'!A1",
        "='a?b'!A1",
        "='a*b'!A1",
        "='a/b'!A1",
        "='a[b'!A1",
        "='a]b'!A1",
        r"='a\b'!A1",
        '=[1]S!A1',
        "='unterminated",
    ],
)
def test_everything_else_is_refused_with_one_static_message(formula: str) -> None:
    with pytest.raises(ValueError) as failure:
        validate_formula(formula)

    assert str(failure.value) == _MESSAGE


def test_refusal_does_not_echo_the_formula() -> None:
    with pytest.raises(ValueError) as failure:
        validate_formula('=SECRETFUNCTION(A1)')

    assert 'SECRETFUNCTION' not in str(failure.value)
