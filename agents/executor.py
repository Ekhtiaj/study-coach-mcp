"""Execute assigned subtasks with retry/backoff.

Mock responses are only used when ``mock=True`` (evaluation / ablation).
Live mode never silently substitutes mock content after an API failure.
"""

from __future__ import annotations

import time
from typing import Any

from openai import APIConnectionError, APIError, AuthenticationError, OpenAI, RateLimitError

from agents.profiles import build_client
from core.knowledge import answer_followup
from core.schemas import AgentProfile, AgentResult, SharedStudyState, Subtask, TokenUsage


class AgentExecutor:
    """Runs one agent call with exponential backoff (2 retries: 2s, 4s)."""

    def __init__(self, mock: bool = False, max_retries: int = 2) -> None:
        self.mock = mock
        self.max_retries = max_retries
        self._clients: dict[str, OpenAI] = {}

    def execute(
        self,
        agent: AgentProfile,
        subtask: Subtask,
        state: SharedStudyState,
        context: str,
        tool_traces: list[dict[str, Any]] | None = None,
        *,
        question: str = "",
        history: str = "",
        followup: bool = False,
    ) -> AgentResult:
        tool_traces = tool_traces or []
        if self.mock:
            content = (
                answer_followup(state.topic, question or subtask.description)
                if followup
                else self._mock(agent, subtask, state, context)
            )
            # Deterministic, load-aware latency model so mock ablations still
            # expose the cost of choosing slow/loaded agents (clearly labeled
            # as modeled in the report).
            modeled_sec = round(agent.base_latency_sec * (0.6 + 0.4 * agent.load_norm()), 3)
            return AgentResult(
                subtask_id=subtask.id,
                agent_id=agent.agent_id,
                content=content,
                tool_traces=tool_traces,
                mock=True,
                execution_sec=modeled_sec,
                tokens=TokenUsage(
                    prompt_tokens=len(context) // 4,
                    completion_tokens=len(content) // 4,
                    total_tokens=(len(context) + len(content)) // 4,
                ),
            )

        delays = [2.0, 4.0]
        last_err: Exception | None = None
        t0 = time.perf_counter()
        for attempt in range(self.max_retries + 1):
            try:
                client = self._client(agent)
                resp = client.chat.completions.create(
                    model=agent.model,
                    messages=[
                        {"role": "system", "content": agent.system_prompt},
                        {"role": "user", "content": self._user_prompt(subtask, context, question, history)},
                    ],
                    temperature=0.35,
                )
                content = resp.choices[0].message.content or ""
                usage = getattr(resp, "usage", None)
                tokens = TokenUsage(
                    prompt_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
                    completion_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
                    total_tokens=int(
                        getattr(usage, "total_tokens", 0)
                        or (len(context) + len(content)) // 4
                    ),
                )
                return AgentResult(
                    subtask_id=subtask.id,
                    agent_id=agent.agent_id,
                    content=content,
                    tool_traces=tool_traces,
                    mock=False,
                    execution_sec=round(time.perf_counter() - t0, 3),
                    tokens=tokens,
                )
            except AuthenticationError as exc:
                raise RuntimeError(
                    f"Authentication failed for agent `{agent.agent_id}` "
                    f"(model={agent.model}, key env={agent.api_key_env}): {exc}"
                ) from exc
            except (RateLimitError, APIConnectionError, APIError, TimeoutError, OSError) as exc:
                last_err = exc
                if attempt < self.max_retries:
                    time.sleep(delays[min(attempt, len(delays) - 1)])
                    continue
                break

        reason = f"{type(last_err).__name__}: {last_err}" if last_err else "unknown API failure"
        raise RuntimeError(
            f"Live API call failed for agent `{agent.agent_id}` "
            f"(model={agent.model}) after {self.max_retries + 1} attempt(s): {reason}. "
            "Check `.env` keys, model availability, and provider rate limits. "
            "Mock answers are not used as a silent fallback in live mode."
        )

    @staticmethod
    def _user_prompt(subtask: Subtask, context: str, question: str, history: str) -> str:
        parts = [
            f"Current user question: {question or subtask.description}",
            f"Subtask: {subtask.description}",
            f"Required skills: {subtask.required_skills}",
            "",
        ]
        if history:
            parts.append("Conversation so far (retain this context; stay consistent):")
            parts.append(history[:2000])
            parts.append("")
        parts.append("Grounding rules:")
        parts.append("- Answer the current user question directly and accurately.")
        parts.append("- Use ONLY the provided notes/context for facts; if something is not")
        parts.append("  covered, say so explicitly instead of inventing it.")
        parts.append("- Keep continuity with the conversation above; do not repeat everything.")
        parts.append("- Be exam-ready: clear headings, short bullets, one concrete example.")
        parts.append("")
        parts.append("Context:")
        parts.append(context)
        return "\n".join(parts)

    def _client(self, agent: AgentProfile) -> OpenAI:
        if agent.agent_id not in self._clients:
            self._clients[agent.agent_id] = build_client(agent)
        return self._clients[agent.agent_id]

    @staticmethod
    def _mock(
        agent: AgentProfile, subtask: Subtask, state: SharedStudyState, context: str
    ) -> str:
        """Rich topic-aware mock content so demos still look exam-ready."""
        topic = state.topic or "this topic"
        facts = [f for f in state.compressed_facts if not f.lower().startswith("[mock]")][:8]
        if not facts and state.notes_excerpt:
            for line in state.notes_excerpt.splitlines():
                s = line.strip()
                if s.startswith(("- ", "* ")) and len(s) > 12:
                    facts.append(s[2:].strip())
                if len(facts) >= 6:
                    break

        if agent.agent_id == "note_extractor":
            bullets = facts or [
                f"Core definition and when to use {topic}",
                "List the standard patterns / cases tested on exams",
                "Write the checklist: definition → method → example → pitfalls",
            ]
            return (
                f"## Key facts extracted — {topic}\n\n"
                + "\n".join(f"- {b}" for b in bullets)
                + "\n\n### Exam focus\n"
                "- Be able to define terms in one sentence\n"
                "- Show one worked mini-example\n"
                "- Name two common mistakes\n"
            )

        if agent.agent_id == "quiz_tracker":
            weak = ", ".join(state.weak_topics) if state.weak_topics else f"{topic} fundamentals"
            return (
                f"## Practice quiz — {topic}\n\n"
                f"**Q1.** In one sentence, what is the core idea of {topic}?\n"
                f"**Q2.** Give a small worked example a professor would expect.\n"
                f"**Q3.** What is a common mistake students make on {topic}?\n"
                f"**Q4.** How would you check your answer under time pressure?\n\n"
                f"**Weak focus for drills:** {weak}\n\n"
                "### Suggested self-check answers\n"
                f"- Q1: Restate the main definition for {topic} without examples.\n"
                "- Q2: Use the smallest non-trivial example from your notes.\n"
                "- Q3: Usually a violated assumption or wrong state/setup.\n"
                "- Q4: Re-derive from definitions; check edge/base cases.\n"
            )

        # concept_tutor
        return (
            f"## Deep explanation — {topic}\n\n"
            f"### Intuition\n"
            f"Think of {topic} as a structured way to avoid redoing work or missing constraints. "
            f"Start from the everyday meaning, then tighten into the formal definition.\n\n"
            f"### Formal view\n"
            f"Write the definition, the conditions under which it applies, and the standard "
            f"algorithmic / mathematical steps. Connect each step back to the exam checklist.\n\n"
            f"### Worked example\n"
            f"1. Restate the problem in your own words\n"
            f"2. Identify the state / variables / resources involved\n"
            f"3. Apply the method from your notes\n"
            f"4. Verify with a tiny edge case\n\n"
            f"### Pitfalls\n"
            f"- Mixing up related but different terms\n"
            f"- Skipping base cases / preconditions\n"
            f"- Using an algorithm outside its assumptions\n"
        )
