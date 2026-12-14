"""Run Static vs Capability-Only vs Full Dynamic ablation across the benchmark.

Exports (default / untagged):
  evaluation/results/ablation_raw.json
  evaluation/results/summary_metrics.csv
  evaluation/results/*.png
  evaluation/results/ABLATION_REPORT.md

With ``--tag NAME`` also writes:
  evaluation/results/ablation_NAME_raw.json
  evaluation/results/ablation_NAME_summary_metrics.csv
  evaluation/results/ablation_NAME_REPORT.md
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from core.orchestrator import StudyCoachOrchestrator  # noqa: E402
from core.schemas import RoutingMode  # noqa: E402
from evaluation.evaluator import (  # noqa: E402
    aggregate_metrics,
    aggregate_selection_distribution,
    grade_task,
)
from evaluation.plot_results import plot_and_report  # noqa: E402
from evaluation.experiments import (  # noqa: E402
    context_consistency_experiment,
    dynamic_selection_experiment,
)

RESULTS = Path(__file__).resolve().parent / "results"
BENCHMARK = Path(__file__).resolve().parent / "benchmark_tasks.json"

STRATEGIES = [
    ("static_fixed", RoutingMode.STATIC_FIXED),
    ("static_round_robin", RoutingMode.STATIC_ROUND_ROBIN),
    ("capability_only", RoutingMode.CAPABILITY_ONLY),
    ("dynamic", RoutingMode.DYNAMIC),
]


def load_tasks(limit: int | None = None) -> list[dict[str, Any]]:
    if not BENCHMARK.exists():
        from evaluation.generate_benchmark import build_tasks, validate

        tasks = build_tasks()
        validate(tasks)
        BENCHMARK.write_text(json.dumps(tasks, indent=2), encoding="utf-8")
    tasks = json.loads(BENCHMARK.read_text(encoding="utf-8"))
    return tasks[:limit] if limit else tasks


def run_strategy(
    tasks: list[dict[str, Any]],
    mode: RoutingMode,
    *,
    mock: bool,
    burst_load: bool,
) -> list[dict[str, Any]]:
    grades = []
    for task in tasks:
        orch = StudyCoachOrchestrator(
            routing_mode=mode,
            mock=mock,
            note_filename=task.get("note_file", "dynamic_programming.md"),
        )
        if burst_load:
            orch.registry.get("concept_tutor").current_load = 0.95
            orch.registry.get("quiz_tracker").current_load = 0.55
        state = orch.run(task["prompt"], topic=task.get("topic"))
        grades.append(grade_task(state, task))
    return grades


def main() -> int:
    # Batch runs use the same MCP tool implementations in-process to avoid
    # subprocess overhead contaminating scheduling/latency measurements.
    os.environ.setdefault("MCP_FORCE_INPROC", "1")
    parser = argparse.ArgumentParser(description="40-task ablation runner")
    parser.add_argument("--limit", type=int, default=None, help="Smoke-test subset size")
    parser.add_argument(
        "--mock",
        action="store_true",
        default=True,
        help="No live LLM calls (default True for batch ablation)",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Call OpenRouter (overrides --mock)",
    )
    parser.add_argument(
        "--burst-load",
        action="store_true",
        help="Simulate concurrent load so w_load affects dynamic routing",
    )
    parser.add_argument(
        "--tag",
        type=str,
        default="",
        help="Optional filename tag, e.g. normal / burst",
    )
    parser.add_argument(
        "--experiment",
        type=str,
        default="",
        help="Human-readable experiment label stored in meta",
    )
    parser.add_argument(
        "--skip-focused-experiments",
        action="store_true",
        help="Skip writing EXPERIMENTS.md (useful for secondary tagged runs)",
    )
    args = parser.parse_args()
    mock = not args.live

    tasks = load_tasks(args.limit)
    RESULTS.mkdir(parents=True, exist_ok=True)
    tag = (args.tag or "").strip().replace(" ", "_")
    experiment = args.experiment or (
        "B_high_workload" if args.burst_load else "A_normal_workload"
    )

    raw: dict[str, Any] = {
        "meta": {
            "n_tasks": len(tasks),
            "smoke_test": bool(args.limit is not None and args.limit < 40),
            "mock": mock,
            "burst_load": args.burst_load,
            "experiment": experiment,
            "tag": tag or "default",
            "latency_note": (
                "Mock latency is modeled from each agent's base latency × load factor; "
                "run with --live for real wall-clock API latency."
            ),
            "cost_note": (
                "relative_cost_estimate uses profile cost_per_1k_tokens weights "
                "(0.10/0.35/1.50); not actual API invoice spend."
            ),
        },
        "strategies": {},
    }
    summary_rows = []

    for name, mode in STRATEGIES:
        print(f"==> Running strategy: {name} ({len(tasks)} tasks, mock={mock})")
        grades = run_strategy(tasks, mode, mock=mock, burst_load=args.burst_load)
        metrics = aggregate_metrics(grades)
        distribution = aggregate_selection_distribution(grades)
        raw["strategies"][name] = {
            "metrics": metrics.model_dump(),
            "agent_selection_distribution": distribution,
            "tasks": grades,
        }
        summary_rows.append(
            {
                "strategy": name,
                **metrics.model_dump(),
                "selections_note_extractor": distribution.get("note_extractor", 0),
                "selections_quiz_tracker": distribution.get("quiz_tracker", 0),
                "selections_concept_tutor": distribution.get("concept_tutor", 0),
            }
        )

    if tag:
        raw_path = RESULTS / f"ablation_{tag}_raw.json"
        csv_path = RESULTS / f"ablation_{tag}_summary_metrics.csv"
    else:
        raw_path = RESULTS / "ablation_raw.json"
        csv_path = RESULTS / "summary_metrics.csv"

    raw_path.write_text(json.dumps(raw, indent=2), encoding="utf-8")
    pd.DataFrame(summary_rows).to_csv(csv_path, index=False)

    report = plot_and_report(raw["meta"], csv_path, RESULTS)
    if tag:
        tagged_report = RESULTS / f"ablation_{tag}_REPORT.md"
        tagged_report.write_text(report.read_text(encoding="utf-8"), encoding="utf-8")
        print(f"Wrote {tagged_report}")
    print(f"Wrote {raw_path}")
    print(f"Wrote {csv_path}")
    print(f"Wrote {report}")

    if not args.skip_focused_experiments:
        try:
            exp = {
                "dynamic_selection": dynamic_selection_experiment(),
                "context_consistency": context_consistency_experiment(),
            }
            (RESULTS / "experiments.json").write_text(
                json.dumps(exp, indent=2, ensure_ascii=False), encoding="utf-8"
            )
            (RESULTS / "EXPERIMENTS.md").write_text(
                _experiments_markdown(exp), encoding="utf-8"
            )
            print(f"Wrote {RESULTS / 'experiments.json'}")
            print(f"Wrote {RESULTS / 'EXPERIMENTS.md'}")
        except Exception as exc:  # noqa: BLE001
            print(f"Experiments skipped: {exc}")
    return 0


def _experiments_markdown(exp: dict[str, Any]) -> str:
    sel = exp["dynamic_selection"]
    con = exp["context_consistency"]
    return "\n".join(
        [
            "# Experimental Validation",
            "",
            "## 1. Dynamic selection under load (acceptance: dynamic selection method)",
            f"- Setup: dual-eligible synthetic tutors; strong tutor load "
            f"**{sel.get('strong_tutor_load', sel.get('tutor_load', 'n/a'))}**.",
            f"- Subtask: `{sel['subtask']}` (deep reasoning + step-by-step).",
            f"- `min_capability`: **{sel.get('min_capability', 0.60)}**",
            f"- `capability_only` selects: **{sel['capability_only_agent']}**",
            f"- `dynamic` selects: **{sel['dynamic_agent']}**",
            f"- Selection changed under load: **{sel['selection_changed']}**",
            f"- Dynamic used capability fallback: "
            f"**{sel.get('dynamic_used_capability_fallback', False)}**",
            "",
            f"- capability_only reason: {sel['capability_only_reason']}",
            f"- dynamic reason: {sel['dynamic_reason']}",
            "",
            "## 2. Context consistency (acceptance: context maintenance method)",
            f"- Contradictory fact injected: {con['new_claim']}",
            f"- Conflict detected: **{con['conflict_detected']}** "
            f"(kind={con['conflict_kind']}, total={con['conflict_count']}).",
            f"- Existing fact preserved: {con['existing_fact']}",
            "",
            "## Interpretation",
            "- Among agents that both clear the capability threshold, dynamic routing",
            "  can shift work away from a saturated / expensive specialist while",
            "  capability-only keeps the highest-skill agent.",
            "- With default production profiles, many specialist skill sets admit only",
            "  one eligible agent above min_capability; Stage B then has no choice.",
            "- The shared state flags contradictory claims instead of silently",
            "  overwriting them, preserving cross-agent consistency for the report.",
            "",
        ]
    )


if __name__ == "__main__":
    raise SystemExit(main())
