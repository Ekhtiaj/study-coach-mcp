"""Controlled Stage-B routing study (clearly labeled synthetic eligibility).

Why this file exists
--------------------
With the *production* skill profiles and min_capability=0.60, every atomic skill
admits at most one eligible agent. Therefore Dynamic and Capability-only select
identically on the 40-task production benchmark — a real research finding, not
a bug in the scorer.

This module isolates Stage B (cost/load among eligible agents) and weight
sensitivity using **synthetic dual-eligible** profiles. Results must never be
conflated with the production 40-task ablation.

It also audits production-profile eligibility so the limitation is measurable.
"""

from __future__ import annotations

import csv
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agents.profiles import build_default_profiles
from agents.registry import AgentRegistry
from core.router import CapabilityRouter
from core.schemas import AgentProfile, RoutingMode, Subtask

RESULTS = Path(__file__).resolve().parent / "results"
WEIGHT_CONFIGS = {
    "A_default": (0.60, 0.25, 0.15),
    "B_cap_heavy": (0.70, 0.15, 0.15),
    "C_balanced_penalties": (0.50, 0.25, 0.25),
}


def production_eligibility_audit(min_capability: float = 0.60) -> dict[str, Any]:
    """Show that production profiles rarely (never) admit ≥2 eligible agents."""
    profiles = build_default_profiles()
    skill_set = sorted({s for p in profiles for s in p.skills})
    rows = []
    multi = 0
    for skill in skill_set:
        caps = {p.agent_id: round(p.capability_match([skill]), 4) for p in profiles}
        eligible = [a for a, c in caps.items() if c >= min_capability]
        if len(eligible) >= 2:
            multi += 1
        rows.append({"skill": skill, "caps": caps, "eligible": eligible, "n_eligible": len(eligible)})
    return {
        "profile_type": "production",
        "min_capability": min_capability,
        "skills_checked": len(skill_set),
        "skills_with_multi_eligible": multi,
        "note": (
            "If skills_with_multi_eligible==0, Stage B cost/load cannot change "
            "selection for single-skill specialist tasks under this threshold."
        ),
        "rows": rows,
    }


def _dual_eligible_registry(
    *,
    strong_load: float,
    backup_load: float,
    strong_cost: float = 1.50,
    backup_cost: float = 0.20,
) -> AgentRegistry:
    strong = AgentProfile(
        agent_id="strong_tutor",
        role_title="Strong / expensive tutor",
        model="synthetic/strong",
        api_key_env="KEY_TEST",
        base_url_env="BASE_URL_TEST",
        system_prompt="synthetic",
        skills={"deep_reasoning": 0.95, "step_by_step_explanation": 0.95, "error_diagnosis": 0.90},
        cost_per_1k_tokens=strong_cost,
        current_load=strong_load,
        max_capacity=1.0,
    )
    backup = AgentProfile(
        agent_id="backup_tutor",
        role_title="Weaker / cheaper tutor",
        model="synthetic/backup",
        api_key_env="KEY_TEST",
        base_url_env="BASE_URL_TEST",
        system_prompt="synthetic",
        skills={"deep_reasoning": 0.80, "step_by_step_explanation": 0.80, "error_diagnosis": 0.75},
        cost_per_1k_tokens=backup_cost,
        current_load=backup_load,
        max_capacity=1.0,
    )
    idle_notes = AgentProfile(
        agent_id="idle_notes",
        role_title="Below-threshold note agent",
        model="synthetic/notes",
        api_key_env="KEY_TEST",
        base_url_env="BASE_URL_TEST",
        system_prompt="synthetic",
        skills={"deep_reasoning": 0.35, "step_by_step_explanation": 0.30, "error_diagnosis": 0.25},
        cost_per_1k_tokens=0.05,
        current_load=0.0,
        max_capacity=1.0,
    )
    return AgentRegistry([strong, backup, idle_notes])


