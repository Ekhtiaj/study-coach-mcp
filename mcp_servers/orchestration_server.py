"""MCP stdio server — orchestration tools for the multi-agent platform.

Teacher acceptance maps directly onto these tools:
  - ``decompose_task``          → task decomposition
  - ``select_agent``            → capability-metadata agent selection
  - ``collaborate_agents``      → inter-agent messaging + shared context
  - ``aggregate_results``       → result aggregation into a study answer

Collaboration persistence
-------------------------
``collaborate_agents`` persists sessions/messages/facts in SQLite via
``core.orchestration_db`` so state survives separate stdio process invocations.

The host application still keeps its own ``AgentMessageBus`` / ``StateStore``
for in-process study state. Those are complementary, not replacements for
MCP-side collaboration storage.
"""

from __future__ import annotations

import json
from typing import Any

from mcp.server.mcpserver import MCPServer

from agents.profiles import build_default_profiles
from agents.registry import AgentRegistry
from core.aggregator import build_followup_answer, build_study_guide
from core.decomposer import GoalDecomposer
from core import orchestration_db
from core.router import CapabilityRouter
from core.schemas import RoutingMode, SharedStudyState, Subtask
from core.scheduler import schedule_waves
from core.state_store import StateStore

mcp = MCPServer("study-orchestration")

_registry = AgentRegistry(build_default_profiles())
_router = CapabilityRouter(_registry)
_decomposer = GoalDecomposer()
_store = StateStore()  # host-compatible fact helpers for conflict detection


def _loads(raw: str | dict | list | None, default: Any) -> Any:
    if raw is None or raw == "":
        return default
    if isinstance(raw, (dict, list)):
        return raw
    return json.loads(raw)


@mcp.tool()
def decompose_task(goal: str, topic_hint: str = "", history: str = "") -> dict[str, Any]:
    """Decompose a student goal into ordered, skill-tagged subtasks (MCP tool)."""
    plan = _decomposer.decompose(
        goal,
        topic_hint=topic_hint or None,
        history=history or None,
        current_topic=topic_hint or None,
    )
    waves = schedule_waves(plan.subtasks)
    return {
        "goal": plan.goal,
        "rationale": plan.rationale,
        "source": plan.source,
        "subtasks": [st.model_dump() for st in plan.subtasks],
        "schedule_waves": [[st.id for st in wave] for wave in waves],
    }


@mcp.tool()
def select_agent(
    subtask_json: str,
    mode: str = "dynamic",
    w_cap: float = 0.60,
    w_cost: float = 0.25,
    w_load: float = 0.15,
    min_capability: float = 0.60,
    agent_loads_json: str = "{}",
    agent_availability_json: str = "{}",
    subtask_index: int = 0,
) -> dict[str, Any]:
    """Select an agent for a subtask using capability / cost / load scoring (MCP tool)."""
    payload = _loads(subtask_json, {})
    subtask = Subtask.model_validate(payload)
    loads = _loads(agent_loads_json, {})
    for agent_id, load in loads.items():
        try:
            _registry.set_load(str(agent_id), float(load))
        except KeyError:
            continue
    availability = _loads(agent_availability_json, {})
    for agent_id, is_available in availability.items():
        try:
            _registry.set_available(str(agent_id), bool(is_available))
        except KeyError:
            continue
    if mode in {"dynamic_full", "full_dynamic"}:
        mode = "dynamic"
    routing_mode = RoutingMode(mode)
    _router.set_weights(w_cap, w_cost, w_load)
    _router.set_min_capability(min_capability)
    decision = _router.route(subtask, mode=routing_mode, subtask_index=subtask_index)
    return decision.model_dump(mode="json")


@mcp.tool()
def collaborate_agents(
    session_id: str,
    action: str,
    from_agent: str = "orchestrator",
    to_agent: str = "*",
    content: str = "",
    kind: str = "handoff",
    related_subtask: str = "",
    fact: str = "",
    topic: str = "",
    goal: str = "",
) -> dict[str, Any]:
    """Collaborative execution: post/read messages or share a key fact.

    Actions:
      - ``post_message`` — addressed handoff / request / broadcast
      - ``read_inbox`` — fetch unread messages for an agent
      - ``share_fact`` — write a compressed fact into shared session context
      - ``snapshot`` — return messaging + facts summary for the session

    State is persisted in SQLite (``ORCH_DB_PATH``) so it survives separate
    stdio process invocations.
    """
    state = orchestration_db.get_or_create_session(session_id, goal=goal, topic=topic)
    action_l = (action or "").strip().lower()

    if action_l == "post_message":
        msg = orchestration_db.post_message(
            state,
            from_agent=from_agent,
            to_agent=to_agent or "*",
            content=content,
            kind=kind or "handoff",
            related_subtask=related_subtask,
        )
        return {
            "ok": True,
            "action": action_l,
            "message": msg.model_dump(mode="json"),
            "storage": "sqlite",
        }

    if action_l == "read_inbox":
        agent = to_agent if to_agent and to_agent != "*" else from_agent
        inbox = orchestration_db.read_inbox(state, agent, unread_only=True, mark_read=True)
        return {
            "ok": True,
            "action": action_l,
            "agent": agent,
            "messages": [m.model_dump(mode="json") for m in inbox],
            "storage": "sqlite",
        }

    if action_l == "share_fact":
        claim = fact or content
        # Reuse StateStore contradiction heuristics, then persist via SQLite.
        before = len(state.conflict_log)
        _store.add_fact(state, claim, agent_id=from_agent or "orchestrator")
        orchestration_db.save_session(state)
        return {
            "ok": True,
            "action": action_l,
            "facts": list(state.compressed_facts),
            "conflicts": len(state.conflict_log),
            "new_conflict": len(state.conflict_log) > before,
            "storage": "sqlite",
        }

    if action_l == "snapshot":
        return orchestration_db.snapshot(state)

    return {"ok": False, "error": f"Unknown collaborate action: {action}"}


@mcp.tool()
def aggregate_results(
    session_json: str,
    turn: int = 0,
    followup_question: str = "",
) -> dict[str, Any]:
    """Aggregate specialist agent outputs into one student-facing answer (MCP tool)."""
    payload = _loads(session_json, {})
    state = SharedStudyState.model_validate(payload)
    if followup_question.strip():
        answer = build_followup_answer(state, turn or state.turn_index, followup_question)
        kind = "followup"
    else:
        answer = build_study_guide(state, turn=turn or None)
        kind = "study_guide"
    return {
        "kind": kind,
        "answer": answer,
        "session_id": state.session_id,
        "topic": state.topic,
        "facts_used": len(state.compressed_facts),
        "agents_contributed": sorted(
            {k.split(":")[1] for k in state.agent_outputs if ":" in k}
        ),
    }


if __name__ == "__main__":
    mcp.run()
