# pyright: strict
"""Characterization tests for the local image generation toolset (U06 child B)."""

from __future__ import annotations

import asyncio
import io
import json
import os
import sys
import types
from pathlib import Path
from typing import Any

import pytest
from maivn.artifact_images import ResolvedArtifactImage
from maivn_contracts.artifacts import ImageGenerationIntentV1
from PIL import Image

from maivn_tools.connectors.images import (
    ImageProviderBatch,
    ImageProviderInputs,
    ImageProviderOutput,
    ImagesToolSet,
    LocalImageGenerationError,
    RoutedImageGenerator,
)
from tests.artifacts.test_revision_sources import (
    _private_receipt,  # pyright: ignore[reportPrivateUsage] - exact private source fixture.
    _receipt,  # pyright: ignore[reportPrivateUsage] - exact ordinary source fixture.
)


def _png(size: tuple[int, int] = (256, 256), color: str = 'blue') -> bytes:
    stream = io.BytesIO()
    Image.new('RGB', size, color).save(stream, 'PNG')
    return stream.getvalue()


def _jpeg(size: tuple[int, int] = (256, 256)) -> bytes:
    stream = io.BytesIO()
    Image.new('RGB', size, 'red').save(stream, 'JPEG')
    return stream.getvalue()


class FixedProvider:
    """Returns the supplied outputs, whatever the intent asks for."""

    def __init__(self, *outputs: ImageProviderOutput) -> None:
        self.outputs = outputs
        self.calls: list[tuple[ImageGenerationIntentV1, ImageProviderInputs]] = []

    async def generate(
        self, intent: ImageGenerationIntentV1, inputs: ImageProviderInputs
    ) -> ImageProviderBatch:
        self.calls.append((intent, inputs))
        return ImageProviderBatch(images=self.outputs)


def _output(data: bytes, mime: str = 'image/png') -> ImageProviderOutput:
    return ImageProviderOutput.model_validate({'image_bytes': data, 'declared_mime': mime})


def _generate(tools: ImagesToolSet, **kwargs: Any) -> Any:
    return asyncio.run(tools.generate_images('A synthetic scene', **kwargs))


# MARK: - Construction


def test_constructor_validation_and_authorized_roots(tmp_path: Path) -> None:
    provider = FixedProvider(_output(_png()))
    with pytest.raises(ValueError, match='unsupported image custody'):
        ImagesToolSet(tmp_path, generator=provider, custody='public')  # type: ignore[arg-type]
    tools = ImagesToolSet(tmp_path / 'out', generator=provider)
    assert tools.authorized_generated_file_roots() == ((tmp_path / 'out').resolve(),)


def test_private_workspace_flag_follows_custody_and_handle(tmp_path: Path) -> None:
    provider = FixedProvider(_output(_png()))
    private = ImagesToolSet(tmp_path / 'private', generator=provider)
    ordinary = ImagesToolSet(tmp_path / 'ordinary', generator=provider, custody='ordinary')
    assert private.sdk_private_workspace({}) is True
    assert private.sdk_private_workspace({'image': 'not-a-mapping'}) is True
    assert ordinary.sdk_private_workspace({}) is False
    assert ordinary.sdk_private_workspace({'image': 7}) is False
    first = _generate(ordinary, width_pixels=256, height_pixels=256).files[0]
    handle = ordinary.resume_artifact(
        _receipt(first), source=ordinary.export_generated_file_source(first)
    )
    assert ordinary.sdk_private_workspace({'image': handle}) is False
    # The handle's own persisted custody wins over the toolset default.
    other = ImagesToolSet(tmp_path / 'ordinary', generator=provider)
    assert other.sdk_private_workspace({'image': handle}) is False


# MARK: - Generation


def test_generate_images_writes_png_and_reports_exact_metadata(tmp_path: Path) -> None:
    provider = FixedProvider(_output(_png()), _output(_png(color='green')))
    tools = ImagesToolSet(tmp_path, generator=provider, custody='ordinary')
    batch = _generate(tools, width_pixels=256, height_pixels=256, image_count=2, quality='high')
    assert len(batch.files) == 2
    intent, inputs = provider.calls[0]
    assert (intent.operation, intent.image_count, intent.quality) == ('generate', 2, 'high')
    assert (intent.width_pixels, intent.height_pixels) == (256, 256)
    assert intent.prompt == 'A synthetic scene'
    assert inputs.references == ()
    for generated in batch.files:
        assert generated.custody == 'ordinary'
        assert generated.mime_type == 'image/png'
        assert generated.filename.startswith('image-')
        assert generated.filename.endswith('.png')
        data = Path(generated.path).read_bytes()
        assert len(data) == generated.size_bytes
        with Image.open(io.BytesIO(data)) as image:
            assert image.format == 'PNG'
            assert image.size == (256, 256)
            assert image.mode == 'RGBA'