def _decision_row(label: str, mode: RoutingMode, decision) -> dict[str, Any]:
    return {
        "scenario": label,
        "mode": mode.value,
        "selected": decision.selected_agent_id,
        "score": decision.score,
        "capability": decision.breakdown.capability_match,
        "cost_norm": decision.breakdown.cost_norm,
        "load_norm": decision.breakdown.load_norm,
        "w_cap": decision.breakdown.w_cap,
        "w_cost": decision.breakdown.w_cost,
        "w_load": decision.breakdown.w_load,
        "used_capability_fallback": decision.used_capability_fallback,
        "reason": decision.reason,
        "overhead_ms": decision.routing_overhead_ms,
        "candidates": [
            {
                "agent_id": c.agent_id,
                "eligible": c.eligible,
                "exclusion_reason": c.exclusion_reason,
                "score": c.score,
                "capability": c.breakdown.capability_match,
                "cost_norm": c.breakdown.cost_norm,
                "load_norm": c.breakdown.load_norm,
            }
            for c in decision.candidates
        ],
    }


def workload_scenarios() -> list[dict[str, Any]]:
    """Compare capability_only vs dynamic under controlled loads (synthetic)."""
    subtask = Subtask(
        id="controlled_explain",
        description="Explain with step-by-step reasoning",
        required_skills=["deep_reasoning", "step_by_step_explanation"],
    )
    scenarios = [
        ("equal_idle", 0.10, 0.10),
        ("strong_saturated", 0.95, 0.05),
        ("both_busy", 0.90, 0.85),
        ("backup_saturated", 0.10, 0.95),
    ]
    out = []
    for name, s_load, b_load in scenarios:
        reg = _dual_eligible_registry(strong_load=s_load, backup_load=b_load)
        router = CapabilityRouter(reg, w_cap=0.60, w_cost=0.25, w_load=0.15, min_capability=0.60)
        cap = router.route(subtask, mode=RoutingMode.CAPABILITY_ONLY)
        dyn = router.route(subtask, mode=RoutingMode.DYNAMIC)
        out.append(
            {
                "profile_type": "synthetic_dual_eligible",
                "scenario": name,
                "strong_load": s_load,
                "backup_load": b_load,
                "selection_changed": cap.selected_agent_id != dyn.selected_agent_id,
                "capability_only": _decision_row(name, RoutingMode.CAPABILITY_ONLY, cap),
                "dynamic": _decision_row(name, RoutingMode.DYNAMIC, dyn),
            }
        )
    return out


def weight_sensitivity_controlled() -> list[dict[str, Any]]:
    """Weight configs A/B/C on a saturated dual-eligible synthetic case."""
    subtask = Subtask(
        id="weight_case",
        description="Deep explanation",
        required_skills=["deep_reasoning", "step_by_step_explanation", "error_diagnosis"],
    )
    rows = []
    for cfg, (w_cap, w_cost, w_load) in WEIGHT_CONFIGS.items():
        reg = _dual_eligible_registry(strong_load=0.95, backup_load=0.05)
        router = CapabilityRouter(
            reg, w_cap=w_cap, w_cost=w_cost, w_load=w_load, min_capability=0.60
        )
        dyn = router.route(subtask, mode=RoutingMode.DYNAMIC)
        rows.append(
            {
                "profile_type": "synthetic_dual_eligible",
                "config": cfg,
                "w_cap": w_cap,
                "w_cost": w_cost,
                "w_load": w_load,
                "strong_load": 0.95,
                "backup_load": 0.05,
                "decision": _decision_row(cfg, RoutingMode.DYNAMIC, dyn),
            }
        )
    return rows


