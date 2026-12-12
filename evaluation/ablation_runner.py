"""Compatibility entrypoint for the complete routing ablation.

The previous version was a planning skeleton that referenced an old benchmark
schema. The canonical runner now executes the same 40-task benchmark used by
the report and emits all six required research metrics.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evaluation.run_ablation import STRATEGIES, load_tasks, run_strategy
from evaluation.evaluator import aggregate_metrics
from core.schemas import RoutingMode


def run_ablation(
    tasks: list[dict], *, stress_load: bool = False, limit: int | None = None
) -> dict:
    """Return comparable per-strategy results for the full benchmark."""
    os.environ.setdefault("MCP_FORCE_INPROC", "1")
    selected_tasks = tasks[:limit] if limit else tasks
    out = {
        "meta": {
            "n_tasks": len(selected_tasks),
            "mock": True,
            "burst_load": stress_load,
            "strategies": [name for name, _ in STRATEGIES],
        },
        "strategies": {},
    }
    for name, mode in STRATEGIES:
        grades = run_strategy(
            selected_tasks, mode, mock=True, burst_load=stress_load
        )
        out["strategies"][name] = {
            "metrics": aggregate_metrics(grades).model_dump(),
            "tasks": grades,
        }
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="Complete MCP routing ablation")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--stress-load", action="store_true")
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()

    report = run_ablation(
        load_tasks(args.limit), stress_load=args.stress_load, limit=args.limit
    )
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