def test_provider_output_is_resized_to_the_requested_dimensions(tmp_path: Path) -> None:
    provider = FixedProvider(_output(_png((300, 300))))
    tools = ImagesToolSet(tmp_path, generator=provider)
    generated = _generate(tools, width_pixels=512, height_pixels=384).files[0]
    with Image.open(generated.path) as image:
        assert image.size == (512, 384)


def test_webp_and_jpeg_provider_output_are_normalised_to_png(tmp_path: Path) -> None:
    webp = io.BytesIO()
    Image.new('RGB', (256, 256), 'purple').save(webp, 'WEBP')
    provider = FixedProvider(_output(webp.getvalue(), 'image/webp'))
    tools = ImagesToolSet(tmp_path / 'webp', generator=provider)
    with Image.open(_generate(tools).files[0].path) as image:
        assert image.format == 'PNG'
    jpeg_tools = ImagesToolSet(
        tmp_path / 'jpeg', generator=FixedProvider(_output(_jpeg(), 'image/jpeg'))
    )
    with Image.open(
        _generate(jpeg_tools, width_pixels=256, height_pixels=256).files[0].path
    ) as image:
        assert image.format == 'PNG'


def test_exif_orientation_is_applied_and_metadata_dropped(tmp_path: Path) -> None:
    source = Image.new('RGB', (256, 512), 'blue')
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90 degrees clockwise on display
    stream = io.BytesIO()
    source.save(stream, 'JPEG', exif=exif)
    tools = ImagesToolSet(
        tmp_path, generator=FixedProvider(_output(stream.getvalue(), 'image/jpeg'))
    )
    generated = _generate(tools, width_pixels=512, height_pixels=256).files[0]
    with Image.open(generated.path) as image:
        assert image.size == (512, 256)
        assert not image.info.get('exif')


def _refused(tools: ImagesToolSet, **kwargs: Any) -> None:
    with pytest.raises(LocalImageGenerationError) as caught:
        _generate(tools, **kwargs)
    assert str(caught.value) == 'Image generation or editing could not be completed.'
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__ is True


def test_declared_mime_must_match_the_real_format(tmp_path: Path) -> None:
    tools = ImagesToolSet(tmp_path, generator=FixedProvider(_output(_jpeg(), 'image/png')))
    _refused(tools)
    assert not list(tmp_path.rglob('*.png'))


def test_oversized_dimensions_are_refused(tmp_path: Path) -> None:
    wide = _png((8193, 16))
    tools = ImagesToolSet(tmp_path, generator=FixedProvider(_output(wide)))
    _refused(tools)


def test_animated_images_are_refused(tmp_path: Path) -> None:
    frames = [Image.new('RGB', (256, 256), color) for color in ('red', 'blue')]
    stream = io.BytesIO()
    frames[0].save(stream, 'PNG', save_all=True, append_images=frames[1:])
    tools = ImagesToolSet(tmp_path, generator=FixedProvider(_output(stream.getvalue())))
    _refused(tools)


def test_normalised_output_that_exceeds_the_byte_ceiling_is_refused(tmp_path: Path) -> None:
    noise = Image.frombytes('RGB', (2000, 2000), os.urandom(2000 * 2000 * 3))
    stream = io.BytesIO()
    noise.save(stream, 'JPEG', quality=30)
    assert len(stream.getvalue()) < 8 * 1024 * 1024
    tools = ImagesToolSet(
        tmp_path, generator=FixedProvider(_output(stream.getvalue(), 'image/jpeg'))
    )
    _refused(tools, width_pixels=2000, height_pixels=2000)


def test_wrong_image_count_is_refused_without_publishing(tmp_path: Path) -> None:
    tools = ImagesToolSet(tmp_path, generator=FixedProvider(_output(_png()), _output(_png())))
    _refused(tools, width_pixels=256, height_pixels=256, image_count=1)
    assert not list(tmp_path.rglob('*.png'))