def production_burst_null_result() -> dict[str, Any]:
    """Document that production burst loads do not change specialist selection."""
    from core.decomposer import GoalDecomposer

    tasks = json.loads((Path(__file__).parent / "benchmark_tasks.json").read_text(encoding="utf-8"))
    decomp = GoalDecomposer()
    reg = AgentRegistry(build_default_profiles())
    reg.get("concept_tutor").current_load = 0.95
    reg.get("quiz_tracker").current_load = 0.55
    router = CapabilityRouter(reg, min_capability=0.60)
    diffs = 0
    checked = 0
    examples = []
    for t in tasks:
        plan = decomp.decompose(t["prompt"], topic_hint=t.get("topic"))
        for i, st in enumerate(plan.subtasks):
            checked += 1
            caps = {a.agent_id: a.capability_match(st.required_skills) for a in reg.all()}
            eligible = [aid for aid, c in caps.items() if c >= 0.60]
            cap = router.route(st, mode=RoutingMode.CAPABILITY_ONLY, subtask_index=i)
            dyn = router.route(st, mode=RoutingMode.DYNAMIC, subtask_index=i)
            if cap.selected_agent_id != dyn.selected_agent_id:
                diffs += 1
                examples.append(
                    {
                        "task_id": t["task_id"],
                        "subtask": st.id,
                        "eligible": eligible,
                        "cap": cap.selected_agent_id,
                        "dyn": dyn.selected_agent_id,
                    }
                )
    return {
        "profile_type": "production",
        "subtasks_checked": checked,
        "selection_diffs_under_burst": diffs,
        "examples": examples,
        "note": (
            "Expected diffs≈0 when every subtask has a single agent above "
            "min_capability=0.60; Stage B never receives a choice set."
        ),
    }


def run_and_write() -> Path:
    RESULTS.mkdir(parents=True, exist_ok=True)
    payload = {
        "production_eligibility_audit": production_eligibility_audit(),
        "production_burst_null_result": production_burst_null_result(),
        "controlled_workload_scenarios": workload_scenarios(),
        "controlled_weight_sensitivity": weight_sensitivity_controlled(),
    }
    out = RESULTS / "controlled_routing_study.json"
    out.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    # Flat CSV for workload scenarios
    csv_path = RESULTS / "controlled_workload_scenarios.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "scenario",
                "strong_load",
                "backup_load",
                "cap_only_agent",
                "dynamic_agent",
                "selection_changed",
                "dynamic_score",
                "dynamic_cap",
                "dynamic_cost",
                "dynamic_load",
            ],
        )
        w.writeheader()
        for row in payload["controlled_workload_scenarios"]:
            w.writerow(
                {
                    "scenario": row["scenario"],
                    "strong_load": row["strong_load"],
                    "backup_load": row["backup_load"],
                    "cap_only_agent": row["capability_only"]["selected"],
                    "dynamic_agent": row["dynamic"]["selected"],
                    "selection_changed": row["selection_changed"],
                    "dynamic_score": row["dynamic"]["score"],
                    "dynamic_cap": row["dynamic"]["capability"],
                    "dynamic_cost": row["dynamic"]["cost_norm"],
                    "dynamic_load": row["dynamic"]["load_norm"],
                }
            )

    sens_csv = RESULTS / "controlled_weight_sensitivity.csv"
    with sens_csv.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "config",
                "w_cap",
                "w_cost",
                "w_load",
                "selected",
                "score",
                "capability",
                "cost_norm",
                "load_norm",
                "reason",
            ],
        )
        w.writeheader()
        for row in payload["controlled_weight_sensitivity"]:
            d = row["decision"]
            w.writerow(
                {
                    "config": row["config"],
                    "w_cap": row["w_cap"],
                    "w_cost": row["w_cost"],
                    "w_load": row["w_load"],
                    "selected": d["selected"],
                    "score": d["score"],
                    "capability": d["capability"],
                    "cost_norm": d["cost_norm"],
                    "load_norm": d["load_norm"],
                    "reason": d["reason"],
                }
            )
    return out


def main() -> int:
    os.environ.setdefault("MCP_FORCE_INPROC", "1")
    path = run_and_write()
    print(f"Wrote {path}")
    print(f"Wrote {RESULTS / 'controlled_workload_scenarios.csv'}")
    print(f"Wrote {RESULTS / 'controlled_weight_sensitivity.csv'}")
    audit = production_eligibility_audit()
    print(
        f"Production multi-eligible skills: {audit['skills_with_multi_eligible']}/"
        f"{audit['skills_checked']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
