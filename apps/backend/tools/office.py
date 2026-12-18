"""Excel and Word packages with the standard library. Documents are untrusted input.

Packages are read from memory, never extracted. Entry counts, sizes and compression ratios
are bounded, and XML with a DOCTYPE is refused. Edits replace only the bytes of one cell,
text node or inserted paragraph, then rebuild the package with every other part unchanged.
The edited package is parsed again before it is returned.
"""

import io
import math
import re
import zipfile
from dataclasses import dataclass
from html import escape, unescape
from xml.etree import ElementTree

from .policy import Unsupported

MAX_ENTRIES = 2000
MAX_PART = 25 * 1024 * 1024
MAX_TOTAL = 60 * 1024 * 1024
MAX_RATIO = 200
MAX_CELLS = 20_000
MAX_TEXT = 32_767
MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
WORD = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_REF = re.compile(r"([A-Z]{1,3})([1-9][0-9]{0,6})")


class Package:
    """Bounded in-memory view of an OOXML zip package."""

    def __init__(self, data: bytes) -> None:
        if type(data) is not bytes:
            raise Unsupported("Expected document bytes")
        try:
            archive = zipfile.ZipFile(io.BytesIO(data))
            infos = archive.infolist()
        except (zipfile.BadZipFile, ValueError, OSError):
            raise Unsupported("This is not a valid Office document") from None
        if len(infos) > MAX_ENTRIES:
            raise Unsupported("The document has too many parts")
        total = 0
        names = set()
        for info in infos:
            name = info.filename
            if name.startswith(("/", "\\")) or ".." in name.split("/") or name in names:
                raise Unsupported("The document has an invalid part name")
            names.add(name)
            total += info.file_size
            if info.file_size > MAX_PART or total > MAX_TOTAL:
                raise Unsupported("The document expands beyond the size limit")
            if info.compress_size and info.file_size / info.compress_size > MAX_RATIO:
                raise Unsupported("The document is compressed suspiciously")
            if info.flag_bits & 0x1:
                raise Unsupported("Encrypted documents are not supported")
        self._archive = archive
        self.infos = infos
        self.names = names

    def read(self, name: str) -> bytes:
        if name not in self.names:
            raise Unsupported("The document is missing a required part")
        try:
            with self._archive.open(name) as stream:
                data = stream.read(MAX_PART + 1)
        except (zipfile.BadZipFile, OSError, RuntimeError, ValueError):
            raise Unsupported("The document has a damaged part") from None
        if len(data) > MAX_PART:
            raise Unsupported("The document expands beyond the size limit")
        return data

    def xml(self, name: str) -> ElementTree.Element:
        return parse_xml(self.read(name))

    def replace(self, name: str, data: bytes) -> bytes:
        """New package bytes with one part replaced and all others copied unchanged."""
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w") as target:
            for info in self.infos:
                content = data if info.filename == name else self.read(info.filename)
                target.writestr(info, content, compress_type=info.compress_type)
        return output.getvalue()


def parse_xml(data: bytes) -> ElementTree.Element:
    head = data[:4096].lower()
    if b"<!doctype" in head or b"<!entity" in data.lower():
        raise Unsupported("Documents with DTDs or entities are refused")
    try:
        return ElementTree.fromstring(data)
    except ElementTree.ParseError:
        raise Unsupported("The document contains malformed XML") from None


def _relationships(package: Package, part: str) -> dict[str, str]:
    folder, _, file = part.rpartition("/")
    rels = f"{folder}/_rels/{file}.rels" if folder else f"_rels/{file}.rels"
    result = {}
    for item in package.xml(rels).findall(f"{{{PKG_REL}}}Relationship"):
        target = item.get("Target", "")
        if item.get("TargetMode") == "External":
            continue
        if target.startswith("/"):
            path = target.lstrip("/")
        else:
            pieces = (folder.split("/") if folder else []) + target.split("/")
            stack: list[str] = []
            for piece in pieces:
                if piece == "..":
                    if not stack:
                        raise Unsupported("The document has an invalid relationship")
                    stack.pop()
                elif piece not in ("", "."):
                    stack.append(piece)
            path = "/".join(stack)
        result[item.get("Id", "")] = path
    return result


