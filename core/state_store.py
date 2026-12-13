"""Unified context store: fact compression, versioning, and conflict detection."""

from __future__ import annotations

import re
import uuid
from typing import Any

from core.schemas import (
    ConflictRecord,
    RoutingDecision,
    SharedStudyState,
    TelemetryEvent,
    TokenUsage,
)


class StateStore:
    """Session-scoped SharedStudyState with conflict / consistency checks."""

    NEGATION_PAIRS = (
        ("memoization", "tabulation is the only valid dp"),
        ("safe state", "unsafe means already deadlocked"),
        ("bayes", "prior does not matter"),
    )

    def __init__(self) -> None:
        self._sessions: dict[str, SharedStudyState] = {}

    def create(self, goal: str = "", topic: str = "", mock: bool = False) -> SharedStudyState:
        sid = uuid.uuid4().hex[:10]
        state = SharedStudyState(session_id=sid, goal=goal, topic=topic, mock=mock)
        state.telemetry.append(
            TelemetryEvent(stage="session_created", detail={"goal": goal, "topic": topic})
        )
        self._sessions[sid] = state
        return state

    def get(self, session_id: str) -> SharedStudyState:
        return self._sessions[session_id]

    def add_message(self, state: SharedStudyState, role: str, content: str) -> None:
        state.messages.append({"role": role, "content": content[:2000]})
        state.version += 1

    def ingest_notes(self, state: SharedStudyState, excerpt: str, facts: list[str]) -> None:
        state.notes_excerpt = excerpt[:2500]
        for f in facts:
            self.add_fact(state, f, agent_id="notes_mcp")

    def add_fact(self, state: SharedStudyState, fact: str, agent_id: str = "system") -> None:
        fact = fact.strip()
        if not fact or fact in state.compressed_facts:
            return
        conflict = self._detect_conflict(state, fact)
        if conflict:
            state.conflict_log.append(
                ConflictRecord(
                    agent_id=agent_id,
                    kind="fact_conflict",
                    detail=f"Conflicts with existing fact: {conflict}",
                    existing_fact=conflict,
                    new_claim=fact,
                )
            )
        state.compressed_facts.append(fact)
        state.version += 1

    def update_mastery(
        self, state: SharedStudyState, topic: str, accuracy: float, agent_id: str
    ) -> None:
        prev = state.topic_mastery_cache.get(topic)
        if prev is not None and abs(prev - accuracy) >= 0.5:
            state.conflict_log.append(
                ConflictRecord(
                    agent_id=agent_id,
                    kind="mastery_conflict",
                    detail=f"mastery for '{topic}' flipped {prev:.2f}→{accuracy:.2f}",
                    existing_fact=f"{topic}={prev}",
                    new_claim=f"{topic}={accuracy}",
                )
            )
        state.topic_mastery_cache[topic] = accuracy
        if accuracy < 0.7 and topic not in state.weak_topics:
            state.weak_topics.append(topic)
        state.version += 1

    def record_routing(self, state: SharedStudyState, decision: RoutingDecision) -> None:
        state.routing_log.append(decision)
        state.telemetry.append(
            TelemetryEvent(
                stage="routed",
                detail={
                    "subtask": decision.subtask_id,
                    "selected_agent": decision.selected_agent_id,
                    "score": decision.score,
                    "routing_overhead_ms": decision.routing_overhead_ms,
                    "mode": decision.mode.value,
                    "candidates": [c.model_dump() for c in decision.candidates],
                },
            )
        )

    def record_output(
        self,
        state: SharedStudyState,
        key: str,
        content: str,
        tokens: TokenUsage,
        execution_sec: float,
        agent_id: str,
    ) -> None:
        state.agent_outputs[key] = content
        state.token_usage.prompt_tokens += tokens.prompt_tokens
        state.token_usage.completion_tokens += tokens.completion_tokens
        state.token_usage.total_tokens += tokens.total_tokens
        for fact in list(state.compressed_facts):
            claim_conflict = self._text_contradicts(fact, content)
            if claim_conflict:
                state.conflict_log.append(
                    ConflictRecord(
                        agent_id=agent_id,
                        kind="output_conflict",
                        detail=claim_conflict,
                        existing_fact=fact,
                        new_claim=content[:180],
                    )
                )
        state.telemetry.append(
            TelemetryEvent(
                stage="agent_output",
                detail={
                    "key": key,
                    "agent_id": agent_id,
                    "execution_sec": execution_sec,
                    "tokens": tokens.model_dump(),
                },
            )
        )
        state.version += 1

    def conflict_rate(self, state: SharedStudyState) -> float:
        steps = max(1, len(state.agent_outputs))
        return round(len(state.conflict_log) / steps, 4)

    def _detect_conflict(self, state: SharedStudyState, fact: str) -> str | None:
        fl = fact.lower()
        for existing in state.compressed_facts:
            if self._negates(existing.lower(), fl) or self._negates(fl, existing.lower()):
                return existing
            # Catch "X is Y" vs "X is not Y" and known negation pairs at fact level too.
            if self._text_contradicts(existing, fact) or self._text_contradicts(fact, existing):
                return existing
        return None

    def _text_contradicts(self, fact: str, content: str) -> str | None:
        fl, cl = fact.lower(), content.lower()
        for a, b in self.NEGATION_PAIRS:
            if a in fl and b in cl:
                return f"Negation pair hit: '{a}' fact vs claim containing '{b}'"
        m = re.search(r"(.+?)\s+is\s+(.+)", fl)
        if m:
            subj, pred = m.group(1).strip(), m.group(2).strip()
            if subj and pred and f"{subj} is not {pred}" in cl:
                return f"Direct negation of fact '{fact}'"
        return None

    @staticmethod
    def _negates(a: str, b: str) -> bool:
        return ("not " + a[:40]) in b or (a.startswith("not ") and a[4:] in b)

    def snapshot(self, state: SharedStudyState) -> dict[str, Any]:
        return state.model_dump(mode="json")
