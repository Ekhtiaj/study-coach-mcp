"""Focused experimental validation for the teacher's acceptance criterion.

Runs two reproducible experiments:
1. Dynamic selection: among agents that both clear the capability threshold,
   cost/load-aware scoring can diverge from pure capability-only selection
   when the top specialist is saturated.
2. Context consistency: inject a contradictory claim and verify the shared
   state records the conflict rather than silently overwriting history.

Note on experiment (1): with the default profiles and min_capability=0.60,
many single-specialist skill sets admit only one eligible agent. To isolate
Stage B (cost/load among eligible agents), this experiment uses two synthetic
agents that both clear the threshold but differ in cost and load.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agents.registry import AgentRegistry
from core.router import CapabilityRouter
from core.schemas import AgentProfile, RoutingMode, Subtask
from core.state_store import StateStore


def _synthetic_dual_eligible() -> AgentRegistry:
    """Two agents both eligible (C>=0.60) for deep_reasoning + step_by_step."""
    strong = AgentProfile(
        agent_id="strong_tutor",
        role_title="Strong but expensive/busy tutor",
        model="test/strong",
        api_key_env="KEY_TEST",
        base_url_env="BASE_URL_TEST",
        system_prompt="test",
        skills={"deep_reasoning": 0.95, "step_by_step_explanation": 0.95},
        cost_per_1k_tokens=1.50,
        current_load=0.95,
        max_capacity=1.0,
        available=True,
    )
    backup = AgentProfile(
        agent_id="backup_tutor",
        role_title="Slightly weaker but cheap/idle tutor",
        model="test/backup",
        api_key_env="KEY_TEST",
        base_url_env="BASE_URL_TEST",
        system_prompt="test",
        skills={"deep_reasoning": 0.80, "step_by_step_explanation": 0.80},
        cost_per_1k_tokens=0.20,
        current_load=0.05,
        max_capacity=1.0,
        available=True,
    )
    return AgentRegistry([strong, backup])


def dynamic_selection_experiment() -> dict:
    registry = _synthetic_dual_eligible()
    subtask = Subtask(
        id="load_test",
        description="Explain a concept with step-by-step reasoning",
        required_skills=["deep_reasoning", "step_by_step_explanation"],
    )
    # Emphasize load/cost so Stage B can prefer the idle cheaper backup.
    router = CapabilityRouter(
        registry, w_cap=0.40, w_cost=0.20, w_load=0.40, min_capability=0.60
    )
    capability = router.route(subtask, mode=RoutingMode.CAPABILITY_ONLY)
    dynamic = router.route(subtask, mode=RoutingMode.DYNAMIC)
    return {
        "subtask": subtask.id,
        "min_capability": 0.60,
        "strong_tutor_load": registry.get("strong_tutor").current_load,
        "capability_only_agent": capability.selected_agent_id,
        "dynamic_agent": dynamic.selected_agent_id,
        "selection_changed": capability.selected_agent_id != dynamic.selected_agent_id,
        "capability_only_reason": capability.reason,
        "dynamic_reason": dynamic.reason,
        "dynamic_used_capability_fallback": dynamic.used_capability_fallback,
        "dynamic_candidates": [c.model_dump() for c in dynamic.candidates],
        "note": (
            "Synthetic dual-eligible profiles isolate Stage B; default production "
            "profiles often have a single eligible specialist per skill set."
        ),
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
