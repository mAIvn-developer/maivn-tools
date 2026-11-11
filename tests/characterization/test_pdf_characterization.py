# pyright: strict
"""Characterization of the PDF toolset: validation, positioning, forged manifests, rendering."""

from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path
from typing import Any, cast

import pytest

import maivn_tools
from maivn_tools.connectors.documents.dependencies import CompositionDependencyError
from maivn_tools.connectors.pdf.models import PDFCompositionContent, PDFDocumentHandle
from maivn_tools.connectors.pdf.renderer import render_pdf_bytes

# MARK: - Helpers


def _tools(tmp_path: Path) -> tuple[maivn_tools.PDFToolSet, PDFDocumentHandle]:
    tools = maivn_tools.PDFToolSet(tmp_path)
    return tools, tools.create_document('report.pdf')


def _text(tools: maivn_tools.PDFToolSet, doc: PDFDocumentHandle, name: str = 'body') -> Any:
    return tools.compose_artifact(doc, name, {'kind': 'text', 'text': 'Body'})


def _edit_manifest(root: Path, doc: PDFDocumentHandle, **changes: Any) -> None:
    path = _manifest_dir(root) / f'{doc["document_id"]}.json'
    manifest = json.loads(path.read_text(encoding='utf-8'))
    manifest.update(changes)
    path.write_text(json.dumps(manifest), encoding='utf-8')


def _manifest_dir(root: Path) -> Path:
    candidates = [p for p in root.glob('.maivn-*') if p.is_dir()]
    assert len(candidates) == 1
    return candidates[0]


# MARK: - Identifiers and custody


def test_blank_identifiers_are_refused(tmp_path: Path) -> None:
    tools, doc = _tools(tmp_path)
    reference = _text(tools, doc)
    block = cast('Any', {'type': 'paragraph', 'composition': reference})
    with pytest.raises(ValueError, match='composition_id must be a non-empty string'):
        tools.compose_artifact(doc, ' ', {'kind': 'text', 'text': 'x'})
    with pytest.raises(ValueError, match='composition_id must be a non-empty string'):
        tools.compose_image(doc, ' ', content_base64='AA==', mime_type='image/png', alt_text='a')
    with pytest.raises(ValueError, match='composition_id must be a non-empty string'):
        asyncio.run(tools.compose_artifact_image(doc, ' ', 'artifact-1', 'alt'))
    with pytest.raises(ValueError, match='block_id must be a non-empty string'):
        tools.put_block(doc, ' ', block, {'anchor': 'end'})
    with pytest.raises(ValueError, match='block_id must be a non-empty string'):
        tools.put_blocks(
            doc,
            [{'block_id': ' ', 'block': {'type': 'page_break'}, 'position': {'anchor': 'end'}}],
        )
    assert tools.read_document(doc)['outline'] == []


def test_sdk_private_workspace_requires_a_mapping_handle(tmp_path: Path) -> None:
    tools, doc = _tools(tmp_path)
    assert tools.sdk_private_workspace({}) is False
    assert tools.sdk_private_workspace({'doc': 'x'}) is False
    assert tools.sdk_private_workspace({'doc': doc}) is False


# MARK: - Content validation

_BAD_CONTENT: list[tuple[dict[str, Any], str]] = [
    ({'kind': 'image'}, 'image compositions require an admitted image reference'),
    ({'kind': 'text'}, "text compositions require a 'text' string"),
    ({'kind': 'list', 'items': []}, "list compositions require a non-empty 'items' list"),
    ({'kind': 'table', 'rows': []}, 'table composition rows must be non-empty and rectangular'),
    ({'kind': 'table', 'rows': [[]]}, 'table composition rows must be non-empty and rectangular'),
    (
        {'kind': 'table', 'rows': [['a', 'b'], ['c']]},
        'table composition rows must be non-empty and rectangular',
    ),
]


@pytest.mark.parametrize(('content', 'message'), _BAD_CONTENT)
def test_compose_artifact_rejects_malformed_content(
    tmp_path: Path, content: dict[str, Any], message: str
) -> None:
    tools, doc = _tools(tmp_path)
    with pytest.raises(ValueError, match=message):
        tools.compose_artifact(doc, 'c', cast('PDFCompositionContent', content))
    assert tools.read_document(doc)['compositions'] == []


def test_block_type_must_match_the_composition_kind(tmp_path: Path) -> None:
    tools, doc = _tools(tmp_path)
    reference = tools.compose_artifact(doc, 'items', {'kind': 'list', 'items': ['a']})
    with pytest.raises(ValueError, match="block type 'paragraph' requires a text composition"):
        tools.put_block(
            doc,
            'wrong',
            cast('Any', {'type': 'paragraph', 'composition': reference}),
            {'anchor': 'end'},
        )
    assert tools.read_document(doc)['outline'] == []


