# pyright: strict
"""Characterization of the documents toolset: validation, forged state, atomic replace, escapes."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any, cast

import pytest

import maivn_tools
from maivn_tools.connectors.artifacts import _atomic as atomic_module
from maivn_tools.connectors.documents import toolset as documents_module
from maivn_tools.connectors.documents.dependencies import (
    CompositionDependencyError,
    requires_composition,
)
from maivn_tools.connectors.documents.models import CompositionContent, DocumentHandle
from maivn_tools.connectors.documents.renderer import render_docx_bytes

# MARK: - Helpers

_MODULE_PRIVATES: Mapping[str, Any] = vars(
    documents_module
)  # module-private retry helper under test


def _manifest_path(root: Path, doc: DocumentHandle) -> Path:
    return root / '.maivn-documents' / f'{doc["document_id"]}.json'


def _edit_manifest(root: Path, doc: DocumentHandle, **changes: Any) -> None:
    path = _manifest_path(root, doc)
    manifest = json.loads(path.read_text(encoding='utf-8'))
    manifest.update(changes)
    path.write_text(json.dumps(manifest), encoding='utf-8')


def _text(documents: maivn_tools.DocumentsToolSet, doc: DocumentHandle, name: str = 'body') -> Any:
    return documents.compose_artifact(doc, name, {'kind': 'text', 'text': 'Body'})


class _FlakyPath:
    """Stands in for a Path whose replace() fails with PermissionError a few times."""

    def __init__(self, failures: int) -> None:
        self.failures = failures
        self.calls = 0

    def replace(self, target: object) -> None:
        self.calls += 1
        if self.calls <= self.failures:
            message = 'held open'
            raise PermissionError(message)

    def read_text(self, encoding: str) -> str:
        self.calls += 1
        if self.calls <= self.failures:
            message = 'held open'
            raise PermissionError(message)
        return f'read as {encoding}'


# MARK: - Atomic replace


def test_replace_retries_permission_errors_with_doubling_delay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr(atomic_module.time, 'sleep', sleeps.append)
    flaky = _FlakyPath(failures=2)
    atomic_module.replace_with_retry(cast('Path', flaky), Path('unused'))
    initial = atomic_module.ATOMIC_REPLACE_INITIAL_DELAY_SECONDS
    assert flaky.calls == 3
    assert sleeps == [initial, initial * 2]


def test_replace_gives_up_after_the_last_attempt(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr(atomic_module.time, 'sleep', sleeps.append)
    attempts = atomic_module.ATOMIC_REPLACE_ATTEMPTS
    flaky = _FlakyPath(failures=attempts)
    with pytest.raises(PermissionError, match='held open'):
        atomic_module.replace_with_retry(cast('Path', flaky), Path('unused'))
    assert flaky.calls == attempts
    assert len(sleeps) == attempts - 1


def test_read_retries_permission_errors_with_doubling_delay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr(atomic_module.time, 'sleep', sleeps.append)
    flaky = _FlakyPath(failures=2)
    assert atomic_module.read_text_with_retry(cast('Path', flaky)) == 'read as utf-8'
    initial = atomic_module.ATOMIC_REPLACE_INITIAL_DELAY_SECONDS
    assert flaky.calls == 3
    assert sleeps == [initial, initial * 2]


def test_read_gives_up_after_the_last_attempt(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr(atomic_module.time, 'sleep', sleeps.append)
    attempts = atomic_module.ATOMIC_REPLACE_ATTEMPTS
    flaky = _FlakyPath(failures=attempts)
    with pytest.raises(PermissionError, match='held open'):
        atomic_module.read_text_with_retry(cast('Path', flaky))
    assert flaky.calls == attempts
    assert len(sleeps) == attempts - 1


# MARK: - Output path confinement


@pytest.mark.parametrize(
    'filename',
    ['../escape.docx', 'sub/dir.docx', 'notes.txt', '', '..', 'a.docx.exe'],
)
def test_create_document_refuses_names_outside_the_output_directory(
    tmp_path: Path, filename: str
) -> None:
    documents = maivn_tools.DocumentsToolSet(tmp_path / 'out')
    with pytest.raises(ValueError, match='directly beneath output_dir'):
        documents.create_document(filename)
    assert list((tmp_path / 'out' / '.maivn-documents').iterdir()) == []
    assert not (tmp_path / 'escape.docx').exists()


def test_create_document_refuses_absolute_paths(tmp_path: Path) -> None:
    documents = maivn_tools.DocumentsToolSet(tmp_path / 'out')
    with pytest.raises(ValueError, match='directly beneath output_dir'):
        documents.create_document(str(tmp_path / 'elsewhere.docx'))


def test_create_document_refuses_a_symlink_that_points_outside(tmp_path: Path) -> None:
    out = tmp_path / 'out'
    documents = maivn_tools.DocumentsToolSet(out)
    outside = tmp_path / 'outside.docx'
    outside.write_bytes(b'precious')
    try:
        (out / 'link.docx').symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip('symlinks are not available here')
    with pytest.raises(ValueError, match='directly beneath output_dir'):
        documents.create_document('link.docx')
    assert outside.read_bytes() == b'precious'


def test_workspace_directories_are_created_under_the_resolved_output_dir(tmp_path: Path) -> None:
    root = tmp_path / 'nested' / 'out'
    documents = maivn_tools.DocumentsToolSet(root)
    doc = documents.create_document('a.docx')
    assert (root / '.maivn-documents').is_dir()
    assert _manifest_path(root.resolve(), doc).is_file()
    assert doc['filename'] == 'a.docx'


# MARK: - Handles and manifests


def test_unknown_and_mismatched_handles_are_rejected(tmp_path: Path) -> None:
    documents = maivn_tools.DocumentsToolSet(tmp_path)
    unknown = cast('DocumentHandle', {'document_id': 'a' * 32, 'filename': 'x.docx'})
    with pytest.raises(ValueError, match='unknown document handle'):
        documents.read_document(unknown)

    doc = documents.create_document('real.docx')
    wrong_name = cast('DocumentHandle', {**doc, 'filename': 'other.docx'})
    with pytest.raises(ValueError, match='does not match its persisted workspace'):
        documents.read_document(wrong_name)

    _edit_manifest(tmp_path, doc, document_id='b' * 32)
    with pytest.raises(ValueError, match='does not match its persisted workspace'):
        documents.read_document(doc)

    _edit_manifest(tmp_path, doc, document_id=doc['document_id'], version=2)
    with pytest.raises(ValueError, match='unsupported manifest version'):
        documents.read_document(doc)


def test_handle_ids_must_be_exactly_32_hex_characters(tmp_path: Path) -> None:
    documents = maivn_tools.DocumentsToolSet(tmp_path)
    forged_id = 'a' * 32 + '/../planted'
    (tmp_path / '.maivn-documents' / ('a' * 32)).mkdir()
    (tmp_path / '.maivn-documents' / 'planted.json').write_text(
        json.dumps(
            {
                'version': 1,
                'document_id': forged_id,
                'filename': 'x.docx',
                'compositions': {},
                'blocks': [],
            }
        ),
        encoding='utf-8',
    )
    forged = cast('DocumentHandle', {'document_id': forged_id, 'filename': 'x.docx'})
    with pytest.raises(ValueError, match='invalid document handle'):
        documents.read_document(forged)


def test_sdk_private_workspace_requires_a_mapping_handle(tmp_path: Path) -> None:
    documents = maivn_tools.DocumentsToolSet(tmp_path)
    doc = documents.create_document('real.docx')
    assert documents.sdk_private_workspace({}) is False
    assert documents.sdk_private_workspace({'doc': 'not-a-mapping'}) is False
    assert documents.sdk_private_workspace({'doc': doc}) is False


# MARK: - Blank identifiers


def test_blank_identifiers_are_refused_before_any_write(tmp_path: Path) -> None:
    documents = maivn_tools.DocumentsToolSet(tmp_path)
    doc = documents.create_document('real.docx')
    reference = _text(documents, doc)
    before = _manifest_path(tmp_path, doc).read_text(encoding='utf-8')

    with pytest.raises(ValueError, match='composition_id must be a non-empty string'):
        documents.compose_artifact(doc, '  ', {'kind': 'text', 'text': 'x'})
    with pytest.raises(ValueError, match='composition_id must be a non-empty string'):
        documents.compose_image(
            doc, ' ', content_base64='AA==', mime_type='image/png', alt_text='a'
        )
    with pytest.raises(ValueError, match='composition_id must be a non-empty string'):
        asyncio.run(documents.compose_artifact_image(doc, ' ', 'artifact-1', 'alt'))
    with pytest.raises(ValueError, match='block_id must be a non-empty string'):
        documents.put_block(
            doc, '', {'type': 'paragraph', 'composition': reference}, {'anchor': 'end'}
        )
    with pytest.raises(ValueError, match='block_id must be a non-empty string'):
        documents.put_blocks(
            doc, [{'block_id': '', 'block': {'type': 'page_break'}, 'position': {'anchor': 'end'}}]
        )
    with pytest.raises(ValueError, match='block_id must be a non-empty string'):
        documents.remove_block(doc, '')
    assert _manifest_path(tmp_path, doc).read_text(encoding='utf-8') == before


# MARK: - Positions


def test_position_anchors_need_a_known_block(tmp_path: Path) -> None:
    documents = maivn_tools.DocumentsToolSet(tmp_path)
    doc = documents.create_document('real.docx')
    reference = _text(documents, doc)
    block = cast('Any', {'type': 'paragraph', 'composition': reference})
    documents.put_block(doc, 'first', block, {'anchor': 'end'})
    documents.put_block(doc, 'zero', block, {'anchor': 'start'})
    documents.put_block(doc, 'after-first', block, {'anchor': 'after', 'block_id': 'first'})
    documents.put_block(doc, 'before-first', block, {'anchor': 'before', 'block_id': 'first'})

    order = [entry['block_id'] for entry in documents.read_document(doc)['outline']]
    assert order == ['zero', 'before-first', 'first', 'after-first']

    with pytest.raises(ValueError, match="position anchor 'before' requires block_id"):
        documents.put_block(doc, 'x', block, {'anchor': 'before'})
    with pytest.raises(ValueError, match="unknown block_id 'ghost'"):
        documents.put_block(doc, 'x', block, {'anchor': 'after', 'block_id': 'ghost'})


def test_put_block_revises_in_place_and_remove_is_idempotent(tmp_path: Path) -> None:
    documents = maivn_tools.DocumentsToolSet(tmp_path)
    doc = documents.create_document('real.docx')
    reference = _text(documents, doc)
    block = cast('Any', {'type': 'paragraph', 'composition': reference})
    assert documents.put_block(doc, 'one', block, {'anchor': 'end'})['created'] is True
    assert documents.put_block(doc, 'one', block, {'anchor': 'end'})['created'] is False
    assert documents.remove_block(doc, 'one')['removed'] is True
    assert documents.remove_block(doc, 'one')['removed'] is False


# MARK: - Composition validation


_BAD_CONTENT: list[tuple[dict[str, Any], str]] = [
    ({'kind': 'image'}, 'image compositions require an admitted image reference'),
    ({'kind': 'text'}, "text compositions require a 'text' string"),
    ({'kind': 'list', 'items': []}, "list compositions require a non-empty 'items' list"),
    ({'kind': 'list'}, "list compositions require a non-empty 'items' list"),
    ({'kind': 'table', 'rows': []}, "table compositions require non-empty 'rows'"),
    ({'kind': 'table', 'rows': [[]]}, "table compositions require non-empty 'rows'"),
    ({'kind': 'table'}, "table compositions require non-empty 'rows'"),
    (
        {'kind': 'table', 'rows': [['a', 'b'], ['c']]},
        'rows must all have the same number of columns',
    ),
]


@pytest.mark.parametrize(('content', 'message'), _BAD_CONTENT)
def test_compose_artifact_rejects_malformed_content(
    tmp_path: Path, content: dict[str, Any], message: str
) -> None:
    documents = maivn_tools.DocumentsToolSet(tmp_path)
    doc = documents.create_document('real.docx')
    with pytest.raises(ValueError, match=message):
        documents.compose_artifact(doc, 'c', cast('CompositionContent', content))
    assert documents.read_document(doc)['compositions'] == []


def test_block_type_must_match_the_composition_kind(tmp_path: Path) -> None:
    documents = maivn_tools.DocumentsToolSet(tmp_path)
    doc = documents.create_document('real.docx')
    reference = documents.compose_artifact(doc, 'items', {'kind': 'list', 'items': ['a']})
    with pytest.raises(ValueError, match="block type 'paragraph' requires a text composition"):
        documents.put_block(
            doc,
            'wrong',
            cast('Any', {'type': 'paragraph', 'composition': reference}),
            {'anchor': 'end'},
        )
    assert documents.read_document(doc)['outline'] == []


def test_put_blocks_is_all_or_nothing(tmp_path: Path) -> None:
    documents = maivn_tools.DocumentsToolSet(tmp_path)
    doc = documents.create_document('real.docx')
    reference = _text(documents, doc)
    good = {
        'block_id': 'good',
        'block': {'type': 'paragraph', 'composition': reference},
        'position': {'anchor': 'end'},
    }
    bad = {
        'block_id': 'bad',
        'block': {'type': 'page_break'},
        'position': {'anchor': 'after', 'block_id': 'ghost'},
    }
    with pytest.raises(ValueError, match="unknown block_id 'ghost'"):
        documents.put_blocks(doc, cast('Any', [good, bad]))
    assert documents.read_document(doc)['outline'] == []


def test_reference_validation_rejects_forged_references(tmp_path: Path) -> None:
    documents = maivn_tools.DocumentsToolSet(tmp_path)
    doc = documents.create_document('real.docx')
    other = documents.create_document('other.docx')
    reference = _text(documents, doc)
    paragraph = cast('Any', {'type': 'paragraph', 'composition': reference})

    with pytest.raises(CompositionDependencyError, match='valid document handle'):
        documents.validate_composition_reference('nope', reference, 'block.composition')
    with pytest.raises(CompositionDependencyError, match='valid existing composition reference'):
        documents.validate_composition_reference(doc, 'nope', 'block.composition')
    with pytest.raises(CompositionDependencyError, match='valid existing composition reference'):
        documents.validate_composition_reference(other, reference, 'block.composition')
    with pytest.raises(CompositionDependencyError, match='valid existing composition reference'):
        documents.validate_composition_reference(
            doc, {'document_id': doc['document_id'], 'composition_id': 7}, 'block.composition'
        )
    with pytest.raises(CompositionDependencyError, match="unknown composition 'ghost'"):
        documents.validate_composition_reference(
            doc, {'document_id': doc['document_id'], 'composition_id': 'ghost'}, 'block.composition'
        )
    with pytest.raises(CompositionDependencyError, match='requires a reference returned by'):
        documents.put_block(doc, 'x', cast('Any', {'type': 'paragraph'}), {'anchor': 'end'})
    with pytest.raises(CompositionDependencyError, match='requires a reference returned by'):
        documents.put_block(doc, 'x', cast('Any', 'not-a-block'), {'anchor': 'end'})
    documents.put_block(doc, 'ok', paragraph, {'anchor': 'end'})


def test_page_breaks_need_no_composition(tmp_path: Path) -> None:
    documents = maivn_tools.DocumentsToolSet(tmp_path)
    doc = documents.create_document('real.docx')
    documents.put_block(doc, 'brk', {'type': 'page_break'}, {'anchor': 'end'})
    result = documents.put_blocks(
        doc,
        [{'block_id': 'brk2', 'block': {'type': 'page_break'}, 'position': {'anchor': 'end'}}],
    )
    assert result['blocks'] == [{'block_id': 'brk2', 'created': True}]
    assert Path(documents.render_document(doc).path).is_file()


def test_put_blocks_rejects_missing_references_and_empty_batches(tmp_path: Path) -> None:
    documents = maivn_tools.DocumentsToolSet(tmp_path)
    doc = documents.create_document('real.docx')
    with pytest.raises(ValueError, match='placements must be a non-empty list'):
        documents.put_blocks(doc, [])
    with pytest.raises(CompositionDependencyError, match=r'placements\[0\].block.composition'):
        documents.put_blocks(
            doc,
            [{'block_id': 'a', 'block': {'type': 'paragraph'}, 'position': {'anchor': 'end'}}],  # pyright: ignore[reportArgumentType]
        )


def test_requires_composition_must_wrap_a_toolified_function() -> None:
    def plain(self: object, doc: object, block: object) -> None:
        return None

    with pytest.raises(TypeError, match='applied outside @toolify'):
        requires_composition('block')(plain)


# MARK: - Forged manifests at render time


def test_render_refuses_forged_blocks(tmp_path: Path) -> None:
    documents = maivn_tools.DocumentsToolSet(tmp_path)
    doc = documents.create_document('real.docx')
    reference = _text(documents, doc)

    _edit_manifest(
        tmp_path,
        doc,
        blocks=[
            {'block_id': 'h', 'block': {'type': 'heading', 'level': 12, 'composition': reference}}
        ],
    )
    with pytest.raises(ValueError, match='heading blocks require level between 1 and 9'):
        documents.render_document(doc)

    _edit_manifest(
        tmp_path,
        doc,
        blocks=[
            {'block_id': 'h', 'block': {'type': 'heading', 'level': 'x', 'composition': reference}}
        ],
    )
    with pytest.raises(ValueError, match='heading blocks require level between 1 and 9'):
        documents.render_document(doc)

    _edit_manifest(tmp_path, doc, blocks=[{'block_id': 'p', 'block': {'type': 'paragraph'}}])
    with pytest.raises(CompositionDependencyError, match=r'block\.composition'):
        documents.render_document(doc)
    assert not (tmp_path / 'real.docx').exists()


def test_renderer_refuses_a_block_without_a_composition_reference(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="block type 'paragraph' is missing its composition"):
        render_docx_bytes(
            {'compositions': {}, 'blocks': [{'block_id': 'p', 'block': {'type': 'paragraph'}}]}
        )


# MARK: - One-shot create_docx


def test_create_docx_builds_every_block_kind_including_tables(tmp_path: Path) -> None:
    documents = maivn_tools.DocumentsToolSet(tmp_path)
    result = documents.create_docx(
        'all.docx',
        {
            'blocks': [
                {'block_id': 't', 'type': 'title', 'content': 'Title'},
                {'block_id': 'h', 'type': 'heading', 'level': 2, 'content': 'Head'},
                {'block_id': 'p', 'type': 'paragraph', 'content': 'Body'},
                {'block_id': 'b', 'type': 'bullet_list', 'items': ['x', 'y']},
                {'block_id': 'tab', 'type': 'table', 'rows': [['A', 'B'], ['1', '2']]},
                {'block_id': 'br', 'type': 'page_break'},
            ]
        },
    )
    assert result.filename == 'all.docx'
    assert Path(result.path).is_file()
    assert result.size_bytes > 0


@pytest.mark.parametrize(
    ('blocks', 'message'),
    [
        (
            [
                {'block_id': 'a', 'type': 'paragraph', 'content': 'x'},
                {'block_id': 'a', 'type': 'paragraph', 'content': 'y'},
            ],
            'must be non-empty and unique',
        ),
        ([{'block_id': ' ', 'type': 'paragraph', 'content': 'x'}], 'must be non-empty and unique'),
        (
            [{'block_id': 'h', 'type': 'heading', 'level': 0, 'content': 'x'}],
            'one-shot heading blocks require level between 1 and 9',
        ),
        (
            [{'block_id': 'h', 'type': 'heading', 'content': 'x'}],
            'one-shot heading blocks require level between 1 and 9',
        ),
        ([{'block_id': 'p', 'type': 'paragraph'}], "text compositions require a 'text' string"),
    ],
)
def test_create_docx_preflight_leaves_no_workspace_behind(
    tmp_path: Path, blocks: list[dict[str, Any]], message: str
) -> None:
    documents = maivn_tools.DocumentsToolSet(tmp_path)
    with pytest.raises(ValueError, match=message):
        documents.create_docx('x.docx', cast('Any', {'blocks': blocks}))
    assert list((tmp_path / '.maivn-documents').iterdir()) == []
    assert not (tmp_path / 'x.docx').exists()


def test_create_docx_refuses_existing_file_unless_overwrite(tmp_path: Path) -> None:
    documents = maivn_tools.DocumentsToolSet(tmp_path)
    document = cast('Any', {'blocks': [{'block_id': 'p', 'type': 'paragraph', 'content': 'x'}]})
    documents.create_docx('x.docx', document)
    with pytest.raises(FileExistsError):
        documents.create_docx('x.docx', document)
    assert Path(documents.create_docx('x.docx', document, overwrite=True).path).is_file()


def test_create_docx_discards_its_workspace_when_a_later_step_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    documents = maivn_tools.DocumentsToolSet(tmp_path)

    def boom(*args: object, **kwargs: object) -> None:
        message = 'render exploded'
        raise RuntimeError(message)

    monkeypatch.setattr(documents, 'render_document', boom)
    document = cast('Any', {'blocks': [{'block_id': 'p', 'type': 'paragraph', 'content': 'x'}]})
    with pytest.raises(RuntimeError, match='render exploded'):
        documents.create_docx('x.docx', document)
    assert list((tmp_path / '.maivn-documents').iterdir()) == []


def test_docx_suffix_is_case_insensitive_and_heading_levels_stop_at_nine(tmp_path: Path) -> None:
    documents = maivn_tools.DocumentsToolSet(tmp_path)
    doc = documents.create_document('UPPER.DOCX')
    assert doc['filename'] == 'UPPER.DOCX'
    heading = {'block_id': 'h', 'type': 'heading', 'content': 'Deep'}
    created = documents.create_docx('deep.docx', cast('Any', {'blocks': [{**heading, 'level': 9}]}))
    assert Path(created.path).is_file()
    with pytest.raises(ValueError, match='one-shot heading blocks require level between 1 and 9'):
        documents.create_docx('toodeep.docx', cast('Any', {'blocks': [{**heading, 'level': 10}]}))
