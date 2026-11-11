# pyright: strict
"""Characterization of the presentations toolset: validation, positioning, layout and colours."""

from __future__ import annotations

import asyncio
import math
from pathlib import Path
from typing import Any, cast

import pytest
from pptx import Presentation

from maivn_tools import PresentationsToolSet
from maivn_tools.connectors.documents.dependencies import CompositionDependencyError
from maivn_tools.connectors.presentations.models import (
    PresentationCompositionContent,
    PresentationHandle,
)

# MARK: - Helpers


def _tools(tmp_path: Path) -> tuple[PresentationsToolSet, PresentationHandle]:
    tools = PresentationsToolSet(tmp_path)
    return tools, tools.create_presentation('deck.pptx')


def _element(reference: Any, **overrides: Any) -> Any:
    element: dict[str, Any] = {
        'type': 'text',
        'composition': reference,
        'x': 1.0,
        'y': 1.0,
        'width': 4.0,
        'height': 1.0,
    }
    element.update(overrides)
    return element


def _deck_with_text(
    tmp_path: Path,
) -> tuple[PresentationsToolSet, PresentationHandle, Any]:
    tools, deck = _tools(tmp_path)
    tools.put_slide(deck, 's1', {'anchor': 'end'})
    reference = tools.compose_artifact(deck, 'body', {'kind': 'text', 'text': 'Hello'})
    return tools, deck, reference


# MARK: - Identifiers and private custody


def test_blank_identifiers_are_refused(tmp_path: Path) -> None:
    tools, deck, reference = _deck_with_text(tmp_path)
    with pytest.raises(ValueError, match='composition_id must be a non-empty string'):
        tools.compose_artifact(deck, ' ', {'kind': 'text', 'text': 'x'})
    with pytest.raises(ValueError, match='composition_id must be a non-empty string'):
        tools.compose_image(deck, ' ', content_base64='AA==', mime_type='image/png', alt_text='a')
    with pytest.raises(ValueError, match='composition_id must be a non-empty string'):
        asyncio.run(tools.compose_artifact_image(deck, ' ', 'artifact-1', 'alt'))
    with pytest.raises(ValueError, match='slide_id must be non-empty'):
        tools.put_slide(deck, ' ', {'anchor': 'end'})
    with pytest.raises(ValueError, match='element_id must be a non-empty string'):
        tools.put_element(deck, 's1', ' ', _element(reference))
    assert tools.read_presentation(deck)['slides'][0]['elements'] == []


def test_slide_layout_must_be_blank(tmp_path: Path) -> None:
    tools, deck = _tools(tmp_path)
    with pytest.raises(ValueError, match="layout must be 'blank'"):
        tools.put_slide(deck, 's1', {'anchor': 'end'}, layout=cast('Any', 'title'))
    assert tools.read_presentation(deck)['slides'] == []


def test_sdk_private_workspace_requires_a_mapping_handle(tmp_path: Path) -> None:
    tools, deck = _tools(tmp_path)
    assert tools.sdk_private_workspace({}) is False
    assert tools.sdk_private_workspace({'presentation': 'x'}) is False
    assert tools.sdk_private_workspace({'presentation': deck}) is False


# MARK: - Composition content validation

_BAD_CONTENT: list[tuple[dict[str, Any], str]] = [
    ({'kind': 'image'}, 'image compositions require an admitted image reference'),
    ({'kind': 'text'}, "text compositions require a 'text' string"),
    ({'kind': 'list', 'items': []}, "list compositions require a non-empty 'items' list"),
    ({'kind': 'table', 'rows': []}, 'table compositions must be non-empty and rectangular'),
    ({'kind': 'table', 'rows': [[]]}, 'table compositions must be non-empty and rectangular'),
    (
        {'kind': 'table', 'rows': [['a', 'b'], ['c']]},
        'table compositions must be non-empty and rectangular',
    ),
    ({'kind': 'chart'}, 'chart compositions require aligned categories and series'),
    (
        {'kind': 'chart', 'categories': ['Q1', 'Q2'], 'series': []},
        'chart compositions require aligned categories and series',
    ),
    (
        {'kind': 'chart', 'categories': ['Q1', 'Q2'], 'series': [{'name': 'A', 'values': [1.0]}]},
        'chart compositions require aligned categories and series',
    ),
]


