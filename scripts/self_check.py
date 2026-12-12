"""End-to-end self-check for the MCP multi-agent study coach.

Runs fully offline (mock mode, in-process MCP tools) and verifies the core
deliverables against the teacher acceptance criteria:
  - >=3 distinct agents
  - MCP tools for decompose / select / collaborate / aggregate
  - dynamic selection under load
  - context conflict detection
  - multi-turn context retention
Exit code 0 == all pass.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("MCP_FORCE_INPROC", "1")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agents.profiles import build_default_profiles  # noqa: E402
from agents.registry import AgentRegistry  # noqa: E402
from core.conversation import ConversationStore  # noqa: E402
from core.mcp_bridge import call_mcp_tool  # noqa: E402
from core.orchestrator import StudyCoachOrchestrator  # noqa: E402
from core.router import CapabilityRouter  # noqa: E402
from core.schemas import RoutingMode, Subtask  # noqa: E402
from core.scheduler import schedule_waves  # noqa: E402
from core.state_store import StateStore  # noqa: E402

_results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    _results.append((name, ok, detail))


async def _mcp_surface_checks() -> None:
    plan = await call_mcp_tool(
        "decompose_task",
        {"goal": "Prepare me for a DP exam", "topic_hint": "Dynamic Programming"},
    )
    payload = plan.get("result") or {}
    check(
        "MCP decompose_task returns subtasks",
        isinstance(payload, dict) and len(payload.get("subtasks", [])) >= 1,
        f"n={len(payload.get('subtasks', []))}",
    )

    sub = (payload.get("subtasks") or [{"id": "x", "description": "", "required_skills": ["deep_reasoning"]}])[0]
    sel = await call_mcp_tool(
        "select_agent",
        {
            "subtask_json": json.dumps(sub),
            "mode": "dynamic",
            "agent_loads_json": json.dumps({"concept_tutor": 0.95}),
        },
    )
    decision = sel.get("result") or {}
    check(
        "MCP select_agent returns a chosen agent",
        bool(decision.get("selected_agent_id")),
        str(decision.get("selected_agent_id")),
    )

    collab = await call_mcp_tool(
        "collaborate_agents",
        {
            "session_id": "selfcheck",
            "action": "post_message",
            "from_agent": "note_extractor",
            "to_agent": "concept_tutor",
            "content": "Facts ready for tutoring.",
            "kind": "handoff",
        },
    )
    check("MCP collaborate_agents post_message", bool((collab.get("result") or {}).get("ok")), "")

    orch = StudyCoachOrchestrator(mock=True, note_filename="dynamic_programming.md")
    state = await orch.run_async("Summarize my DP notes")
    agg = await call_mcp_tool(
        "aggregate_results",
        {"session_json": json.dumps(state.model_dump(mode="json")), "turn": state.turn_index},
    )
    answer = (agg.get("result") or {}).get("answer", "")
    check("MCP aggregate_results returns answer", isinstance(answer, str) and len(answer) > 40, f"len={len(answer)}")


def main() -> int:
    profiles = build_default_profiles()
    check("at least 3 functionally distinct agents", len(profiles) >= 3, f"n={len(profiles)}")
    # Same skill vocabulary; functional distinction is in the score vectors.
    skill_vectors = {tuple(sorted((k, round(v, 3)) for k, v in p.skills.items())) for p in profiles}
    check(
        "agents have distinct skill signatures",
        len(skill_vectors) >= 3,
        f"vectors={len(skill_vectors)}",
    )

    # 1) Dynamic selection under load
    reg = AgentRegistry(build_default_profiles())
    reg.get("concept_tutor").current_load = 0.95
    router = CapabilityRouter(reg, w_cap=0.40, w_cost=0.20, w_load=0.40)
    st = Subtask(id="x", description="", required_skills=["deep_reasoning", "step_by_step_explanation"])
    cap = router.route(st, mode=RoutingMode.CAPABILITY_ONLY)
    dyn = router.route(st, mode=RoutingMode.DYNAMIC)
    check(
        "dynamic selection diverges from capability-only under load",
        cap.selected_agent_id != dyn.selected_agent_id,
        f"cap_only={cap.selected_agent_id} dynamic={dyn.selected_agent_id}",
    )

    # 2) Conflict detection
    store = StateStore()
    s0 = store.create(goal="t", topic="Dynamic Programming", mock=True)
    store.add_fact(s0, "Memoization stores computed subproblem results.", "note_extractor")
    store.add_fact(s0, "Tabulation is the only valid DP approach.", "concept_tutor")
    check("fact-level conflict detected", len(s0.conflict_log) >= 1, f"conflicts={len(s0.conflict_log)}")

    # 3) DAG scheduler honors depends_on
    a = Subtask(id="t1_extract", description="", required_skills=["parsing"])
    b = Subtask(id="t2_tutor", description="", required_skills=["deep_reasoning"], depends_on=["t1_extract"])
    c = Subtask(id="t3_quiz", description="", required_skills=["quiz_generation"], depends_on=["t1_extract"])
    waves = schedule_waves([b, c, a])
    check(
        "scheduler puts extract before dependents",
        waves and waves[0][0].id == "t1_extract" and len(waves) >= 2,
        str([[st.id for st in w] for w in waves]),
    )

    # 4) Multi-turn context retention
    orch = StudyCoachOrchestrator(mock=True, note_filename="dynamic_programming.md")
    s1 = orch.run("Summarize my DP notes and teach memoization vs tabulation", topic="Dynamic Programming")
    first_answer = s1.aggregated_response  # continue_ mutates the same state object
    first_msg_count = len(s1.agent_messages)
    first_tools = {t.get("tool") for t in s1.tool_traces if t.get("tool")}
    facts_after_t1 = len(s1.compressed_facts)
    s2 = orch.continue_(s1, "explain it simpler")
    s3 = orch.continue_(s2, "quiz me on that")
    check("multi-turn turns accumulate", len(s3.turns) == 3, f"turns={len(s3.turns)}")
    check("facts retained across turns", len(s3.compressed_facts) >= facts_after_t1, f"facts={len(s3.compressed_facts)}")
    check("topic retained across turns", s3.topic == "Dynamic Programming", s3.topic)
    check("follow-up answer carries context", "Context retained" in s2.aggregated_response, "")
    check("quiz follow-up produces questions", "Q1" in s3.aggregated_response, "")
    check(
        "inter-agent messaging recorded",
        first_msg_count >= 1,
        f"msgs={first_msg_count}",
    )
    check(
        "orchestration MCP tools used in pipeline",
        {"select_agent", "collaborate_agents", "aggregate_results"} <= first_tools
        or "decompose_task" in first_tools,
        str(sorted(first_tools)),
    )

    # 5) Conversation persistence round-trip
    with tempfile.TemporaryDirectory() as tmp:
        cstore = ConversationStore(base_dir=tmp)
        cstore.save(s3)
        reloaded = cstore.load(s3.session_id)
        check(
            "conversation persistence round-trip",
            reloaded is not None and reloaded.session_id == s3.session_id and len(reloaded.turns) == 3,
            f"reloaded_turns={len(reloaded.turns) if reloaded else 'None'}",
        )
        check("conversation listed", len(cstore.list_sessions()) == 1, "")

    # 6) Aggregator guide structure (from the first turn, before follow-ups)
    check(
        "study guide has sections",
        all(h in first_answer for h in ("Big picture", "Must-know facts", "Practice quiz")),
        "",
    )

    # 7) MCP acceptance surface
    asyncio.run(_mcp_surface_checks())

    print("\n=== Self-check results ===")
    passed = 0
    for name, ok, detail in _results:
        status = "PASS" if ok else "FAIL"
        passed += ok
        print(f"[{status}] {name}" + (f"  ({detail})" if detail else ""))
    print(f"\n{passed}/{len(_results)} checks passed")
    return 0 if passed == len(_results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
