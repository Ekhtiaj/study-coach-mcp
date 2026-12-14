"""Weight sensitivity study for dynamic routing (separate from strategy ablation).

Compares several valid (w_cap, w_cost, w_load) configurations that each sum to 1.
Does NOT auto-select a "best" configuration — reports trade-offs only.

Outputs:
  evaluation/results/sensitivity_raw.json
  evaluation/results/sensitivity_metrics.csv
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
from evaluation.evaluator import aggregate_metrics, grade_task  # noqa: E402
from evaluation.run_ablation import load_tasks  # noqa: E402

RESULTS = Path(__file__).resolve().parent / "results"

# Valid weight configs (sum to 1). Not claimed optimal.
WEIGHT_CONFIGS: list[tuple[str, float, float, float]] = [
    ("A_default", 0.60, 0.25, 0.15),
    ("B_cap_heavy", 0.70, 0.15, 0.15),
    ("C_balanced_penalties", 0.50, 0.25, 0.25),
]


def run_config(
    tasks: list[dict[str, Any]],
    *,
    w_cap: float,
    w_cost: float,
    w_load: float,
    mock: bool,
    burst_load: bool,
    min_capability: float,
) -> list[dict[str, Any]]:
    grades = []
    for task in tasks:
        orch = StudyCoachOrchestrator(
            routing_mode=RoutingMode.DYNAMIC,
            mock=mock,
            note_filename=task.get("note_file", "dynamic_programming.md"),
            w_cap=w_cap,
            w_cost=w_cost,
            w_load=w_load,
            min_capability=min_capability,
        )
        if burst_load:
            orch.registry.get("concept_tutor").current_load = 0.95
            orch.registry.get("quiz_tracker").current_load = 0.55
        state = orch.run(task["prompt"], topic=task.get("topic"))
        grades.append(grade_task(state, task))
    return grades


def main() -> int:
    os.environ.setdefault("MCP_FORCE_INPROC", "1")
    parser = argparse.ArgumentParser(description="Dynamic routing weight sensitivity")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--mock", action="store_true", default=True)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--burst-load", action="store_true")
    parser.add_argument(
        "--min-capability",
        type=float,
        default=0.60,
        help="Optional capability threshold for this experiment (default 0.60)",
    )
    parser.add_argument(
        "--tag",
        type=str,
        default="",
        help="Optional filename tag for parallel experiment outputs",
    )
    args = parser.parse_args()
    mock = not args.live
    tasks = load_tasks(args.limit)
    RESULTS.mkdir(parents=True, exist_ok=True)
    tag = (args.tag or "").strip().replace(" ", "_")

    raw: dict[str, Any] = {
        "meta": {
            "n_tasks": len(tasks),
            "smoke_test": bool(args.limit is not None and args.limit < 40),
            "mock": mock,
            "burst_load": args.burst_load,
            "min_capability": args.min_capability,
            "experiment": "D_weight_sensitivity",
            "tag": tag or "default",
            "note": (
                "Sensitivity study only. Do not treat any single config as optimal; "
                "compare suitability, completion, relative cost, latency, and fallback rate. "
                "Profile costs are relative weights, not invoice prices."
            ),
        },
        "configs": {},
    }
    rows = []
    for name, w_cap, w_cost, w_load in WEIGHT_CONFIGS:
        print(f"==> Sensitivity config {name}: ({w_cap}, {w_cost}, {w_load})")
        grades = run_config(
            tasks,
            w_cap=w_cap,
            w_cost=w_cost,
            w_load=w_load,
            mock=mock,
            burst_load=args.burst_load,
            min_capability=args.min_capability,
        )
        metrics = aggregate_metrics(grades)
        raw["configs"][name] = {
            "weights": {"w_cap": w_cap, "w_cost": w_cost, "w_load": w_load},
            "metrics": metrics.model_dump(),
            "tasks": grades,
        }
        rows.append(
            {
                "config": name,
                "w_cap": w_cap,
                "w_cost": w_cost,
                "w_load": w_load,
                **metrics.model_dump(),
            }
        )

    if tag:
        raw_path = RESULTS / f"sensitivity_{tag}_raw.json"
        csv_path = RESULTS / f"sensitivity_{tag}_metrics.csv"
    else:
        raw_path = RESULTS / "sensitivity_raw.json"
        csv_path = RESULTS / "sensitivity_metrics.csv"
    raw_path.write_text(json.dumps(raw, indent=2), encoding="utf-8")
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    print(f"Wrote {raw_path}")
    print(f"Wrote {csv_path}")
    print(
        "Interpretation: higher capability weight tends to favor specialists; "
        "higher cost/load weights trade suitability for cheaper/less-loaded agents "
        "when multiple agents are eligible. Inspect CSV for trade-offs."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
