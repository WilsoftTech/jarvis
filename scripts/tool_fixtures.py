"""Synthetic Excel, Word and PDF fixtures built with the standard library."""

import io
import zipfile

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
WORD = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
OFFICE_DOCUMENT = f"{REL}/officeDocument"
HEADER = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'


def _zip(parts: dict[str, str]) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in parts.items():
            # A fixed timestamp keeps fixtures byte-identical between calls.
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            archive.writestr(info, text, compress_type=zipfile.ZIP_DEFLATED)
    return output.getvalue()


def _types(overrides: dict[str, str]) -> str:
    items = "".join(
        f'<Override PartName="/{name}" ContentType="{kind}"/>' for name, kind in overrides.items()
    )
    return (
        HEADER + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>' + items + "</Types>"
    )


def _rels(targets: dict[str, tuple[str, str]]) -> str:
    items = "".join(
        f'<Relationship Id="{key}" Type="{kind}" Target="{target}"/>'
        for key, (kind, target) in targets.items()
    )
    return HEADER + f'<Relationships xmlns="{PKG}">{items}</Relationships>'


def workbook() -> bytes:
    """Budget sheet with shared strings, numbers, a formula and a merged range."""
    sheet_kind = "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"
    strings = ["Item", "Amount", "Rent", "Food", "Budget title"]
    return _zip(
        {
            "[Content_Types].xml": _types(
                {
                    "xl/workbook.xml": "application/vnd.openxmlformats-officedocument."
                    "spreadsheetml.sheet.main+xml",
                    "xl/worksheets/sheet1.xml": sheet_kind,
                    "xl/worksheets/sheet2.xml": sheet_kind,
                    "xl/sharedStrings.xml": "application/vnd.openxmlformats-officedocument."
                    "spreadsheetml.sharedStrings+xml",
                }
            ),
            "_rels/.rels": _rels({"rId1": (OFFICE_DOCUMENT, "xl/workbook.xml")}),
            "xl/workbook.xml": HEADER + f'<workbook xmlns="{MAIN}" xmlns:r="{REL}"><sheets>'
            '<sheet name="Budget" sheetId="1" r:id="rId1"/>'
            '<sheet name="Notes" sheetId="2" r:id="rId2"/></sheets></workbook>',
            "xl/_rels/workbook.xml.rels": _rels(
                {
                    "rId1": (f"{REL}/worksheet", "worksheets/sheet1.xml"),
                    "rId2": (f"{REL}/worksheet", "worksheets/sheet2.xml"),
                    "rId3": (f"{REL}/sharedStrings", "sharedStrings.xml"),
                }
            ),
            "xl/sharedStrings.xml": HEADER
            + f'<sst xmlns="{MAIN}" count="{len(strings)}" uniqueCount="{len(strings)}">'
            + "".join(f"<si><t>{text}</t></si>" for text in strings)
            + "</sst>",
            "xl/worksheets/sheet1.xml": HEADER + f'<worksheet xmlns="{MAIN}"><sheetData>'
            '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c>'
            '<c r="D1" t="s"><v>4</v></c></row>'
            '<row r="2"><c r="A2" t="s"><v>2</v></c><c r="B2"><v>1200</v></c></row>'
            '<row r="3"><c r="A3" t="s"><v>3</v></c><c r="B3"><v>350.5</v></c></row>'
            '<row r="5"><c r="B5"><f>SUM(B2:B3)</f><v>1550.5</v></c></row>'
            '</sheetData><mergeCells count="1"><mergeCell ref="D1:E1"/></mergeCells>'
            "</worksheet>",
            "xl/worksheets/sheet2.xml": HEADER
            + f'<worksheet xmlns="{MAIN}"><sheetData/></worksheet>',
        }
    )


def document() -> bytes:
    """Report with a plain run, a bold run and a phrase split across runs."""
    return _zip(
        {
            "[Content_Types].xml": _types(
                {
                    "word/document.xml": "application/vnd.openxmlformats-officedocument."
                    "wordprocessingml.document.main+xml"
                }
            ),
            "_rels/.rels": _rels({"rId1": (OFFICE_DOCUMENT, "word/document.xml")}),
            "word/document.xml": HEADER + f'<w:document xmlns:w="{WORD}"><w:body>'
            "<w:p><w:r><w:t>Quarterly report</w:t></w:r></w:p>"
            '<w:p><w:r><w:t xml:space="preserve">Status: </w:t></w:r>'
            "<w:r><w:rPr><w:b/></w:rPr><w:t>draft</w:t></w:r></w:p>"
            '<w:p><w:r><w:t xml:space="preserve">Split </w:t></w:r>'
            "<w:r><w:t>phrase</w:t></w:r></w:p>"
            "<w:sectPr/></w:body></w:document>",
        }
    )


def _pdf_string(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def pdf(pages: list[str]) -> bytes:
    """Unencrypted PDF with one line of Helvetica text per page."""
    count = len(pages)
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids ["
        + " ".join(f"{4 + index * 2} 0 R" for index in range(count))
        + f"] /Count {count} >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    for index, text in enumerate(pages):
        stream = f"BT /F1 12 Tf 72 720 Td ({_pdf_string(text)}) Tj ET".encode("latin-1")
        objects.append(
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {5 + index * 2} 0 R >>"
        )
        objects.append(
            f"<< /Length {len(stream)} >>\nstream\n" + stream.decode("latin-1") + "\nendstream"
        )
    output = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(output))
        output += f"{number} 0 obj\n{body}\nendobj\n".encode("latin-1")
    xref = len(output)
    output += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        output += f"{offset:010d} 00000 n \n".encode()
    output += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    ).encode()
    return bytes(output)
