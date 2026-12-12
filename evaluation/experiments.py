"""Focused experimental validation for the teacher's acceptance criterion.

Runs two reproducible experiments:
1. Dynamic selection: compare capability-only routing with cost/load-aware
   routing under a saturated tutor.
2. Context consistency: inject a contradictory claim and verify the shared
   state records the conflict rather than silently overwriting history.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agents.profiles import build_default_profiles
from agents.registry import AgentRegistry
from core.router import CapabilityRouter
from core.schemas import RoutingMode, Subtask
from core.state_store import StateStore


def dynamic_selection_experiment() -> dict:
    registry = AgentRegistry(build_default_profiles())
    tutor = registry.get("concept_tutor")
    tutor.current_load = 0.95
    subtask = Subtask(
        id="load_test",
        description="Explain a concept with step-by-step reasoning",
        required_skills=["deep_reasoning", "step_by_step_explanation"],
    )
    router = CapabilityRouter(registry, w_cap=0.40, w_cost=0.20, w_load=0.40)
    capability = router.route(subtask, mode=RoutingMode.CAPABILITY_ONLY)
    dynamic = router.route(subtask, mode=RoutingMode.DYNAMIC)
    return {
        "subtask": subtask.id,
        "tutor_load": tutor.current_load,
        "capability_only_agent": capability.selected_agent_id,
        "dynamic_agent": dynamic.selected_agent_id,
        "selection_changed": capability.selected_agent_id != dynamic.selected_agent_id,
        "capability_only_reason": capability.reason,
        "dynamic_reason": dynamic.reason,
        "dynamic_candidates": [c.model_dump() for c in dynamic.candidates],
    }


def context_consistency_experiment() -> dict:
    store = StateStore()
    state = store.create(goal="Consistency test", topic="Dynamic Programming", mock=True)
    store.add_fact(state, "Memoization stores computed subproblem results.", "note_extractor")
    before = len(state.conflict_log)
    store.add_fact(state, "Tabulation is the only valid DP approach.", "concept_tutor")
    return {
        "conflict_detected": len(state.conflict_log) > before,
        "conflict_count": len(state.conflict_log),
        "conflict_kind": state.conflict_log[-1].kind if state.conflict_log else None,
        "existing_fact": state.conflict_log[-1].existing_fact if state.conflict_log else None,
        "new_claim": state.conflict_log[-1].new_claim if state.conflict_log else None,
    }


def main() -> int:
    os.environ.setdefault("MCP_FORCE_INPROC", "1")
    report = {
        "dynamic_selection": dynamic_selection_experiment(),
        "context_consistency": context_consistency_experiment(),
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
