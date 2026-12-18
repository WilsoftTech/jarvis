"""PDF text extraction in a short-lived worker process. Needs the documents extra.

PDFs are untrusted input. The parent sends bytes on stdin and kills the worker after a
deadline, so a malformed file cannot hang or grow the caller. The worker reads no path,
writes no file and returns bounded JSON.
"""

import io
import json
import os
import subprocess
import sys
from pathlib import Path

from .policy import Unsupported

MAX_PDF = 10 * 1024 * 1024
MAX_PAGES = 200
MAX_CHARACTERS = 2_000_000
DEADLINE_SECONDS = 30
ROOT = Path(__file__).resolve().parents[3]
_ERRORS = {
    3: "PDF support needs the documents extra",
    4: "Encrypted PDFs are not supported",
    5: "The PDF has too many pages",
    6: "The PDF could not be read",
}


def extract_text(data: bytes) -> list[str]:
    """Text of each page, in order. Layout, images and scanned pages are not recovered."""
    if type(data) is not bytes or not data.startswith(b"%PDF-") or len(data) > MAX_PDF:
        raise Unsupported("Expected a PDF of up to 10 MiB")
    try:
        completed = subprocess.run(
            [sys.executable, "-B", "-E", "-s", "-m", "apps.backend.tools.pdf"],
            check=False,
            input=data,
            capture_output=True,
            timeout=DEADLINE_SECONDS,
            cwd=ROOT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            # The worker reads untrusted files. JARVIS settings and tokens stay behind.
            env={k: v for k, v in os.environ.items() if not k.upper().startswith("JARVIS")},
        )
    except subprocess.TimeoutExpired:
        raise Unsupported("Reading the PDF took too long") from None
    except OSError:
        raise Unsupported("The PDF worker could not start") from None
    if completed.returncode in _ERRORS:
        raise Unsupported(_ERRORS[completed.returncode])
    if completed.returncode != 0 or len(completed.stdout) > MAX_CHARACTERS * 6:
        raise Unsupported("The PDF could not be read")
    try:
        pages = json.loads(completed.stdout)
    except ValueError:
        raise Unsupported("The PDF could not be read") from None
    if type(pages) is not list or not all(type(page) is str for page in pages):
        raise Unsupported("The PDF could not be read")
    return pages


def _work() -> int:
    data = sys.stdin.buffer.read(MAX_PDF + 1)
    if len(data) > MAX_PDF:
        return 6
    try:
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError
    except ImportError:
        return 3
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            return 4
        if len(reader.pages) > MAX_PAGES:
            return 5
        pages = []
        total = 0
        for page in reader.pages:
            text = page.extract_text() or ""
            total += len(text)
            if total > MAX_CHARACTERS:
                return 6
            pages.append(text)
    except (PdfReadError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return 6
    sys.stdout.write(json.dumps(pages))
    return 0


if __name__ == "__main__":
    raise SystemExit(_work())