# Excel -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Sheet:
    name: str
    part: str


def _main_part(package: Package, kind: str) -> str:
    rels = package.xml("_rels/.rels")
    for item in rels.findall(f"{{{PKG_REL}}}Relationship"):
        if item.get("Type", "").endswith("/officeDocument"):
            return item.get("Target", "").lstrip("/")
    raise Unsupported(f"This is not {kind} document")


def sheets(package: Package) -> list[Sheet]:
    workbook = _main_part(package, "an Excel")
    if not workbook.endswith(".xml") or "/" not in workbook:
        raise Unsupported("This is not an Excel workbook")
    root = package.xml(workbook)
    if root.tag != f"{{{MAIN}}}workbook":
        raise Unsupported("This is not an Excel workbook")
    targets = _relationships(package, workbook)
    found = []
    for sheet in root.iter(f"{{{MAIN}}}sheet"):
        part = targets.get(sheet.get(f"{{{REL}}}id", ""))
        if part and part in package.names:
            found.append(Sheet(sheet.get("name", ""), part))
    if not found:
        raise Unsupported("The workbook has no worksheets")
    return found


def _shared_strings(package: Package, workbook_part: str) -> list[str]:
    for target in _relationships(package, workbook_part).values():
        if target.endswith("sharedStrings.xml"):
            root = package.xml(target)
            return [
                "".join(node.text or "" for node in item.iter(f"{{{MAIN}}}t"))
                for item in root.findall(f"{{{MAIN}}}si")
            ]
    return []


def _sheet(package: Package, name: str | None) -> Sheet:
    available = sheets(package)
    if name is None:
        return available[0]
    for sheet in available:
        if sheet.name == name:
            return sheet
    raise Unsupported("The workbook has no sheet with that name")


def read_cells(data: bytes, sheet: str | None = None) -> dict[str, str | float | bool]:
    """Cell values of one sheet. Formulas return their cached value."""
    package = Package(data)
    target = _sheet(package, sheet)
    workbook = _main_part(package, "an Excel")
    strings = _shared_strings(package, workbook)
    cells: dict[str, str | float | bool] = {}
    for cell in package.xml(target.part).iter(f"{{{MAIN}}}c"):
        if len(cells) >= MAX_CELLS:
            raise Unsupported("The sheet has too many cells")
        ref = cell.get("r", "")
        kind = cell.get("t", "n")
        value = cell.find(f"{{{MAIN}}}v")
        text = value.text if value is not None else None
        if kind == "inlineStr":
            cells[ref] = "".join(node.text or "" for node in cell.iter(f"{{{MAIN}}}t"))
        elif text is None:
            continue
        elif kind == "s":
            try:
                cells[ref] = strings[int(text)]
            except (ValueError, IndexError):
                raise Unsupported("The sheet references a missing shared string") from None
        elif kind == "b":
            cells[ref] = text == "1"
        elif kind in ("str", "e"):
            cells[ref] = text
        else:
            try:
                cells[ref] = float(text)
            except ValueError:
                raise Unsupported("The sheet has an invalid number") from None
    return cells


def _column_number(letters: str) -> int:
    number = 0
    for letter in letters:
        number = number * 26 + ord(letter) - 64
    return number


def _cell_xml(ref: str, value: str | float, style: str | None) -> str:
    style_attr = f' s="{style}"' if style is not None else ""
    if isinstance(value, str):
        return (
            f'<c r="{ref}"{style_attr} t="inlineStr"><is>'
            f'<t xml:space="preserve">{escape(value, quote=False)}</t></is></c>'
        )
    return f'<c r="{ref}"{style_attr}><v>{repr(float(value)) if value % 1 else int(value)}</v></c>'


