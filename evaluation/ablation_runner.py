"""Ablation skeleton across routing baselines.

Compares ``dynamic`` vs ``capability_only`` vs ``static_round_robin`` and
documents how the research metrics below will be measured once full logs exist:

| Metric | How it will be measured |
|--------|-------------------------|
| Task Completion Rate | fraction of benchmark goals that finish without crash/fallback-fail |
| Selection Accuracy | selected_agent matches ``expected_agent`` (or skill-best for multi) |
| Scheduling Overhead | mean ``routing_overhead_ms`` from RoutingDecision |
| Token Consumption | sum of telemetry ``tokens`` across agent_output events |
| Latency | sum / p50 of ``execution_sec`` |
| Context Conflict Rate | fraction of runs where later agents contradict compressed key_facts |

Usage
-----
    python -m evaluation.ablation_runner
    python -m evaluation.ablation_runner --stress-load
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from agents.profiles import build_default_profiles  # noqa: E402
from agents.registry import AgentRegistry  # noqa: E402
from core.decomposer import GoalDecomposer  # noqa: E402
from core.router import CapabilityRouter  # noqa: E402
from core.schemas import RoutingMode  # noqa: E402


def load_benchmark(path: Path) -> list[dict[str, Any]]:
    """Load the 6-task sample benchmark."""
    return json.loads(path.read_text(encoding="utf-8"))


def _divergence_rate(rows: list[dict[str, Any]], left: str, right: str) -> float:
    divergences = comparisons = 0
    for row in rows:
        for a, b in zip(row["routing"][left], row["routing"][right]):
            comparisons += 1
            if a["agent"] != b["agent"]:
                divergences += 1
    return round(divergences / comparisons, 3) if comparisons else 0.0


def _selection_accuracy(rows: list[dict[str, Any]], mode: str) -> float:
    """Proxy Selection Accuracy using first subtask vs expected_agent (non-multi)."""
    hits = total = 0
    for row in rows:
        expected = row.get("expected_agent")
        if not expected or expected == "multi":
            continue
        selections = row["routing"][mode]
        if not selections:
            continue
        total += 1
        if selections[0]["agent"] == expected:
            hits += 1
    return round(hits / total, 3) if total else 0.0


def run_ablation(tasks: list[dict[str, Any]], stress_load: bool = False) -> dict[str, Any]:
    """Score every benchmark task under each routing mode; emit metric skeletons."""
    registry = AgentRegistry(build_default_profiles())
    if stress_load:
        # Heavier tutor load → dynamic may diverge from capability_only / RR
        registry.get("concept_tutor").current_load = 0.95
        registry.get("note_extractor").skills["deep_reasoning"] = 0.70
        registry.get("note_extractor").skills["step_by_step_explanation"] = 0.68

    router = CapabilityRouter(registry)
    decomposer = GoalDecomposer()

    mode_counts: dict[str, Counter[str]] = {m.value: Counter() for m in RoutingMode}
    overheads: dict[str, list[float]] = {m.value: [] for m in RoutingMode}
    rows: list[dict[str, Any]] = []

    for task in tasks:
        plan = decomposer.decompose(task["goal"], topic_hint=task.get("topic"))
        task_row: dict[str, Any] = {
            "id": task["id"],
            "tier": task["tier"],
            "category": task.get("category"),
            "goal": task["goal"],
            "expected_agent": task.get("expected_agent"),
            "plan_source": plan.source,
            "routing": {},
        }
        for mode in RoutingMode:
            selections = []
            for idx, st in enumerate(plan.subtasks):
                d = router.route(st, mode=mode, subtask_index=idx)
                selections.append(
                    {
                        "subtask": st.id,
                        "skills": st.required_skills,
                        "agent": d.selected_agent_id,
                        "score": d.score,
                        "routing_overhead_ms": d.routing_overhead_ms,
                    }
                )
                mode_counts[mode.value][d.selected_agent_id] += 1
                overheads[mode.value].append(d.routing_overhead_ms)
            task_row["routing"][mode.value] = selections
        rows.append(task_row)

    metrics_skeleton = {
        "task_completion_rate": {
            "definition": "finished_goals / total_goals (fill after live/mock runs)",
            "value": None,
        },
        "selection_accuracy": {
            "definition": "first-subtask agent == expected_agent (non-multi tasks)",
            "by_mode": {
                m.value: _selection_accuracy(rows, m.value) for m in RoutingMode
            },
        },
        "scheduling_overhead_ms": {
            "definition": "mean routing_overhead_ms",
            "by_mode": {
                m: round(sum(v) / len(v), 4) if v else 0.0 for m, v in overheads.items()
            },
        },
        "token_consumption": {
            "definition": "sum telemetry tokens (fill after orchestrator runs)",
            "value": None,
        },
        "latency_sec": {
            "definition": "sum/p50 execution_sec (fill after orchestrator runs)",
            "value": None,
        },
        "context_conflict_rate": {
            "definition": "later agent contradicts SharedStudyState.key_facts",
            "value": None,
        },
    }

    return {
        "n_tasks": len(tasks),
        "stress_load": stress_load,
        "agent_selection_counts": {k: dict(v) for k, v in mode_counts.items()},
        "static_rr_vs_dynamic_divergence_rate": _divergence_rate(
            rows, "static_round_robin", "dynamic"
        ),
        "capability_vs_dynamic_divergence_rate": _divergence_rate(
            rows, "capability_only", "dynamic"
        ),
        "metrics": metrics_skeleton,
        "tasks": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Routing ablation skeleton")
    parser.add_argument(
        "--benchmark",
        type=Path,
        default=ROOT / "evaluation" / "benchmark_sample.json",
    )
    parser.add_argument(
        "--stress-load",
        action="store_true",
        help="Raise concept_tutor load to expose dynamic divergence",
    )
    args = parser.parse_args()

    report = run_ablation(load_benchmark(args.benchmark), stress_load=args.stress_load)
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
