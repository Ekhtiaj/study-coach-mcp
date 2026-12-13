"""Generate matplotlib comparison charts + Markdown ablation report."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import matplotlib.pyplot as plt
import pandas as pd

RESULTS = Path(__file__).resolve().parent / "results"


def plot_and_report(
    summary: dict[str, Any],
    csv_path: Path,
    out_dir: Path | None = None,
) -> Path:
    """Create bar/line charts and ABLATION_REPORT.md from summary metrics."""
    out_dir = out_dir or RESULTS
    out_dir.mkdir(parents=True, exist_ok=True)

    df = pd.read_csv(csv_path)
    modes = df["strategy"].tolist()

    # --- Bar charts for key metrics ---
    metric_cols = [
        ("task_completion_rate", "Task Completion Rate (%)"),
        ("selection_accuracy", "Selection Accuracy (%)"),
        ("scheduling_overhead_ms", "Scheduling Overhead (ms)"),
        ("total_tokens", "Token Consumption (total)"),
        ("execution_latency_sec", "Execution Latency (s)"),
        ("context_conflict_rate", "Context Conflict Rate (%)"),
    ]

    fig, axes = plt.subplots(2, 3, figsize=(14, 8))
    axes = axes.flatten()
    for ax, (col, title) in zip(axes, metric_cols):
        ax.bar(modes, df[col].tolist(), color=["#4C78A8", "#F58518", "#54A24B", "#E45756"])
        ax.set_title(title, fontsize=10)
        ax.tick_params(axis="x", rotation=25)
        ax.grid(axis="y", alpha=0.3)
    fig.suptitle("Ablation Study — Dynamic Routing vs Baselines", fontsize=13)
    fig.tight_layout()
    chart_path = out_dir / "ablation_metrics_bars.png"
    fig.savefig(chart_path, dpi=140)
    plt.close(fig)

    # Overhead vs accuracy line-ish dual view
    fig2, ax1 = plt.subplots(figsize=(8, 4.5))
    ax1.plot(modes, df["selection_accuracy"], marker="o", label="Selection Accuracy (%)")
    ax1.set_ylabel("Selection Accuracy (%)")
    ax2 = ax1.twinx()
    ax2.plot(
        modes,
        df["scheduling_overhead_ms"],
        marker="s",
        color="#E45756",
        label="Overhead (ms)",
    )
    ax2.set_ylabel("Scheduling Overhead (ms)")
    ax1.set_title("Accuracy vs Scheduling Overhead")
    ax1.tick_params(axis="x", rotation=20)
    fig2.tight_layout()
    line_path = out_dir / "ablation_accuracy_vs_overhead.png"
    fig2.savefig(line_path, dpi=140)
    plt.close(fig2)

    report = _markdown_report(summary, df, chart_path.name, line_path.name)
    report_path = out_dir / "ABLATION_REPORT.md"
    report_path.write_text(report, encoding="utf-8")

    # Also write REPORT_DRAFT.md alias at evaluation/results
    (out_dir / "REPORT_DRAFT.md").write_text(report, encoding="utf-8")
    return report_path


def _df_to_md(df: pd.DataFrame) -> str:
    cols = list(df.columns)
    header = "| " + " | ".join(cols) + " |"
    sep = "| " + " | ".join("---" for _ in cols) + " |"
    rows = [
        "| " + " | ".join(str(r[c]) for c in cols) + " |"
        for _, r in df.iterrows()
    ]
    return "\n".join([header, sep, *rows])


def _markdown_report(summary: dict[str, Any], df: pd.DataFrame, bar: str, line: str) -> str:
    lines = [
        "# Ablation Study Report Draft",
        "",
        "## Setup",
        f"- Tasks evaluated: **{summary.get('n_tasks', len(df))}**",
        f"- Mock mode: **{summary.get('mock', True)}**",
        f"- Burst load simulation: **{summary.get('burst_load', False)}**",
        "- Strategies: `static_fixed`, `static_round_robin`, `capability_only`, `dynamic`",
        "",
        "## Scoring Function",
        "```",
        "Stage A: exclude unavailable agents and agents with C(a,t) < min_capability (default 0.60)",
        "Stage B: Score(a,t) = w_cap * C(a,t) - w_cost * K(a) - w_load * L(a)",
        "```",
        "",
        "- Selection suitability uses manually reviewed `expected_agents` (task intent +",
        "  required skills + capability profiles), not router self-labels.",
        "- `selection_accuracy` in CSV/plots is the suitability percentage (compat alias).",
        "- Capability fallback rate is reported separately when present in metrics.",
        "",
        "## Summary Metrics",
        "",
        _df_to_md(df),
        "",
        "## Charts",
        f"![Metrics bars]({bar})",
        "",
        f"![Accuracy vs overhead]({line})",
        "",
        "## Observations (auto-draft)",
        "- Mock execution latency is modeled from agent base latency and load; use `--live` for wall-clock API latency.",
        "- Acceptance evidence is in `EXPERIMENTS.md`: among dual-eligible agents, dynamic routing can shift under saturation; shared state detects contradictory claims.",
        "- Default weights and min_capability=0.60 are initial research settings, not claimed optimal.",
    ]
    # Simple auto commentary
    try:
        best_acc = df.loc[df["selection_accuracy"].idxmax()]
        lines.append(
            f"- Highest selection accuracy: **{best_acc['strategy']}** "
            f"({best_acc['selection_accuracy']}%)."
        )
        dyn = df[df["strategy"] == "dynamic"]
        cap = df[df["strategy"] == "capability_only"]
        if not dyn.empty and not cap.empty:
            lines.append(
                f"- Dynamic vs capability_only completion: "
                f"{dyn.iloc[0]['task_completion_rate']}% vs "
                f"{cap.iloc[0]['task_completion_rate']}%."
            )
            lines.append(
                "- Under burst load, `w_load` is expected to shift assignments away "
                "from saturated high-latency tutors compared to capability-only."
            )
    except Exception:
        lines.append("- See CSV/JSON for detailed numeric comparison.")

    lines.extend(
        [
            "",
            "## Files",
            "- `ablation_raw.json` — per-task grades",
            "- `summary_metrics.csv` — aggregated 6-metric table",
            "- `ABLATION_REPORT.md` / `REPORT_DRAFT.md` — this document",
            "",
        ]
    )
    return "\n".join(lines)


if __name__ == "__main__":
    raw = RESULTS / "ablation_raw.json"
    csv_path = RESULTS / "summary_metrics.csv"
    summary = json.loads(raw.read_text(encoding="utf-8")) if raw.exists() else {}
    if not csv_path.exists():
        raise SystemExit("Missing summary_metrics.csv — run evaluation/run_ablation.py first")
    path = plot_and_report(summary.get("meta", summary), csv_path)
    print(f"Wrote report: {path}")
