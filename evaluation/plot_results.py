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

    # Prefer explicit Phase-3/4 columns when present; fall back for older CSVs.
    def _col(*names: str) -> str | None:
        for n in names:
            if n in df.columns:
                return n
        return None

    pipeline_col = _col("pipeline_success_rate")
    completion_col = _col("task_completion_rate")
    suitability_col = _col("selection_suitability", "selection_accuracy")
    accuracy_alias_col = _col("selection_accuracy", "selection_suitability")

    # --- Bar charts for key metrics ---
    metric_cols: list[tuple[str, str]] = []
    if pipeline_col:
        metric_cols.append((pipeline_col, "Pipeline Success Rate (%)"))
    if completion_col:
        metric_cols.append((completion_col, "Task Completion Proxy (%)"))
    if suitability_col:
        metric_cols.append((suitability_col, "Selection Suitability (%)"))
    for col, title in [
        ("scheduling_overhead_ms", "Scheduling Overhead (ms)"),
        ("total_tokens", "Token Consumption (total)"),
        ("execution_latency_sec", "Execution Latency (s)"),
    ]:
        if col in df.columns:
            metric_cols.append((col, title))

    # Pad / trim to 6 panels for a stable layout
    while len(metric_cols) < 6:
        # Prefer conflict rate as the last panel when available
        if "context_conflict_rate" in df.columns and all(
            c != "context_conflict_rate" for c, _ in metric_cols
        ):
            metric_cols.append(("context_conflict_rate", "Context Conflict Rate (%)"))
        else:
            break
    metric_cols = metric_cols[:6]

    fig, axes = plt.subplots(2, 3, figsize=(14, 8))
    axes = axes.flatten()
    colors = ["#4C78A8", "#F58518", "#54A24B", "#E45756", "#B279A2", "#9C755F"]
    for i, ax in enumerate(axes):
        if i >= len(metric_cols):
            ax.axis("off")
            continue
        col, title = metric_cols[i]
        ax.bar(modes, df[col].fillna(0).tolist(), color=colors[i % len(colors)])
        ax.set_title(title, fontsize=10)
        ax.tick_params(axis="x", rotation=25)
        ax.grid(axis="y", alpha=0.3)
    fig.suptitle("Ablation Study — Dynamic Routing vs Baselines", fontsize=13)
    fig.tight_layout()
    chart_path = out_dir / "ablation_metrics_bars.png"
    fig.savefig(chart_path, dpi=140)
    plt.close(fig)

    # Suitability vs overhead
    fig2, ax1 = plt.subplots(figsize=(8, 4.5))
    suit_series = df[suitability_col] if suitability_col else df[accuracy_alias_col]
    ax1.plot(modes, suit_series, marker="o", label="Selection Suitability (%)")
    ax1.set_ylabel("Selection Suitability (%)")
    ax2 = ax1.twinx()
    ax2.plot(
        modes,
        df["scheduling_overhead_ms"],
        marker="s",
        color="#E45756",
        label="Overhead (ms)",
    )
    ax2.set_ylabel("Scheduling Overhead (ms)")
    ax1.set_title("Selection Suitability vs Scheduling Overhead")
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
        "| " + " | ".join(_fmt(r[c]) for c in cols) + " |"
        for _, r in df.iterrows()
    ]
    return "\n".join([header, sep, *rows])


def _fmt(value: Any) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return "unavailable"
    return str(value)


