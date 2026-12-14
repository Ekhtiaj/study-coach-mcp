"""Automated grading for selection suitability, completion proxy, and pipeline success.

Ground truth for agent suitability is independent of the router:
  - Benchmark tasks declare ``expected_agents`` from manually reviewed
    task category → required skills → specialist capability profiles
    (see ``evaluation/generate_benchmark.py`` and
    ``docs/dynamic_agent_selection.md``).
  - Suitability is NOT derived from whatever the router previously selected.

Metrics (kept separate on purpose):
  - pipeline_success: control-plane + execution finished without fatal gaps
  - task_completion_proxy: automated keyword/structure proxy — NOT semantic correctness
  - selection_suitability: match to independent expected_agents
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from agents.profiles import build_default_profiles
from core.schemas import MetricBundle, SharedStudyState


def _pipeline_success(state: SharedStudyState, task: dict[str, Any]) -> tuple[bool, dict[str, bool]]:
    """Structural evidence that the multi-agent pipeline ran end-to-end."""
    tools = {t.get("tool") for t in state.tool_traces if t.get("tool")}
    flags = {
        "decomposition": "decompose_task" in tools or bool(state.schedule_waves) or bool(state.routing_log),
        "agent_selection": bool(state.routing_log) and "select_agent" in tools,
        "agent_execution": bool(state.agent_outputs),
        "aggregation": bool((state.aggregated_response or "").strip()),
        "required_tools": True,
    }
    expected_tools = set(task.get("expected_tools") or [])
    if expected_tools:
        # Soft structural check: at least one expected tool observed when declared.
        flags["required_tools"] = bool(expected_tools & tools)
    # No explicit fatal error marker in telemetry
    flags["no_fatal_error"] = not any(
        (t.stage or "").endswith("error") for t in state.telemetry
    )
    ok = all(flags.values())
    return ok, flags


def _per_agent_relative_cost(state: SharedStudyState) -> tuple[float | None, str]:
    """Relative profile cost from per-agent telemetry × profile cost weights.

    Profile ``cost_per_1k_tokens`` values are manually assigned relative weights
    for routing/research comparison — **not** live OpenRouter invoice prices.
    Returns (estimate, note). Estimate is None when per-agent usage cannot be
    attributed. Does NOT invent an equal-split allocation.
    """
    cost_map = {p.agent_id: p.cost_per_1k_tokens for p in build_default_profiles()}
    total_cost = 0.0
    attributed = 0
    for event in state.telemetry:
        if event.stage != "agent_output":
            continue
        agent_id = event.detail.get("agent_id")
        tokens = event.detail.get("tokens") or {}
        total_tokens = int(tokens.get("total_tokens") or 0)
        if not agent_id or total_tokens <= 0:
            continue
        total_cost += (total_tokens / 1000.0) * float(cost_map.get(str(agent_id), 0.0))
        attributed += 1
    if attributed == 0:
        return None, (
            "unavailable: no per-agent token usage in telemetry; "
            "relative profile cost cannot be attributed"
        )
    return (
        round(total_cost, 6),
        f"relative_profile_cost from {attributed} agent_outputs "
        f"(not actual API invoice spend)",
    )


def grade_task(
    state: SharedStudyState,
    task: dict[str, Any],
    *,
    completed: bool | None = None,
) -> dict[str, Any]:
    """Grade one orchestrator run against benchmark ground truth.

    ``completed`` is deprecated. Pipeline success and the completion proxy are
    derived from state evidence. Passing ``completed=True`` no longer forces
    task completion.
    """
    expected_agents = list(task.get("expected_agents") or [])
    selected = [d.selected_agent_id for d in state.routing_log]

    # --- Selection suitability (independent GT) ---
    if len(expected_agents) == 1:
        suitability = (
            1.0
            if selected and (selected[0] == expected_agents[0] or expected_agents[0] in selected)
            else 0.0
        )
    else:
        hits = sum(1 for a in expected_agents if a in selected)
        suitability = hits / max(1, len(expected_agents))

    # --- Capability-threshold fallback rate ---
    n_decisions = max(1, len(state.routing_log))
    cap_fallbacks = sum(1 for d in state.routing_log if d.used_capability_fallback)
    capability_fallback_rate = cap_fallbacks / n_decisions

    # --- Tools / keywords (supporting signals) ---
    expected_tools = set(task.get("expected_tools") or [])
    used_tools = {t.get("tool") for t in state.tool_traces if t.get("tool")}
    tool_recall = (
        len(expected_tools & used_tools) / len(expected_tools) if expected_tools else 1.0
    )

    blob = (state.aggregated_response + "\n" + "\n".join(state.agent_outputs.values())).lower()
    keywords = task.get("validation_keywords") or []
    kw_hits = sum(1 for k in keywords if k.lower() in blob)
    kw_rate = kw_hits / max(1, len(keywords)) if keywords else 0.0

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

    pipeline_ok, pipeline_flags = _pipeline_success(state, task)

    # Automated completion proxy — NOT claimed semantic correctness.
    # Requires pipeline success + non-empty answer + keyword support when keywords exist.
    if keywords:
        completion_proxy = pipeline_ok and kw_rate >= 0.2
    else:
        completion_proxy = pipeline_ok and len((state.aggregated_response or "").strip()) >= 40

    relative_cost, cost_note = _per_agent_relative_cost(state)

    return {
        "task_id": task.get("task_id"),
        "pipeline_success": pipeline_ok,
        "pipeline_flags": pipeline_flags,
        "task_completion_proxy": completion_proxy,
        "task_completion_proxy_note": (
            "Automated keyword/structure proxy only; not verified semantic correctness."
        ),
        # Backward-compatible alias used by existing plots/CSV columns.
        "completed": completion_proxy,
        "selection_suitability": round(suitability, 4),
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
        "relative_cost_estimate": relative_cost,
        # Compat alias — same relative profile estimate, not invoice spend.
        "estimated_api_cost": relative_cost,
        "estimated_api_cost_note": cost_note,
        "relative_cost_estimate_note": cost_note,
        "selected_agents": selected,
        "expected_agents": expected_agents,
        "used_fallback": state.used_fallback,
        "used_capability_fallback": any(d.used_capability_fallback for d in state.routing_log),
        # Workload / assignment distribution signal (counts of who was selected).
        "agent_selection_counts": dict(Counter(selected)),
        "routing_decisions": [
            {
                "subtask_id": d.subtask_id,
                "selected": d.selected_agent_id,
                "mode": d.mode.value if hasattr(d.mode, "value") else d.mode,
                "used_capability_fallback": d.used_capability_fallback,
                "reason": d.reason,
                "score": d.score,
                "capability": d.breakdown.capability_match,
                "load_norm": d.breakdown.load_norm,
                "cost_norm": d.breakdown.cost_norm,
            }
            for d in state.routing_log
        ],
    }


def aggregate_selection_distribution(rows: list[dict[str, Any]]) -> dict[str, int]:
    """Sum per-agent selection counts across graded tasks."""
    totals: Counter[str] = Counter()
    for row in rows:
        totals.update(row.get("agent_selection_counts") or {})
    return dict(totals)


def aggregate_metrics(rows: list[dict[str, Any]]) -> MetricBundle:
    """Aggregate per-task grades into research metrics."""
    n = max(1, len(rows))
    suitability_pct = (
        100.0
        * sum(r.get("selection_suitability", r.get("selection_accuracy", 0.0)) for r in rows)
        / n
    )
    costs = [
        r.get("relative_cost_estimate", r.get("estimated_api_cost")) for r in rows
    ]
    known_costs = [c for c in costs if isinstance(c, (int, float))]
    avg_cost: float | None
    if known_costs:
        avg_cost = round(sum(known_costs) / len(known_costs), 6)
    else:
        avg_cost = None

    return MetricBundle(
        pipeline_success_rate=round(
            100.0 * sum(1 for r in rows if r.get("pipeline_success")) / n, 2
        ),
        task_completion_rate=round(
            100.0
            * sum(1 for r in rows if r.get("task_completion_proxy", r.get("completed")))
            / n,
            2,
        ),
        selection_accuracy=round(suitability_pct, 2),
        selection_suitability=round(suitability_pct, 2),
        capability_fallback_rate=round(
            100.0 * sum(r.get("capability_fallback_rate", 0.0) for r in rows) / n, 2
        ),
        scheduling_overhead_ms=round(
            sum(r.get("scheduling_overhead_ms", 0.0) for r in rows) / n, 4
        ),
        prompt_tokens=sum(r.get("prompt_tokens", 0) for r in rows),
        completion_tokens=sum(r.get("completion_tokens", 0) for r in rows),
        total_tokens=sum(r.get("total_tokens", 0) for r in rows),
        execution_latency_sec=round(
            sum(r.get("execution_latency_sec", 0.0) for r in rows) / n, 4
        ),
        context_conflict_rate=round(
            100.0 * sum(r.get("context_conflict_rate", 0.0) for r in rows) / n, 2
        ),
        relative_cost_estimate=avg_cost,
        estimated_api_cost=avg_cost,
    )
