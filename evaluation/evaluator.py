"""Automated grading for selection suitability, completion, conflicts, cost, latency.

Ground truth for agent suitability is independent of the router:
  - Benchmark tasks declare ``expected_agents`` from manually reviewed
    task category → required skills → specialist capability profiles
    (see ``evaluation/generate_benchmark.py`` and
    ``docs/dynamic_agent_selection.md``).
  - Suitability is NOT derived from whatever the router previously selected.
"""

from __future__ import annotations

from typing import Any

from agents.profiles import build_default_profiles
from core.schemas import MetricBundle, SharedStudyState


def grade_task(
    state: SharedStudyState,
    task: dict[str, Any],
    *,
    completed: bool = True,
) -> dict[str, Any]:
    """Grade one orchestrator run against benchmark ground truth."""
    expected_agents = list(task.get("expected_agents") or [])
    selected = [d.selected_agent_id for d in state.routing_log]

    # Selection suitability: fraction of expected specialists that appear in
    # the router's selections (order-tolerant for multi-step tasks).
    if len(expected_agents) == 1:
        suitability = (
            1.0
            if selected and (selected[0] == expected_agents[0] or expected_agents[0] in selected)
            else 0.0
        )
    else:
        hits = sum(1 for a in expected_agents if a in selected)
        suitability = hits / max(1, len(expected_agents))

    # Capability-threshold fallback rate (distinct from executor API mock fallback).
    n_decisions = max(1, len(state.routing_log))
    cap_fallbacks = sum(1 for d in state.routing_log if d.used_capability_fallback)
    capability_fallback_rate = cap_fallbacks / n_decisions

    # Tool presence (soft): share of expected tools observed in traces
    expected_tools = set(task.get("expected_tools") or [])
    used_tools = {t.get("tool") for t in state.tool_traces if t.get("tool")}
    tool_recall = (
        len(expected_tools & used_tools) / len(expected_tools) if expected_tools else 1.0
    )

    # Keyword validation against aggregated text
    blob = (state.aggregated_response + "\n" + "\n".join(state.agent_outputs.values())).lower()
    keywords = task.get("validation_keywords") or []
    kw_hits = sum(1 for k in keywords if k.lower() in blob)
    kw_rate = kw_hits / max(1, len(keywords))

    overheads = [d.routing_overhead_ms for d in state.routing_log]
    exec_secs = [
        float(t.detail.get("execution_sec", 0) or 0)
        for t in state.telemetry
        if t.stage == "agent_output"
    ]
    conflict_rate = (
        len(state.conflict_log) / max(1, len(state.agent_outputs))
        if state.agent_outputs
        else 0.0
    )

    # Estimated API cost from selected agents × token usage (profile unit costs).
    cost_map = {p.agent_id: p.cost_per_1k_tokens for p in build_default_profiles()}
    if selected and state.token_usage.total_tokens:
        # Attribute tokens evenly across selected agents for a reproducible estimate.
        per_agent_tokens = state.token_usage.total_tokens / len(selected)
        estimated_api_cost = sum(
            (per_agent_tokens / 1000.0) * cost_map.get(aid, 0.0) for aid in selected
        )
    else:
        estimated_api_cost = 0.0

    # Completion: finished pipeline + keyword soft check (mock-friendly)
    done = completed and bool(state.agent_outputs) and kw_rate >= 0.2

    return {
        "task_id": task.get("task_id"),
        "completed": done,
        "selection_suitability": round(suitability, 4),
        # Backward-compatible alias used by existing plots/CSV columns.
        "selection_accuracy": round(suitability, 4),
        "capability_fallback_rate": round(capability_fallback_rate, 4),
        "tool_recall": round(tool_recall, 4),
        "keyword_hit_rate": round(kw_rate, 4),
        "scheduling_overhead_ms": round(sum(overheads) / max(1, len(overheads)), 4),
        "prompt_tokens": state.token_usage.prompt_tokens,
        "completion_tokens": state.token_usage.completion_tokens,
        "total_tokens": state.token_usage.total_tokens,
        "execution_latency_sec": round(sum(exec_secs), 4),
        "context_conflict_rate": round(conflict_rate, 4),
        "estimated_api_cost": round(estimated_api_cost, 6),
        "selected_agents": selected,
        "expected_agents": expected_agents,
        "used_fallback": state.used_fallback,
        "used_capability_fallback": any(d.used_capability_fallback for d in state.routing_log),
        "routing_decisions": [
            {
                "subtask_id": d.subtask_id,
                "selected": d.selected_agent_id,
                "mode": d.mode.value if hasattr(d.mode, "value") else d.mode,
                "used_capability_fallback": d.used_capability_fallback,
                "reason": d.reason,
                "score": d.score,
                "capability": d.breakdown.capability_match,
            }
            for d in state.routing_log
        ],
    }


def aggregate_metrics(rows: list[dict[str, Any]]) -> MetricBundle:
    """Aggregate per-task grades into research metrics."""
    n = max(1, len(rows))
    suitability_pct = 100.0 * sum(r.get("selection_suitability", r["selection_accuracy"]) for r in rows) / n
    return MetricBundle(
        task_completion_rate=round(100.0 * sum(1 for r in rows if r["completed"]) / n, 2),
        selection_accuracy=round(suitability_pct, 2),
        selection_suitability=round(suitability_pct, 2),
        capability_fallback_rate=round(
            100.0 * sum(r.get("capability_fallback_rate", 0.0) for r in rows) / n, 2
        ),
        scheduling_overhead_ms=round(
            sum(r["scheduling_overhead_ms"] for r in rows) / n, 4
        ),
        prompt_tokens=sum(r["prompt_tokens"] for r in rows),
        completion_tokens=sum(r["completion_tokens"] for r in rows),
        total_tokens=sum(r["total_tokens"] for r in rows),
        execution_latency_sec=round(sum(r["execution_latency_sec"] for r in rows) / n, 4),
        context_conflict_rate=round(
            100.0 * sum(r["context_conflict_rate"] for r in rows) / n, 2
        ),
        estimated_api_cost=round(sum(r.get("estimated_api_cost", 0.0) for r in rows) / n, 6),
    )