def _markdown_report(summary: dict[str, Any], df: pd.DataFrame, bar: str, line: str) -> str:
    has_pipeline = "pipeline_success_rate" in df.columns
    has_suitability = "selection_suitability" in df.columns
    has_cost = (
        "relative_cost_estimate" in df.columns or "estimated_api_cost" in df.columns
    )
    n_tasks = int(summary.get("n_tasks", len(df)))
    is_smoke = bool(summary.get("smoke_test")) or n_tasks < 40

    lines = [
        "# Ablation Study Report Draft",
        "",
        "## Setup",
        f"- Tasks evaluated: **{n_tasks}**",
        f"- Mock mode: **{summary.get('mock', True)}**",
        f"- Burst load simulation: **{summary.get('burst_load', False)}**",
        "- Strategies: `static_fixed`, `static_round_robin`, `capability_only`, `dynamic`",
        (
            "- **Scope: smoke / subset run — not a full 40-task research result.**"
            if is_smoke
            else "- Scope: full benchmark run (40 tasks)."
        ),
        "",
        "## Metric definitions (kept separate)",
        "",
        "| Metric | Meaning |",
        "| --- | --- |",
        "| `pipeline_success_rate` | Structural end-to-end control-plane success "
        "(decompose → select → execute → aggregate). |",
        "| `task_completion_rate` | **Automated task-completion proxy** "
        "(keyword/structure). **Not** verified semantic correctness. |",
        "| `selection_suitability` | Match to independent benchmark `expected_agents` "
        "(manual GT from task intent + skills + profiles). |",
        "| `selection_accuracy` | Compatibility alias of selection suitability (%). |",
        "| `capability_fallback_rate` | Share of routing decisions that used "
        "capability-threshold fallback. |",
        "| `relative_cost_estimate` | Tokens × **relative** profile "
        "`cost_per_1k_tokens` weights. **Not** actual API invoice spend. |",
        "| `estimated_api_cost` | Compatibility alias of `relative_cost_estimate` "
        "(same relative figure; unavailable when usage cannot be attributed). |",
        "",
        "## Scoring Function",
        "```",
        "Stage A: exclude unavailable agents and agents with C(a,t) < min_capability (default 0.60)",
        "Stage B: Score(a,t) = w_cap * C(a,t) - w_cost * K(a) - w_load * L(a)",
        "```",
        "",
        "## Summary Metrics",
        "",
        _df_to_md(df),
        "",
    ]

    if has_cost:
        lines.append("### Cost notes")
        lines.append("")
        lines.append(
            "- Profile `cost_per_1k_tokens` values (0.10 / 0.35 / 1.50) are "
            "**manually assigned relative weights** for routing research, not "
            "OpenRouter invoice prices."
        )
        cost_notes = []
        for _, row in df.iterrows():
            val = row.get("relative_cost_estimate", row.get("estimated_api_cost"))
            if val is None or (isinstance(val, float) and pd.isna(val)):
                cost_notes.append(
                    f"- `{row['strategy']}`: relative cost estimate **unavailable** "
                    "(no attributable per-agent token usage)."
                )
        if cost_notes:
            lines.extend(cost_notes)
        lines.append("")

    lines.extend(
        [
            "## Charts",
            f"![Metrics bars]({bar})",
            "",
            f"![Suitability vs overhead]({line})",
            "",
            "## Observations (auto-draft)",
            "- Mock execution latency is modeled from agent base latency and load; "
            "use `--live` for wall-clock API latency.",
            "- Acceptance evidence is in `EXPERIMENTS.md`: among dual-eligible agents, "
            "dynamic routing can shift under saturation; shared state detects "
            "contradictory claims.",
            "- Default weights and min_capability=0.60 are initial research settings, "
            "not claimed optimal.",
            "- Do not interpret `task_completion_rate` as human-verified correctness.",
        ]
    )

    try:
        suit_col = "selection_suitability" if has_suitability else "selection_accuracy"
        best = df.loc[df[suit_col].idxmax()]
        lines.append(
            f"- Highest selection suitability: **{best['strategy']}** "
            f"({best[suit_col]}%)."
        )
        if has_pipeline:
            dyn = df[df["strategy"] == "dynamic"]
            if not dyn.empty:
                lines.append(
                    f"- Dynamic pipeline success: **{dyn.iloc[0]['pipeline_success_rate']}%**; "
                    f"completion proxy: **{dyn.iloc[0]['task_completion_rate']}%**."
                )
        dyn = df[df["strategy"] == "dynamic"]
        cap = df[df["strategy"] == "capability_only"]
        if not dyn.empty and not cap.empty:
            lines.append(
                f"- Dynamic vs capability_only completion proxy: "
                f"{dyn.iloc[0]['task_completion_rate']}% vs "
                f"{cap.iloc[0]['task_completion_rate']}%."
            )
    except Exception:
        lines.append("- See CSV/JSON for detailed numeric comparison.")

    lines.extend(
        [
            "",
            "## Files",
            "- `ablation_raw.json` — per-task grades",
            "- `summary_metrics.csv` — aggregated metrics table",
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
