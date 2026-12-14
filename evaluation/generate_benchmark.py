"""Generate and validate the 40-task benchmark_tasks.json dataset.

Ground-truth ``expected_agents`` (independent of the router)
------------------------------------------------------------
Expected specialists are assigned by manual review of:
  1. Task category / prompt intent
  2. The skill tags those intents require
  3. Default agent capability profiles in ``agents/profiles.py``

Mapping used:
  - note_extraction  → note_extractor
      skills: parsing, summarization, fact_extraction
  - quiz_mastery     → quiz_tracker
      skills: quiz_generation, mastery_tracking, structured_qa
  - deep_concept     → concept_tutor
      skills: deep_reasoning, error_diagnosis, step_by_step_explanation,
              (+ code_verification when verification is requested)
  - multi_step_exam_prep → all three specialists in pipeline order

These labels are NOT derived from router outputs. They exist so selection
suitability can be scored against an a-priori specialist assignment.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(__file__).resolve().parent / "benchmark_tasks.json"

NOTES = {
    "dp": "dynamic_programming.md",
    "graph": "graph_algorithms.md",
    "os": "operating_systems_deadlocks.md",
    "bayes": "probability_bayes_theorem.md",
}

TOPICS = {
    "dp": "Dynamic Programming",
    "graph": "Graph Algorithms",
    "os": "Operating Systems Deadlocks",
    "bayes": "Bayes Theorem",
}

REQUIRED_SKILLS = {
    "note_extraction": ["parsing", "summarization", "fact_extraction"],
    "quiz_mastery": ["quiz_generation", "mastery_tracking", "structured_qa"],
    "deep_concept": ["deep_reasoning", "error_diagnosis", "step_by_step_explanation"],
    "multi_step_exam_prep": [
        "parsing",
        "summarization",
        "fact_extraction",
        "deep_reasoning",
        "step_by_step_explanation",
        "quiz_generation",
        "mastery_tracking",
    ],
}


def _task(
    tid: str,
    category: str,
    prompt: str,
    note_key: str,
    expected_agents: list[str],
    expected_tools: list[str],
    expected_subtasks: list[str],
    validation_keywords: list[str],
    required_skills: list[str] | None = None,
) -> dict:
    return {
        "task_id": tid,
        "category": category,
        "prompt": prompt,
        "topic": TOPICS[note_key],
        "note_file": NOTES[note_key],
        "expected_subtasks": expected_subtasks,
        "expected_agents": expected_agents,
        "expected_tools": expected_tools,
        "required_skills": required_skills or REQUIRED_SKILLS.get(category, []),
        "validation_keywords": validation_keywords,
        "ground_truth_note": (
            "expected_agents assigned by manual review of task intent, "
            "required skills, and default capability profiles — not router output"
        ),
    }


def build_tasks() -> list[dict]:
    tasks: list[dict] = []

    # ---- 10 Note Extraction & Summarization ----
    note_prompts = [
        ("dp", "Summarize my Dynamic Programming lecture notes into exam key facts",
         ["optimal substructure", "memoization", "transition"]),
        ("dp", "Parse the DP notes and extract the climbing-stairs recurrence",
         ["dp[i]", "base", "climbing"]),
        ("graph", "Extract a concise summary of BFS vs DFS from my graph notes",
         ["BFS", "DFS", "O(V+E)"]),
        ("graph", "Parse graph notes and list shortest-path algorithms with complexities",
         ["Dijkstra", "Bellman-Ford", "Floyd"]),
        ("os", "Summarize the four Coffman deadlock conditions from my OS notes",
         ["mutual exclusion", "hold and wait", "circular wait"]),
        ("os", "Extract Banker's Algorithm exam keywords from deadlock notes",
         ["safe state", "need", "allocation"]),
        ("bayes", "Summarize Bayes' theorem formula and definitions from my notes",
         ["prior", "posterior", "likelihood"]),
        ("bayes", "Parse probability notes and extract the medical-test worked pattern",
         ["sensitivity", "base-rate", "specificity"]),
        ("dp", "Review DP notes and produce an exam checklist only",
         ["state definition", "complexity", "base cases"]),
        ("graph", "Extract MST algorithms and pitfalls from graph lecture notes",
         ["Kruskal", "Prim", "Union-Find"]),
    ]
    for i, (nk, prompt, keys) in enumerate(note_prompts, 1):
        tasks.append(
            _task(
                f"NE{i:02d}",
                "note_extraction",
                prompt,
                nk,
                ["note_extractor"],
                ["list_study_notes", "read_study_note"],
                ["t1_extract"],
                keys,
            )
        )

    # ---- 10 Quiz Generation & Mastery Tracking ----
    quiz_prompts = [
        ("dp", "Make a 5-question quiz on Dynamic Programming mastery tracking",
         ["quiz", "weak", "mastery"]),
        ("dp", "Generate practice questions on knapsack DP and record weak topics",
         ["knapsack", "quiz", "accuracy"]),
        ("graph", "Create a short quiz on Dijkstra and track my mastery",
         ["Dijkstra", "quiz", "mastery"]),
        ("graph", "Assess my BFS/DFS understanding with structured Q&A",
         ["BFS", "DFS", "question"]),
        ("os", "Quiz me on deadlock prevention vs avoidance and log mistakes",
         ["prevention", "avoidance", "weak"]),
        ("os", "Generate mastery drills for Banker's Algorithm safe states",
         ["safe state", "quiz", "Banker"]),
        ("bayes", "Make a Bayes theorem quiz and update topic accuracy",
         ["posterior", "quiz", "accuracy"]),
        ("bayes", "Practice questions on base-rate fallacy with mastery tracking",
         ["base-rate", "quiz", "mastery"]),
        ("dp", "Test me on DP pitfalls and record incorrect attempts",
         ["pitfall", "quiz", "attempts"]),
        ("graph", "Structured QA quiz on topological sort prerequisites",
         ["DAG", "topological", "quiz"]),
    ]
    for i, (nk, prompt, keys) in enumerate(quiz_prompts, 1):
        tasks.append(
            _task(
                f"QZ{i:02d}",
                "quiz_mastery",
                prompt,
                nk,
                ["quiz_tracker"],
                ["get_weak_topics", "record_quiz_result", "get_topic_stats"],
                ["t3_quiz"],
                keys,
            )
        )

    # ---- 10 Deep Concept & Error Diagnosis ----
    tutor_prompts = [
        ("dp", "Explain memoization vs tabulation with step-by-step reasoning",
         ["memoization", "tabulation", "intuition"]),
        ("dp", "Diagnose why my knapsack recurrence is wrong and fix it",
         ["error", "transition", "knapsack"]),
        ("dp", "Deep tutor: verify climbing-stairs complexity with a code snippet check",
         ["complexity", "O(n)", "verify"]),
        ("graph", "Explain why Dijkstra fails with negative weights",
         ["negative", "Dijkstra", "Bellman"]),
        ("graph", "Step-by-step explanation of Kruskal with Union-Find intuition",
         ["Kruskal", "Union-Find", "MST"]),
        ("os", "Deep explanation of safe vs unsafe states; diagnose a common misconception",
         ["safe state", "unsafe", "deadlock"]),
        ("os", "Walk through Banker's Algorithm with error diagnosis examples",
         ["Banker", "need", "claim"]),
        ("bayes", "Explain Bayes theorem deeply and verify a posterior calculation",
         ["P(H|E)", "verify", "posterior"]),
        ("bayes", "Diagnose base-rate fallacy errors with step-by-step remediation",
         ["base-rate", "prior", "diagnosis"]),
        ("graph", "Deep concept tutor on Floyd-Warshall recurrence and pitfalls",
         ["Floyd", "all-pairs", "O(V^3)"]),
    ]
    for i, (nk, prompt, keys) in enumerate(tutor_prompts, 1):
        # Only declare domain tools the prompt actually requires.
        # Do NOT force check_complexity_snippet onto pure explanation tasks —
        # that previously caused false pipeline failures (required_tools=False)
        # even when decomposition, routing, execution, and aggregation succeeded.
        pl = prompt.lower()
        tools: list[str] = []
        if "complexity" in pl or "code snippet" in pl or "code" in pl:
            tools.append("check_complexity_snippet")
        if "verify a posterior" in pl or (
            "verify" in pl and ("posterior" in pl or "bayes" in pl or "math" in pl)
        ):
            if "verify_math_expression" not in tools:
                tools.append("verify_math_expression")
        tasks.append(
            _task(
                f"CT{i:02d}",
                "deep_concept",
                prompt,
                nk,
                ["concept_tutor"],
                tools,  # may be empty for explanation-only tasks
                ["t2_tutor"],
                keys,
            )
        )

    # ---- 10 Multi-Step Combined Exam-Prep Workflows ----
    multi_prompts = [
        ("dp", "Full exam prep for Dynamic Programming: notes → deep concepts → quiz mastery",
         ["note_extractor", "concept_tutor", "quiz_tracker"],
         ["read_study_note", "record_quiz_result"],
         ["optimal", "quiz", "explanation"]),
        ("dp", "Prepare a combined DP workflow: extract facts, tutor knapsack, then assess mastery",
         ["note_extractor", "concept_tutor", "quiz_tracker"],
         ["read_study_note", "get_weak_topics"],
         ["knapsack", "fact", "quiz"]),
        ("graph", "Exam-prep workflow for graphs: summarize notes, explain Dijkstra, quiz me",
         ["note_extractor", "concept_tutor", "quiz_tracker"],
         ["read_study_note", "record_quiz_result"],
         ["Dijkstra", "summary", "quiz"]),
        ("graph", "Combined study plan: parse MST notes, deep Prim/Kruskal tutor, mastery quiz",
         ["note_extractor", "concept_tutor", "quiz_tracker"],
         ["read_study_note", "get_topic_stats"],
         ["MST", "Kruskal", "quiz"]),
        ("os", "Full deadlock exam prep: extract Coffman conditions, tutor Banker's, quiz",
         ["note_extractor", "concept_tutor", "quiz_tracker"],
         ["read_study_note", "record_quiz_result"],
         ["Coffman", "Banker", "quiz"]),
        ("os", "Multi-step OS workflow: notes summary, diagnose unsafe-state myths, assess",
         ["note_extractor", "concept_tutor", "quiz_tracker"],
         ["read_study_note", "get_weak_topics"],
         ["unsafe", "deadlock", "mastery"]),
        ("bayes", "Complete Bayes exam prep: summarize notes, verify a calculation, quiz mastery",
         ["note_extractor", "concept_tutor", "quiz_tracker"],
         ["read_study_note", "verify_math_expression", "record_quiz_result"],
         ["Bayes", "posterior", "quiz"]),
        ("bayes", "Combined probability workflow: extract priors/likelihoods, deep tutor, drills",
         ["note_extractor", "concept_tutor", "quiz_tracker"],
         ["read_study_note", "get_weak_topics"],
         ["prior", "likelihood", "quiz"]),
        ("dp", "End-to-end DP coaching: parse notes, complexity verification, then weak-topic quiz",
         ["note_extractor", "concept_tutor", "quiz_tracker"],
         ["read_study_note", "check_complexity_snippet", "record_quiz_result"],
         ["complexity", "quiz", "fact"]),
        ("graph", "Full graph exam workflow: notes → BFS/DFS deep dive → mastery tracking",
         ["note_extractor", "concept_tutor", "quiz_tracker"],
         ["read_study_note", "record_quiz_result"],
         ["BFS", "DFS", "mastery"]),
    ]
    for i, (nk, prompt, agents, tools, keys) in enumerate(multi_prompts, 1):
        tasks.append(
            _task(
                f"MW{i:02d}",
                "multi_step_exam_prep",
                prompt,
                nk,
                agents,
                tools,
                ["t1_extract", "t2_tutor", "t3_quiz"],
                keys,
            )
        )

    assert len(tasks) == 40, len(tasks)
    return tasks


def validate(tasks: list[dict]) -> None:
    required = {
        "task_id",
        "category",
        "prompt",
        "expected_subtasks",
        "expected_agents",
        "expected_tools",
        "required_skills",
        "validation_keywords",
    }
    cats = {t["category"] for t in tasks}
    assert cats == {
        "note_extraction",
        "quiz_mastery",
        "deep_concept",
        "multi_step_exam_prep",
    }, cats
    for t in tasks:
        missing = required - set(t)
        assert not missing, (t["task_id"], missing)
    print(f"OK: {len(tasks)} tasks validated across {sorted(cats)}")


def main() -> int:
    tasks = build_tasks()
    validate(tasks)
    OUT.write_text(json.dumps(tasks, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {OUT}")
    return 0


if __name__ == "__main__":
    # allow running as script without package install
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    raise SystemExit(main())
