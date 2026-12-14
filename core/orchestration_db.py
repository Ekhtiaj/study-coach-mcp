"""SQLite persistence for MCP orchestration collaboration state.

Why this exists
---------------
Each normal-app MCP stdio call may spawn a fresh orchestration server process.
In-memory session maps therefore cannot retain collaboration state across
separate tool invocations. This module stores sessions, messages, and shared
facts in SQLite so ``collaborate_agents`` remains consistent under stdio.

Concurrency model
-----------------
- ``post_message`` performs an atomic INSERT (no delete-all rewrite).
- ``read_inbox`` SELECTs then UPDATEs ``read`` flags by message_id.
- ``share_fact`` uses ``BEGIN IMMEDIATE`` and reloads facts inside the
  transaction so concurrent appends are not lost.
- ``save_session_meta`` updates session metadata/facts/conflicts only and
  never deletes messages (avoids stale-snapshot lost updates).

Ordering: messages are ordered by ``ts ASC, message_id ASC``.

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
    conn = sqlite3.connect(str(path), timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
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
    # executescript issues its own commits; do not wrap in BEGIN/COMMIT.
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
        CREATE INDEX IF NOT EXISTS idx_orch_messages_order
            ON orch_messages(session_id, ts, message_id);
        """
    )


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ensure_session_row(
    conn: sqlite3.Connection, session_id: str, goal: str = "", topic: str = ""
) -> None:
    conn.execute(
        """
        INSERT INTO orch_sessions(session_id, goal, topic, version, facts_json, conflicts_json, updated_at)
        VALUES (?, ?, ?, 0, '[]', '[]', ?)
        ON CONFLICT(session_id) DO NOTHING
        """,
        (session_id, goal or "", topic or "", _now()),
    )


