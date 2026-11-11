# pyright: strict
"""Characterization tests for ``maivn_tools.files`` attachments, MIME detection and extractors.

PDF and DOCX inputs are generated in memory: the PDF is a hand-built
single-page document with a correct cross-reference table, the DOCX comes
from ``python-docx`` itself. Nothing touches the filesystem.
"""

from __future__ import annotations

import hashlib
import io
from typing import Any

import pytest

from maivn_tools.files import Attachment
from maivn_tools.files.attachments import AttachmentSource
from maivn_tools.files.extra_extractors import (
    DocxTextExtractor,
    HtmlTextExtractor,
    PdfTextExtractor,
)
from maivn_tools.files.mime import DEFAULT_MIME_TYPE, classify_kind, detect_mime_type

PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 16


# MARK: Attachments


def test_inline_attachment_derives_type_size_and_checksum() -> None:
    attachment = Attachment(name='chart.bin', content=PNG, extras={'id': 'a-1'})
    assert attachment.source is AttachmentSource.INLINE
    assert attachment.mime_type == 'image/png'
    assert attachment.size == len(PNG)
    assert attachment.checksum == hashlib.sha256(PNG).hexdigest()
    assert attachment.kind == 'image'
    assert attachment.to_dict() == {
        'name': 'chart.bin',
        'mime_type': 'image/png',
        'source': 'inline',
        'url': None,
        'path': None,
        'size': len(PNG),
        'checksum': hashlib.sha256(PNG).hexdigest(),
        'kind': 'image',
        'extras': {'id': 'a-1'},
    }


def test_inline_attachment_keeps_explicit_metadata() -> None:
    attachment = Attachment(
        name='x.png',
        content=PNG,
        mime_type='application/x-custom',
        size=999,
        checksum='feed',
    )
    assert (attachment.mime_type, attachment.size, attachment.checksum) == (
        'application/x-custom',
        999,
        'feed',
    )


def test_empty_inline_content_is_allowed() -> None:
    attachment = Attachment(name='empty', content=b'')
    assert attachment.size == 0
    assert attachment.mime_type == DEFAULT_MIME_TYPE
    assert attachment.checksum == hashlib.sha256(b'').hexdigest()


@pytest.mark.parametrize(
    ('kwargs', 'source'),
    [
        ({'url': 'https://files.example.test/report.pdf'}, AttachmentSource.URL),
        ({'path': 'reports/report.pdf'}, AttachmentSource.PATH),
    ],
)
def test_reference_attachments_guess_type_from_name(
    kwargs: dict[str, Any], source: AttachmentSource
) -> None:
    attachment = Attachment(name='report.pdf', **kwargs)
    assert attachment.source is source
    assert attachment.mime_type == 'application/pdf'
    assert attachment.size is None
    assert attachment.checksum is None
    assert attachment.kind == 'pdf'


@pytest.mark.parametrize('kwargs', [{'url': 'https://x.test/blob'}, {'path': 'blob'}])
def test_reference_attachments_without_extension_keep_default(kwargs: dict[str, Any]) -> None:
    attachment = Attachment(name='blob', **kwargs)
    assert attachment.mime_type == DEFAULT_MIME_TYPE
    assert attachment.kind == 'other'


@pytest.mark.parametrize('kwargs', [{'url': 'https://x.test/a.pdf'}, {'path': 'a.pdf'}])
def test_reference_attachments_keep_explicit_mime(kwargs: dict[str, Any]) -> None:
    attachment = Attachment(name='a.pdf', mime_type='text/plain', **kwargs)
    assert attachment.mime_type == 'text/plain'


