"""Full workflow coordinator via MCP orchestration + domain tools.

Pipeline (each control-plane step is an MCP tool):
  decompose_task → select_agent → collaborate_agents → domain MCP → aggregate_results

Supports one-shot runs and multi-turn conversations. A conversation reuses the
same ``SharedStudyState`` so compressed facts, topic, mastery, notes, messages,
and prior exchanges are never lost between follow-up questions.
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any

from agents.executor import AgentExecutor
from agents.profiles import build_client, build_default_profiles
from agents.registry import AgentRegistry
from core.decomposer import GoalDecomposer
from core.mcp_bridge import call_mcp_tool
from core.messaging import AgentMessageBus
from core.router import CapabilityRouter
from core.schemas import (
    ConversationTurn,
    RoutingDecision,
    RoutingMode,
    SharedStudyState,
    Subtask,
    TelemetryEvent,
)
from core.scheduler import flatten_schedule, schedule_waves
from core.state_store import StateStore


class StudyCoachOrchestrator:
    """Capability-metadata-driven multi-agent study coach control plane."""

    def __init__(
        self,
        routing_mode: RoutingMode | str = RoutingMode.DYNAMIC,
        mock: bool = False,
        note_filename: str = "dynamic_programming.md",
        w_cap: float = 0.60,
        w_cost: float = 0.25,
        w_load: float = 0.15,
        min_capability: float = 0.60,
    ) -> None:
        if isinstance(routing_mode, str):
            if routing_mode in {"dynamic_full", "full_dynamic"}:
                routing_mode = "dynamic"
            routing_mode = RoutingMode(routing_mode)

        self.mock = mock
        self.note_filename = note_filename
        self.w_cap = w_cap
        self.w_cost = w_cost
        self.w_load = w_load
        self.min_capability = min_capability
        self.routing_mode = routing_mode
        # In-flight workload reservation; must match release in finally.
        self._load_delta = 0.18
        self.store = StateStore()
        self.bus = AgentMessageBus()
        self.registry = AgentRegistry(build_default_profiles())
        self.router = CapabilityRouter(
            self.registry,
            mode=routing_mode,
            w_cap=w_cap,
            w_cost=w_cost,
            w_load=w_load,
            min_capability=min_capability,
        )
        self.executor = AgentExecutor(mock=mock)

        if not mock:
            try:
                ne = self.registry.get("note_extractor")
                self.decomposer = GoalDecomposer(build_client(ne), ne.model)
            except Exception:
                self.decomposer = GoalDecomposer()
        else:
            self.decomposer = GoalDecomposer()

    def run(self, goal: str, topic: str | None = None) -> SharedStudyState:
        return asyncio.run(self.run_async(goal, topic=topic))

    async def run_async(self, goal: str, topic: str | None = None) -> SharedStudyState:
        topic = topic or _infer_topic(goal)
        state = self.store.create(goal=goal, topic=topic, mock=self.mock)
        state.note_filename = self.note_filename
        return await self._process_turn(state, goal, is_new=True)

    def continue_(self, state: SharedStudyState, goal: str, topic: str | None = None) -> SharedStudyState:
        return asyncio.run(self.continue_async(state, goal, topic=topic))

    async def continue_async(
        self, state: SharedStudyState, goal: str, topic: str | None = None
    ) -> SharedStudyState:
        if topic:
            state.topic = topic
        if not state.topic:
            state.topic = _infer_topic(goal)
        state.note_filename = self.note_filename
        state.mock = self.mock
        return await self._process_turn(state, goal, is_new=False)

    async def _process_turn(
        self, state: SharedStudyState, goal: str, *, is_new: bool
    ) -> SharedStudyState:
        state.turn_index += 1
        turn = state.turn_index

        explicit = _explicit_topic(goal)
        topic_switched = bool(explicit) and explicit != state.topic
        if topic_switched and explicit:
            state.topic = explicit

        state.goal = goal
        self.store.add_message(state, "user", goal)

        has_history = bool(state.turns)
        is_followup = (
            (not is_new)
            and (not topic_switched)
            and self.decomposer.is_followup(goal, has_history=has_history)
        )
        history = self._conversation_context(state)

        # --- MCP: decompose_task ---
        plan_payload = await self._mcp_decompose(goal, state.topic, history if has_history else "")
        state.tool_traces.append(
            {"tool": "decompose_task", "turn": turn, "result": {"n": len(plan_payload.get("subtasks", []))}}
        )
        subtasks = [Subtask.model_validate(s) for s in plan_payload.get("subtasks", [])]
        if not subtasks:
            fallback = self.decomposer.decompose(
                goal,
                topic_hint=state.topic,
                history=history if has_history else None,
                current_topic=state.topic,
            )
            subtasks = fallback.subtasks
            plan_payload = {
                "source": fallback.source,
                "rationale": fallback.rationale,
                "subtasks": [s.model_dump() for s in subtasks],
            }

        waves = schedule_waves(subtasks)
        ordered = flatten_schedule(subtasks)
        state.schedule_waves = [[st.id for st in wave] for wave in waves]
        state.telemetry.append(
            TelemetryEvent(
                stage="decomposed",
                detail={
                    "turn": turn,
                    "source": plan_payload.get("source"),
                    "n_subtasks": len(subtasks),
                    "followup": is_followup,
                    "via": "mcp:decompose_task",
                    "schedule_waves": state.schedule_waves,
                },
            )
        )

        await self._mcp_collaborate(
            state,
            action="post_message",
            from_agent="orchestrator",
            to_agent="*",
            content=f"Turn {turn} goal: {goal}",
            kind="broadcast",
        )

        selected_agents: list[str] = []
        selected_subtasks: list[str] = []

        # Run in dependency order (wave-flattened). Sequential keeps shared
        # state mutations race-free while still honoring depends_on.
        for idx, subtask in enumerate(ordered):
            agent_id, subtask_id = await self._run_subtask(
                subtask,
                state,
                turn=turn,
                goal=goal,
                history=history,
                is_followup=is_followup,
                subtask_index=idx,
            )
            selected_agents.append(agent_id)
            selected_subtasks.append(subtask_id)

        # --- MCP: aggregate_results ---
        followup_q = goal if is_followup else ""
        answer = await self._mcp_aggregate(state, turn=turn, followup_question=followup_q)

        state.aggregated_response = answer
        state.turns.append(
            ConversationTurn(
                turn=turn,
                user=goal,
                assistant=answer,
                topic=state.topic,
                agents=selected_agents,
                subtasks=selected_subtasks,
                facts_carried=len(state.compressed_facts),
            )
        )
        self.store.add_message(state, "assistant", answer[:1500])
        state.version += 1
        return state

    async def _run_subtask(
        self,
        subtask: Subtask,
        state: SharedStudyState,
        *,
        turn: int,
        goal: str,
        history: str,
        is_followup: bool,
        subtask_index: int,
    ) -> tuple[str, str]:
        decision = await self._mcp_select(subtask, state, subtask_index=subtask_index)
        self.store.record_routing(state, decision)

        agent = self.registry.get(decision.selected_agent_id)
        # Reserve only what fits under max_capacity; release exactly that amount.
        reserved = agent.reserve_load(self._load_delta)
        try:
            await self._mcp_collaborate(
                state,
                action="post_message",
                from_agent="orchestrator",
                to_agent=agent.agent_id,
                content=(
                    f"Assigned subtask `{subtask.id}`: {subtask.description}. "
                    f"Required skills: {', '.join(subtask.required_skills)}."
                ),
                kind="assignment",
                related_subtask=subtask.id,
            )
            inbox_trace = await self._mcp_collaborate(
                state,
                action="read_inbox",
                from_agent=agent.agent_id,
                to_agent=agent.agent_id,
            )

            traces = await self._run_tools(subtask, state, turn)
            context = self._build_context(subtask, state, traces, history, goal, inbox_trace)
            result = self.executor.execute(
                agent,
                subtask,
                state,
                context,
                traces,
                question=goal,
                history=history,
                followup=is_followup,
            )

            key = f"t{turn}:{agent.agent_id}:{subtask.id}"
            self.store.record_output(
                state, key, result.content, result.tokens, result.execution_sec, agent.agent_id
            )
            self.store.add_message(state, "agent", f"[{agent.agent_id}] {result.content[:500]}")
            if result.fallback_reason:
                state.used_fallback = True
            self._absorb(state, subtask, result.content, agent.agent_id)

            preview = re.sub(r"\s+", " ", result.content.strip())[:220]
            await self._mcp_collaborate(
                state,
                action="post_message",
                from_agent=agent.agent_id,
                to_agent="*",
                content=f"Completed `{subtask.id}`: {preview}",
                kind="handoff",
                related_subtask=subtask.id,
            )
            if "fact_extraction" in subtask.required_skills and state.compressed_facts:
                await self._mcp_collaborate(
                    state,
                    action="share_fact",
                    from_agent=agent.agent_id,
                    fact=state.compressed_facts[-1],
                )
            return agent.agent_id, subtask.id
        finally:
            # Release exactly what was reserved (success, failure, or exception).
            agent.release_load(reserved)

    def compare_modes(self, goal: str, topic: str | None = None) -> dict[str, Any]:
        plan = self.decomposer.decompose(goal, topic_hint=topic)
        out: dict[str, Any] = {"goal": goal, "modes": {}}
        for mode in RoutingMode:
            rows = []
            for i, st in enumerate(plan.subtasks):
                d = self.router.route(st, mode=mode, subtask_index=i)
                rows.append(
                    {
                        "subtask": st.id,
                        "skills": st.required_skills,
                        "agent": d.selected_agent_id,
                        "score": d.score,
                        "routing_overhead_ms": d.routing_overhead_ms,
                        "candidates": [c.model_dump() for c in d.candidates],
                        "reason": d.reason,
                    }
                )
            out["modes"][mode.value] = rows
        return out

    async def _mcp_decompose(self, goal: str, topic: str, history: str) -> dict[str, Any]:
        trace = await call_mcp_tool(
            "decompose_task",
            {"goal": goal, "topic_hint": topic or "", "history": history or ""},
        )
        result = trace.get("result") or {}
        return result if isinstance(result, dict) else {}

    async def _mcp_select(
        self, subtask: Subtask, state: SharedStudyState, *, subtask_index: int
    ) -> RoutingDecision:
        loads = {a.agent_id: a.current_load for a in self.registry.all()}
        availability = {a.agent_id: a.available for a in self.registry.all()}
        trace = await call_mcp_tool(
            "select_agent",
            {
                "subtask_json": json.dumps(subtask.model_dump()),
                "mode": self.routing_mode.value,
                "w_cap": self.w_cap,
                "w_cost": self.w_cost,
                "w_load": self.w_load,
                "min_capability": self.min_capability,
                "agent_loads_json": json.dumps(loads),
                "agent_availability_json": json.dumps(availability),
                "subtask_index": subtask_index,
            },
        )
        state.tool_traces.append({**trace, "turn": state.turn_index})
        payload = trace.get("result") or {}
        return RoutingDecision.model_validate(payload)

    async def _mcp_collaborate(
        self,
        state: SharedStudyState,
        *,
        action: str,
        from_agent: str = "orchestrator",
        to_agent: str = "*",
        content: str = "",
        kind: str = "handoff",
        related_subtask: str = "",
        fact: str = "",
    ) -> dict[str, Any]:
        # Prefer local bus for durable session state; also call MCP for acceptance surface.
        if action == "post_message":
            self.bus.post(
                state,
                from_agent=from_agent,
                to_agent=to_agent,
                content=content,
                kind=kind,
                related_subtask=related_subtask,
            )
        elif action == "share_fact" and (fact or content):
            self.store.add_fact(state, fact or content, agent_id=from_agent)

        trace = await call_mcp_tool(
            "collaborate_agents",
            {
                "session_id": state.session_id,
                "action": action,
                "from_agent": from_agent,
                "to_agent": to_agent,
                "content": content,
                "kind": kind,
                "related_subtask": related_subtask,
                "fact": fact,
                "topic": state.topic,
                "goal": state.goal,
            },
        )
        state.tool_traces.append({**trace, "turn": state.turn_index})
        result = trace.get("result") or {}

        if action == "read_inbox":
            # Merge local unread inbox so agents always see durable messages.
            local = self.bus.inbox(state, to_agent if to_agent != "*" else from_agent)
            merged = result if isinstance(result, dict) else {}
            if local and not merged.get("messages"):
                merged = {
                    "ok": True,
                    "action": "read_inbox",
                    "agent": to_agent,
                    "messages": [m.model_dump(mode="json") for m in local],
                }
            return merged

        return result if isinstance(result, dict) else {"raw": result}

    async def _mcp_aggregate(
        self, state: SharedStudyState, *, turn: int, followup_question: str
    ) -> str:
        trace = await call_mcp_tool(
            "aggregate_results",
            {
                "session_json": json.dumps(state.model_dump(mode="json")),
                "turn": turn,
                "followup_question": followup_question,
            },
        )
        state.tool_traces.append({**trace, "turn": turn})
        result = trace.get("result") or {}
        if isinstance(result, dict) and result.get("answer"):
            return str(result["answer"])

        from core.aggregator import build_followup_answer, build_study_guide

        if followup_question:
            return build_followup_answer(state, turn, followup_question)
        return build_study_guide(state, turn=turn)

    async def _run_tools(
        self, subtask: Subtask, state: SharedStudyState, turn: int
    ) -> list[dict[str, Any]]:
        traces: list[dict[str, Any]] = []
        for name in subtask.mcp_tools:
            args = self._tool_args(name, state)
            try:
                trace = await call_mcp_tool(name, args)
                trace["turn"] = turn
                self._absorb_tool(name, trace.get("result"), state)
                traces.append(trace)
                state.tool_traces.append(trace)
                state.telemetry.append(
                    TelemetryEvent(
                        stage="mcp_tool",
                        detail={
                            "turn": turn,
                            "tool": name,
                            "ok": True,
                            "transport": trace.get("transport"),
                        },
                    )
                )
            except Exception as exc:  # noqa: BLE001
                traces.append({"tool": name, "turn": turn, "error": str(exc)})
        return traces

    def _tool_args(self, name: str, state: SharedStudyState) -> dict[str, Any]:
        if name == "read_study_note":
            return {"filename": state.note_filename or self.note_filename}
        if name == "search_notes":
            return {"query": (state.topic.split()[0] if state.topic else "DP"), "max_hits": 5}
        if name == "get_weak_topics":
            return {"threshold": 0.7, "limit": 5}
        if name == "get_topic_stats":
            return {"topic": state.topic}
        if name == "record_quiz_result":
            return {
                "topic": state.topic or "general",
                "correct": False,
                "weakness_note": "formative miss — transitions/base cases",
            }
        if name == "verify_math_expression":
            return {"expression": "0.9*0.01/(0.9*0.01+0.05*0.99)", "expected": None}
        if name == "check_complexity_snippet":
            return {"code": "def fib(n):\n  if n<2: return n\n  return fib(n-1)+fib(n-2)\n"}
        return {}

    def _absorb_tool(self, name: str, result: Any, state: SharedStudyState) -> None:
        if name == "read_study_note" and isinstance(result, str):
            facts = _bullet_facts(result)
            self.store.ingest_notes(state, result, facts)
        elif name == "get_weak_topics" and isinstance(result, list):
            for row in result:
                if isinstance(row, dict) and row.get("topic"):
                    state.weak_topics.append(row["topic"])
                    self.store.update_mastery(
                        state, row["topic"], float(row.get("accuracy", 0.5)), "progress_mcp"
                    )
            if not result and state.topic:
                state.weak_topics.append(f"{state.topic} — fundamentals")
        elif name == "record_quiz_result" and isinstance(result, dict):
            topic = result.get("topic") or state.topic
            if topic:
                self.store.update_mastery(
                    state, topic, float(result.get("accuracy", 0.0)), "quiz_tracker"
                )
        elif name == "get_topic_stats" and isinstance(result, list):
            for row in result:
                if isinstance(row, dict) and row.get("topic"):
                    state.topic_mastery_cache[row["topic"]] = float(row.get("accuracy", 0))

    def _conversation_context(self, state: SharedStudyState) -> str:
        if not state.turns:
            return ""
        lines: list[str] = []
        for t in state.turns[-4:]:
            lines.append(f"[Turn {t.turn}] User: {t.user[:300]}")
            lines.append(f"[Turn {t.turn}] Assistant: {t.assistant[:500]}")
        return "\n".join(lines)

    def _build_context(
        self,
        subtask: Subtask,
        state: SharedStudyState,
        traces: list[dict[str, Any]],
        history: str,
        question: str,
        inbox: dict[str, Any] | None = None,
    ) -> str:
        parts = [
            f"Goal: {state.goal}",
            f"Current question: {question}",
            f"Topic: {state.topic}",
            f"State v{state.version} · turn {state.turn_index}",
        ]
        if history:
            parts.append("Conversation so far:\n" + history)
        if state.compressed_facts:
            parts.append("Compressed facts:\n- " + "\n- ".join(state.compressed_facts[:12]))
        if state.notes_excerpt and (
            "notes_excerpt" in subtask.context_keys or not subtask.context_keys
        ):
            parts.append("Notes excerpt:\n" + state.notes_excerpt[:1000])
        if state.weak_topics:
            parts.append("Weak topics: " + ", ".join(state.weak_topics))
        if state.topic_mastery_cache:
            parts.append("Mastery cache: " + str(state.topic_mastery_cache))
        if inbox and inbox.get("messages"):
            parts.append("Agent inbox:\n" + str(inbox.get("messages"))[:500])
        recent_msgs = state.agent_messages[-6:]
        if recent_msgs:
            parts.append(
                "Inter-agent messages:\n"
                + "\n".join(
                    f"- {m.from_agent}→{m.to_agent} ({m.kind}): {m.content[:160]}"
                    for m in recent_msgs
                )
            )
        if traces:
            parts.append("MCP traces: " + str(traces)[:700])
        return "\n\n".join(parts)

    def _absorb(
        self, state: SharedStudyState, subtask: Subtask, content: str, agent_id: str
    ) -> None:
        if "fact_extraction" in subtask.required_skills:
            for line in content.splitlines():
                line = line.strip()
                if line.startswith("#"):
                    continue
                line = re.sub(r"^[-•]\s+", "", line).strip()
                line = re.sub(r"^\*\s+", "", line).strip()
                low = line.lower()
                if low.startswith(("exam focus", "key facts", "subtask", "[mock]")):
                    continue
                if 20 < len(line) < 160:
                    self.store.add_fact(state, line, agent_id=agent_id)
                    if len(state.compressed_facts) >= 16:
                        break


def _bullet_facts(md: str) -> list[str]:
    facts = []
    for line in md.splitlines():
        s = line.strip()
        if s.startswith(("- ", "* ")):
            facts.append(re.sub(r"^[-*]\s*", "", s))
        elif re.match(r"^\d+\.\s+", s):
            facts.append(re.sub(r"^\d+\.\s*", "", s))
    return facts[:20]


def _explicit_topic(goal: str) -> str | None:
    g = goal.lower()
    if "deadlock" in g or "banker" in g:
        return "Operating Systems Deadlocks"
    if "bayes" in g or "probab" in g:
        return "Bayes Theorem"
    if any(k in g for k in ("graph", "dijkstra", "bfs", "dfs", "mst", "spanning tree")):
        return "Graph Algorithms"
    if any(k in g for k in ("dynamic programming", "knapsack", "dp ")):
        return "Dynamic Programming"
    return None


def _infer_topic(goal: str) -> str:
    explicit = _explicit_topic(goal)
    if explicit:
        return explicit
    g = goal.lower()
    if "deadlock" in g or "banker" in g:
        return "Operating Systems Deadlocks"
    if "bayes" in g or "probability" in g:
        return "Bayes Theorem"
    if "graph" in g or "dijkstra" in g or "bfs" in g:
        return "Graph Algorithms"
    return "Dynamic Programming"
