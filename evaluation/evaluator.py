"""Automated grading for selection accuracy, completion, conflicts, cost, latency."""

from __future__ import annotations

from typing import Any

from core.schemas import MetricBundle, SharedStudyState


def grade_task(
    state: SharedStudyState,
    task: dict[str, Any],
    *,
    completed: bool = True,
) -> dict[str, Any]:
    """Grade one orchestrator run against benchmark ground truth."""
    expected_agents = task.get("expected_agents") or []
    selected = [d.selected_agent_id for d in state.routing_log]

    # Selection accuracy: fraction of expected agents that appear in selections
    # (order-tolerant for multi-step; exact first-match for single-agent tasks)
    if len(expected_agents) == 1:
        sel_acc = 1.0 if selected and selected[0] == expected_agents[0] else (
            1.0 if expected_agents[0] in selected else 0.0
        )
    else:
        hits = sum(1 for a in expected_agents if a in selected)
        sel_acc = hits / max(1, len(expected_agents))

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

    # Completion: finished pipeline + keyword soft check (mock-friendly)
    done = completed and bool(state.agent_outputs) and kw_rate >= 0.2

    return {
        "task_id": task.get("task_id"),
        "completed": done,
        "selection_accuracy": round(sel_acc, 4),
        "tool_recall": round(tool_recall, 4),
        "keyword_hit_rate": round(kw_rate, 4),
        "scheduling_overhead_ms": round(sum(overheads) / max(1, len(overheads)), 4),
        "prompt_tokens": state.token_usage.prompt_tokens,
        "completion_tokens": state.token_usage.completion_tokens,
        "total_tokens": state.token_usage.total_tokens,
        "execution_latency_sec": round(sum(exec_secs), 4),
        "context_conflict_rate": round(conflict_rate, 4),
        "selected_agents": selected,
        "expected_agents": expected_agents,
        "used_fallback": state.used_fallback,
    }


def aggregate_metrics(rows: list[dict[str, Any]]) -> MetricBundle:
    """Aggregate per-task grades into the 6 research metrics."""
    n = max(1, len(rows))
    return MetricBundle(
        task_completion_rate=round(100.0 * sum(1 for r in rows if r["completed"]) / n, 2),
        selection_accuracy=round(
            100.0 * sum(r["selection_accuracy"] for r in rows) / n, 2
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
    )
