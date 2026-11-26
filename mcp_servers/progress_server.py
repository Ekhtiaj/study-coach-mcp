"""MCP stdio server — SQLite mastery & mistake tracker.

Tools: ``record_quiz_result``, ``get_weak_topics``, ``get_topic_stats``.
Uses parameterized SQL only.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

mcp = MCPServer("study-progress")
DB_PATH = Path(os.getenv("PROGRESS_DB_PATH", "study_progress.db")).resolve()


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS topic_progress (
            topic TEXT PRIMARY KEY,
            attempts INTEGER NOT NULL DEFAULT 0,
            correct_count INTEGER NOT NULL DEFAULT 0,
            accuracy REAL NOT NULL DEFAULT 0.0,
            weakness_notes TEXT NOT NULL DEFAULT '',
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS quiz_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            topic TEXT NOT NULL,
            correct INTEGER NOT NULL,
            note TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.commit()
    return conn


@mcp.tool()
def record_quiz_result(
    topic: str, correct: bool, weakness_note: str = ""
) -> dict[str, Any]:
    """Record one quiz attempt and refresh topic accuracy / weakness notes."""
    with _connect() as conn:
        conn.execute(
            "INSERT INTO quiz_events (topic, correct, note) VALUES (?, ?, ?)",
            (topic, 1 if correct else 0, weakness_note),
        )
        row = conn.execute(
            "SELECT attempts, correct_count, weakness_notes FROM topic_progress WHERE topic = ?",
            (topic,),
        ).fetchone()
        if row is None:
            attempts, correct_count = 1, (1 if correct else 0)
            notes = weakness_note.strip()
            conn.execute(
                """
                INSERT INTO topic_progress
                    (topic, attempts, correct_count, accuracy, weakness_notes)
                VALUES (?, ?, ?, ?, ?)
                """,
                (topic, attempts, correct_count, correct_count / attempts, notes),
            )
        else:
            attempts = int(row["attempts"]) + 1
            correct_count = int(row["correct_count"]) + (1 if correct else 0)
            notes = row["weakness_notes"] or ""
            if weakness_note.strip():
                notes = (notes + " | " if notes else "") + weakness_note.strip()
            conn.execute(
                """
                UPDATE topic_progress
                SET attempts=?, correct_count=?, accuracy=?, weakness_notes=?,
                    updated_at=CURRENT_TIMESTAMP
                WHERE topic=?
                """,
                (attempts, correct_count, correct_count / attempts, notes, topic),
            )
        conn.commit()
        return {
            "ok": True,
            "topic": topic,
            "attempts": attempts,
            "correct_count": correct_count,
            "accuracy": round(correct_count / attempts, 3),
            "weakness_notes": notes,
        }


@mcp.tool()
def get_weak_topics(threshold: float = 0.7, limit: int = 5) -> list[dict[str, Any]]:
    """Return topics with accuracy below threshold."""
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT topic, attempts, correct_count, accuracy, weakness_notes
            FROM topic_progress
            WHERE accuracy < ? AND attempts > 0
            ORDER BY accuracy ASC
            LIMIT ?
            """,
            (threshold, limit),
        ).fetchall()
    return [dict(r) for r in rows]


@mcp.tool()
def get_topic_stats(topic: str | None = None) -> list[dict[str, Any]]:
    """Return mastery stats for one topic or all topics."""
    with _connect() as conn:
        if topic:
            rows = conn.execute(
                """
                SELECT topic, attempts, correct_count, accuracy, weakness_notes
                FROM topic_progress WHERE topic = ?
                """,
                (topic,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT topic, attempts, correct_count, accuracy, weakness_notes
                FROM topic_progress ORDER BY topic
                """
            ).fetchall()
    return [dict(r) for r in rows]


if __name__ == "__main__":
    mcp.run()
