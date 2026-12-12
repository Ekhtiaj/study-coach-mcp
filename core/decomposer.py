"""LLM task decomposer with strict JSON parsing + deterministic fallback.

Fresh goals are decomposed (LLM when available, deterministic otherwise). Follow-up
messages inside an existing conversation are turned into a single focused subtask
so the user's specific question is answered quickly without re-running the whole
pipeline and without losing context.
"""

from __future__ import annotations

import json
import re
from typing import Any

from core.schemas import DecompositionPlan, Subtask

SKILL_VOCAB = {
    "parsing",
    "summarization",
    "fact_extraction",
    "quiz_generation",
    "mastery_tracking",
    "structured_qa",
    "deep_reasoning",
    "error_diagnosis",
    "step_by_step_explanation",
    "code_verification",
}

_QUIZ_CUES = ("quiz", "test", "practice", "drill", "assess", "exercise", "more questions", "flashcard")
_SUMMARY_CUES = ("summar", "checklist", "recap", "review", "revise", "key facts", "extract")
_EXPLAIN_CUES = (
    "explain",
    "why",
    "how",
    "simpler",
    "simple",
    "example",
    "worked",
    "deeper",
    "elaborate",
    "clarify",
    "difference",
    "differ",
    " vs ",
    "versus",
    "compare",
    "intuition",
    "more",
    "another",
    "go on",
    "continue",
)


