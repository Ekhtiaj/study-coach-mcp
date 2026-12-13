"""Capability-cost-load dynamic router + ablation baseline strategies.

Two-stage dynamic selection
---------------------------
Stage A — Capability eligibility filtering:
  Agents with C(a,t) < min_capability are excluded (default 0.60).
  Unavailable agents are always excluded.
  If required_skills is empty, Stage A is skipped (all available agents eligible).

Stage B — Weighted utility among eligible agents:
  Score(a,t) = w_cap * C(a,t) - w_cost * K(a) - w_load * L(a)

  C(a,t) = mean skill score over required skills (missing skill → 0.0)
  K(a)   = cost_per_1k_tokens / max_cost among considered agents  (∈ [0, 1])
  L(a)   = current_load / max_capacity clamped to [0, 1]

Default weights (initial configuration; not claimed optimal):
  w_cap=0.60, w_cost=0.25, w_load=0.15  (non-negative, sum to 1)

Fallback when no available agent meets the threshold:
  Select the available agent with the highest C(a,t), set
  used_capability_fallback=True, and record an explicit reason.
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

# Initial research default — not claimed optimal; overridable per experiment.
DEFAULT_MIN_CAPABILITY = 0.60
_WEIGHT_EPS = 1e-6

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


def validate_weights(w_cap: float, w_cost: float, w_load: float) -> None:
    """Require non-negative weights that sum to 1.0."""
    if w_cap < 0 or w_cost < 0 or w_load < 0:
        raise ValueError(f"Weights must be non-negative; got {w_cap}, {w_cost}, {w_load}")
    total = w_cap + w_cost + w_load
    if abs(total - 1.0) > _WEIGHT_EPS:
        raise ValueError(f"Weights must sum to 1.0; got {total} from {w_cap}+{w_cost}+{w_load}")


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
    # Consistent cost normalization: relative to max among considered agents.
    # Identical costs → all K=1.0 (or 0.0 if max_cost==0); no division-by-zero.
    if max_cost > 0:
        cost_norm = agent.cost_per_1k_tokens / max_cost
    else:
        cost_norm = 0.0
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
        min_capability: float = DEFAULT_MIN_CAPABILITY,
    ) -> None:
        validate_weights(w_cap, w_cost, w_load)
        if not 0.0 <= min_capability <= 1.0:
            raise ValueError(f"min_capability must be in [0, 1]; got {min_capability}")
        self.registry = registry
        self.mode = mode
        self.w_cap = w_cap
        self.w_cost = w_cost
        self.w_load = w_load
        self.min_capability = min_capability
        self._rr_index = 0

    def set_weights(self, w_cap: float, w_cost: float, w_load: float) -> None:
        validate_weights(w_cap, w_cost, w_load)
        self.w_cap, self.w_cost, self.w_load = w_cap, w_cost, w_load

    def set_min_capability(self, min_capability: float) -> None:
        if not 0.0 <= min_capability <= 1.0:
            raise ValueError(f"min_capability must be in [0, 1]; got {min_capability}")
        self.min_capability = min_capability

    def route(
        self,
        subtask: Subtask,
        mode: RoutingMode | None = None,
        subtask_index: int | None = None,
    ) -> RoutingDecision:
        t0 = time.perf_counter()
        active = mode or self.mode
        agents = self.registry.all()
        if not agents:
            raise ValueError("Cannot route: agent registry is empty")

        if active == RoutingMode.STATIC_ROUND_ROBIN:
            decision = self._round_robin(subtask, agents, subtask_index)
        elif active == RoutingMode.STATIC_FIXED:
            decision = self._static_fixed(subtask, agents)
        elif active == RoutingMode.CAPABILITY_ONLY:
            decision = self._capability_only(subtask, agents)
        else:
            decision = self._dynamic(subtask, agents)

        decision.routing_overhead_ms = round((time.perf_counter() - t0) * 1000, 3)
        return decision

    def _dynamic(self, subtask: Subtask, agents: list[AgentProfile]) -> RoutingDecision:
        """Stage A eligibility filter + Stage B weighted scoring among eligible."""
        available = [a for a in agents if a.available]
        if not available:
            raise ValueError("Cannot route: no available agents")

        skip_threshold = not subtask.required_skills
        threshold = self.min_capability
        max_cost = max((a.cost_per_1k_tokens for a in available), default=0.0)

        candidates: list[CandidateScore] = []
        eligible: list[CandidateScore] = []

        for agent in agents:
            bd = score_agent(
                agent,
                subtask,
                max_cost=max_cost if max_cost > 0 else 1.0,
                w_cap=self.w_cap,
                w_cost=self.w_cost,
                w_load=self.w_load,
                capability_only=False,
            )
            if not agent.available:
                candidates.append(
                    CandidateScore(
                        agent_id=agent.agent_id,
                        score=bd.total,
                        breakdown=bd,
                        eligible=False,
                        exclusion_reason="unavailable",
                    )
                )
                continue
            if not skip_threshold and bd.capability_match < threshold:
                candidates.append(
                    CandidateScore(
                        agent_id=agent.agent_id,
                        score=bd.total,
                        breakdown=bd,
                        eligible=False,
                        exclusion_reason=(
                            f"capability {bd.capability_match:.4f} < "
                            f"min_capability {threshold:.2f}"
                        ),
                    )
                )
                continue
            cs = CandidateScore(
                agent_id=agent.agent_id,
                score=bd.total,
                breakdown=bd,
                eligible=True,
            )
            candidates.append(cs)
            eligible.append(cs)

        used_fallback = False
        if eligible:
            winner = max(eligible, key=lambda c: c.score)
            reason = _reason(RoutingMode.DYNAMIC, subtask, winner, fallback=False)
        else:
            # Approved fallback: highest-capability available agent (not silent).
            used_fallback = True
            avail_scored = [c for c in candidates if c.exclusion_reason != "unavailable"]
            winner = max(avail_scored, key=lambda c: c.breakdown.capability_match)
            reason = (
                f"capability_fallback: no agent met min_capability={threshold:.2f}; "
                f"selected highest-capability available {winner.agent_id} "
                f"(C={winner.breakdown.capability_match:.4f}) "
                f"[{','.join(subtask.required_skills) or '∅'}]"
            )

        return RoutingDecision(
            subtask_id=subtask.id,
            selected_agent_id=winner.agent_id,
            mode=RoutingMode.DYNAMIC,
            score=winner.score,
            breakdown=winner.breakdown,
            candidates=candidates,
            reason=reason,
            used_capability_fallback=used_fallback,
            min_capability=threshold,
        )

    def _capability_only(
        self, subtask: Subtask, agents: list[AgentProfile]
    ) -> RoutingDecision:
        """Baseline: max capability among available agents (no cost/load, no threshold)."""
        available = [a for a in agents if a.available]
        if not available:
            raise ValueError("Cannot route: no available agents")

        max_cost = max((a.cost_per_1k_tokens for a in available), default=0.0) or 1.0
        candidates: list[CandidateScore] = []
        pool: list[CandidateScore] = []
        for agent in agents:
            bd = score_agent(
                agent,
                subtask,
                max_cost=max_cost,
                capability_only=True,
            )
            if not agent.available:
                candidates.append(
                    CandidateScore(
                        agent_id=agent.agent_id,
                        score=bd.total,
                        breakdown=bd,
                        eligible=False,
                        exclusion_reason="unavailable",
                    )
                )
                continue
            cs = CandidateScore(
                agent_id=agent.agent_id,
                score=bd.total,
                breakdown=bd,
                eligible=True,
            )
            candidates.append(cs)
            pool.append(cs)

        winner = max(pool, key=lambda c: c.score)
        return RoutingDecision(
            subtask_id=subtask.id,
            selected_agent_id=winner.agent_id,
            mode=RoutingMode.CAPABILITY_ONLY,
            score=winner.score,
            breakdown=winner.breakdown,
            candidates=candidates,
            reason=_reason(RoutingMode.CAPABILITY_ONLY, subtask, winner),
            used_capability_fallback=False,
            min_capability=self.min_capability,
        )

    def _round_robin(
        self, subtask: Subtask, agents: list[AgentProfile], subtask_index: int | None
    ) -> RoutingDecision:
        if not agents:
            raise ValueError("Cannot route: agent registry is empty")
        available = [a for a in agents if a.available]
        if not available:
            raise ValueError("Cannot route: no available agents")

        idx = subtask_index if subtask_index is not None else self._rr_index
        self._rr_index += 1
        winner = available[idx % len(available)]
        bd = ScoreBreakdown(capability_match=0, cost_norm=0, load_norm=0, total=0)
        candidates: list[CandidateScore] = []
        for a in agents:
            if not a.available:
                candidates.append(
                    CandidateScore(
                        agent_id=a.agent_id,
                        score=0.0,
                        breakdown=bd,
                        eligible=False,
                        exclusion_reason="unavailable",
                    )
                )
            else:
                candidates.append(
                    CandidateScore(
                        agent_id=a.agent_id,
                        score=1.0 if a.agent_id == winner.agent_id else 0.0,
                        breakdown=bd,
                        eligible=True,
                    )
                )
        return RoutingDecision(
            subtask_id=subtask.id,
            selected_agent_id=winner.agent_id,
            mode=RoutingMode.STATIC_ROUND_ROBIN,
            score=0.0,
            breakdown=bd,
            candidates=candidates,
            reason=(
                f"static_round_robin idx={idx % len(available)} "
                f"among {len(available)} available → {winner.agent_id}"
            ),
            used_capability_fallback=False,
            min_capability=self.min_capability,
        )

    def _static_fixed(
        self, subtask: Subtask, agents: list[AgentProfile]
    ) -> RoutingDecision:
        if not agents:
            raise ValueError("Cannot route: agent registry is empty")
        available = [a for a in agents if a.available]
        if not available:
            raise ValueError("Cannot route: no available agents")

        votes = {a.agent_id: 0 for a in agents}
        for skill in subtask.required_skills:
            mapped = STATIC_FIXED_MAP.get(skill)
            if mapped in votes:
                votes[mapped] += 1

        preferred_id = (
            max(votes, key=votes.get) if any(votes.values()) else available[0].agent_id
        )
        preferred = next((a for a in agents if a.agent_id == preferred_id), None)
        if preferred is not None and preferred.available:
            winner_id = preferred_id
            reason = f"static_fixed votes={votes} → {winner_id}"
        else:
            # Mapped specialist unavailable: pick highest vote among available,
            # else first available agent. Always recorded explicitly in reason
            # (not capability-threshold fallback — that flag stays False here).
            avail_votes = {a.agent_id: votes.get(a.agent_id, 0) for a in available}
            if any(avail_votes.values()):
                winner_id = max(avail_votes, key=avail_votes.get)
            else:
                winner_id = available[0].agent_id
            reason = (
                f"static_fixed_fallback: mapped={preferred_id} unavailable; "
                f"votes={votes}; selected available {winner_id}"
            )

        bd = ScoreBreakdown(
            capability_match=float(votes.get(winner_id, 0)),
            cost_norm=0,
            load_norm=0,
            total=float(votes.get(winner_id, 0)),
        )
        candidates: list[CandidateScore] = []
        for a in agents:
            candidates.append(
                CandidateScore(
                    agent_id=a.agent_id,
                    score=float(votes.get(a.agent_id, 0)),
                    breakdown=bd,
                    eligible=a.available,
                    exclusion_reason="" if a.available else "unavailable",
                )
            )
        return RoutingDecision(
            subtask_id=subtask.id,
            selected_agent_id=winner_id,
            mode=RoutingMode.STATIC_FIXED,
            score=bd.total,
            breakdown=bd,
            candidates=candidates,
            reason=reason,
            used_capability_fallback=False,
            min_capability=self.min_capability,
        )


def _reason(
    mode: RoutingMode,
    subtask: Subtask,
    winner: CandidateScore,
    *,
    fallback: bool = False,
) -> str:
    skills = ",".join(subtask.required_skills) or "∅"
    bd = winner.breakdown
    if mode == RoutingMode.CAPABILITY_ONLY:
        return f"capability_only [{skills}] → {winner.agent_id} ({bd.total:.3f})"
    if fallback:
        return (
            f"capability_fallback [{skills}] → {winner.agent_id} "
            f"(C={bd.capability_match:.3f})"
        )
    return (
        f"dynamic: {bd.w_cap}*cap={bd.capability_match:.2f} "
        f"-{bd.w_cost}*cost={bd.cost_norm:.2f} "
        f"-{bd.w_load}*load={bd.load_norm:.2f} → {winner.agent_id} ({bd.total:.3f})"
    )