@pytest.mark.parametrize(
    ('kwargs', 'message'),
    [
        ({'name': '', 'content': b'x'}, 'Attachment.name is required'),
        ({'name': 'n'}, "exactly one of 'content', 'url', or 'path'"),
        ({'name': 'n', 'content': b'x', 'url': 'u'}, 'exactly one of'),
        ({'name': 'n', 'url': 'u', 'path': 'p'}, 'exactly one of'),
    ],
)
def test_attachment_validation(kwargs: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        Attachment(**kwargs)


# MARK: MIME detection


def test_detect_without_magic_or_filename_returns_default() -> None:
    assert detect_mime_type(b'plain words') == DEFAULT_MIME_TYPE
    assert detect_mime_type(b'') == DEFAULT_MIME_TYPE
    assert detect_mime_type(b'', filename='notes.txt') == 'text/plain'
    assert detect_mime_type(b'plain words', filename='archive.unknownext') == DEFAULT_MIME_TYPE


def test_magic_beats_filename() -> None:
    assert detect_mime_type(PNG, filename='photo.jpg') == 'image/png'


@pytest.mark.parametrize(
    ('mime', 'kind'),
    [
        ('application/pdf', 'pdf'),
        ('application/json', 'data'),
        ('application/zip', 'archive'),
        ('image/webp', 'image'),
        ('application/octet-stream', 'other'),
    ],
)
def test_classify_kind(mime: str, kind: str) -> None:
    assert classify_kind(mime) == kind


# MARK: HTML extractor


def test_html_extractor_collapses_blank_runs_and_skips_nested_head() -> None:
    html = (
        b'<html><head><title>Hidden</title><style>p{}</style></head><body>'
        b'<div>One</div><div></div><div></div><p>Two<br>Three</p>'
        b'<ul><li>A</li><li>B</li></ul><table><tr><td>Cell</td></tr></table>'
        b'</body></html>'
    )
    result = HtmlTextExtractor().extract(html, mime_type='application/xhtml+xml')
    assert result.text == 'One\n\nTwo\nThree\n\nA\n\nB\n\nCell'
    assert result.mime_type == 'text/plain'
    assert result.metadata == {'source_mime': 'application/xhtml+xml'}


def test_html_extractor_unbalanced_skip_end_tag_is_ignored() -> None:
    result = HtmlTextExtractor().extract('</script>café &amp; bar'.encode())
    assert result.text == 'café & bar'


# MARK: PDF extractor


def _pdf(*page_texts: str) -> bytes:
    """Build a minimal valid PDF with one Helvetica text line per page."""
    page_count = len(page_texts)
    kids = ' '.join(f'{3 + 2 * i} 0 R' for i in range(page_count))
    font_id = 3 + 2 * page_count
    objects: list[bytes] = [
        b'<< /Type /Catalog /Pages 2 0 R >>',
        f'<< /Type /Pages /Kids [{kids}] /Count {page_count} >>'.encode(),
    ]
    for index, text in enumerate(page_texts):
        content_id = 4 + 2 * index
        objects.append(
            f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] '
            f'/Resources << /Font << /F1 {font_id} 0 R >> >> '
            f'/Contents {content_id} 0 R >>'.encode()
        )
        stream = f'BT /F1 12 Tf 72 720 Td ({text}) Tj ET'.encode() if text else b''
        objects.append(f'<< /Length {len(stream)} >>\nstream\n'.encode() + stream + b'\nendstream')
    objects.append(b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>')
    out = io.BytesIO()
    out.write(b'%PDF-1.4\n')
    offsets: list[int] = []
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f'{number} 0 obj\n'.encode() + body + b'\nendobj\n')
    xref_at = out.tell()
    out.write(f'xref\n0 {len(objects) + 1}\n0000000000 65535 f \n'.encode())
    for offset in offsets:
        out.write(f'{offset:010d} 00000 n \n'.encode())
    trailer = f'trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n'
    out.write(f'{trailer}startxref\n{xref_at}\n%%EOF\n'.encode())
    return out.getvalue()


def test_pdf_extractor_joins_pages() -> None:
    result = PdfTextExtractor().extract(_pdf('Hello PDF', '', 'Third page'))
    assert result.text == 'Hello PDF\n\n\n\nThird page'
    assert result.mime_type == 'text/plain'
    assert result.metadata == {'page_count': 3, 'source_mime': 'application/pdf'}


def test_pdf_extractor_blank_document() -> None:
    result = PdfTextExtractor().extract(_pdf(''))
    assert result.text == ''
    assert result.metadata['page_count'] == 1


# MARK: DOCX extractor


def _docx(*paragraphs: str) -> bytes:
    docx = pytest.importorskip('docx')
    document = docx.Document()
    for paragraph in paragraphs:
        document.add_paragraph(paragraph)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def test_docx_extractor_skips_empty_paragraphs() -> None:
    data = _docx('Quarterly report', '', 'Revenue grew.')
    result = DocxTextExtractor().extract(data)
    assert result.text == 'Quarterly report\nRevenue grew.'
    assert result.mime_type == 'text/plain'
    assert result.metadata == {'paragraph_count': 3, 'source_mime': 'docx'}


def test_docx_extractor_reports_supplied_mime() -> None:
    mime = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
    result = DocxTextExtractor().extract(_docx('x'), mime_type=mime)
    assert result.metadata['source_mime'] == mime
