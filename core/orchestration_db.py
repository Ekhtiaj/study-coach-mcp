"""SQLite persistence for MCP orchestration collaboration state.

Why this exists
---------------
Each normal-app MCP stdio call may spawn a fresh orchestration server process.
In-memory ``_SESSIONS`` / message buses therefore cannot retain collaboration
state across separate tool invocations. This module stores sessions, messages,
and shared facts in SQLite so ``collaborate_agents`` remains consistent under
stdio.

Responsibilities
----------------
- MCP orchestration server: use this DB as the source of truth for
  post_message / read_inbox / share_fact / snapshot across process boundaries.
- Application local ``AgentMessageBus`` + ``StateStore``: remain the host-side
  shared study state for the Streamlit/orchestrator process. They are not
  replaced by this DB; they serve a different lifetime (one app process).

Path: ``ORCH_DB_PATH`` env, default ``study_orchestration.db`` under project root.
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from core.schemas import AgentMessage, ConflictRecord, SharedStudyState

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "study_orchestration.db"


def db_path() -> Path:
    return Path(os.getenv("ORCH_DB_PATH", str(DEFAULT_DB)))


def _connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    _ensure_schema(conn)
    return conn


def _with_conn(fn):
    """Run ``fn(conn)`` and always close the connection (needed on Windows)."""
    conn = _connect()
    try:
        return fn(conn)
    finally:
        conn.close()


def _ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS orch_sessions (
            session_id TEXT PRIMARY KEY,
            goal TEXT NOT NULL DEFAULT '',
            topic TEXT NOT NULL DEFAULT '',
            version INTEGER NOT NULL DEFAULT 0,
            facts_json TEXT NOT NULL DEFAULT '[]',
            conflicts_json TEXT NOT NULL DEFAULT '[]',
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS orch_messages (
            message_id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            from_agent TEXT NOT NULL,
            to_agent TEXT NOT NULL,
            kind TEXT NOT NULL DEFAULT 'handoff',
            content TEXT NOT NULL DEFAULT '',
            related_subtask TEXT NOT NULL DEFAULT '',
            read INTEGER NOT NULL DEFAULT 0,
            ts TEXT NOT NULL,
            FOREIGN KEY(session_id) REFERENCES orch_sessions(session_id)
        );
        CREATE INDEX IF NOT EXISTS idx_orch_messages_session
            ON orch_messages(session_id);
        """
    )
    conn.commit()


def session_exists(session_id: str) -> bool:
    """Return True if ``session_id`` is already stored in SQLite."""
    if not session_id:
        return False

    def _exists(conn: sqlite3.Connection) -> bool:
        row = conn.execute(
            "SELECT 1 FROM orch_sessions WHERE session_id = ? LIMIT 1",
            (session_id,),
        ).fetchone()
        return row is not None

    return bool(_with_conn(_exists))


def get_or_create_session(session_id: str, goal: str = "", topic: str = "") -> SharedStudyState:
    """Load a collaboration session from SQLite or create a new one."""
    sid = session_id or uuid4().hex[:10]

    def _load(conn: sqlite3.Connection) -> SharedStudyState:
        row = conn.execute(
            "SELECT * FROM orch_sessions WHERE session_id = ?", (sid,)
        ).fetchone()
        if row is None:
            now = datetime.now(timezone.utc).isoformat()
            conn.execute(
                """
                INSERT INTO orch_sessions(session_id, goal, topic, version, facts_json, conflicts_json, updated_at)
                VALUES (?, ?, ?, 0, '[]', '[]', ?)
                """,
                (sid, goal or "", topic or "", now),
            )
            conn.commit()
            return SharedStudyState(session_id=sid, goal=goal or "", topic=topic or "")

        facts = json.loads(row["facts_json"] or "[]")
        conflicts_raw = json.loads(row["conflicts_json"] or "[]")
        conflicts = [ConflictRecord.model_validate(c) for c in conflicts_raw]
        msgs = []
        for m in conn.execute(
            "SELECT * FROM orch_messages WHERE session_id = ? ORDER BY ts ASC",
            (sid,),
        ):
            msgs.append(
                AgentMessage(
                    message_id=m["message_id"],
                    session_id=m["session_id"],
                    from_agent=m["from_agent"],
                    to_agent=m["to_agent"],
                    kind=m["kind"],
                    content=m["content"],
                    related_subtask=m["related_subtask"] or "",
                    read=bool(m["read"]),
                    ts=datetime.fromisoformat(m["ts"]),
                )
            )
        return SharedStudyState(
            session_id=sid,
            goal=row["goal"] or goal or "",
            topic=row["topic"] or topic or "",
            version=int(row["version"] or 0),
            compressed_facts=list(facts),
            conflict_log=conflicts,
            agent_messages=msgs,
        )

    return _with_conn(_load)


