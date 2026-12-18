"""Offline Excel, Word and PDF tests on synthetic fixtures."""

import importlib.util
import io
import zipfile

import pytest

from apps.backend.tools import office, pdf
from apps.backend.tools.policy import Unsupported
from scripts import tool_fixtures

SHEET = "xl/worksheets/sheet1.xml"
HAS_PYPDF = importlib.util.find_spec("pypdf") is not None


def parts(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def test_reads_workbook_values_and_sheets():
    data = tool_fixtures.workbook()
    assert [sheet.name for sheet in office.sheets(office.Package(data))] == ["Budget", "Notes"]
    cells = office.read_cells(data)
    assert cells["A1"] == "Item" and cells["B2"] == 1200.0 and cells["B3"] == 350.5
    assert cells["B5"] == 1550.5 and cells["D1"] == "Budget title"
    assert office.read_cells(data, "Notes") == {}
    with pytest.raises(Unsupported):
        office.read_cells(data, "Missing")


def test_sets_cells_and_preserves_other_parts():
    original = tool_fixtures.workbook()
    edited = office.set_cell(original, "B2", 1300)
    edited = office.set_cell(edited, "C2", "paid")  # New cell in an existing row.
    edited = office.set_cell(edited, "A4", "Travel & <misc>")  # New row between rows.
    edited = office.set_cell(edited, "A9", 2.25)  # New row after all rows.
    edited = office.set_cell(edited, "A1", "Notes start", "Notes")  # Empty sheet.
    cells = office.read_cells(edited)
    assert cells["B2"] == 1300.0 and cells["C2"] == "paid"
    assert cells["A4"] == "Travel & <misc>" and cells["A9"] == 2.25
    assert office.read_cells(edited, "Notes") == {"A1": "Notes start"}
    before, after = parts(original), parts(edited)
    assert before.keys() == after.keys()
    changed = {name for name in before if before[name] != after[name]}
    assert changed == {SHEET, "xl/worksheets/sheet2.xml"}
    text = after[SHEET].decode()
    assert text.index('r="2"') < text.index('r="3"') < text.index('r="4"') < text.index('r="5"')
    assert text.index('r="B2"') < text.index('r="C2"')


@pytest.mark.parametrize(
    ("ref", "value"),
    [
        ("B5", 1),  # Formula
        ("E1", "x"),  # Merged range
        ("b2", 1),
        ("A0", 1),
        ("XFE1", 1),
        ("B2", float("nan")),
        ("B2", float("inf")),
        ("B2", True),
        ("B2", None),
        ("B2", "bell\x07"),
        ("B2", "x" * 32_768),
    ],
)
def test_refuses_unsafe_cell_edits(ref, value):
    with pytest.raises(Unsupported):
        office.set_cell(tool_fixtures.workbook(), ref, value)


def test_reads_and_edits_word_documents():
    original = tool_fixtures.document()
    assert office.paragraphs(original) == ["Quarterly report", "Status: draft", "Split phrase"]
    edited = office.replace_text(original, "draft", "final & approved")
    edited = office.append_paragraph(edited, "Reviewed <by> ops")
    assert office.paragraphs(edited) == [
        "Quarterly report",
        "Status: final & approved",
        "Split phrase",
        "Reviewed <by> ops",
    ]
    text = parts(edited)["word/document.xml"].decode()
    assert text.index("Reviewed") < text.index("<w:sectPr") and "<w:b/>" in text
    assert {n for n, d in parts(original).items() if parts(edited)[n] != d} == {"word/document.xml"}
    for old in ("Split phrase", "missing", ""):
        with pytest.raises(Unsupported):
            office.replace_text(original, old, "x")
    with pytest.raises(Unsupported):
        office.replace_text(office.append_paragraph(original, "draft"), "draft", "x")
    with pytest.raises(Unsupported):
        office.append_paragraph(original, "two\nlines")
    with pytest.raises(Unsupported):
        office.paragraphs(tool_fixtures.workbook())
    with pytest.raises(Unsupported):
        office.read_cells(original)


def _package(parts: dict[str, bytes], method=zipfile.ZIP_DEFLATED) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", method) as archive:
        for name, data in parts.items():
            archive.writestr(name, data)
    return output.getvalue()


def test_refuses_hostile_packages(monkeypatch):
    for data in (b"not a zip", b"", "text"):
        with pytest.raises(Unsupported):
            office.Package(data)
    bomb = _package({"_rels/.rels": b"<a/>", "big.xml": b"\x00" * (5 * 1024 * 1024)})
    with pytest.raises(Unsupported):
        office.Package(bomb)
    entity = parts(tool_fixtures.document())
    entity["word/document.xml"] = (
        b'<?xml version="1.0"?><!DOCTYPE d [<!ENTITY x "y">]>' + entity["word/document.xml"][56:]
    )
    with pytest.raises(Unsupported):
        office.paragraphs(_package(entity))
    traversal = _package({"../evil.xml": b"<a/>", "_rels/.rels": b"<a/>"})
    with pytest.raises(Unsupported):
        office.Package(traversal)
    monkeypatch.setattr(office, "MAX_ENTRIES", 3)
    with pytest.raises(Unsupported):
        office.Package(tool_fixtures.workbook())


@pytest.mark.skipif(not HAS_PYPDF, reason="documents extra not installed")
def test_extracts_pdf_text_in_a_worker():
    pages = pdf.extract_text(tool_fixtures.pdf(["Invoice 42 (draft)", "Total due: 99"]))
    assert len(pages) == 2 and "Invoice 42 (draft)" in pages[0] and "Total due" in pages[1]
    with pytest.raises(Unsupported):
        pdf.extract_text(b"%PDF-1.4\nthis is not really a pdf")


@pytest.mark.skipif(HAS_PYPDF, reason="documents extra installed")
def test_pdf_without_the_extra_is_reported():
    with pytest.raises(Unsupported, match="documents extra"):
        pdf.extract_text(tool_fixtures.pdf(["x"]))


def test_pdf_worker_does_not_inherit_jarvis_settings(monkeypatch):
    seen = {}

    def capture(*args, **kwargs):
        seen.update(kwargs["env"])
        raise pdf.subprocess.TimeoutExpired("worker", 30)

    monkeypatch.setenv("JARVIS_API_TOKEN", "synthetic-token")
    monkeypatch.setattr(pdf.subprocess, "run", capture)
    with pytest.raises(Unsupported):
        pdf.extract_text(tool_fixtures.pdf(["x"]))
    assert seen and not any(key.upper().startswith("JARVIS") for key in seen)


def test_pdf_input_checks_and_deadline(monkeypatch):
    for data in (b"", b"PK\x03\x04", "text", b"%PDF-" + b"0" * (10 * 1024 * 1024)):
        with pytest.raises(Unsupported):
            pdf.extract_text(data)

    def hang(*args, **kwargs):
        raise pdf.subprocess.TimeoutExpired("worker", 30)

    monkeypatch.setattr(pdf.subprocess, "run", hang)
    with pytest.raises(Unsupported, match="too long"):
        pdf.extract_text(tool_fixtures.pdf(["x"]))
