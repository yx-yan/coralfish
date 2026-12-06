"""PDF uploads: agents and the Files preview read their text (app/services/pdftext.py)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from conftest import Harness

from app.services import pdftext
from app.services.workspace import Workspace, WorkspaceError
from app.tools import TOOLS, ToolExecutor


def make_pdf(pages: list[str]) -> bytes:
    """A minimal valid PDF with one line of Helvetica text per page ('' = a page with no text)."""
    n = len(pages)
    font = 3 + 2 * n
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>"]
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(n))
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode())
    for i, text in enumerate(pages):
        objs.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {4 + 2 * i} 0 R "
            f"/Resources << /Font << /F1 {font} 0 R >> >> >>".encode()
        )
        stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode() if text else b""
        objs.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)


def test_extracts_text_with_page_markers(tmp_path: Path):
    f = tmp_path / "paper.pdf"
    f.write_bytes(make_pdf(["Constrained PPO for EV aggregators", "Results: 12 percent lower cost"]))
    text = pdftext.extract(f)
    assert "--- page 1 ---\nConstrained PPO for EV aggregators" in text
    assert "--- page 2 ---\nResults: 12 percent lower cost" in text


def test_cache_follows_the_file_version(tmp_path: Path):
    f = tmp_path / "paper.pdf"
    f.write_bytes(make_pdf(["First version"]))
    assert "First version" in pdftext.extract(f)
    f.write_bytes(make_pdf(["Second version, longer"]))
    os.utime(f, ns=(f.stat().st_atime_ns, f.stat().st_mtime_ns + 1_000_000))
    assert "Second version, longer" in pdftext.extract(f)


def test_scanned_pdf_says_so_and_damaged_pdf_is_an_error(tmp_path: Path):
    scanned = tmp_path / "scan.pdf"
    scanned.write_bytes(make_pdf(["", ""]))
    assert pdftext.extract(scanned) == pdftext.NO_TEXT
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"%PDF-1.4\nnot really a pdf")
    with pytest.raises(pdftext.PdfTextError):
        pdftext.extract(broken)


def test_page_limit(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(pdftext, "MAX_PAGES", 2)
    f = tmp_path / "long.pdf"
    f.write_bytes(make_pdf(["one", "two", "three"]))
    text = pdftext.extract(f)
    assert "--- page 2 ---" in text and "three" not in text
    assert "[Stopped after page 2: page limit reached; the PDF has more pages.]" in text


def test_workspace_and_agent_tool_read_pdf_text(tmp_path: Path):
    ws = Workspace(tmp_path / "ws")
    ws.ensure()
    ws.write_bytes("literature/paper.pdf", make_pdf(["Safety layer by action projection"]))
    text, truncated = ws.read_text("literature/paper.pdf")
    assert "Safety layer by action projection" in text and not truncated
    text, truncated = ws.read_text("literature/paper.pdf", max_bytes=10)
    assert truncated and len(text.encode()) <= 10
    out = ToolExecutor().execute("workspace.read_file", {"path": "literature/paper.pdf"}, list(TOOLS), ws)
    assert "Safety layer by action projection" in out
    ws.write_bytes("literature/broken.pdf", b"%PDF-1.4\nbroken")
    with pytest.raises(WorkspaceError) as e:
        ws.read_text("literature/broken.pdf")
    assert e.value.status == 422


async def test_uploaded_pdf_previews_as_text_and_reaches_agent_context(h: Harness):
    pid = await h.project_id()
    r = await h.client.post(
        f"/api/projects/{pid}/files",
        files={"file": ("paper.pdf", make_pdf(["Benchmark against MPC"]), "application/pdf")},
        data={"folder": "literature"},
    )
    assert r.status_code == 201
    body = await h.get(f"/api/projects/{pid}/files/content?path=literature/paper.pdf")
    assert body["extracted"] is True and body["binary"] is False
    assert "Benchmark against MPC" in body["text"]
    context = h.ctx.engine._files_context(pid, ["literature/paper.pdf"])
    assert "Benchmark against MPC" in context
