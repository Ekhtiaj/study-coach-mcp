"""Full workflow coordinator: decompose → route → MCP → execute → aggregate."""

from __future__ import annotations

import asyncio
import re
from typing import Any

from agents.executor import AgentExecutor
from agents.profiles import build_client, build_default_profiles
from agents.registry import AgentRegistry
from core.aggregator import build_study_guide
from core.decomposer import GoalDecomposer
from core.mcp_bridge import call_mcp_tool
from core.router import CapabilityRouter
from core.schemas import RoutingMode, SharedStudyState, Subtask, TelemetryEvent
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
    ) -> None:
        if isinstance(routing_mode, str):
            # accept alias used in ablation docs
            if routing_mode in {"dynamic_full", "full_dynamic"}:
                routing_mode = "dynamic"
            routing_mode = RoutingMode(routing_mode)

        self.mock = mock
        self.note_filename = note_filename
        self.store = StateStore()
        self.registry = AgentRegistry(build_default_profiles())
        self.router = CapabilityRouter(
            self.registry, mode=routing_mode, w_cap=w_cap, w_cost=w_cost, w_load=w_load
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
        self.store.add_message(state, "user", goal)

        plan = self.decomposer.decompose(goal, topic_hint=topic)
        state.telemetry.append(
            TelemetryEvent(
                stage="decomposed",
                detail={"source": plan.source, "n_subtasks": len(plan.subtasks)},
            )
        )

        for idx, subtask in enumerate(plan.subtasks):
            decision = self.router.route(subtask, subtask_index=idx)
            self.store.record_routing(state, decision)

            agent = self.registry.get(decision.selected_agent_id)
            agent.bump_load(0.18)

            traces = await self._run_tools(subtask, state)
            context = self._build_context(subtask, state, traces)
            result = self.executor.execute(agent, subtask, state, context, traces)

            key = f"{agent.agent_id}:{subtask.id}"
            self.store.record_output(
                state, key, result.content, result.tokens, result.execution_sec, agent.agent_id
            )
            self.store.add_message(state, "agent", f"[{agent.agent_id}] {result.content[:500]}")
            if result.fallback_reason:
                state.used_fallback = True
            self._absorb(state, subtask, result.content, agent.agent_id)
            agent.release_load(0.10)

        state.aggregated_response = self._aggregate(state)
        return state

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

    async def _run_tools(self, subtask: Subtask, state: SharedStudyState) -> list[dict[str, Any]]:
        traces: list[dict[str, Any]] = []
        for name in subtask.mcp_tools:
            args = self._tool_args(name, state)
            try:
                trace = await call_mcp_tool(name, args)
                self._absorb_tool(name, trace.get("result"), state)
                traces.append(trace)
                state.tool_traces.append(trace)
                state.telemetry.append(
                    TelemetryEvent(
                        stage="mcp_tool",
                        detail={
                            "tool": name,
                            "ok": True,
                            "transport": trace.get("transport"),
                        },
                    )
                )
            except Exception as exc:  # noqa: BLE001
                traces.append({"tool": name, "error": str(exc)})
        return traces

    def _tool_args(self, name: str, state: SharedStudyState) -> dict[str, Any]:
        if name == "read_study_note":
            return {"filename": self.note_filename}
        if name == "search_notes":
            return {"query": state.topic.split()[0] if state.topic else "DP", "max_hits": 5}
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

    def _build_context(
        self, subtask: Subtask, state: SharedStudyState, traces: list[dict[str, Any]]
    ) -> str:
        parts = [f"Goal: {state.goal}", f"Topic: {state.topic}", f"State v{state.version}"]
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

    def _aggregate(self, state: SharedStudyState) -> str:
        """Compose a polished student-facing guide (not a raw agent dump)."""
        return build_study_guide(state)


def _bullet_facts(md: str) -> list[str]:
    facts = []
    for line in md.splitlines():
        s = line.strip()
        if s.startswith(("- ", "* ")):
            facts.append(re.sub(r"^[-*]\s*", "", s))
        elif re.match(r"^\d+\.\s+", s):
            facts.append(re.sub(r"^\d+\.\s*", "", s))
    return facts[:20]


def _infer_topic(goal: str) -> str:
    g = goal.lower()
    if "deadlock" in g or "banker" in g:
        return "Operating Systems Deadlocks"
    if "bayes" in g or "probability" in g:
        return "Bayes Theorem"
    if "graph" in g or "dijkstra" in g or "bfs" in g:
        return "Graph Algorithms"
    return "Dynamic Programming"
