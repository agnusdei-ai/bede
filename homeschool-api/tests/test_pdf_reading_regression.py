"""PDF reading regression checks for the pypdf 7 upgrade.

pypdf is used in two places: narration PDFs (services/document_extraction.py,
text extracted with pypdf) and Practice Coach pages
(services/practice/upload_safety.py, checked with pypdf and drawn with
pdfium). These pin what each must keep doing across a pypdf major version:
the words come out, in page order, accented and non-Latin text survives, and
encrypted or damaged files are still refused rather than read.

Every PDF here is built in the test from sample text. None comes from a learner.
"""

from __future__ import annotations

import base64
import io

import pytest
from PIL import Image
from pypdf import PdfReader, PdfWriter

from services.document_extraction import UnsupportedNarrationFileError, extract_narration_text
from services.practice import upload_safety
from services.practice.upload_safety import PhotoRejected
from tests.test_document_extraction import _build_minimal_pdf, _build_multipage_pdf
from tests.test_practice_upload_safety import make_pdf


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


def _single_page_pdf(content: bytes, font: bytes) -> bytes:
    """One page with a single font and content stream, real xref table."""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 4 0 R >> >> "
        b"/MediaBox [0 0 300 200] /Contents 5 0 R >>",
        font,
        f"<< /Length {len(content)} >>\nstream\n".encode() + content + b"\nendstream",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{i} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = out.tell()
    n = len(objects) + 1
    out.write(f"xref\n0 {n}\n0000000000 65535 f \n".encode())
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {n} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode())
    return out.getvalue()


def _encrypted(raw: bytes, user_password: str) -> bytes:
    reader = PdfReader(io.BytesIO(raw))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    writer.encrypt(user_password, owner_password="owner-sample")
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


# ── narration PDFs ──────────────────────────────────────────────────────────

def test_narration_text_comes_out_word_for_word():
    text = extract_narration_text(
        "narration.pdf", _b64(_build_minimal_pdf("The heron waited by the cold river"))
    )
    assert "The heron waited by the cold river" in text


def test_narration_pages_come_out_in_page_order():
    pages = ["Alpha begins", "Bravo continues", "Charlie ends"]
    text = extract_narration_text("narration.pdf", _b64(_build_multipage_pdf(pages)))
    positions = [text.index(p) for p in pages]
    assert positions == sorted(positions), text


def test_accented_spanish_text_survives_extraction():
    # WinAnsiEncoding bytes for: El niño comió piña; ¡qué rico!
    sample = "El niño comió piña; ¡qué rico!"
    content = b"BT /F1 12 Tf 10 100 Td (" + sample.encode("cp1252") + b") Tj ET"
    font = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    text = extract_narration_text("narration.pdf", _b64(_single_page_pdf(content, font)))
    assert sample in text


def test_text_mapped_through_tounicode_survives_extraction():
    # A Type0 font whose ToUnicode CMap maps two-byte codes to Greek letters,
    # the way a word processor embeds characters outside WinAnsi.
    cmap = (
        b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
        b"/CMapName /Sample def 1 begincodespacerange <0000> <FFFF> endcodespacerange\n"
        b"3 beginbfchar <0001> <03B1> <0002> <03B2> <0003> <03B3> endbfchar\n"
        b"endcmap CMapName currentdict /CMap defineresource pop end end"
    )
    content = b"BT /F1 12 Tf 10 100 Td <000100020003> Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 4 0 R >> >> "
        b"/MediaBox [0 0 300 200] /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type0 /BaseFont /Sample /Encoding /Identity-H "
        b"/DescendantFonts [7 0 R] /ToUnicode 6 0 R >>",
        f"<< /Length {len(content)} >>\nstream\n".encode() + content + b"\nendstream",
        f"<< /Length {len(cmap)} >>\nstream\n".encode() + cmap + b"\nendstream",
        b"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /Sample "
        b"/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> /DW 500 >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{i} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = out.tell()
    n = len(objects) + 1
    out.write(f"xref\n0 {n}\n0000000000 65535 f \n".encode())
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {n} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode())
    text = extract_narration_text("narration.pdf", _b64(out.getvalue()))
    assert "αβγ" in text


@pytest.mark.parametrize("user_password", ["sample-secret", ""])
def test_an_encrypted_narration_pdf_is_refused(user_password):
    raw = _encrypted(_build_minimal_pdf("Hidden text"), user_password)
    with pytest.raises(UnsupportedNarrationFileError):
        extract_narration_text("narration.pdf", _b64(raw))


@pytest.mark.parametrize("damage", ["truncated", "broken_xref", "garbage_body"])
def test_a_damaged_narration_pdf_is_refused_not_half_read(damage):
    raw = _build_minimal_pdf("Readable text")
    if damage == "truncated":
        raw = raw[: len(raw) // 2]
    elif damage == "broken_xref":
        # Damage the table only; "startxref" further down stays intact.
        raw = raw.replace(b"endobj\nxref\n", b"endobj\nxrex\n")
    else:
        raw = b"%PDF-1.4\n" + b"\x00\xff" * 200 + b"\n%%EOF"
    with pytest.raises(UnsupportedNarrationFileError):
        extract_narration_text("narration.pdf", _b64(raw))


# ── Practice Coach pages ────────────────────────────────────────────────────

def _blueish(png: bytes) -> tuple[int, int, int]:
    img = Image.open(io.BytesIO(png)).convert("RGB")
    return img.getpixel((img.width // 2, img.height // 2))


@pytest.mark.asyncio
async def test_practice_pages_are_drawn_in_page_order():
    # "jpeg" pages are dark blue (10, 40, 160); "raw" pages light blue (90, 140, 200).
    # Not a palindrome, so pages drawn in reverse order give a different answer.
    raw = make_pdf(("jpeg", "jpeg", "raw"))
    pages = await upload_safety.prepare_pages([_b64(raw)])
    assert len(pages) == 3
    colours = [_blueish(base64.b64decode(data)) for _, data in pages]
    dark = [c[0] < 50 for c in colours]
    assert dark == [True, True, False], colours


@pytest.mark.asyncio
@pytest.mark.parametrize("user_password", ["sample-secret", ""])
async def test_an_encrypted_practice_pdf_is_refused(user_password):
    raw = _encrypted(make_pdf(("jpeg",)), user_password)
    with pytest.raises(PhotoRejected):
        await upload_safety.prepare_pages([_b64(raw)])


@pytest.mark.asyncio
async def test_a_truncated_practice_pdf_is_refused():
    raw = make_pdf(("jpeg", "raw"))
    with pytest.raises(PhotoRejected):
        await upload_safety.prepare_pages([_b64(raw[: len(raw) // 2])])