@pytest.mark.parametrize(('content', 'message'), _BAD_CONTENT)
def test_compose_artifact_rejects_malformed_content(
    tmp_path: Path, content: dict[str, Any], message: str
) -> None:
    tools, deck = _tools(tmp_path)
    with pytest.raises(ValueError, match=message):
        tools.compose_artifact(deck, 'c', cast('PresentationCompositionContent', content))
    assert tools.read_presentation(deck)['compositions'] == []


# MARK: - Element geometry and typography


@pytest.mark.parametrize(
    ('overrides', 'message'),
    [
        ({'x': math.nan}, 'element geometry must be finite'),
        ({'height': math.inf}, 'element geometry must be finite'),
        ({'font_size': 5.9}, 'font_size must be finite and between 6 and 96'),
        ({'font_size': 96.1}, 'font_size must be finite and between 6 and 96'),
        ({'font_size': math.nan}, 'font_size must be finite and between 6 and 96'),
        ({'font_family': '   '}, 'font_family must contain 1 to 100 printable characters'),
        ({'font_family': 'x' * 101}, 'font_family must contain 1 to 100 printable characters'),
        ({'font_family': 'Aptos\x07'}, 'font_family must contain 1 to 100 printable characters'),
        ({'x': -0.1}, 'element geometry cannot be negative'),
        ({'y': -1}, 'element geometry cannot be negative'),
        ({'width': 0}, 'element width and height must be positive'),
        ({'height': 0}, 'element width and height must be positive'),
        ({'x': 10, 'width': 3.4}, 'must remain within the slide canvas'),
        ({'y': 7, 'height': 0.6}, 'must remain within the slide canvas'),
    ],
)
def test_put_element_refuses_bad_geometry_and_typography(
    tmp_path: Path, overrides: dict[str, Any], message: str
) -> None:
    tools, deck, reference = _deck_with_text(tmp_path)
    with pytest.raises(ValueError, match=message):
        tools.put_element(deck, 's1', 'e', _element(reference, **overrides))
    assert tools.read_presentation(deck)['slides'][0]['elements'] == []


def test_put_element_accepts_the_exact_canvas_and_font_limits(tmp_path: Path) -> None:
    tools, deck, reference = _deck_with_text(tmp_path)
    tools.put_element(
        deck,
        's1',
        'edge',
        _element(reference, x=0, y=0, width=13.333, height=7.5, font_size=6, font_family='x' * 100),
    )
    tools.put_element(deck, 's1', 'big', _element(reference, font_size=96))
    stored = cast('list[Any]', tools.read_presentation(deck)['slides'][0]['elements'])
    assert [e['element_id'] for e in stored] == ['edge', 'big']


def test_element_type_must_match_the_composition_kind(tmp_path: Path) -> None:
    tools, deck, reference = _deck_with_text(tmp_path)
    with pytest.raises(ValueError, match="element type 'table' requires table content"):
        tools.put_element(deck, 's1', 'e', _element(reference, type='table'))
    slide = tools.read_presentation(deck)['slides'][0]
    assert slide['elements'] == []


def test_unknown_slide_and_missing_references_are_refused(tmp_path: Path) -> None:
    tools, deck, reference = _deck_with_text(tmp_path)
    with pytest.raises(ValueError, match="unknown slide_id 'ghost'"):
        tools.put_element(deck, 'ghost', 'e', _element(reference))
    with pytest.raises(ValueError, match="unknown slide_id 'ghost'"):
        tools.remove_element(deck, 'ghost', 'e')
    with pytest.raises(CompositionDependencyError, match='requires a reference returned by'):
        tools.put_element(deck, 's1', 'e', cast('Any', {'type': 'text', 'x': 1}))