def set_cell(data: bytes, ref: str, value: str | float, sheet: str | None = None) -> bytes:
    """Set one constant cell. Formula cells, merged ranges and tables are not edited."""
    match = _REF.fullmatch(ref) if type(ref) is str else None
    if not match or _column_number(match[1]) > 16_384 or int(match[2]) > 1_048_576:
        raise Unsupported("Enter a cell reference such as B4")
    if type(value) is str:
        if len(value) > MAX_TEXT or not all(ch.isprintable() or ch in "\t\n" for ch in value):
            raise Unsupported(f"Cell text must be up to {MAX_TEXT} printable characters")
    elif type(value) not in (int, float) or not math.isfinite(value):
        raise Unsupported("Cell values must be text or finite numbers")
    package = Package(data)
    target = _sheet(package, sheet)
    raw = package.read(target.part)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise Unsupported("The sheet is not UTF-8 XML") from None
    root = parse_xml(raw)
    # Edits match unprefixed SpreadsheetML elements, as Excel writes them.
    if root.find(f"{{{MAIN}}}sheetData") is None or not re.search(r"<worksheet[\s>]", text):
        raise Unsupported("This sheet uses a layout that cannot be edited safely")
    for merge in root.iter(f"{{{MAIN}}}mergeCell"):
        if ref in _expand(merge.get("ref", "")):
            raise Unsupported("Merged cells are not edited")
    row_number = int(match[2])
    cell_pattern = re.compile(rf'<c\s[^>]*?\br="{ref}"[^>]*?(?:/>|>.*?</c>)', re.DOTALL)
    existing = cell_pattern.search(text)
    if existing:
        if re.search(r"<f[\s>/]", existing[0]):
            raise Unsupported("Formula cells are not edited")
        style = re.search(r'\bs="(\d+)"', existing[0].split(">", 1)[0])
        new = _cell_xml(ref, value, style[1] if style else None)
        text = text[: existing.start()] + new + text[existing.end() :]
    else:
        new = _cell_xml(ref, value, None)
        row_pattern = re.compile(
            rf'<row\s[^>]*?\br="{row_number}"[^>]*?(?:/>|>.*?</row>)', re.DOTALL
        )
        row = row_pattern.search(text)
        if row:
            body = row[0]
            if body.endswith("/>"):
                replacement = body[:-2] + ">" + new + "</row>"
            else:
                position = len(body) - len("</row>")
                for other in re.finditer(r'<c\s[^>]*?\br="([A-Z]+)\d+"', body):
                    if _column_number(other[1]) > _column_number(match[1]):
                        position = other.start()
                        break
                replacement = body[:position] + new + body[position:]
            text = text[: row.start()] + replacement + text[row.end() :]
        else:
            new_row = f'<row r="{row_number}">{new}</row>'
            position = None
            for other in re.finditer(r'<row\s[^>]*?\br="(\d+)"', text):
                if int(other[1]) > row_number:
                    position = other.start()
                    break
            if position is None:
                empty = re.search(r"<sheetData\s*/>", text)
                if empty:
                    text = (
                        text[: empty.start()]
                        + f"<sheetData>{new_row}</sheetData>"
                        + text[empty.end() :]
                    )
                    position = -1
                else:
                    position = text.index("</sheetData>")
            if position != -1:
                text = text[:position] + new_row + text[position:]
    result = package.replace(target.part, text.encode("utf-8"))
    if read_cells(result, target.name).get(ref) != (value if type(value) is str else float(value)):
        raise Unsupported("The edit could not be verified")
    return result


def _expand(area: str) -> set[str]:
    match = re.fullmatch(r"([A-Z]+)(\d+):([A-Z]+)(\d+)", area)
    if not match:
        return set()
    first, last = _column_number(match[1]), _column_number(match[3])
    top, bottom = int(match[2]), int(match[4])
    if (last - first + 1) * (bottom - top + 1) > MAX_CELLS:
        return set()
    cells = set()
    for column in range(first, last + 1):
        letters = ""
        number = column
        while number:
            number, remainder = divmod(number - 1, 26)
            letters = chr(65 + remainder) + letters
        cells.update(f"{letters}{row}" for row in range(top, bottom + 1))
    return cells