def test_provider_exceptions_never_leak_their_message(tmp_path: Path) -> None:
    class Failing:
        async def generate(
            self, intent: ImageGenerationIntentV1, inputs: ImageProviderInputs
        ) -> ImageProviderBatch:
            message = 'sk-secret provider failure for prompt'
            raise RuntimeError(message)

    tools = ImagesToolSet(tmp_path, generator=Failing())
    with pytest.raises(LocalImageGenerationError) as caught:
        _generate(tools)
    assert 'sk-secret' not in str(caught.value)
    assert 'sk-secret' not in repr(caught.value)


def test_invalid_dimensions_fail_validation_before_the_provider_is_called(tmp_path: Path) -> None:
    provider = FixedProvider(_output(_png()))
    tools = ImagesToolSet(tmp_path, generator=provider)
    for kwargs in (
        {'width_pixels': 100},
        {'height_pixels': 9000},
        {'image_count': 0},
        {'image_count': 5},
    ):
        with pytest.raises(ValueError, match=r'validation error|Invalid|invariant'):
            _generate(tools, **kwargs)
    assert provider.calls == []


# MARK: - Editing


def test_edit_image_refuses_unsupported_base_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = FixedProvider(_output(_png()))
    ordinary = ImagesToolSet(tmp_path / 'ordinary', generator=provider, custody='ordinary')
    first = _generate(ordinary, width_pixels=256, height_pixels=256).files[0]
    receipt = _receipt(first)
    for update in ({'mime_type': 'image/webp'}, {'kind': 'document'}):
        bad = receipt.model_copy(update=update)

        async def resolve(artifact_id: str, bad: Any = bad) -> ResolvedArtifactImage:
            return ResolvedArtifactImage(
                content=_png(), artifact_ref=bad, mime_type=bad.mime_type, private=False
            )

        monkeypatch.setattr('maivn_tools.connectors.images.toolset.resolve_artifact_image', resolve)
        with pytest.raises(LocalImageGenerationError):
            asyncio.run(ordinary.edit_image(receipt.artifact_id, 'Recolour'))
    assert len(provider.calls) == 1