def test_reference_validation_rejects_forged_references(tmp_path: Path) -> None:
    tools, doc = _tools(tmp_path)
    other = tools.create_document('other.pdf')
    reference = _text(tools, doc)
    with pytest.raises(CompositionDependencyError, match='valid existing composition reference'):
        tools.validate_composition_reference(doc, 'nope', 'block.composition')
    with pytest.raises(CompositionDependencyError, match='valid existing composition reference'):
        tools.validate_composition_reference(other, reference, 'block.composition')
    with pytest.raises(CompositionDependencyError, match='valid existing composition reference'):
        tools.validate_composition_reference(
            doc, {'document_id': doc['document_id'], 'composition_id': 3}, 'block.composition'
        )
    with pytest.raises(CompositionDependencyError, match="unknown composition 'ghost'"):
        tools.validate_composition_reference(
            doc, {'document_id': doc['document_id'], 'composition_id': 'ghost'}, 'block.composition'
        )


# MARK: - Positioning


def test_positions_revisions_and_removal(tmp_path: Path) -> None:
    tools, doc = _tools(tmp_path)
    block = cast('Any', {'type': 'paragraph', 'composition': _text(tools, doc)})

    def ids() -> list[str]:
        return [e['block_id'] for e in tools.read_document(doc)['outline']]  # type: ignore[misc]

    assert tools.put_block(doc, 'b', block, {'anchor': 'end'})['created'] is True
    tools.put_block(doc, 'a', block, {'anchor': 'start'})
    tools.put_block(doc, 'c', block, {'anchor': 'after', 'block_id': 'b'})
    tools.put_block(doc, 'z', block, {'anchor': 'before', 'block_id': 'b'})
    assert ids() == ['a', 'z', 'b', 'c']
    assert tools.put_block(doc, 'a', block, {'anchor': 'start'})['created'] is False
    assert ids() == ['a', 'z', 'b', 'c']
    assert tools.put_block(doc, 'a', block, {'anchor': 'end'})['created'] is False
    assert ids() == ['z', 'b', 'c', 'a']
    with pytest.raises(ValueError, match="position anchor 'after' requires block_id"):
        tools.put_block(doc, 'n', block, {'anchor': 'after'})
    with pytest.raises(ValueError, match="unknown block_id 'ghost'"):
        tools.put_block(doc, 'n', block, {'anchor': 'before', 'block_id': 'ghost'})
    assert tools.remove_block(doc, 'z') == {'document': doc, 'block_id': 'z', 'removed': True}
    assert tools.remove_block(doc, 'z')['removed'] is False
    assert ids() == ['b', 'c', 'a']


# MARK: - Layout blocks and forged manifests


def test_page_breaks_and_spacers_render_without_a_composition(tmp_path: Path) -> None:
    tools, doc = _tools(tmp_path)
    reference = _text(tools, doc)
    tools.put_block(
        doc, 'p1', cast('Any', {'type': 'paragraph', 'composition': reference}), {'anchor': 'end'}
    )
    tools.put_block(doc, 'brk', {'type': 'page_break'}, {'anchor': 'end'})
    tools.put_block(doc, 'gap', {'type': 'spacer', 'height': 144}, {'anchor': 'end'})
    tools.put_block(doc, 'gap2', {'type': 'spacer'}, {'anchor': 'end'})
    generated = tools.render_document(doc)
    assert Path(generated.path).read_bytes().startswith(b'%PDF')


def test_render_refuses_forged_blocks(tmp_path: Path) -> None:
    tools, doc = _tools(tmp_path)
    reference = _text(tools, doc)
    forged = {
        'spacer height 200': (
            {'type': 'spacer', 'height': 200},
            'spacer height must be between 0 and 144 points',
        ),
        'spacer height -1': (
            {'type': 'spacer', 'height': -1},
            'spacer height must be between 0 and 144 points',
        ),
        'heading level 10': (
            {'type': 'heading', 'level': 10, 'composition': reference},
            'heading blocks require level between 1 and 9',
        ),
        'no composition': (
            {'type': 'paragraph'},
            'argument',
        ),
    }
    for block, message in forged.values():
        _edit_manifest(tmp_path, doc, blocks=[{'block_id': 'x', 'block': block}])
        with pytest.raises((ValueError, CompositionDependencyError), match=message):
            tools.render_document(doc)
    assert not (tmp_path / 'report.pdf').exists()


def test_renderer_refuses_a_block_without_a_composition_reference() -> None:
    manifest: dict[str, object] = {
        'compositions': {},
        'blocks': [{'block_id': 'x', 'block': {'type': 'paragraph'}}],
    }
    with pytest.raises(ValueError, match="block type 'paragraph' is missing its composition"):
        render_pdf_bytes(manifest)