def _load_messages(conn: sqlite3.Connection, session_id: str) -> list[AgentMessage]:
    msgs: list[AgentMessage] = []
    for m in conn.execute(
        """
        SELECT * FROM orch_messages
        WHERE session_id = ?
        ORDER BY ts ASC, message_id ASC
        """,
        (session_id,),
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
    return msgs


def _row_to_state(conn: sqlite3.Connection, row: sqlite3.Row, goal: str = "", topic: str = "") -> SharedStudyState:
    facts = json.loads(row["facts_json"] or "[]")
    conflicts_raw = json.loads(row["conflicts_json"] or "[]")
    conflicts = [ConflictRecord.model_validate(c) for c in conflicts_raw]
    return SharedStudyState(
        session_id=row["session_id"],
        goal=row["goal"] or goal or "",
        topic=row["topic"] or topic or "",
        version=int(row["version"] or 0),
        compressed_facts=list(facts),
        conflict_log=conflicts,
        agent_messages=_load_messages(conn, row["session_id"]),
    )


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
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute(
                "SELECT * FROM orch_sessions WHERE session_id = ?", (sid,)
            ).fetchone()
            if row is None:
                _ensure_session_row(conn, sid, goal=goal, topic=topic)
                conn.execute("COMMIT")
                return SharedStudyState(session_id=sid, goal=goal or "", topic=topic or "")
            state = _row_to_state(conn, row, goal=goal, topic=topic)
            conn.execute("COMMIT")
            return state
        except Exception:
            conn.execute("ROLLBACK")
            raise

    return _with_conn(_load)


def save_session_meta(state: SharedStudyState) -> None:
    """Persist session metadata / facts / conflicts without rewriting messages."""
    now = _now()
    facts_json = json.dumps(list(state.compressed_facts), ensure_ascii=False)
    conflicts_json = json.dumps(
        [c.model_dump(mode="json") for c in state.conflict_log], ensure_ascii=False
    )

    def _save(conn: sqlite3.Connection) -> None:
        conn.execute("BEGIN IMMEDIATE")
        try:
            _ensure_session_row(conn, state.session_id, goal=state.goal, topic=state.topic)
            conn.execute(
                """
                UPDATE orch_sessions SET
                    goal = ?,
                    topic = ?,
                    version = ?,
                    facts_json = ?,
                    conflicts_json = ?,
                    updated_at = ?
                WHERE session_id = ?
                """,
                (
                    state.goal,
                    state.topic,
                    state.version,
                    facts_json,
                    conflicts_json,
                    now,
                    state.session_id,
                ),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise

    _with_conn(_save)


def save_session(state: SharedStudyState) -> None:
    """Backward-compatible alias: metadata/facts only (messages are never wiped)."""
    save_session_meta(state)


def post_message(
    state: SharedStudyState,
    *,
    from_agent: str,
    to_agent: str,
    content: str,
    kind: str = "handoff",
    related_subtask: str = "",
) -> AgentMessage:
    """Atomically insert one message; concurrent posts cannot overwrite each other."""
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
    ts = msg.ts.isoformat()

    def _insert(conn: sqlite3.Connection) -> None:
        conn.execute("BEGIN IMMEDIATE")
        try:
            _ensure_session_row(conn, state.session_id, goal=state.goal, topic=state.topic)
            conn.execute(
                """
                INSERT INTO orch_messages(
                    message_id, session_id, from_agent, to_agent, kind, content,
                    related_subtask, read, ts
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    msg.message_id,
                    state.session_id,
                    msg.from_agent,
                    msg.to_agent,
                    msg.kind,
                    msg.content,
                    msg.related_subtask or "",
                    ts,
                ),
            )
            conn.execute(
                """
                UPDATE orch_sessions
                SET version = version + 1, updated_at = ?
                WHERE session_id = ?
                """,
                (_now(), state.session_id),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise

    _with_conn(_insert)
    # Keep caller's in-memory view consistent without trusting it as write authority.
    state.agent_messages.append(msg)
    state.version += 1
    return msg


def read_inbox(
    state: SharedStudyState,
    agent_id: str,
    *,
    unread_only: bool = True,
    mark_read: bool = True,
) -> list[AgentMessage]:
    """Load inbox from SQLite; mark-read uses targeted UPDATEs (no message wipe)."""

    def _read(conn: sqlite3.Connection) -> list[AgentMessage]:
        conn.execute("BEGIN IMMEDIATE")
        try:
            _ensure_session_row(conn, state.session_id, goal=state.goal, topic=state.topic)
            rows = conn.execute(
                """
                SELECT * FROM orch_messages
                WHERE session_id = ?
                  AND (to_agent = ? OR to_agent = '*')
                ORDER BY ts ASC, message_id ASC
                """,
                (state.session_id, agent_id),
            ).fetchall()
            out: list[AgentMessage] = []
            ids_to_mark: list[str] = []
            for m in rows:
                if unread_only and bool(m["read"]):
                    continue
                msg = AgentMessage(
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
                out.append(msg)
                if mark_read and not msg.read:
                    ids_to_mark.append(msg.message_id)
                    msg.read = True
            if ids_to_mark:
                conn.executemany(
                    "UPDATE orch_messages SET read = 1 WHERE message_id = ?",
                    [(mid,) for mid in ids_to_mark],
                )
                conn.execute(
                    """
                    UPDATE orch_sessions
                    SET version = version + 1, updated_at = ?
                    WHERE session_id = ?
                    """,
                    (_now(), state.session_id),
                )
            conn.execute("COMMIT")
            return out
        except Exception:
            conn.execute("ROLLBACK")
            raise

    out = _with_conn(_read)
    # Refresh in-memory message list from DB so callers see concurrent inserts.
    refreshed = get_or_create_session(state.session_id)
    state.agent_messages = list(refreshed.agent_messages)
    state.version = refreshed.version
    return out


def share_fact(state: SharedStudyState, claim: str, agent_id: str) -> dict[str, Any]:
    """Append a shared fact with transaction-safe reload of current facts."""
    claim = (claim or "").strip()
    if not claim:
        return {"facts": list(state.compressed_facts), "conflicts": len(state.conflict_log)}

    def _share(conn: sqlite3.Connection) -> dict[str, Any]:
        conn.execute("BEGIN IMMEDIATE")
        try:
            _ensure_session_row(conn, state.session_id, goal=state.goal, topic=state.topic)
            row = conn.execute(
                "SELECT * FROM orch_sessions WHERE session_id = ?",
                (state.session_id,),
            ).fetchone()
            facts = list(json.loads(row["facts_json"] or "[]"))
            conflicts = [ConflictRecord.model_validate(c) for c in json.loads(row["conflicts_json"] or "[]")]

            negators = ("only ", "never ", "not ", "cannot ", "can't ")
            cl = claim.lower()
            for existing in list(facts):
                el = existing.lower()
                if any(n in cl for n in negators) and any(
                    tok in el for tok in cl.split() if len(tok) > 4
                ):
                    if ("only" in cl and "only" not in el) or ("never" in cl) or ("not " in cl):
                        conflicts.append(
                            ConflictRecord(
                                agent_id=agent_id,
                                kind="fact_conflict",
                                detail="Potential contradiction with an existing shared fact",
                                existing_fact=existing,
                                new_claim=claim[:180],
                            )
                        )
                        break

            if claim not in facts:
                facts.append(claim)

            version = int(row["version"] or 0) + 1
            conn.execute(
                """
                UPDATE orch_sessions SET
                    facts_json = ?,
                    conflicts_json = ?,
                    version = ?,
                    updated_at = ?
                WHERE session_id = ?
                """,
                (
                    json.dumps(facts, ensure_ascii=False),
                    json.dumps([c.model_dump(mode="json") for c in conflicts], ensure_ascii=False),
                    version,
                    _now(),
                    state.session_id,
                ),
            )
            conn.execute("COMMIT")
            return {"facts": facts, "conflicts": len(conflicts), "version": version}
        except Exception:
            conn.execute("ROLLBACK")
            raise

    result = _with_conn(_share)
    state.compressed_facts = list(result["facts"])
    state.version = int(result["version"])
    # Reload conflicts into state for callers that inspect conflict_log.
    refreshed = get_or_create_session(state.session_id)
    state.conflict_log = list(refreshed.conflict_log)
    state.agent_messages = list(refreshed.agent_messages)
    return {"facts": list(state.compressed_facts), "conflicts": len(state.conflict_log)}


def snapshot(state: SharedStudyState) -> dict[str, Any]:
    """Return a fresh DB snapshot (not the possibly stale in-memory object)."""
    fresh = get_or_create_session(state.session_id, goal=state.goal, topic=state.topic)
    state.compressed_facts = list(fresh.compressed_facts)
    state.agent_messages = list(fresh.agent_messages)
    state.conflict_log = list(fresh.conflict_log)
    state.version = fresh.version
    state.topic = fresh.topic or state.topic
    state.goal = fresh.goal or state.goal
    return {
        "ok": True,
        "action": "snapshot",
        "session_id": fresh.session_id,
        "topic": fresh.topic,
        "goal": fresh.goal,
        "facts": list(fresh.compressed_facts),
        "messages": [m.model_dump(mode="json") for m in fresh.agent_messages],
        "conflicts": [c.model_dump(mode="json") for c in fresh.conflict_log],
        "storage": "sqlite",
        "db_path": str(db_path()),
    }