def test_edit_image_sends_the_resolved_bytes_as_the_only_reference(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = FixedProvider(_output(_png(color='green')))
    ordinary = ImagesToolSet(tmp_path / 'ordinary', generator=provider, custody='ordinary')
    first = _generate(ordinary, width_pixels=256, height_pixels=256).files[0]
    receipt = _receipt(first)
    original = Path(first.path).read_bytes()

    async def resolve(artifact_id: str) -> ResolvedArtifactImage:
        assert artifact_id == receipt.artifact_id
        return ResolvedArtifactImage(
            content=original, artifact_ref=receipt, mime_type='image/png', private=False
        )

    monkeypatch.setattr('maivn_tools.connectors.images.toolset.resolve_artifact_image', resolve)
    edited = asyncio.run(
        ordinary.edit_image(
            receipt.artifact_id, 'Make it green', width_pixels=256, height_pixels=256
        )
    )
    intent, inputs = provider.calls[-1]
    assert intent.operation == 'edit'
    assert intent.edit_source_local_id == 'source'
    assert [r.image_bytes for r in inputs.references] == [original]
    assert edited.expected_base == receipt
    assert edited.custody == 'ordinary'
    assert edited.filename == receipt.display_filename


def test_edit_source_refuses_tampered_source_bytes(tmp_path: Path) -> None:
    provider = FixedProvider(_output(_png()))
    tools = ImagesToolSet(tmp_path, generator=provider, custody='ordinary')
    first = _generate(tools, width_pixels=256, height_pixels=256).files[0]
    handle = tools.resume_artifact(
        _receipt(first), source=tools.export_generated_file_source(first)
    )
    manifest_path = tools._workspace.workspace_dir / f'{handle["image_id"]}.json'  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    original = manifest['image_bytes_base64']
    manifest['image_bytes_base64'] = original[:-8] + (
        'AAAAAAAA' if original[-8:] != 'AAAAAAAA' else 'BBBBBBBB'
    )
    manifest_path.write_text(json.dumps(manifest), encoding='utf-8')
    with pytest.raises(LocalImageGenerationError):
        asyncio.run(tools.edit_source(handle, 'Recolour'))
    assert len(provider.calls) == 1


def test_edit_source_requires_a_published_base(tmp_path: Path) -> None:
    provider = FixedProvider(_output(_png()))
    tools = ImagesToolSet(tmp_path, generator=provider, custody='ordinary')
    first = _generate(tools, width_pixels=256, height_pixels=256).files[0]
    handle = {
        'image_id': first.workspace['image_id'],
        'filename': first.workspace['filename'],
    }
    with pytest.raises(LocalImageGenerationError):
        asyncio.run(tools.edit_source(handle, 'Recolour'))  # type: ignore[arg-type]
    assert len(provider.calls) == 1


# MARK: - Resuming


def test_resume_refuses_non_image_receipts(tmp_path: Path) -> None:
    provider = FixedProvider(_output(_png()))
    tools = ImagesToolSet(tmp_path, generator=provider, custody='ordinary')
    first = _generate(tools, width_pixels=256, height_pixels=256).files[0]
    source = tools.export_generated_file_source(first)
    ordinary = _receipt(first).model_copy(update={'kind': 'document'})
    private = _private_receipt(first).model_copy(update={'kind': 'document'})
    with pytest.raises(LocalImageGenerationError):
        tools.resume_artifact(ordinary, source=source)
    with pytest.raises(LocalImageGenerationError):
        tools.resume_private_artifact(private, source=source)


# MARK: - Routed generator


def _install_fake_router(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    seen: dict[str, Any] = {}

    class FakeModel:
        def __init__(self, label: str) -> None:
            self.label = label

        def model_validate(self, value: object) -> object:
            seen.setdefault(self.label, []).append(value)
            return {self.label: value}

    class Batch:
        def model_dump(self, *, mode: str) -> dict[str, object]:
            seen['dump_mode'] = mode
            return {'images': [{'image_bytes': _png(), 'declared_mime': 'image/png'}]}

    async def generate_routed_images(
        catalog: object, intent: object, inputs: object, providers: Any
    ) -> Batch:
        seen['call'] = (catalog, intent, inputs, dict(providers))
        return Batch()

    module = types.ModuleType('maivn_brain.models.image_generation')
    module.ImageGenerationIntent = FakeModel('intent')  # type: ignore[attr-defined]
    module.ImageGenerationInputs = FakeModel('inputs')  # type: ignore[attr-defined]
    module.generate_routed_images = generate_routed_images  # type: ignore[attr-defined]
    for name in ('maivn_brain', 'maivn_brain.models'):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    monkeypatch.setitem(sys.modules, 'maivn_brain.models.image_generation', module)
    return seen


def _intent(**overrides: Any) -> ImageGenerationIntentV1:
    fields: dict[str, Any] = {
        'intent_version': 'v1',
        'operation': 'generate',
        'prompt': 'A lighthouse',
        'negative_prompt': None,
        'aspect_ratio': 'custom',
        'width_pixels': 256,
        'height_pixels': 256,
        'image_count': 1,
        'quality': 'standard',
        'style': 'natural',
        'transparency': False,
        'reference_input_local_ids': (),
        'edit_source_local_id': None,
        'edit_mask_local_id': None,
        'safety_policy': 'standard',
    }
    fields.update(overrides)
    return ImageGenerationIntentV1.model_validate(fields)


def test_routed_generator_maps_the_intent_for_the_brain_router(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = _install_fake_router(monkeypatch)
    providers = {'p1': object()}
    generator = RoutedImageGenerator(catalog='catalog-snapshot', providers=providers)
    batch = asyncio.run(
        generator.generate(
            _intent(
                negative_prompt='no text',
                aspect_ratio='16:9',
                quality='high',
                transparency=True,
                safety_policy='strict',
            ),
            ImageProviderInputs(),
        )
    )
    assert len(batch.images) == 1
    assert seen['intent'] == [
        {
            'prompt': 'A lighthouse\nVisual style: natural.\nAvoid: no text',
            'operation': 'generate',
            'image_count': 1,
            'width_pixels': 256,
            'height_pixels': 256,
            'aspect_ratio': '16:9',
            'transparency': True,
            'quality': 'professional',
            'safety_policy': 'strict',
        }
    ]
    catalog, _, _, passed_providers = seen['call']
    assert catalog == 'catalog-snapshot'
    assert passed_providers == providers
    assert seen['dump_mode'] == 'python'


def test_routed_generator_defaults_for_custom_ratio_and_standard_quality(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = _install_fake_router(monkeypatch)
    generator = RoutedImageGenerator(catalog=None, providers={})
    asyncio.run(generator.generate(_intent(), ImageProviderInputs()))
    routed = seen['intent'][0]
    assert routed['prompt'] == 'A lighthouse\nVisual style: natural.'
    assert routed['aspect_ratio'] is None
    assert routed['quality'] == 'balanced'
    assert seen['inputs'] == [{'references': (), 'mask': None}]
