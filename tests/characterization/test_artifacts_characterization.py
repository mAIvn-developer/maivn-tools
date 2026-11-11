# pyright: strict, reportPrivateUsage=false
# ruff: noqa: SLF001
"""Characterization of the artifact workspace: confinement, receipts, images, ZIP."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import os
import zipfile
from pathlib import Path
from typing import Any, cast

import pytest
from maivn_contracts.artifacts import GeneratedFile, OrdinaryArtifactRef
from PIL import Image

import maivn_tools
from maivn_tools.connectors.artifacts import images, revisions
from maivn_tools.connectors.artifacts.deterministic_zip import canonicalize_zip
from maivn_tools.connectors.artifacts.workspace import (
    ManifestWorkspace,
    assert_process_owner,
    process_lock_for,
)
from tests.artifacts.test_revision_sources import _private_receipt, _receipt

DOCUMENT_ID_FIELD = 'document_id'

# MARK: - Helpers


def _rendered(tmp_path: Path) -> tuple[maivn_tools.DocumentsToolSet, GeneratedFile, Path]:
    tools = maivn_tools.DocumentsToolSet(tmp_path)
    doc = tools.create_document('report.docx')
    reference = tools.compose_artifact(doc, 'body', {'kind': 'text', 'text': 'Body'})
    tools.put_block(doc, 'body', {'type': 'paragraph', 'composition': reference}, {'anchor': 'end'})
    generated = tools.render_document(doc)
    return tools, generated, tmp_path / '.maivn-documents'


def _workspace(tmp_path: Path) -> ManifestWorkspace:
    return ManifestWorkspace(tmp_path, workspace_name='demo', id_field='demo_id', extension='.demo')


def _png(size: tuple[int, int] = (4, 4), mode: str = 'RGB') -> bytes:
    buffer = io.BytesIO()
    Image.new(mode, size, 'red' if mode == 'RGB' else 128).save(buffer, format='PNG')
    return buffer.getvalue()


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode('ascii')


def _forged_snapshot(workspace_dir: Path, manifest: dict[str, object], raw: bytes) -> str:
    return revisions.snapshot_source(workspace_dir, manifest, raw)


# MARK: - ManifestWorkspace


def test_workspace_creates_confined_handles(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path / 'out')
    handle = workspace.create('a.demo', {'items': []})
    assert set(handle) == {'demo_id', 'filename'}
    manifest = workspace.load(handle)
    assert manifest['items'] == []
    assert manifest['version'] == 1
    with pytest.raises(ValueError, match=r'filename must be a \.demo file directly beneath'):
        workspace.create('../a.demo', {})
    with pytest.raises(ValueError, match=r'filename must be a \.demo file directly beneath'):
        workspace.create('a.txt', {})
    assert workspace.safe_output_path('B.DEMO') == (tmp_path / 'out' / 'B.DEMO').resolve()


def test_workspace_load_refuses_forged_handles(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    handle = workspace.create('a.demo', {})
    forged_dir = workspace.workspace_dir / 'planted.json'
    forged_dir.write_text('{}', encoding='utf-8')
    for bad in (
        {'demo_id': 7, 'filename': 'a.demo'},
        {'demo_id': 'x', 'filename': 'a.demo'},
        {'demo_id': 'a' * 32 + '/../planted', 'filename': 'a.demo'},
        {'demo_id': handle['demo_id'], 'filename': 7},
        {'filename': 'a.demo'},
    ):
        with pytest.raises(ValueError, match='invalid demo_id handle'):
            workspace.load(bad)
    with pytest.raises(ValueError, match='unknown demo_id'):
        workspace.load({'demo_id': 'b' * 32, 'filename': 'a.demo'})
    with pytest.raises(ValueError, match='does not match its persisted workspace'):
        workspace.load({'demo_id': handle['demo_id'], 'filename': 'other.demo'})


def test_workspace_load_refuses_tampered_manifests(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    handle = workspace.create('a.demo', {})
    path = workspace.workspace_dir / f'{handle["demo_id"]}.json'
    original = json.loads(path.read_text(encoding='utf-8'))
    path.write_text(json.dumps({**original, 'version': 2}), encoding='utf-8')
    with pytest.raises(ValueError, match='unsupported manifest version'):
        workspace.load(handle)
    path.write_text(json.dumps({**original, 'demo_id': 'c' * 32}), encoding='utf-8')
    with pytest.raises(ValueError, match='does not match its persisted workspace'):
        workspace.load(handle)


def test_workspace_discard_only_removes_existing_valid_handles(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    handle = workspace.create('a.demo', {})
    workspace.discard({'demo_id': 'not-hex'})
    workspace.discard({})
    workspace.discard({'demo_id': 'd' * 32})
    assert (workspace.workspace_dir / f'{handle["demo_id"]}.json').is_file()
    workspace.discard(handle)
    assert not (workspace.workspace_dir / f'{handle["demo_id"]}.json').exists()
    workspace.discard(handle)


def test_workspace_write_output_modes(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    target = workspace.write_output('out.demo', b'one', overwrite=False)
    assert target.read_bytes() == b'one'
    with pytest.raises(FileExistsError):
        workspace.write_output('out.demo', b'two', overwrite=False)
    workspace.write_output('out.demo', b'three', overwrite=True)
    assert target.read_bytes() == b'three'
    assert [p.name for p in tmp_path.iterdir() if p.name.endswith('.tmp')] == []
    with pytest.raises(ValueError, match='directly beneath output_dir'):
        workspace.write_output('../escape.demo', b'x', overwrite=True)
    assert not (tmp_path.parent / 'escape.demo').exists()


def test_process_ownership_guard(tmp_path: Path) -> None:
    assert_process_owner(os.getpid())
    with pytest.raises(RuntimeError, match='single-process-per-workspace'):
        assert_process_owner(os.getpid() + 1)
    assert process_lock_for(tmp_path) is process_lock_for(tmp_path / '.')


# MARK: - Source snapshots and receipts


def test_export_refuses_bad_snapshot_references(tmp_path: Path) -> None:
    _, generated, workspace_dir = _rendered(tmp_path)
    for token in (None, 7, 'not-a-token', 'A' * 64):
        broken = generated.model_copy(update={'workspace': {'source_revision': token}})
        with pytest.raises(ValueError, match='invalid source snapshot'):
            revisions.export_source(workspace_dir, 'documents', broken)
    no_workspace = generated.model_copy(update={'workspace': None})
    with pytest.raises(ValueError, match='invalid source snapshot'):
        revisions.export_source(workspace_dir, 'documents', no_workspace)


def test_export_refuses_tampered_or_mismatched_sources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, generated, workspace_dir = _rendered(tmp_path)
    mismatched = generated.model_copy(update={'sha256': '0' * 64})
    with pytest.raises(ValueError, match='source does not match the generated output'):
        revisions.export_source(workspace_dir, 'documents', mismatched)

    assert generated.workspace is not None
    token = generated.workspace['source_revision']
    snapshot_path = workspace_dir / 'sources' / f'{token}.json'
    original = snapshot_path.read_bytes()
    snapshot_path.write_bytes(original + b' ')
    with pytest.raises(ValueError, match='source snapshot integrity mismatch'):
        revisions.export_source(workspace_dir, 'documents', generated)
    snapshot_path.write_bytes(original)

    monkeypatch.setattr(revisions, '_MAX_SOURCE_BYTES', 10)
    with pytest.raises(ValueError, match='source archive exceeds the custody limit'):
        revisions.export_source(workspace_dir, 'documents', generated)


def test_import_refuses_mismatched_archives(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tools, generated, workspace_dir = _rendered(tmp_path)
    receipt = _receipt(generated)
    archive = tools.export_generated_file_source(generated)
    package = json.loads(archive)

    def reimport(changed: dict[str, Any], artifact: OrdinaryArtifactRef = receipt) -> None:
        revisions.import_source(
            tmp_path / 'fresh',
            'documents',
            artifact,
            json.dumps(changed).encode(),
        )

    (tmp_path / 'fresh').mkdir()
    with pytest.raises(ValueError, match='invalid source archive size'):
        revisions.import_source(tmp_path / 'fresh', 'documents', receipt, b'')
    monkeypatch.setattr(revisions, '_MAX_SOURCE_BYTES', 5)
    with pytest.raises(ValueError, match='invalid source archive size'):
        revisions.import_source(tmp_path / 'fresh', 'documents', receipt, archive)
    monkeypatch.undo()

    wrong_type = {**package, 'workspace_type': 'pdf'}
    wrong_format = {**package, 'format': 'other'}
    wrong_digest = {**package, 'output_sha256': '1' * 64}
    extra_key = {**package, 'extra': True}
    wrong_name = {**package, 'manifest': {**package['manifest'], 'filename': 'other.docx'}}
    bad_manifest = {**package, 'manifest': 'not-a-dict'}
    for changed in (wrong_type, wrong_format, wrong_digest, extra_key, wrong_name, bad_manifest):
        with pytest.raises(ValueError, match='source does not match the selected artifact'):
            reimport(changed)
    reimport(package)
    assert list((tmp_path / 'fresh' / 'sources').glob('receipt-*.json'))
    assert workspace_dir.is_dir()


def test_bind_receipt_refuses_mismatches(tmp_path: Path) -> None:
    _, generated, workspace_dir = _rendered(tmp_path)
    receipt = _receipt(generated)
    document_id = generated.workspace['document_id'] if generated.workspace else ''
    other_sha = receipt.model_copy(update={'sha256': '2' * 64})
    other_name = receipt.model_copy(update={'display_filename': 'other.docx'})
    other_size = receipt.model_copy(update={'size_bytes': receipt.size_bytes + 1})
    for bad in (other_sha, other_name, other_size):
        with pytest.raises(ValueError, match='source receipt mismatch'):
            revisions.bind_receipt(workspace_dir, DOCUMENT_ID_FIELD, generated, bad)
    revisions.bind_receipt(workspace_dir, DOCUMENT_ID_FIELD, generated, receipt)
    manifest = json.loads((workspace_dir / f'{document_id}.json').read_text(encoding='utf-8'))
    assert manifest['published_artifact']['artifact_id'] == receipt.artifact_id


def test_bind_receipt_conflict_and_later_revision_guards(tmp_path: Path) -> None:
    _, generated, workspace_dir = _rendered(tmp_path)
    receipt = _receipt(generated)
    key = hashlib.sha256(receipt.artifact_id.encode()).hexdigest()
    receipt_path = workspace_dir / 'sources' / f'receipt-{key}.json'
    receipt_path.write_text(json.dumps({'artifact': {}, 'source_revision': 'other'}))
    with pytest.raises(ValueError, match='source receipt conflict'):
        revisions.bind_receipt(workspace_dir, DOCUMENT_ID_FIELD, generated, receipt)
    receipt_path.unlink()

    document_id = generated.workspace['document_id'] if generated.workspace else ''
    current_path = workspace_dir / f'{document_id}.json'
    current = json.loads(current_path.read_text(encoding='utf-8'))
    unrelated = _receipt(generated, revision=5).model_dump(mode='json')
    unrelated['logical_output_id'] = 'something-else'
    current['published_artifact'] = unrelated
    current_path.write_text(json.dumps(current), encoding='utf-8')
    with pytest.raises(ValueError, match='source receipt cannot replace a later revision'):
        revisions.bind_receipt(workspace_dir, DOCUMENT_ID_FIELD, generated, receipt)


def test_bind_receipt_refuses_a_forged_source_handle(tmp_path: Path) -> None:
    _, generated, workspace_dir = _rendered(tmp_path)
    raw = b'forged render'
    manifest: dict[str, object] = {'filename': generated.filename, 'document_id': 'not-hex'}
    token = _forged_snapshot(workspace_dir, manifest, raw)
    forged = generated.model_copy(
        update={
            'workspace': {'source_revision': token},
            'sha256': hashlib.sha256(raw).hexdigest(),
        }
    )
    artifact = _receipt(forged)
    with pytest.raises(ValueError, match='invalid source handle'):
        revisions.bind_receipt(workspace_dir, DOCUMENT_ID_FIELD, forged, artifact)


def test_resume_source_refuses_unknown_or_mismatched_receipts(tmp_path: Path) -> None:
    _, generated, workspace_dir = _rendered(tmp_path)
    receipt = _receipt(generated)
    with pytest.raises(ValueError, match='published source is unavailable in this workspace'):
        revisions.resume_source(workspace_dir, DOCUMENT_ID_FIELD, receipt)

    key = hashlib.sha256(receipt.artifact_id.encode()).hexdigest()
    receipt_path = workspace_dir / 'sources' / f'receipt-{key}.json'
    other = _receipt(generated, revision=2).model_dump(mode='json')
    receipt_path.write_text(json.dumps({'artifact': other, 'source_revision': 'x'}))
    with pytest.raises(ValueError, match='source does not match the selected artifact'):
        revisions.resume_source(workspace_dir, DOCUMENT_ID_FIELD, receipt)

    manifest: dict[str, object] = {'filename': generated.filename}
    token = _forged_snapshot(workspace_dir, manifest, b'different bytes')
    receipt_path.write_text(
        json.dumps({'artifact': receipt.model_dump(mode='json'), 'source_revision': token})
    )
    with pytest.raises(ValueError, match='source does not match the selected artifact'):
        revisions.resume_source(workspace_dir, DOCUMENT_ID_FIELD, receipt)


def test_resume_rebinds_composition_references_to_the_new_handle(tmp_path: Path) -> None:
    tools, generated, workspace_dir = _rendered(tmp_path)
    receipt = _receipt(generated)
    tools.bind_generated_file_receipt(generated, receipt)
    resumed = revisions.resume_source(workspace_dir, DOCUMENT_ID_FIELD, receipt)
    assert resumed['filename'] == 'report.docx'
    assert resumed[DOCUMENT_ID_FIELD] != generated.workspace['document_id']  # type: ignore[index]
    state = tools.read_document(cast('Any', resumed))
    outline_ref = cast('Any', state['outline'][0])['block']['composition']
    assert outline_ref['document_id'] == resumed[DOCUMENT_ID_FIELD]


def test_immutable_render_path_refuses_changed_bytes(tmp_path: Path) -> None:
    path = revisions.immutable_render_path(tmp_path, 'token', 'a.docx', b'one')
    assert path == tmp_path / 'renders' / 'token' / 'a.docx'
    assert revisions.immutable_render_path(tmp_path, 'token', 'a.docx', b'one') == path
    with pytest.raises(ValueError, match='render snapshot integrity mismatch'):
        revisions.immutable_render_path(tmp_path, 'token', 'a.docx', b'two')
    assert path.read_bytes() == b'one'


def test_private_receipts_and_restore_refuse_bad_inputs(tmp_path: Path) -> None:
    tools, generated, workspace_dir = _rendered(tmp_path)
    reference = _private_receipt(generated)
    revisions.bind_private_receipt(workspace_dir, DOCUMENT_ID_FIELD, generated, reference)
    revisions.bind_private_receipt(workspace_dir, DOCUMENT_ID_FIELD, generated, reference)

    document_id = generated.workspace['document_id'] if generated.workspace else ''
    current_path = workspace_dir / f'{document_id}.json'
    current = json.loads(current_path.read_text(encoding='utf-8'))
    unrelated = _private_receipt(generated, revision=3).model_dump(mode='json')
    unrelated['logical_output_id'] = 'something-else'
    current['published_private_artifact'] = unrelated
    current_path.write_text(json.dumps(current), encoding='utf-8')
    with pytest.raises(ValueError, match='private source receipt cannot replace a later revision'):
        revisions.bind_private_receipt(workspace_dir, DOCUMENT_ID_FIELD, generated, reference)

    raw = b'forged render'
    token = _forged_snapshot(workspace_dir, {'filename': 'x.docx', 'document_id': 'bad'}, raw)
    forged = generated.model_copy(
        update={'workspace': {'source_revision': token}, 'sha256': hashlib.sha256(raw).hexdigest()}
    )
    with pytest.raises(ValueError, match='invalid source handle'):
        revisions.bind_private_receipt(workspace_dir, DOCUMENT_ID_FIELD, forged, reference)

    archive = tools.export_generated_file_source(generated)
    package = json.loads(archive)
    fresh = tmp_path / 'fresh'
    fresh.mkdir()
    with pytest.raises(ValueError, match='invalid source archive size'):
        revisions.resume_private_source(fresh, 'documents', DOCUMENT_ID_FIELD, reference, b'')
    bad_archives: list[dict[str, Any]] = [
        {**package, 'workspace_type': 'pdf'},
        {**package, 'format': 'other'},
        {**package, 'output_sha256': 'short'},
        {**package, 'output_sha256': 7},
        {**package, 'manifest': []},
        {**package, 'extra': 1},
    ]
    for changed in bad_archives:
        with pytest.raises(ValueError, match='invalid private source archive'):
            revisions.resume_private_source(
                fresh, 'documents', DOCUMENT_ID_FIELD, reference, json.dumps(changed).encode()
            )
    restored = revisions.resume_private_source(
        fresh, 'documents', DOCUMENT_ID_FIELD, reference, archive
    )
    assert restored['filename'] == f'private-{restored[DOCUMENT_ID_FIELD]}.docx'


# MARK: - Image admission


def test_admit_image_normalizes_and_hashes_png(tmp_path: Path) -> None:
    manifest: dict[str, object] = {}
    reference = images.admit_image(
        manifest, content_base64=_b64(_png()), mime_type='image/png', alt_text='A red square'
    )
    assert reference['alt_text'] == 'A red square'
    stored = cast('dict[str, str]', manifest['images'])
    raw = base64.b64decode(stored[reference['asset_id']])
    assert hashlib.sha256(raw).hexdigest() == reference['asset_id']
    assert images.image_bytes(manifest, reference) == raw
    private: dict[str, object] = {}
    secret = images.admit_image(
        private,
        content_base64=_b64(_png()),
        mime_type='image/png',
        alt_text='A red square',
        custody='vault_private',
    )
    assert secret['asset_id'].startswith('private-image-')
    assert private['source_custody'] == 'vault_private'
    assert images.image_bytes(private, secret) == raw


@pytest.mark.parametrize(
    ('mime_type', 'content', 'alt', 'message'),
    [
        ('image/gif', _b64(_png()), 'alt', 'image MIME type must be image/png or image/jpeg'),
        ('image/png', _b64(_png()), '   ', 'image alt_text must contain 1 to 1000 printable'),
        ('image/png', _b64(_png()), 'a' * 1001, 'image alt_text must contain 1 to 1000 printable'),
        (
            'image/png',
            _b64(_png()),
            'bad\x00alt',
            'image alt_text must contain 1 to 1000 printable',
        ),
        ('image/png', '!!!not-base64!!!', 'alt', 'image requires valid base64'),
        ('image/png', '', 'alt', 'image exceeds the 8 MiB byte limit or is empty'),
        ('image/png', _b64(b'not an image'), 'alt', 'image data is invalid or unsafe'),
        ('image/jpeg', _b64(_png()), 'alt', 'image bytes do not match the declared MIME type'),
    ],
)
def test_admit_image_rejects_bad_input(
    mime_type: str, content: str, alt: str, message: str
) -> None:
    manifest: dict[str, object] = {}
    with pytest.raises(ValueError, match=message):
        images.admit_image(manifest, content_base64=content, mime_type=mime_type, alt_text=alt)
    assert manifest == {}


def test_admit_image_enforces_size_dimension_and_frame_limits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manifest: dict[str, object] = {}
    oversize = _b64(b'x' * (images.MAX_IMAGE_BYTES + 3))
    with pytest.raises(ValueError, match='exceeds the 8 MiB byte limit'):
        images.admit_image(manifest, content_base64=oversize, mime_type='image/png', alt_text='alt')
    monkeypatch.setattr(images, 'MAX_IMAGE_DIMENSION', 8)
    with pytest.raises(ValueError, match='exceeds pixel or dimension limits'):
        images.admit_image(
            manifest, content_base64=_b64(_png((9, 1))), mime_type='image/png', alt_text='alt'
        )
    monkeypatch.undo()
    monkeypatch.setattr(images, 'MAX_IMAGE_PIXELS', 10)
    with pytest.raises(ValueError, match='exceeds pixel or dimension limits'):
        images.admit_image(
            manifest, content_base64=_b64(_png((4, 4))), mime_type='image/png', alt_text='alt'
        )
    monkeypatch.undo()
    animated = io.BytesIO()
    Image.new('P', (2, 2)).save(
        animated, format='PNG', save_all=True, append_images=[Image.new('P', (2, 2))]
    )
    with pytest.raises(ValueError, match='exactly one frame'):
        images.admit_image(
            manifest,
            content_base64=_b64(animated.getvalue()),
            mime_type='image/png',
            alt_text='alt',
        )
    assert manifest == {}


def test_admit_image_refuses_output_that_grows_past_the_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = io.BytesIO()
    Image.new('L', (200, 200), 128).save(source, format='JPEG', quality=1)
    small = source.getvalue()
    normalized = io.BytesIO()
    with Image.open(io.BytesIO(small)) as opened:
        opened.convert('RGB').save(normalized, format='JPEG')
    assert len(normalized.getvalue()) > len(small)
    monkeypatch.setattr(images, 'MAX_IMAGE_BYTES', len(small))
    with pytest.raises(ValueError, match='normalized image exceeds the 8 MiB byte limit'):
        images.admit_image({}, content_base64=_b64(small), mime_type='image/jpeg', alt_text='alt')


def test_image_bytes_refuses_unknown_oversize_and_tampered_assets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manifest: dict[str, object] = {}
    reference = images.admit_image(
        manifest, content_base64=_b64(_png()), mime_type='image/png', alt_text='alt'
    )
    with pytest.raises(ValueError, match='unknown image asset'):
        images.image_bytes({}, reference)
    with pytest.raises(ValueError, match='unknown image asset'):
        images.image_bytes(manifest, {'asset_id': 'f' * 64, 'alt_text': 'alt'})
    with pytest.raises(ValueError, match='image alt_text must contain'):
        images.image_bytes(manifest, {'asset_id': reference['asset_id'], 'alt_text': ' '})
    cast('dict[str, str]', manifest['images'])[reference['asset_id']] = _b64(b'tampered')
    with pytest.raises(ValueError, match='persisted image asset digest mismatch'):
        images.image_bytes(manifest, reference)
    monkeypatch.setattr(images, 'MAX_IMAGE_BYTES', 3)
    with pytest.raises(ValueError, match='persisted image exceeds byte limit'):
        images.image_bytes(manifest, reference)


def test_placement_and_contain_size() -> None:
    with pytest.raises(ValueError, match='image blocks require explicit image_placement'):
        images.validate_placement(None, max_width=6, max_height=8)
    for width, height in ((math.nan, 1.0), (1.0, math.inf)):
        with pytest.raises(ValueError, match='dimensions must be finite'):
            images.validate_placement(
                {'width_inches': width, 'height_inches': height, 'alignment': 'left'},
                max_width=6,
                max_height=8,
            )
    for width, height in ((0.0, 1.0), (1.0, 0.0), (6.1, 1.0), (1.0, 8.1)):
        with pytest.raises(ValueError, match='must fit within 6 by 8 inches'):
            images.validate_placement(
                {'width_inches': width, 'height_inches': height, 'alignment': 'left'},
                max_width=6,
                max_height=8,
            )
    images.validate_placement(
        {'width_inches': 6, 'height_inches': 8, 'alignment': 'center'}, max_width=6, max_height=8
    )
    assert images.contain_size(_png((4, 2)), 8, 8) == (8, 4)
    assert images.contain_size(_png((2, 4)), 8, 8) == (4, 8)


# MARK: - Canonical ZIP


def _zip(members: list[tuple[str, bytes]]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        for name, content in members:
            archive.writestr(name, content)
    return buffer.getvalue()


def test_canonical_zip_sorts_members_fixes_metadata_and_transforms() -> None:
    raw = _zip([('b.xml', b'<b/>'), ('a.xml', b'<a/>')])
    plain = canonicalize_zip(raw)
    transformed = canonicalize_zip(raw, member_transform=lambda name, data: data + name.encode())
    with zipfile.ZipFile(io.BytesIO(plain)) as archive:
        assert archive.namelist() == ['a.xml', 'b.xml']
        assert {info.date_time for info in archive.infolist()} == {(1980, 1, 1, 0, 0, 0)}
        assert archive.read('a.xml') == b'<a/>'
    with zipfile.ZipFile(io.BytesIO(transformed)) as archive:
        assert archive.read('a.xml') == b'<a/>a.xml'
        assert archive.read('b.xml') == b'<b/>b.xml'
    assert canonicalize_zip(raw) == plain


def test_canonical_zip_refuses_duplicate_members() -> None:
    with pytest.warns(UserWarning, match='Duplicate name'):
        raw = _zip([('a.xml', b'one'), ('a.xml', b'two')])
    with pytest.raises(ValueError, match='duplicate members'):
        canonicalize_zip(raw)


def test_workspace_accepts_the_private_handle_filename_beside_the_original(
    tmp_path: Path,
) -> None:
    workspace = _workspace(tmp_path)
    handle = workspace.create('a.demo', {})
    path = workspace.workspace_dir / f'{handle["demo_id"]}.json'
    manifest = json.loads(path.read_text(encoding='utf-8'))
    path.write_text(
        json.dumps({**manifest, 'private_handle_filename': 'private-x.demo'}), encoding='utf-8'
    )
    assert workspace.load({'demo_id': handle['demo_id'], 'filename': 'private-x.demo'})
    assert workspace.load(handle)
    with pytest.raises(ValueError, match='does not match its persisted workspace'):
        workspace.load({'demo_id': handle['demo_id'], 'filename': 'private-y.demo'})


def test_admit_image_enforces_exact_dimension_and_pixel_limits() -> None:
    manifest: dict[str, object] = {}
    at_dimension = _png((images.MAX_IMAGE_DIMENSION, 1), mode='L')
    images.admit_image(
        manifest, content_base64=_b64(at_dimension), mime_type='image/png', alt_text='alt'
    )
    over_dimension = _png((images.MAX_IMAGE_DIMENSION + 1, 1), mode='L')
    with pytest.raises(ValueError, match='exceeds pixel or dimension limits'):
        images.admit_image(
            manifest, content_base64=_b64(over_dimension), mime_type='image/png', alt_text='alt'
        )
    side = math.isqrt(images.MAX_IMAGE_PIXELS)
    assert side * side == images.MAX_IMAGE_PIXELS
    at_pixels = _png((side, side), mode='L')
    images.admit_image(
        manifest, content_base64=_b64(at_pixels), mime_type='image/png', alt_text='alt'
    )
    over_pixels = _png((side + 1, side), mode='L')
    with pytest.raises(ValueError, match='exceeds pixel or dimension limits'):
        images.admit_image(
            manifest, content_base64=_b64(over_pixels), mime_type='image/png', alt_text='alt'
        )


def test_admit_image_refuses_base64_with_foreign_characters() -> None:
    encoded = _b64(_png())
    tainted = encoded[:8] + '!' + encoded[8:]
    manifest: dict[str, object] = {}
    with pytest.raises(ValueError, match='image requires valid base64'):
        images.admit_image(manifest, content_base64=tainted, mime_type='image/png', alt_text='alt')
    assert manifest == {}