def test_tables_render_after_headings_and_after_plain_paragraphs(tmp_path: Path) -> None:
    tools, doc = _tools(tmp_path)
    label = _text(tools, doc, 'label')
    rows = tools.compose_artifact(
        doc, 'rows', {'kind': 'table', 'rows': [['Gate', 'Result'], ['PDF', 'real file']]}
    )
    for lead in ('heading', 'paragraph'):
        target = tools.create_document(f'{lead}.pdf')
        label_ref = _text(tools, target, 'label')
        rows_ref = tools.compose_artifact(
            target, 'rows', {'kind': 'table', 'rows': [['Gate', 'Result'], ['PDF', 'ok']]}
        )
        first: Any = (
            {'type': 'heading', 'level': 2, 'composition': label_ref}
            if lead == 'heading'
            else {'type': 'paragraph', 'composition': label_ref}
        )
        tools.put_block(target, 'lead', first, {'anchor': 'end'})
        tools.put_block(
            target,
            'table',
            cast('Any', {'type': 'table', 'composition': rows_ref}),
            {'anchor': 'end'},
        )
        assert Path(tools.render_document(target).path).read_bytes().startswith(b'%PDF')
    assert label is not None
    assert rows is not None


# MARK: - One-shot create_pdf


def test_create_pdf_builds_every_block_kind(tmp_path: Path) -> None:
    tools = maivn_tools.PDFToolSet(tmp_path)
    document = cast(
        'Any',
        {
            'blocks': [
                {'block_id': 't', 'type': 'title', 'content': 'Title'},
                {'block_id': 'h', 'type': 'heading', 'level': 2, 'content': 'Head'},
                {'block_id': 'p', 'type': 'paragraph', 'content': 'Body'},
                {'block_id': 'b', 'type': 'bullet_list', 'items': ['x', 'y']},
                {'block_id': 'n', 'type': 'numbered_list', 'items': ['x', 'y']},
                {'block_id': 'tab', 'type': 'table', 'rows': [['A', 'B'], ['1', '2']]},
                {'block_id': 'gap', 'type': 'spacer', 'height': 20},
                {'block_id': 'br', 'type': 'page_break'},
            ]
        },
    )
    result = tools.create_pdf('all.pdf', document)
    assert result.filename == 'all.pdf'
    assert Path(result.path).read_bytes().startswith(b'%PDF')
    with pytest.raises(FileExistsError):
        tools.create_pdf('all.pdf', document)
    assert Path(tools.create_pdf('all.pdf', document, overwrite=True).path).is_file()


def test_create_pdf_discards_its_workspace_when_a_step_fails(tmp_path: Path) -> None:
    tools = maivn_tools.PDFToolSet(tmp_path)
    document = cast('Any', {'blocks': [{'block_id': 'p', 'type': 'paragraph'}]})
    with pytest.raises(ValueError, match='Input should be a valid string'):
        tools.create_pdf('x.pdf', document)
    assert list(_manifest_dir(tmp_path).glob('*.json')) == []
    assert not (tmp_path / 'x.pdf').exists()


@pytest.mark.parametrize('filename', ['../escape.pdf', 'sub/x.pdf', 'x.txt', ''])
def test_output_names_cannot_escape_the_output_directory(tmp_path: Path, filename: str) -> None:
    tools = maivn_tools.PDFToolSet(tmp_path / 'out')
    with pytest.raises(ValueError, match='directly beneath output_dir'):
        tools.create_document(filename)
    with pytest.raises(ValueError, match='directly beneath output_dir'):
        tools.create_pdf(filename, cast('Any', {'blocks': []}))
    assert not (tmp_path / 'escape.pdf').exists()


def test_render_returns_bytes_only_on_request(tmp_path: Path) -> None:
    tools, doc = _tools(tmp_path)
    reference = _text(tools, doc)
    tools.put_block(doc, 'body', {'type': 'paragraph', 'composition': reference}, {'anchor': 'end'})
    without = tools.render_document(doc, overwrite=True)
    with_bytes = tools.render_document(doc, overwrite=True, include_bytes=True)
    assert without.content_base64 is None
    assert with_bytes.content_base64 is not None
    assert base64.b64decode(with_bytes.content_base64) == Path(with_bytes.path).read_bytes()


def test_render_refuses_to_overwrite_an_existing_output_by_default(tmp_path: Path) -> None:
    tools, first = _tools(tmp_path)
    reference = _text(tools, first)
    tools.put_block(
        first, 'body', {'type': 'paragraph', 'composition': reference}, {'anchor': 'end'}
    )
    tools.render_document(first)
    second = tools.create_document('report.pdf')
    again = _text(tools, second)
    tools.put_block(second, 'body', {'type': 'paragraph', 'composition': again}, {'anchor': 'end'})
    with pytest.raises(FileExistsError):
        tools.render_document(second)
    assert tools.render_document(second, overwrite=True).filename == 'report.pdf'