def test_reference_validation_rejects_forged_references(tmp_path: Path) -> None:
    tools, deck, reference = _deck_with_text(tmp_path)
    other = tools.create_presentation('other.pptx')
    with pytest.raises(CompositionDependencyError, match='requires a reference returned by'):
        tools.validate_composition_reference('nope', reference, 'element.composition')
    with pytest.raises(CompositionDependencyError, match='requires a reference returned by'):
        tools.validate_composition_reference(deck, 'nope', 'element.composition')
    with pytest.raises(CompositionDependencyError, match='requires a reference returned by'):
        tools.validate_composition_reference(other, reference, 'element.composition')
    with pytest.raises(CompositionDependencyError, match='requires a reference returned by'):
        tools.validate_composition_reference(
            deck,
            {'presentation_id': deck['presentation_id'], 'composition_id': 9},
            'element.composition',
        )
    with pytest.raises(CompositionDependencyError, match="unknown composition 'ghost'"):
        tools.validate_composition_reference(
            deck,
            {'presentation_id': deck['presentation_id'], 'composition_id': 'ghost'},
            'element.composition',
        )


# MARK: - Slide and element ordering


def test_slide_positions_and_moves(tmp_path: Path) -> None:
    tools, deck = _tools(tmp_path)
    assert tools.put_slide(deck, 'b', {'anchor': 'end'})['created'] is True
    tools.put_slide(deck, 'a', {'anchor': 'start'})
    tools.put_slide(deck, 'c', {'anchor': 'after', 'item_id': 'b'})
    tools.put_slide(deck, 'z', {'anchor': 'before', 'item_id': 'b'})

    def order() -> list[str]:
        return [cast('str', s['slide_id']) for s in tools.read_presentation(deck)['slides']]

    assert order() == ['a', 'z', 'b', 'c']
    moved = tools.put_slide(deck, 'a', {'anchor': 'end'})
    assert moved['created'] is False
    assert order() == ['z', 'b', 'c', 'a']
    with pytest.raises(ValueError, match="position anchor 'before' requires item_id"):
        tools.put_slide(deck, 'x', {'anchor': 'before'})
    with pytest.raises(ValueError, match="unknown item_id 'ghost'"):
        tools.put_slide(deck, 'x', {'anchor': 'after', 'item_id': 'ghost'})
    assert order() == ['z', 'b', 'c', 'a']


def test_moving_a_slide_keeps_its_elements(tmp_path: Path) -> None:
    tools, deck, reference = _deck_with_text(tmp_path)
    tools.put_element(deck, 's1', 'e', _element(reference))
    tools.put_slide(deck, 's0', {'anchor': 'start'})
    tools.put_slide(deck, 's1', {'anchor': 'start'})
    slides = tools.read_presentation(deck)['slides']
    assert [s['slide_id'] for s in slides] == ['s1', 's0']
    assert [e['element_id'] for e in cast('list[Any]', slides[0]['elements'])] == ['e']


def test_element_positions_updates_and_removal(tmp_path: Path) -> None:
    tools, deck, reference = _deck_with_text(tmp_path)

    def ids() -> list[str]:
        slide = tools.read_presentation(deck)['slides'][0]
        return [e['element_id'] for e in cast('list[Any]', slide['elements'])]

    assert tools.put_element(deck, 's1', 'b', _element(reference))['created'] is True
    tools.put_element(deck, 's1', 'a', _element(reference), {'anchor': 'start'})
    tools.put_element(deck, 's1', 'c', _element(reference), {'anchor': 'after', 'item_id': 'b'})
    tools.put_element(deck, 's1', 'z', _element(reference), {'anchor': 'before', 'item_id': 'b'})
    assert ids() == ['a', 'z', 'b', 'c']

    same_position = tools.put_element(
        deck, 's1', 'a', _element(reference, x=2.0), {'anchor': 'start'}
    )
    assert same_position['created'] is False
    assert ids() == ['a', 'z', 'b', 'c']
    stored = tools.read_presentation(deck)['slides'][0]['elements']
    assert cast('Any', stored)[0]['element']['x'] == 2.0

    moved = tools.put_element(deck, 's1', 'a', _element(reference), {'anchor': 'end'})
    assert moved['created'] is False
    assert ids() == ['z', 'b', 'c', 'a']

    with pytest.raises(ValueError, match="position anchor 'after' requires item_id"):
        tools.put_element(deck, 's1', 'n', _element(reference), {'anchor': 'after'})
    with pytest.raises(ValueError, match="unknown item_id 'ghost'"):
        tools.put_element(
            deck, 's1', 'n', _element(reference), {'anchor': 'before', 'item_id': 'ghost'}
        )
    assert tools.remove_element(deck, 's1', 'z')['removed'] is True
    assert tools.remove_element(deck, 's1', 'z')['removed'] is False
    assert ids() == ['b', 'c', 'a']


