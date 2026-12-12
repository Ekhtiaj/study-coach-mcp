"""MCP stdio server — local study notes filesystem reader.

Tools: ``list_study_notes``, ``read_study_note``, ``search_notes``.
Enforces path-traversal protection and allows ``.md`` / ``.txt`` / ``.pdf``.
"""

from __future__ import annotations

import os
from pathlib import Path

from mcp.server.mcpserver import MCPServer

mcp = MCPServer("study-notes")
NOTES_DIR = Path(os.getenv("STUDY_NOTES_DIR", "study_notes")).resolve()
ALLOWED = {".md", ".txt", ".pdf"}


def _safe_path(filename: str) -> Path:
    """Resolve filename under NOTES_DIR; block traversal and bad suffixes."""
    name = Path(filename).name
    path = (NOTES_DIR / name).resolve()
    if not str(path).startswith(str(NOTES_DIR)):
        raise PermissionError(f"Path traversal blocked: {filename}")
    if path.suffix.lower() not in ALLOWED:
        raise ValueError(f"Unsupported note type: {path.suffix}")
    if not path.is_file():
        raise FileNotFoundError(f"Note not found: {name}")
    return path


def _extract_pdf_text(path: Path) -> str:
    """Extract readable text from a PDF via pypdf."""
    try:
        from pypdf import PdfReader  # type: ignore
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError(
            "PDF support requires pypdf. Install with: pip install pypdf"
        ) from exc

    reader = PdfReader(str(path))
    chunks: list[str] = []
    for i, page in enumerate(reader.pages, 1):
        text = (page.extract_text() or "").strip()
        if text:
            chunks.append(f"--- page {i} ---\n{text}")
    if not chunks:
        return f"[PDF empty] No extractable text in '{path.name}'."
    return "\n\n".join(chunks)


@mcp.tool()
def list_study_notes() -> list[str]:
    """List available study note filenames under the notes directory."""
    if not NOTES_DIR.exists():
        return []
    return sorted(
        p.name for p in NOTES_DIR.iterdir() if p.is_file() and p.suffix.lower() in ALLOWED
    )


@mcp.tool()
def read_study_note(filename: str) -> str:
    """Read a study note (.md/.txt as UTF-8; .pdf via pypdf extraction)."""
    path = _safe_path(filename)
    if path.suffix.lower() == ".pdf":
        return _extract_pdf_text(path)
    return path.read_text(encoding="utf-8")


@mcp.tool()
def search_notes(query: str, max_hits: int = 8) -> list[dict]:
    """Case-insensitive keyword search across notes (including extracted PDF text)."""
    q = query.strip().lower()
    if not q or not NOTES_DIR.exists():
        return []
    hits: list[dict] = []
    for path in sorted(NOTES_DIR.iterdir()):
        if not path.is_file() or path.suffix.lower() not in ALLOWED:
            continue
        try:
            if path.suffix.lower() == ".pdf":
                text = _extract_pdf_text(path)
            else:
                text = path.read_text(encoding="utf-8")
        except Exception:  # noqa: BLE001
            continue
        for i, line in enumerate(text.splitlines(), 1):
            if q in line.lower():
                hits.append({"filename": path.name, "line": i, "snippet": line.strip()[:200]})
                if len(hits) >= max_hits:
                    return hits
    return hits


if __name__ == "__main__":
    mcp.run()
