"""Specialist role definitions, system prompts, and OpenRouter client builders."""

from __future__ import annotations

import os

from openai import OpenAI

from core.schemas import AgentProfile


def build_default_profiles() -> list[AgentProfile]:
    """Three functionally distinct agents with research-facing capability metadata.

    ``cost_per_1k_tokens`` values are **relative research weights** used by the
    router and for ``relative_cost_estimate`` metrics. They are NOT live
    OpenRouter invoice prices.
    """
    return [
        AgentProfile(
            agent_id="note_extractor",
            role_title="Note Extractor & Orchestrator",
            model=os.getenv("MODEL_NOTE_EXTRACTOR", "nvidia/nemotron-3.5-lightning:free"),
            api_key_env="KEY_NOTE_EXTRACTOR",
            base_url_env="BASE_URL_NOTE_EXTRACTOR",
            system_prompt=(
                "You are the Note Extractor for exam prep. "
                "Output markdown with: (1) 6-10 crisp key-fact bullets, "
                "(2) a short 'Exam focus' subsection. "
                "No preamble. Prefer precise terms from the notes."
            ),
            skills={
                "parsing": 0.95,
                "summarization": 0.92,
                "fact_extraction": 0.94,
                "quiz_generation": 0.20,
                "mastery_tracking": 0.15,
                "structured_qa": 0.25,
                "deep_reasoning": 0.35,
                "error_diagnosis": 0.25,
                "step_by_step_explanation": 0.30,
                "code_verification": 0.20,
            },
            cost_per_1k_tokens=0.10,  # relative profile weight, not API invoice price
            base_latency_sec=0.8,
            max_capacity=1.0,
            current_load=0.05,
        ),
        AgentProfile(
            agent_id="quiz_tracker",
            role_title="Quiz & Mastery Tracker",
            model=os.getenv("MODEL_QUIZ_TRACKER", "nvidia/nemotron-3.5-super-vl:free"),
            api_key_env="KEY_QUIZ_TRACKER",
            base_url_env="BASE_URL_QUIZ_TRACKER",
            system_prompt=(
                "You are the Quiz & Mastery Tracker. "
                "Output markdown with 4 exam-style questions, a short answer key, "
                "and a 'Weak focus' line. Questions must be specific to the topic context."
            ),
            skills={
                "quiz_generation": 0.96,
                "mastery_tracking": 0.93,
                "structured_qa": 0.90,
                "parsing": 0.30,
                "summarization": 0.35,
                "fact_extraction": 0.30,
                "deep_reasoning": 0.40,
                "error_diagnosis": 0.50,
                "step_by_step_explanation": 0.35,
                "code_verification": 0.25,
            },
            cost_per_1k_tokens=0.35,
            base_latency_sec=1.3,
            max_capacity=1.0,
            current_load=0.10,
        ),
        AgentProfile(
            agent_id="concept_tutor",
            role_title="Deep Concept Tutor",
            model=os.getenv(
                "MODEL_CONCEPT_TUTOR", "nvidia/nemotron-3-ultra-550b-a55b:free"
            ),
            api_key_env="KEY_CONCEPT_TUTOR",
            base_url_env="BASE_URL_CONCEPT_TUTOR",
            system_prompt=(
                "You are the Deep Concept Tutor. "
                "Output markdown sections: Intuition → Formal view → Worked example "
                "(numbered steps) → Pitfalls. Be concrete and exam-ready; avoid vague filler."
            ),
            skills={
                "deep_reasoning": 0.97,
                "error_diagnosis": 0.94,
                "step_by_step_explanation": 0.96,
                "code_verification": 0.90,
                "parsing": 0.40,
                "summarization": 0.45,
                "fact_extraction": 0.40,
                "quiz_generation": 0.35,
                "mastery_tracking": 0.30,
                "structured_qa": 0.45,
            },
            cost_per_1k_tokens=1.50,
            base_latency_sec=3.0,
            max_capacity=1.0,
            current_load=0.15,
        ),
    ]


def build_client(profile: AgentProfile) -> OpenAI:
    """Build an OpenAI-compatible client using this agent's key + base URL."""
    key = os.getenv(profile.api_key_env, "")
    if not key:
        raise RuntimeError(f"Missing API key env: {profile.api_key_env}")
    base = os.getenv(profile.base_url_env, "https://openrouter.ai/api/v1")
    return OpenAI(api_key=key, base_url=base)
