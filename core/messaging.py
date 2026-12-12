"""Explicit inter-agent messaging bus (point-to-point + broadcast).

Complements the shared blackboard (``SharedStudyState``) with addressed
messages so collaborative handoffs are inspectable for research demos.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from core.schemas import AgentMessage, SharedStudyState


class AgentMessageBus:
    """Session-scoped mailbox for multi-agent collaboration."""

    def post(
        self,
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
        return msg

    def inbox(
        self,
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
        return out

    def transcript(self, state: SharedStudyState, limit: int = 20) -> list[dict[str, Any]]:
        return [m.model_dump(mode="json") for m in state.agent_messages[-limit:]]
