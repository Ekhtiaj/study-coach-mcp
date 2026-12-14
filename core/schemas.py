"""Pydantic contracts for the multi-agent study-coach research platform."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


class RoutingMode(str, Enum):
    DYNAMIC = "dynamic"
    CAPABILITY_ONLY = "capability_only"
    STATIC_ROUND_ROBIN = "static_round_robin"
    STATIC_FIXED = "static_fixed"


class AgentProfile(BaseModel):
    """Capability metadata used by the dynamic router."""

    agent_id: str
    role_title: str
    model: str
    api_key_env: str
    base_url_env: str
    system_prompt: str
    skills: dict[str, float] = Field(default_factory=dict)
    # Relative research weight for routing / cost estimates — NOT live API prices.
    cost_per_1k_tokens: float = 0.0
    base_latency_sec: float = 1.0
    max_capacity: float = 1.0
    current_load: float = 0.0
    available: bool = True

    def capability_match(self, required_skills: list[str]) -> float:
        """Mean skill score over required skills; missing skills contribute 0.0.

        Empty required_skills returns a neutral 0.5 prior (eligibility filtering
        is skipped for empty skill lists in the dynamic router).
        """
        if not required_skills:
            return 0.5
        return sum(self.skills.get(s, 0.0) for s in required_skills) / len(required_skills)

    def load_norm(self) -> float:
        """Normalize current_load into [0, 1] relative to max_capacity."""
        return min(1.0, self.current_load / max(self.max_capacity, 1e-6))

    def bump_load(self, delta: float = 0.15) -> None:
        """Increase in-flight workload (clamped to max_capacity). Prefer reserve_load()."""
        self.reserve_load(delta)

    def reserve_load(self, delta: float = 0.15) -> float:
        """Reserve up to ``delta`` without exceeding max_capacity.

        Returns the amount actually reserved (may be less than ``delta`` when
        near capacity, or 0.0 when already at max). Callers must release exactly
        this returned amount in a finally block.
        """
        if delta <= 0:
            return 0.0
        room = max(0.0, self.max_capacity - self.current_load)
        reserved = min(float(delta), room)
        self.current_load = round(self.current_load + reserved, 6)
        return reserved

    def release_load(self, delta: float = 0.15) -> None:
        """Release previously reserved workload (never below 0)."""
        self.current_load = round(max(0.0, self.current_load - max(0.0, float(delta))), 6)


class Subtask(BaseModel):
    id: str
    description: str
    required_skills: list[str] = Field(default_factory=list)
    priority: float = 0.5
    depends_on: list[str] = Field(default_factory=list)
    mcp_tools: list[str] = Field(default_factory=list)
    context_keys: list[str] = Field(default_factory=list)


class DecompositionPlan(BaseModel):
    goal: str
    subtasks: list[Subtask]
    rationale: str = ""
    source: Literal["llm", "heuristic_fallback"] = "heuristic_fallback"


class ScoreBreakdown(BaseModel):
    capability_match: float
    cost_norm: float
    load_norm: float
    total: float
    w_cap: float = 0.60
    w_cost: float = 0.25
    w_load: float = 0.15


class CandidateScore(BaseModel):
    agent_id: str
    score: float
    breakdown: ScoreBreakdown
    eligible: bool = True
    exclusion_reason: str = ""


class RoutingDecision(BaseModel):
    subtask_id: str
    selected_agent_id: str
    mode: RoutingMode
    score: float
    breakdown: ScoreBreakdown
    candidates: list[CandidateScore] = Field(default_factory=list)
    routing_overhead_ms: float = 0.0
    reason: str = ""
    used_capability_fallback: bool = False
    min_capability: float = 0.60


class ConflictRecord(BaseModel):
    ts: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    agent_id: str
    kind: str
    detail: str
    existing_fact: str = ""
    new_claim: str = ""


class TelemetryEvent(BaseModel):
    ts: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    stage: str
    detail: dict[str, Any] = Field(default_factory=dict)


class TokenUsage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class ConversationTurn(BaseModel):
    """One user → assistant exchange retained for multi-turn context."""

    turn: int
    user: str
    assistant: str
    topic: str = ""
    agents: list[str] = Field(default_factory=list)
    subtasks: list[str] = Field(default_factory=list)
    facts_carried: int = 0
    ts: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class AgentMessage(BaseModel):
    """Addressed inter-agent message (handoff / request / broadcast)."""

    message_id: str
    session_id: str
    from_agent: str
    to_agent: str  # concrete agent_id or "*" for broadcast
    kind: str = "handoff"
    content: str
    related_subtask: str = ""
    read: bool = False
    ts: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class SharedStudyState(BaseModel):
    """Unified shared context across agents in one session."""

    session_id: str
    goal: str = ""
    topic: str = ""
    version: int = 0
    compressed_facts: list[str] = Field(default_factory=list)
    topic_mastery_cache: dict[str, float] = Field(default_factory=dict)
    weak_topics: list[str] = Field(default_factory=list)
    notes_excerpt: str = ""
    messages: list[dict[str, str]] = Field(default_factory=list)
    agent_messages: list[AgentMessage] = Field(default_factory=list)
    routing_log: list[RoutingDecision] = Field(default_factory=list)
    conflict_log: list[ConflictRecord] = Field(default_factory=list)
    telemetry: list[TelemetryEvent] = Field(default_factory=list)
    agent_outputs: dict[str, str] = Field(default_factory=dict)
    tool_traces: list[dict[str, Any]] = Field(default_factory=list)
    token_usage: TokenUsage = Field(default_factory=TokenUsage)
    mock: bool = False
    used_fallback: bool = False
    aggregated_response: str = ""
    schedule_waves: list[list[str]] = Field(default_factory=list)

    # Multi-turn conversation support (context is never lost between turns)
    turns: list[ConversationTurn] = Field(default_factory=list)
    turn_index: int = 0
    note_filename: str = ""

    # Back-compat aliases used by older helpers
    @property
    def key_facts(self) -> list[str]:
        return self.compressed_facts

    @property
    def latest_user_message(self) -> str:
        return self.turns[-1].user if self.turns else self.goal


class AgentResult(BaseModel):
    subtask_id: str
    agent_id: str
    content: str
    tool_traces: list[dict[str, Any]] = Field(default_factory=list)
    mock: bool = False
    execution_sec: float = 0.0
    tokens: TokenUsage = Field(default_factory=TokenUsage)
    fallback_reason: str | None = None


class MetricBundle(BaseModel):
    pipeline_success_rate: float = 0.0
    task_completion_rate: float = 0.0  # automated proxy rate (%); not semantic GT
    selection_accuracy: float = 0.0  # = selection_suitability (%); plot/CSV compat
    selection_suitability: float = 0.0
    capability_fallback_rate: float = 0.0
    scheduling_overhead_ms: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    execution_latency_sec: float = 0.0
    context_conflict_rate: float = 0.0
    # Relative profile cost estimate (tokens × profile weights). Not invoice spend.
    # ``estimated_api_cost`` kept as a backward-compatible alias field name in CSV.
    relative_cost_estimate: float | None = None
    estimated_api_cost: float | None = None  # alias of relative_cost_estimate


StudyState = SharedStudyState
