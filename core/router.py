"""Capability-cost-load dynamic router + ablation baseline strategies.

Score(a,t) = w_cap * CapMatch(a,t) - w_cost * CostNorm(a) - w_load * LoadNorm(a)
"""

from __future__ import annotations

import time

from agents.registry import AgentRegistry
from core.schemas import (
    AgentProfile,
    CandidateScore,
    RoutingDecision,
    RoutingMode,
    ScoreBreakdown,
    Subtask,
)

# Hardcoded role rules for static_fixed ablation baseline
STATIC_FIXED_MAP: dict[str, str] = {
    "parsing": "note_extractor",
    "summarization": "note_extractor",
    "fact_extraction": "note_extractor",
    "quiz_generation": "quiz_tracker",
    "mastery_tracking": "quiz_tracker",
    "structured_qa": "quiz_tracker",
    "deep_reasoning": "concept_tutor",
    "error_diagnosis": "concept_tutor",
    "step_by_step_explanation": "concept_tutor",
    "code_verification": "concept_tutor",
}


def score_agent(
    agent: AgentProfile,
    subtask: Subtask,
    *,
    max_cost: float,
    w_cap: float = 0.60,
    w_cost: float = 0.25,
    w_load: float = 0.15,
    capability_only: bool = False,
) -> ScoreBreakdown:
    """Compute transparent utility breakdown for one (agent, subtask) pair."""
    cap = agent.capability_match(subtask.required_skills)
    cost_norm = (agent.cost_per_1k_tokens / max_cost) if max_cost > 0 else 0.0
    load_norm = agent.load_norm()
    if capability_only:
        return ScoreBreakdown(
            capability_match=round(cap, 4),
            cost_norm=0.0,
            load_norm=0.0,
            total=round(cap, 4),
            w_cap=1.0,
            w_cost=0.0,
            w_load=0.0,
        )
    total = w_cap * cap - w_cost * cost_norm - w_load * load_norm
    return ScoreBreakdown(
        capability_match=round(cap, 4),
        cost_norm=round(cost_norm, 4),
        load_norm=round(load_norm, 4),
        total=round(total, 4),
        w_cap=w_cap,
        w_cost=w_cost,
        w_load=w_load,
    )


class CapabilityRouter:
    """Select agents under dynamic / capability_only / RR / static_fixed modes."""

    def __init__(
        self,
        registry: AgentRegistry,
        mode: RoutingMode = RoutingMode.DYNAMIC,
        w_cap: float = 0.60,
        w_cost: float = 0.25,
        w_load: float = 0.15,
    ) -> None:
        self.registry = registry
        self.mode = mode
        self.w_cap = w_cap
        self.w_cost = w_cost
        self.w_load = w_load
        self._rr_index = 0

    def set_weights(self, w_cap: float, w_cost: float, w_load: float) -> None:
        self.w_cap, self.w_cost, self.w_load = w_cap, w_cost, w_load

    def route(
        self,
        subtask: Subtask,
        mode: RoutingMode | None = None,
        subtask_index: int | None = None,
    ) -> RoutingDecision:
        t0 = time.perf_counter()
        active = mode or self.mode
        agents = self.registry.all()

        if active == RoutingMode.STATIC_ROUND_ROBIN:
            decision = self._round_robin(subtask, agents, subtask_index)
        elif active == RoutingMode.STATIC_FIXED:
            decision = self._static_fixed(subtask, agents)
        else:
            decision = self._scored(
                subtask, agents, capability_only=(active == RoutingMode.CAPABILITY_ONLY)
            )
            decision.mode = active

        decision.routing_overhead_ms = round((time.perf_counter() - t0) * 1000, 3)
        return decision

    def _scored(
        self, subtask: Subtask, agents: list[AgentProfile], capability_only: bool
    ) -> RoutingDecision:
        max_cost = max((a.cost_per_1k_tokens for a in agents), default=1.0) or 1.0
        candidates: list[CandidateScore] = []
        for agent in agents:
            bd = score_agent(
                agent,
                subtask,
                max_cost=max_cost,
                w_cap=self.w_cap,
                w_cost=self.w_cost,
                w_load=self.w_load,
                capability_only=capability_only,
            )
            candidates.append(
                CandidateScore(agent_id=agent.agent_id, score=bd.total, breakdown=bd)
            )
        winner = max(candidates, key=lambda c: c.score)
        mode = (
            RoutingMode.CAPABILITY_ONLY if capability_only else RoutingMode.DYNAMIC
        )
        return RoutingDecision(
            subtask_id=subtask.id,
            selected_agent_id=winner.agent_id,
            mode=mode,
            score=winner.score,
            breakdown=winner.breakdown,
            candidates=candidates,
            reason=_reason(mode, subtask, winner),
        )

    def _round_robin(
        self, subtask: Subtask, agents: list[AgentProfile], subtask_index: int | None
    ) -> RoutingDecision:
        idx = subtask_index if subtask_index is not None else self._rr_index
        self._rr_index += 1
        winner = agents[idx % len(agents)]
        bd = ScoreBreakdown(capability_match=0, cost_norm=0, load_norm=0, total=0)
        candidates = [
            CandidateScore(
                agent_id=a.agent_id,
                score=1.0 if a.agent_id == winner.agent_id else 0.0,
                breakdown=bd,
            )
            for a in agents
        ]
        return RoutingDecision(
            subtask_id=subtask.id,
            selected_agent_id=winner.agent_id,
            mode=RoutingMode.STATIC_ROUND_ROBIN,
            score=0.0,
            breakdown=bd,
            candidates=candidates,
            reason=f"static_round_robin idx={idx % len(agents)} → {winner.agent_id}",
        )

    def _static_fixed(
        self, subtask: Subtask, agents: list[AgentProfile]
    ) -> RoutingDecision:
        votes = {a.agent_id: 0 for a in agents}
        for skill in subtask.required_skills:
            mapped = STATIC_FIXED_MAP.get(skill)
            if mapped in votes:
                votes[mapped] += 1
        winner_id = max(votes, key=votes.get) if any(votes.values()) else agents[0].agent_id
        bd = ScoreBreakdown(
            capability_match=float(votes.get(winner_id, 0)),
            cost_norm=0,
            load_norm=0,
            total=float(votes.get(winner_id, 0)),
        )
        candidates = [
            CandidateScore(agent_id=aid, score=float(v), breakdown=bd)
            for aid, v in votes.items()
        ]
        return RoutingDecision(
            subtask_id=subtask.id,
            selected_agent_id=winner_id,
            mode=RoutingMode.STATIC_FIXED,
            score=bd.total,
            breakdown=bd,
            candidates=candidates,
            reason=f"static_fixed votes={votes} → {winner_id}",
        )


def _reason(mode: RoutingMode, subtask: Subtask, winner: CandidateScore) -> str:
    skills = ",".join(subtask.required_skills) or "∅"
    bd = winner.breakdown
    if mode == RoutingMode.CAPABILITY_ONLY:
        return f"capability_only [{skills}] → {winner.agent_id} ({bd.total:.3f})"
    return (
        f"dynamic: {bd.w_cap}*cap={bd.capability_match:.2f} "
        f"-{bd.w_cost}*cost={bd.cost_norm:.2f} "
        f"-{bd.w_load}*load={bd.load_norm:.2f} → {winner.agent_id} ({bd.total:.3f})"
    )