def save_session(state: SharedStudyState) -> None:
    """Persist session metadata, facts, conflicts, and messages."""
    now = datetime.now(timezone.utc).isoformat()
    facts_json = json.dumps(list(state.compressed_facts), ensure_ascii=False)
    conflicts_json = json.dumps(
        [c.model_dump(mode="json") for c in state.conflict_log], ensure_ascii=False
    )

    def _save(conn: sqlite3.Connection) -> None:
        conn.execute(
            """
            INSERT INTO orch_sessions(session_id, goal, topic, version, facts_json, conflicts_json, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET
                goal=excluded.goal,
                topic=excluded.topic,
                version=excluded.version,
                facts_json=excluded.facts_json,
                conflicts_json=excluded.conflicts_json,
                updated_at=excluded.updated_at
            """,
            (
                state.session_id,
                state.goal,
                state.topic,
                state.version,
                facts_json,
                conflicts_json,
                now,
            ),
        )
        conn.execute("DELETE FROM orch_messages WHERE session_id = ?", (state.session_id,))
        for msg in state.agent_messages:
            ts = msg.ts.isoformat() if isinstance(msg.ts, datetime) else str(msg.ts)
            conn.execute(
                """
                INSERT INTO orch_messages(
                    message_id, session_id, from_agent, to_agent, kind, content,
                    related_subtask, read, ts
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    msg.message_id,
                    state.session_id,
                    msg.from_agent,
                    msg.to_agent,
                    msg.kind,
                    msg.content,
                    msg.related_subtask or "",
                    1 if msg.read else 0,
                    ts,
                ),
            )
        conn.commit()

    _with_conn(_save)


def post_message(
    state: SharedStudyState,
    *,
    from_agent: str,
    to_agent: str,
    content: str,
    kind: str = "handoff",
    related_subtask: str = "",
) -> AgentMessage:
    msg = AgentMessage(
        message_id=uuid4().hex[:12],
        session_id=state.session_id,
        from_agent=from_agent,
        to_agent=to_agent,
        kind=kind,
        content=content[:4000],
        related_subtask=related_subtask,
        ts=datetime.now(timezone.utc),
    )
    state.agent_messages.append(msg)
    state.version += 1
    save_session(state)
    return msg


def read_inbox(
    state: SharedStudyState,
    agent_id: str,
    *,
    unread_only: bool = True,
    mark_read: bool = True,
) -> list[AgentMessage]:
    out: list[AgentMessage] = []
    for msg in state.agent_messages:
        if msg.to_agent not in {agent_id, "*"}:
            continue
        if unread_only and msg.read:
            continue
        out.append(msg)
        if mark_read:
            msg.read = True
    if mark_read and out:
        state.version += 1
        save_session(state)
    return out


def share_fact(state: SharedStudyState, claim: str, agent_id: str) -> dict[str, Any]:
    """Append a shared fact with simple contradiction detection."""
    claim = (claim or "").strip()
    if not claim:
        return {"facts": list(state.compressed_facts), "conflicts": len(state.conflict_log)}

    # Lightweight contradiction: opposing polarity keywords against existing facts.
    negators = ("only ", "never ", "not ", "cannot ", "can't ")
    cl = claim.lower()
    for existing in list(state.compressed_facts):
        el = existing.lower()
        if any(n in cl for n in negators) and any(tok in el for tok in cl.split() if len(tok) > 4):
            # Conservative: flag when claim uses negation and shares content words.
            if ("only" in cl and "only" not in el) or ("never" in cl) or ("not " in cl):
                state.conflict_log.append(
                    ConflictRecord(
                        agent_id=agent_id,
                        kind="fact_conflict",
                        detail="Potential contradiction with an existing shared fact",
                        existing_fact=existing,
                        new_claim=claim[:180],
                    )
                )
                break

    if claim not in state.compressed_facts:
        state.compressed_facts.append(claim)
    state.version += 1
    save_session(state)
    return {
        "facts": list(state.compressed_facts),
        "conflicts": len(state.conflict_log),
    }


def snapshot(state: SharedStudyState) -> dict[str, Any]:
    return {
        "ok": True,
        "action": "snapshot",
        "session_id": state.session_id,
        "topic": state.topic,
        "goal": state.goal,
        "facts": list(state.compressed_facts),
        "messages": [m.model_dump(mode="json") for m in state.agent_messages],
        "conflicts": [c.model_dump(mode="json") for c in state.conflict_log],
        "storage": "sqlite",
        "db_path": str(db_path()),
    }