class GoalDecomposer:
    """Break a study goal into ordered, dependency-aware, skill-tagged subtasks."""

    def __init__(self, llm_client: Any | None = None, model: str | None = None) -> None:
        self.llm_client = llm_client
        self.model = model

    def is_followup(self, goal: str, has_history: bool) -> bool:
        """Heuristic: is this message a continuation of an existing conversation?"""
        if not has_history:
            return False
        g = goal.strip().lower()
        if not g:
            return False
        if any(cue in g for cue in _QUIZ_CUES + _SUMMARY_CUES + _EXPLAIN_CUES):
            return True
        # Pronoun-led short questions ("what about that", "is it safe?", "explain it")
        if len(g) < 140 and re.match(r"^(and|but|so|then|also|what about|how about|why|is|are|can|could|does|do)\b", g):
            return True
        if re.search(r"\b(it|that|this|them|those|these)\b", g) and len(g) < 160:
            return True
        return False

    def decompose(
        self,
        goal: str,
        topic_hint: str | None = None,
        *,
        history: str | None = None,
        current_topic: str | None = None,
    ) -> DecompositionPlan:
        topic = current_topic or topic_hint
        if history and self.is_followup(goal, has_history=True):
            return self._followup_plan(goal, topic)
        if self.llm_client and self.model:
            try:
                return self._via_llm(goal, topic, history)
            except Exception:
                pass
        return self._heuristic(goal, topic)

    def _followup_plan(self, goal: str, topic: str | None) -> DecompositionPlan:
        topic = topic or _guess_topic(goal)
        g = goal.lower()
        if any(c in g for c in _QUIZ_CUES):
            subtask = Subtask(
                id="t_followup_quiz",
                description=f"Answer the follow-up and generate practice questions on {topic}",
                required_skills=["quiz_generation", "mastery_tracking", "structured_qa"],
                priority=0.8,
                mcp_tools=["get_weak_topics", "record_quiz_result", "get_topic_stats"],
                context_keys=["compressed_facts", "weak_topics", "conversation_history"],
            )
        elif any(c in g for c in _SUMMARY_CUES):
            subtask = Subtask(
                id="t_followup_summary",
                description=f"Summarize / recap the requested part of {topic}",
                required_skills=["parsing", "summarization", "fact_extraction"],
                priority=0.8,
                mcp_tools=["read_study_note", "search_notes"],
                context_keys=["notes_excerpt", "compressed_facts", "conversation_history"],
            )
        else:
            tools: list[str] = []
            if "bayes" in g or "prob" in g or "math" in g or "posterior" in g:
                tools.append("verify_math_expression")
            if "code" in g or "complexity" in g or "dp" in g:
                tools.append("check_complexity_snippet")
            subtask = Subtask(
                id="t_followup_tutor",
                description=f"Answer the follow-up question accurately about {topic}",
                required_skills=["deep_reasoning", "step_by_step_explanation", "error_diagnosis"],
                priority=0.85,
                mcp_tools=tools,
                context_keys=["compressed_facts", "notes_excerpt", "conversation_history"],
            )
        return DecompositionPlan(
            goal=goal,
            subtasks=[subtask],
            rationale="Follow-up detected: single focused subtask using retained conversation context.",
            source="heuristic_fallback",
        )

    def _via_llm(
        self, goal: str, topic_hint: str | None, history: str | None = None
    ) -> DecompositionPlan:
        prompt = (
            "Decompose into 2-5 ordered subtasks. Return ONLY JSON with keys "
            "rationale, subtasks[{id,description,required_skills,priority,depends_on,mcp_tools}]. "
            f"Skills must be from {sorted(SKILL_VOCAB)}.\n"
            f"Goal: {goal}\nTopic: {topic_hint or 'none'}"
        )
        if history:
            prompt += f"\nConversation so far (for context only):\n{history[:1500]}"
        resp = self.llm_client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": "Output strict JSON only."},
                {"role": "user", "content": prompt},
            ],
            temperature=0.2,
        )
        data = _extract_json(resp.choices[0].message.content or "")
        subtasks = [Subtask.model_validate(s) for s in data.get("subtasks", [])]
        if not subtasks:
            raise ValueError("empty subtasks")
        return DecompositionPlan(
            goal=goal,
            subtasks=subtasks,
            rationale=data.get("rationale", "LLM"),
            source="llm",
        )

    def _heuristic(self, goal: str, topic_hint: str | None) -> DecompositionPlan:
        topic = topic_hint or _guess_topic(goal)
        g = goal.lower()
        wants_quiz = any(k in g for k in ("quiz", "test", "practice", "assess", "mastery", "weak"))
        wants_explain = any(
            k in g for k in ("explain", "tutor", "deep", "diagnose", "concept", "verify", "code")
        )
        wants_notes = any(
            k in g for k in ("note", "summary", "summarize", "extract", "parse", "review")
        )
        wants_full = any(k in g for k in ("prepare", "exam", "full", "workflow", "combined"))
        if wants_full or not (wants_quiz or wants_explain or wants_notes):
            wants_notes = wants_explain = wants_quiz = True

        subtasks: list[Subtask] = []
        if wants_notes:
            subtasks.append(
                Subtask(
                    id="t1_extract",
                    description=f"Parse/summarize notes and extract key facts on {topic}",
                    required_skills=["parsing", "summarization", "fact_extraction"],
                    priority=0.9,
                    mcp_tools=["list_study_notes", "read_study_note", "search_notes"],
                    context_keys=["notes_excerpt"],
                )
            )
        if wants_explain:
            tools = ["verify_math_expression"] if "bayes" in g or "prob" in g or "math" in g else []
            if "code" in g or "complexity" in g or "dp" in g:
                tools.append("check_complexity_snippet")
            subtasks.append(
                Subtask(
                    id="t2_tutor",
                    description=f"Deep step-by-step explanation / error diagnosis for {topic}",
                    required_skills=[
                        "deep_reasoning",
                        "step_by_step_explanation",
                        "error_diagnosis",
                        "code_verification",
                    ],
                    priority=0.85,
                    depends_on=["t1_extract"] if wants_notes else [],
                    mcp_tools=tools,
                    context_keys=["compressed_facts", "notes_excerpt"],
                )
            )
        if wants_quiz:
            subtasks.append(
                Subtask(
                    id="t3_quiz",
                    description=f"Generate quiz and update mastery tracking for {topic}",
                    required_skills=["quiz_generation", "mastery_tracking", "structured_qa"],
                    priority=0.8,
                    depends_on=["t1_extract"] if wants_notes else [],
                    mcp_tools=["get_weak_topics", "record_quiz_result", "get_topic_stats"],
                    context_keys=["compressed_facts", "weak_topics"],
                )
            )
        return DecompositionPlan(
            goal=goal,
            subtasks=subtasks,
            rationale="Deterministic keyword→skill mapping with MCP tool hints.",
            source="heuristic_fallback",
        )


def _guess_topic(goal: str) -> str:
    mapping = [
        ("dynamic programming", "Dynamic Programming"),
        ("knapsack", "0/1 Knapsack"),
        ("graph", "Graph Algorithms"),
        ("dijkstra", "Shortest Paths"),
        ("deadlock", "Operating Systems Deadlocks"),
        ("bayes", "Bayes Theorem"),
        ("probability", "Probability"),
    ]
    gl = goal.lower()
    for needle, label in mapping:
        if needle in gl:
            return label
    return "General Study Topic"


def _extract_json(text: str) -> dict[str, Any]:
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{[\s\S]*\}", text)
        if not m:
            raise
        return json.loads(m.group(0))