# Word --------------------------------------------------------------------------------


def _document_part(package: Package) -> str:
    part = _main_part(package, "a Word")
    if part not in package.names or not part.endswith(".xml"):
        raise Unsupported("This is not a Word document")
    return part


def paragraphs(data: bytes) -> list[str]:
    package = Package(data)
    root = package.xml(_document_part(package))
    if root.tag != f"{{{WORD}}}document":
        raise Unsupported("This is not a Word document")
    body = root.find(f"{{{WORD}}}body")
    if body is None:
        raise Unsupported("The document has no body")
    found = []
    for paragraph in body.iter(f"{{{WORD}}}p"):
        pieces = []
        for node in paragraph.iter():
            if node.tag == f"{{{WORD}}}t":
                pieces.append(node.text or "")
            elif node.tag == f"{{{WORD}}}tab":
                pieces.append("\t")
            elif node.tag in (f"{{{WORD}}}br", f"{{{WORD}}}cr"):
                pieces.append("\n")
        found.append("".join(pieces))
    return found


def _word_text(data: bytes) -> tuple[Package, str, str]:
    package = Package(data)
    part = _document_part(package)
    raw = package.read(part)
    root = parse_xml(raw)
    if root.tag != f"{{{WORD}}}document":
        raise Unsupported("This is not a Word document")
    text = raw.decode("utf-8")
    if not re.search(r'xmlns:w="' + re.escape(WORD) + '"', text):
        raise Unsupported("This document uses an unusual layout that cannot be edited safely")
    return package, part, text


def _check_text(value: str, *, allow_empty: bool = False) -> None:
    if type(value) is not str or (not value and not allow_empty) or len(value) > 5000:
        raise Unsupported("Enter up to 5000 characters")
    if not value.isprintable():
        raise Unsupported("Use printable text on a single line")


def replace_text(data: bytes, old: str, new: str) -> bytes:
    """Replace text that occurs exactly once and lies inside a single formatting run."""
    _check_text(old)
    _check_text(new, allow_empty=True)
    package, part, text = _word_text(data)
    if sum(paragraph.count(old) for paragraph in paragraphs(data)) != 1:
        raise Unsupported("The text must appear exactly once in the document")
    nodes = list(re.finditer(r"<w:t(\s[^>]*)?>([^<]*)</w:t>", text))
    hits = [node for node in nodes if unescape(node[2]).count(old) == 1]
    if len(hits) != 1:
        raise Unsupported("The text spans formatting runs and cannot be replaced safely")
    node = hits[0]
    updated = unescape(node[2]).replace(old, new)
    element = f'<w:t xml:space="preserve">{escape(updated, quote=False)}</w:t>'
    result = package.replace(part, (text[: node.start()] + element + text[node.end() :]).encode())
    if sum(paragraph.count(new) for paragraph in paragraphs(result)) < (1 if new else 0):
        raise Unsupported("The edit could not be verified")
    return result


def append_paragraph(data: bytes, value: str) -> bytes:
    _check_text(value)
    package, part, text = _word_text(data)
    paragraph = (
        f'<w:p><w:r><w:t xml:space="preserve">{escape(value, quote=False)}</w:t></w:r></w:p>'
    )
    end = text.rfind("</w:body>")
    section = text.rfind("<w:sectPr", 0, end)
    last_paragraph = text.rfind("</w:p>", 0, end)
    if end < 0:
        raise Unsupported("The document has no body")
    position = section if section > last_paragraph else end
    result = package.replace(part, (text[:position] + paragraph + text[position:]).encode())
    if value not in paragraphs(result):
        raise Unsupported("The edit could not be verified")
    return result
