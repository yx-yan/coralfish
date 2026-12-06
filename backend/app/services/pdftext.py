"""Text of a PDF in a project folder, so agents and the Files preview can read uploaded papers.

pdfminer.six (pure Python, MIT) reads the text layer page by page and infers word spaces from glyph
positions, which LaTeX output needs; each page starts with a `--- page N ---` line so an agent can cite
pages. Scanned PDFs have no text layer: the result says so instead of being empty, and
no OCR is attempted. Extraction is bounded (pages and characters) and cached per file version.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path

log = logging.getLogger("coralfish.pdftext")

MAX_PAGES = 300
MAX_CHARS = 2_000_000
NO_TEXT = (
    "[This PDF has no extractable text layer (it may be a scanned document). Coralfish does not run OCR; "
    "ask the human for a text version.]"
)

_cache: dict[Path, tuple[int, int, str]] = {}
_lock = threading.Lock()
_CACHE_ENTRIES = 64


class PdfTextError(Exception):
    """The file could not be read as a PDF (damaged, or encrypted with a password)."""


def extract(path: Path) -> str:
    """The PDF's text, with page markers. Cached until the file's size or modification time changes."""
    st = path.stat()
    with _lock:
        hit = _cache.get(path)
    if hit and hit[0] == st.st_mtime_ns and hit[1] == st.st_size:
        return hit[2]
    text = _extract(path)
    with _lock:
        if len(_cache) >= _CACHE_ENTRIES:
            _cache.pop(next(iter(_cache)))
        _cache[path] = (st.st_mtime_ns, st.st_size, text)
    return text


def _extract(path: Path) -> str:
    # Imported on first use: most projects never read a PDF.
    from pdfminer.high_level import extract_pages
    from pdfminer.layout import LTTextContainer
    from pdfminer.pdfdocument import PDFPasswordIncorrect

    parts: list[str] = []
    size = 0
    found = False
    try:
        for i, layout in enumerate(extract_pages(path), start=1):
            if i > MAX_PAGES:
                parts.append(f"[Stopped after page {MAX_PAGES}: page limit reached; the PDF has more pages.]")
                break
            body = "".join(el.get_text() for el in layout if isinstance(el, LTTextContainer)).strip()
            found = found or bool(body)
            chunk = f"--- page {i} ---\n{body}\n"
            parts.append(chunk)
            size += len(chunk)
            if size >= MAX_CHARS:
                parts.append(f"[Stopped after page {i}: text limit reached.]")
                break
    except PDFPasswordIncorrect as e:
        raise PdfTextError("This PDF is protected with a password.") from e
    except Exception as e:  # noqa: BLE001 - the parser raises many types on damaged files
        log.info("PDF text extraction failed for %s: %s", path.name, e)
        raise PdfTextError("This PDF could not be read (it may be damaged).") from e
    return "\n".join(parts)[:MAX_CHARS] if found else NO_TEXT