# MARK: - Layout inspection


def test_inspect_layout_reports_overlapping_elements(tmp_path: Path) -> None:
    tools, deck, reference = _deck_with_text(tmp_path)
    tools.put_element(deck, 's1', 'first', _element(reference, x=1, y=1, width=4, height=1))
    tools.put_element(deck, 's1', 'second', _element(reference, x=3, y=1.5, width=4, height=1))
    tools.put_element(deck, 's1', 'apart', _element(reference, x=8, y=5, width=2, height=1))
    overlaps = [i for i in tools.inspect_layout(deck) if i['code'] == 'element_overlap']
    assert len(overlaps) == 1
    assert overlaps[0]['slide_id'] == 's1'
    assert overlaps[0]['element_id'] == 'second'
    assert 'first' in overlaps[0]['message']


# MARK: - Rendering


def test_render_refuses_an_empty_presentation(tmp_path: Path) -> None:
    tools, deck = _tools(tmp_path)
    with pytest.raises(ValueError, match='presentation must contain at least one slide'):
        tools.render_presentation(deck)
    assert not (tmp_path / 'deck.pptx').exists()


@pytest.mark.parametrize(
    ('style', 'rgb'),
    [('accent', '0070AD'), ('muted', '64748B'), ('default', '183153')],
)
def test_text_style_selects_the_theme_colour(tmp_path: Path, style: str, rgb: str) -> None:
    tools, deck, reference = _deck_with_text(tmp_path)
    tools.put_element(deck, 's1', 'e', _element(reference, style=style))
    result = tools.render_presentation(deck)
    slide: Any = Presentation(result.path).slides[0]
    colours: set[str] = set()
    for shape in list(slide.shapes):
        if shape.has_text_frame:
            for paragraph in list(shape.text_frame.paragraphs):
                colours.add(str(paragraph.font.color.rgb))
    assert colours == {rgb}


def test_create_pptx_refuses_existing_file_without_overwrite(tmp_path: Path) -> None:
    tools = PresentationsToolSet(tmp_path)
    document = cast(
        'Any',
        {
            'slides': [
                {
                    'slide_id': 's',
                    'elements': [
                        {
                            'element_id': 'e',
                            'type': 'text',
                            'content': {'kind': 'text', 'text': 'Hi'},
                            'x': 1,
                            'y': 1,
                            'width': 4,
                            'height': 1,
                        }
                    ],
                }
            ]
        },
    )
    first = tools.create_pptx('one.pptx', document)
    assert Path(first.path).is_file()
    with pytest.raises(FileExistsError):
        tools.create_pptx('one.pptx', document)
    assert Path(tools.create_pptx('one.pptx', document, overwrite=True).path).is_file()


def test_create_pptx_discards_its_workspace_when_a_step_fails(tmp_path: Path) -> None:
    tools = PresentationsToolSet(tmp_path)
    document = cast(
        'Any',
        {
            'slides': [
                {
                    'slide_id': 's',
                    'elements': [
                        {
                            'element_id': 'e',
                            'type': 'text',
                            'content': {'kind': 'text', 'text': 'Hi'},
                            'x': 12,
                            'y': 1,
                            'width': 4,
                            'height': 1,
                        }
                    ],
                }
            ]
        },
    )
    with pytest.raises(ValueError, match='must remain within the slide canvas'):
        tools.create_pptx('bad.pptx', document)
    assert list(tmp_path.glob('.maivn-*/*.json')) == []
    assert not (tmp_path / 'bad.pptx').exists()
