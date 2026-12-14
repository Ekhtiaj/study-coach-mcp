"""Orchestrate Experiments A–D and write FINAL_RESEARCH_REPORT.md.

Experiment A — normal workload (4 strategies × full benchmark)
Experiment B — high / burst workload
Experiment C — capability-category breakdown (derived from A/B raw grades)
Experiment D — weight sensitivity (A/B/C weight configs)

Default mode is mock + MCP_FORCE_INPROC for reproducible offline research runs.
Live API runs are optional via --live (consumes credits; slower).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

RESULTS = Path(__file__).resolve().parent / "results"
BENCHMARK = Path(__file__).resolve().parent / "benchmark_tasks.json"


def _run(cmd: list[str]) -> None:
    print("\n>>>", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=str(ROOT), check=True)


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _category_breakdown(raw: dict[str, Any], tasks: list[dict[str, Any]]) -> dict[str, Any]:
    """Experiment C: suitability / completion by category × strategy."""
    by_id = {t["task_id"]: t for t in tasks}
    out: dict[str, Any] = {}
    for strategy, blob in raw.get("strategies", {}).items():
        cats: dict[str, dict[str, list[float]]] = defaultdict(
            lambda: {"suitability": [], "completion": [], "pipeline": []}
        )
        for grade in blob.get("tasks", []):
            tid = grade.get("task_id")
            cat = by_id.get(tid, {}).get("category", "unknown")
            cats[cat]["suitability"].append(float(grade.get("selection_suitability", 0)))
            cats[cat]["completion"].append(
                1.0 if grade.get("task_completion_proxy", grade.get("completed")) else 0.0
            )
            cats[cat]["pipeline"].append(1.0 if grade.get("pipeline_success") else 0.0)
        out[strategy] = {
            cat: {
                "n": len(vals["suitability"]),
                "selection_suitability_pct": round(
                    100.0 * sum(vals["suitability"]) / max(1, len(vals["suitability"])), 2
                ),
                "task_completion_proxy_pct": round(
                    100.0 * sum(vals["completion"]) / max(1, len(vals["completion"])), 2
                ),
                "pipeline_success_pct": round(
                    100.0 * sum(vals["pipeline"]) / max(1, len(vals["pipeline"])), 2
                ),
            }
            for cat, vals in sorted(cats.items())
        }
    return out


def _md_table(headers: list[str], rows: list[list[Any]]) -> str:
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(str(c) for c in row) + " |")
    return "\n".join(lines)


def _strategy_rows(raw: dict[str, Any]) -> list[list[Any]]:
    rows = []
    for name, blob in raw.get("strategies", {}).items():
        m = blob.get("metrics", {})
        dist = blob.get("agent_selection_distribution", {})
        rows.append(
            [
                name,
                m.get("pipeline_success_rate"),
                m.get("task_completion_rate"),
                m.get("selection_suitability", m.get("selection_accuracy")),
                m.get("capability_fallback_rate"),
                m.get("scheduling_overhead_ms"),
                m.get("execution_latency_sec"),
                m.get("relative_cost_estimate", m.get("estimated_api_cost")),
                dist.get("note_extractor", 0),
                dist.get("quiz_tracker", 0),
                dist.get("concept_tutor", 0),
            ]
        )
    return rows


def write_final_report(
    *,
    tasks: list[dict[str, Any]],
    normal: dict[str, Any],
    burst: dict[str, Any],
    sensitivity: dict[str, Any],
    collaboration: dict[str, Any],
    category_normal: dict[str, Any],
    category_burst: dict[str, Any],
) -> Path:
    cats = sorted({t["category"] for t in tasks})
    counts = {c: sum(1 for t in tasks if t["category"] == c) for c in cats}
    lines = [
        "# Final Research Report — Dynamic Agent Selection & Collaboration",
        "",
        "## 1. Experimental setup",
        "",
        "- Platform: MCP multi-agent Study Coach (`note_extractor`, `quiz_tracker`, `concept_tutor`).",
        "- Primary mechanism: capability-threshold filtering + weighted scoring",
        "  `Score = w_cap·C − w_cost·K − w_load·L` (defaults 0.60 / 0.25 / 0.15; min_capability=0.60).",
        "- Mode: **mock offline** (MCP_FORCE_INPROC=1). Latency is **modeled**, not wall-clock API latency.",
        "- Relative cost uses profile weights 0.10 / 0.35 / 1.50 — **not** OpenRouter invoice prices.",
        "- Task completion rate is an **automated keyword/structure proxy**, not verified semantic correctness.",
        "",
        f"- Benchmark size: **{len(tasks)}** tasks.",
        "- Categories: "
        + ", ".join(f"`{c}` ({counts[c]})" for c in cats)
        + ".",
        "- Ground truth `expected_agents`: manually reviewed from task intent + skills + profiles",
        "  (independent of router outputs).",
        "",
        "## 2. Experiments executed",
        "",
        "| ID | Condition | Description |",
        "| --- | --- | --- |",
        "| A | Normal workload | Four strategies on full benchmark |",
        "| B | High workload | concept_tutor load=0.95, quiz_tracker load=0.55 |",
        "| C | Capability differences | Per-category suitability breakdown from A/B |",
        "| D | Weight sensitivity | Dynamic only; weight configs A/B/C |",
        "| E | Collaboration / context | Focused messaging + conflict detection checks |",
        "",
        "## 3. Experiment A — Normal workload (four strategies)",
        "",
        _md_table(
            [
                "strategy",
                "pipeline%",
                "completion_proxy%",
                "suitability%",
                "cap_fallback%",
                "overhead_ms",
                "latency_s",
                "rel_cost",
                "sel_note",
                "sel_quiz",
                "sel_tutor",
            ],
            _strategy_rows(normal),
        ),
        "",
        "## 4. Experiment B — High workload",
        "",
        _md_table(
            [
                "strategy",
                "pipeline%",
                "completion_proxy%",
                "suitability%",
                "cap_fallback%",
                "overhead_ms",
                "latency_s",
                "rel_cost",
                "sel_note",
                "sel_quiz",
                "sel_tutor",
            ],
            _strategy_rows(burst),
        ),
        "",
        "## 5. Experiment C — Capability / category differences (from A)",
        "",
    ]

    # Flatten category table for dynamic vs baselines on suitability
    for strategy in ["dynamic", "capability_only", "static_fixed", "static_round_robin"]:
        lines.append(f"### Strategy `{strategy}`")
        lines.append("")
        cat_rows = []
        for cat, vals in (category_normal.get(strategy) or {}).items():
            cat_rows.append(
                [
                    cat,
                    vals["n"],
                    vals["pipeline_success_pct"],
                    vals["task_completion_proxy_pct"],
                    vals["selection_suitability_pct"],
                ]
            )
        lines.append(
            _md_table(
                ["category", "n", "pipeline%", "completion_proxy%", "suitability%"],
                cat_rows,
            )
        )
        lines.append("")

    lines.extend(
        [
            "## 6. Experiment D — Weight sensitivity (dynamic only)",
            "",
        ]
    )
    sens_rows = []
    for name, blob in sensitivity.get("configs", {}).items():
        w = blob.get("weights", {})
        m = blob.get("metrics", {})
        sens_rows.append(
            [
                name,
                w.get("w_cap"),
                w.get("w_cost"),
                w.get("w_load"),
                m.get("pipeline_success_rate"),
                m.get("task_completion_rate"),
                m.get("selection_suitability", m.get("selection_accuracy")),
                m.get("capability_fallback_rate"),
                m.get("relative_cost_estimate", m.get("estimated_api_cost")),
                m.get("execution_latency_sec"),
            ]
        )
    lines.append(
        _md_table(
            [
                "config",
                "w_cap",
                "w_cost",
                "w_load",
                "pipeline%",
                "completion_proxy%",
                "suitability%",
                "cap_fallback%",
                "rel_cost",
                "latency_s",
            ],
            sens_rows,
        )
    )

    sel = collaboration.get("dynamic_selection", {})
    con = collaboration.get("context_consistency", {})
    lines.extend(
        [
            "",
            "## 7. Collaboration and context consistency",
            "",
            f"- Dynamic selection under synthetic dual-eligible load changed: "
            f"**{sel.get('selection_changed')}** "
            f"(capability_only=`{sel.get('capability_only_agent')}`, "
            f"dynamic=`{sel.get('dynamic_agent')}`).",
            f"- Contradiction detection: **{con.get('conflict_detected')}** "
            f"(kind=`{con.get('conflict_kind')}`).",
            "- Cross-process MCP message/fact persistence is covered by",
            "  `tests/test_mcp_stdio_integration.py` (stdio + SQLite).",
            "",
            "## 8. Observations",
            "",
            "- With default profiles and min_capability=0.60, many single-skill specialist",
            "  tasks admit only one eligible agent, so Dynamic and Capability-only often",
            "  match on selection suitability. Round-robin is expected to score lower on",
            "  suitability because it ignores skills.",
            "- Stage-B cost/load effects appear primarily when ≥2 agents clear the threshold",
            "  (shown in the synthetic dual-eligible experiment) or under burst conditions",
            "  that redistribute multi-step assignments.",
            "- Do not treat mock completion_proxy as human-verified answer quality.",
            "- Do not treat relative_cost_estimate as billed API spend.",
            "",
            "## 9. Limitations",
            "",
            "1. Mock execution: latency modeled; tokens estimated in mock mode.",
            "2. Completion metric is an automated proxy only.",
            "3. Relative profile costs are research weights, not market prices.",
            "4. Default skill profiles make Stage B inactive for many specialist tasks.",
            "5. Full live-API replication was not required for this offline research suite.",
            "",
            "## 10. Reproducibility commands",
            "",
            "```bat",
            "python evaluation/generate_benchmark.py",
            "python evaluation/run_research_suite.py",
            "python evaluation/run_ablation.py --tag normal --experiment A_normal_workload",
            "python evaluation/run_ablation.py --burst-load --tag burst --experiment B_high_workload --skip-focused-experiments",
            "python evaluation/run_sensitivity.py --burst-load --tag full",
            "```",
            "",
            "## Files",
            "",
            "- `ablation_normal_raw.json` / `ablation_burst_raw.json`",
            "- `sensitivity_full_raw.json` (or `sensitivity_raw.json`)",
            "- `category_breakdown.json`",
            "- `FINAL_RESEARCH_REPORT.md` (this document)",
            "",
        ]
    )

    out = RESULTS / "FINAL_RESEARCH_REPORT.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="Full research evaluation suite")
    parser.add_argument("--limit", type=int, default=None, help="Optional subset for smoke")
    parser.add_argument("--live", action="store_true", help="Use live APIs (not default)")
    parser.add_argument(
        "--skip-runs",
        action="store_true",
        help="Only rebuild report from existing result JSON files",
    )
    args = parser.parse_args()

    os.environ.setdefault("MCP_FORCE_INPROC", "1")
    RESULTS.mkdir(parents=True, exist_ok=True)
    py = sys.executable

    # Ensure benchmark exists / is valid
    _run([py, "evaluation/generate_benchmark.py"])
    tasks = json.loads(BENCHMARK.read_text(encoding="utf-8"))
    if args.limit:
        # Still allow smoke orchestration of the suite
        pass

    limit_args = ["--limit", str(args.limit)] if args.limit else []
    live_args = ["--live"] if args.live else []

    if not args.skip_runs:
        # Experiment A
        _run(
            [
                py,
                "evaluation/run_ablation.py",
                "--tag",
                "normal",
                "--experiment",
                "A_normal_workload",
                *limit_args,
                *live_args,
            ]
        )
        # Experiment B
        _run(
            [
                py,
                "evaluation/run_ablation.py",
                "--burst-load",
                "--tag",
                "burst",
                "--experiment",
                "B_high_workload",
                "--skip-focused-experiments",
                *limit_args,
                *live_args,
            ]
        )
        # Experiment D
        _run(
            [
                py,
                "evaluation/run_sensitivity.py",
                "--burst-load",
                "--tag",
                "full",
                *limit_args,
                *live_args,
            ]
        )

    normal_path = RESULTS / "ablation_normal_raw.json"
    burst_path = RESULTS / "ablation_burst_raw.json"
    sens_path = RESULTS / "sensitivity_full_raw.json"
    if not sens_path.exists():
        sens_path = RESULTS / "sensitivity_raw.json"
    if not normal_path.exists() or not burst_path.exists() or not sens_path.exists():
        raise SystemExit(
            "Missing result JSON files. Re-run without --skip-runs, or ensure "
            "ablation_normal_raw.json / ablation_burst_raw.json / sensitivity_*_raw.json exist."
        )

    normal = _load_json(normal_path)
    burst = _load_json(burst_path)
    sensitivity = _load_json(sens_path)
    collaboration = {
        "dynamic_selection": __import__(
            "evaluation.experiments", fromlist=["dynamic_selection_experiment"]
        ).dynamic_selection_experiment(),
        "context_consistency": __import__(
            "evaluation.experiments", fromlist=["context_consistency_experiment"]
        ).context_consistency_experiment(),
    }
    (RESULTS / "collaboration_experiments.json").write_text(
        json.dumps(collaboration, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    category_normal = _category_breakdown(normal, tasks)
    category_burst = _category_breakdown(burst, tasks)
    (RESULTS / "category_breakdown.json").write_text(
        json.dumps(
            {"normal": category_normal, "burst": category_burst},
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    report = write_final_report(
        tasks=tasks,
        normal=normal,
        burst=burst,
        sensitivity=sensitivity,
        collaboration=collaboration,
        category_normal=category_normal,
        category_burst=category_burst,
    )
    print(f"Wrote {report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
