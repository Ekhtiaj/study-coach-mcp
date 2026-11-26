"""MCP stdio server — local study notes filesystem reader.

Tools: ``list_study_notes``, ``read_study_note``, ``search_notes``.
Enforces path-traversal protection and allows only ``.md`` / ``.txt`` / ``.pdf`` names.
"""

from __future__ import annotations

import os
import re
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
    """Read a study note by filename (text extraction for .md/.txt; PDF name stub)."""
    path = _safe_path(filename)
    if path.suffix.lower() == ".pdf":
        # Lightweight stub: production would plug in pypdf; keep dependency-light.
        return f"[PDF placeholder] Binary PDF '{path.name}' — use a .md twin for text demos."
    return path.read_text(encoding="utf-8")


@mcp.tool()
def search_notes(query: str, max_hits: int = 8) -> list[dict]:
    """Case-insensitive keyword search across .md/.txt notes; returns filename + snippet."""
    q = query.strip().lower()
    if not q or not NOTES_DIR.exists():
        return []
    hits: list[dict] = []
    for path in sorted(NOTES_DIR.iterdir()):
        if not path.is_file() or path.suffix.lower() not in {".md", ".txt"}:
            continue
        text = path.read_text(encoding="utf-8")
        for i, line in enumerate(text.splitlines(), 1):
            if q in line.lower():
                hits.append({"filename": path.name, "line": i, "snippet": line.strip()[:200]})
                if len(hits) >= max_hits:
                    return hits
    return hits


if __name__ == "__main__":
    mcp.run()
