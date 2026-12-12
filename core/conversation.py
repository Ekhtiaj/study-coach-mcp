"""Persistent conversation sessions for multi-turn study coaching.

Each conversation is a ``SharedStudyState`` (facts, topic, mastery, routing log,
turns) serialized to ``study_sessions/<session_id>.json``. This lets the UI resume
a conversation after a restart without losing context.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.schemas import SharedStudyState

DEFAULT_DIR = Path(__file__).resolve().parents[1] / "study_sessions"


class ConversationStore:
    """Tiny JSON-backed store for conversation sessions."""

    def __init__(self, base_dir: Path | str | None = None) -> None:
        self.base = Path(base_dir or DEFAULT_DIR)
        self.base.mkdir(parents=True, exist_ok=True)

    def _path(self, session_id: str) -> Path:
        safe = "".join(c for c in session_id if c.isalnum() or c in "-_")
        return self.base / f"{safe}.json"

    def save(self, state: SharedStudyState) -> Path:
        path = self._path(state.session_id)
        path.write_text(state.model_dump_json(indent=2), encoding="utf-8")
        return path

    def load(self, session_id: str) -> SharedStudyState | None:
        path = self._path(session_id)
        if not path.exists():
            return None
        try:
            return SharedStudyState.model_validate_json(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return None

    def delete(self, session_id: str) -> None:
        self._path(session_id).unlink(missing_ok=True)

    def list_sessions(self) -> list[dict[str, Any]]:
        """Return lightweight summaries, newest first."""
        out: list[dict[str, Any]] = []
        for path in self.base.glob("*.json"):
            try:
                state = SharedStudyState.model_validate_json(path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                continue
            out.append(
                {
                    "session_id": state.session_id,
                    "topic": state.topic or "—",
                    "turns": len(state.turns),
                    "last_user": state.turns[-1].user if state.turns else state.goal,
                    "updated": path.stat().st_mtime,
                }
            )
        out.sort(key=lambda r: r["updated"], reverse=True)
        return out

    def to_json(self, state: SharedStudyState) -> str:
        return json.dumps(state.model_dump(mode="json"), indent=2)
