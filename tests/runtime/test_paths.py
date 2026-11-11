# pyright: strict
"""The shared URL path builder (U06-D2)."""

from __future__ import annotations

import pytest

from maivn_tools.runtime._paths import path_as_segment, path_segments, segment


@pytest.mark.parametrize(
    ('value', 'encoded'),
    [
        ('abc-123_X.y~z', 'abc-123_X.y~z'),
        ('a/b', 'a%2Fb'),
        ('../admin?x=1#f', '..%2Fadmin%3Fx%3D1%23f'),
        (
            'en.usa#holiday@group.v.calendar.google.com',
            'en.usa%23holiday%40group.v.calendar.google.com',
        ),
        ('Q1 Sales!A1', 'Q1%20Sales%21A1'),
        ('100%', '100%25'),
        (42, '42'),
        ('ünïcode', '%C3%BCn%C3%AFcode'),
    ],
)
def test_segment_encodes_everything_but_unreserved_characters(value: object, encoded: str) -> None:
    assert segment(value) == encoded


@pytest.mark.parametrize('value', ['.', '..', ''])
def test_segment_refuses_dot_segments_and_empty_values(value: str) -> None:
    with pytest.raises(ValueError, match='path segment'):
        segment(value)


def test_segment_refuses_booleans() -> None:
    with pytest.raises(ValueError, match='path segment'):
        segment(True)  # noqa: FBT003 - the boolean is the input under test


@pytest.mark.parametrize('value', [None, b'x', 1.5, ['a']])
def test_segment_refuses_values_that_are_not_text_or_integers(value: object) -> None:
    # str(None) would otherwise send a request for the record named "None".
    with pytest.raises(ValueError, match='path segment'):
        segment(value)


@pytest.mark.parametrize(
    ('value', 'encoded'),
    [
        ('docs/readme.md', 'docs/readme.md'),
        ('dir with space/file#1.txt', 'dir%20with%20space/file%231.txt'),
        ('a/b?c', 'a/b%3Fc'),
    ],
)
def test_path_segments_encode_each_segment_and_keep_slashes(value: str, encoded: str) -> None:
    assert path_segments(value) == encoded


@pytest.mark.parametrize('value', ['../etc/passwd', 'a/../b', 'a/./b', 'a//b', '/a', 'a/', ''])
def test_path_segments_refuse_dot_and_empty_segments(value: str) -> None:
    with pytest.raises(ValueError, match='path segment'):
        path_segments(value)


def test_path_as_segment_encodes_the_whole_path_as_one_segment() -> None:
    assert path_as_segment('group/sub group/project') == 'group%2Fsub%20group%2Fproject'


@pytest.mark.parametrize('value', ['..', 'group/../other', 'a//b', ''])
def test_path_as_segment_refuses_dot_and_empty_segments(value: str) -> None:
    with pytest.raises(ValueError, match='path segment'):
        path_as_segment(value)
