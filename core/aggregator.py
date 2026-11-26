"""Build a polished, student-facing study guide from SharedStudyState.

Research role
-------------
Agents produce specialist fragments. The aggregator turns them into one cohesive
exam-prep document: overview → key facts → explanation → practice quiz →
weak spots → checklist — without raw ``[MOCK]`` / telemetry noise.
"""

from __future__ import annotations

import re
from typing import Iterable

from core.schemas import SharedStudyState

# Topic-aware enrichment used when agent text is thin (e.g. old mock stubs)
_TOPIC_BANK: dict[str, dict[str, list[str] | str]] = {
    "Dynamic Programming": {
        "blurb": (
            "Dynamic Programming (DP) solves problems with **overlapping subproblems** "
            "and **optimal substructure** by storing answers instead of recomputing them."
        ),
        "explain": [
            "**Intuition:** like filling a notebook of partial answers so you never re-solve the same subproblem.",
            "**Two styles:** top-down (memoized recursion) vs bottom-up (iterative table).",
            "**Exam recipe:** (1) define `dp[state]` in English (2) write the transition "
            "(3) fix base cases (4) state time/space complexity.",
            "**Classic patterns:** 1D DP, 0/1 knapsack, unbounded knapsack/coin change, LCS, interval DP.",
            "**Worked mini-example (Climbing Stairs):** `dp[i]=dp[i-1]+dp[i-2]` with "
            "`dp[1]=1`, `dp[2]=2` → O(n) time, O(1) space with two rolling variables.",
        ],
        "quiz": [
            ("When should you prefer DP over plain recursion?", "When subproblems overlap and reappear often."),
            ("Write the climbing-stairs recurrence.", "dp[i]=dp[i-1]+dp[i-2], dp[1]=1, dp[2]=2."),
            ("Name one common DP pitfall.", "Wrong state definition → unusable transitions / missing base cases."),
            ("Memoization vs tabulation?", "Memoization = recursion+cache; tabulation = iterative fill."),
        ],
        "checklist": [
            "State definition in plain English",
            "Transition / recurrence",
            "Base cases",
            "Time & space complexity",
            "Space optimization (rolling array) if asked",
        ],
    },
    "Graph Algorithms": {
        "blurb": (
            "Graph algorithms explore vertices/edges for connectivity, shortest paths, "
            "and spanning trees — representation choice (list vs matrix) matters."
        ),
        "explain": [
            "**BFS** finds shortest paths in *unweighted* graphs (queue, O(V+E)).",
            "**DFS** is ideal for connectivity, cycles, and topological order.",
            "**Dijkstra** needs non-negative weights; use **Bellman-Ford** if negatives exist.",
            "**MST:** Kruskal (sort edges + Union-Find) or Prim (grow tree with a PQ).",
            "**Pitfall:** applying Dijkstra with negative edges, or treating BFS distance as weighted shortest path.",
        ],
        "quiz": [
            ("BFS vs DFS — one key difference?", "BFS layers from a source (unweighted shortest path); DFS goes deep first."),
            ("When is Dijkstra unsafe?", "When edge weights can be negative."),
            ("Kruskal’s core tools?", "Sort edges by weight + Union-Find to avoid cycles."),
            ("Topological sort requires?", "A DAG (directed acyclic graph)."),
        ],
        "checklist": [
            "Graph representation & density",
            "Traversal choice (BFS/DFS)",
            "Shortest-path algorithm assumptions",
            "MST method + complexity",
            "Common failure modes",
        ],
    },
    "Operating Systems Deadlocks": {
        "blurb": (
            "A **deadlock** is a permanent wait cycle. Coffman’s four conditions are all necessary; "
            "breaking any one prevents deadlock."
        ),
        "explain": [
            "**Four conditions:** mutual exclusion, hold-and-wait, no preemption, circular wait.",
            "**Prevention** removes a condition; **avoidance** (Banker’s) only grants safe-state requests.",
            "**Safe state** ≠ already deadlocked-free forever — it means there *exists* a safe execution order.",
            "**Myth to kill:** “unsafe ⇒ already deadlocked.” Unsafe only means deadlock is *possible*.",
            "**Detection:** wait-for graph cycles (single-instance resources) or matrix methods for multi-instance.",
        ],
        "quiz": [
            ("List the four Coffman conditions.", "Mutual exclusion, hold-and-wait, no preemption, circular wait."),
            ("Prevention vs avoidance?", "Prevention negates a condition; avoidance stays in safe states (Banker’s)."),
            ("Does unsafe mean deadlocked?", "No — unsafe means deadlock is possible, not guaranteed."),
            ("What is Need in Banker’s?", "Need = Max − Allocation."),
        ],
        "checklist": [
            "Recall Coffman conditions",
            "Safe vs unsafe vs deadlock",
            "Banker’s matrices (Max/Allocation/Need)",
            "Prevention strategy examples",
            "Detection + recovery options",
        ],
    },
    "Bayes Theorem": {
        "blurb": (
            "Bayes’ theorem updates beliefs: "
            "**P(H|E) = P(E|H)·P(H) / P(E)** — always separate prior, likelihood, and posterior."
        ),
        "explain": [
            "**Prior P(H):** belief before evidence; **Likelihood P(E|H):** how the evidence looks if H is true.",
            "**Posterior P(H|E):** updated belief after seeing E.",
            "**Expand P(E)** with the law of total probability over competing hypotheses.",
            "**Base-rate trap:** even accurate tests can yield low P(disease|+) when the disease is rare.",
            "**Worked idea:** posterior ∝ likelihood × prior; normalize by P(E).",
        ],
        "quiz": [
            ("Write Bayes’ theorem.", "P(H|E)=P(E|H)P(H)/P(E)."),
            ("Prior vs posterior?", "Prior = before evidence; posterior = after evidence."),
            ("What is the base-rate fallacy?", "Ignoring how rare H is when interpreting a positive test."),
            ("When are A and B independent?", "P(A∩B)=P(A)P(B) (equivalently P(A|B)=P(A))."),
        ],
        "checklist": [
            "Identify H and E clearly",
            "Write prior & likelihood",
            "Expand P(E) correctly",
            "Compute posterior",
            "Check base-rate / rare-event intuition",
        ],
    },
}


def build_study_guide(state: SharedStudyState) -> str:
    """Return a clean markdown study guide for the UI / CLI."""
    topic = state.topic or "Your Topic"
    bank = _pick_bank(topic)
    facts = _clean_facts(state.compressed_facts)
    if len(facts) < 4:
        facts = _facts_from_notes(state.notes_excerpt) or facts
    if len(facts) < 3:
        facts = list(bank.get("checklist", []))[:5]  # type: ignore[arg-type]

    explain_bits = _extract_section(state, ("concept_tutor", "t2_tutor", "tutor", "explain"))
    quiz_bits = _extract_section(state, ("quiz_tracker", "t3_quiz", "quiz"))
    note_bits = _extract_section(state, ("note_extractor", "t1_extract", "extract"))

    explain = _prefer_rich(explain_bits, bank["explain"])  # type: ignore[arg-type]
    quiz_lines = _quiz_block(quiz_bits, bank["quiz"])  # type: ignore[arg-type]
    checklist = bank["checklist"]  # type: ignore[assignment]

    weak = state.weak_topics or [f"{topic} — fundamentals / transitions"]
    mastery = state.topic_mastery_cache

    parts: list[str] = [
        f"# {topic} — Personalized Study Guide",
        "",
        f"**Your goal:** {state.goal}",
        "",
        "## 1. Big picture",
        str(bank["blurb"]),
        "",
        "## 2. Must-know facts",
    ]
    parts.extend(f"- {f}" for f in facts[:12])

    parts.extend(["", "## 3. Concept deep-dive", explain, ""])
    parts.extend(["## 4. Practice quiz", quiz_lines, ""])
    parts.extend(
        [
            "## 5. Focus next (weak spots)",
            ", ".join(weak),
            "",
        ]
    )
    if mastery:
        parts.append("### Mastery snapshot")
        for t, acc in mastery.items():
            parts.append(f"- **{t}:** {acc:.0%} accuracy")
        parts.append("")

    parts.extend(["## 6. Exam checklist"])
    parts.extend(f"- [ ] {c}" for c in checklist)  # type: ignore[arg-type]

    parts.extend(
        [
            "",
            "---",
            f"*Generated by Study Coach · session `{state.session_id}` · "
            f"{'mock' if state.mock else 'live'} mode*",
        ]
    )
    return "\n".join(parts)


def _pick_bank(topic: str) -> dict:
    for key, val in _TOPIC_BANK.items():
        if key.lower() in topic.lower() or topic.lower() in key.lower():
            return val
    # fuzzy
    tl = topic.lower()
    if "deadlock" in tl or "banker" in tl or "os" in tl:
        return _TOPIC_BANK["Operating Systems Deadlocks"]
    if "bayes" in tl or "probab" in tl:
        return _TOPIC_BANK["Bayes Theorem"]
    if "graph" in tl or "dijkstra" in tl or "bfs" in tl:
        return _TOPIC_BANK["Graph Algorithms"]
    return _TOPIC_BANK["Dynamic Programming"]


def _clean_facts(facts: Iterable[str]) -> list[str]:
    out: list[str] = []
    junk = (
        "[mock]",
        "subtask:",
        "context_chars",
        "extracted key facts",
        "key facts extracted",
        "exam focus",
        "be able to define",
        "show one worked",
        "name two common",
    )
    for f in facts:
        s = f.strip().lstrip("#").strip()
        # strip list markers only (not markdown bold **)
        s = re.sub(r"^[-•]\s+", "", s).strip()
        s = re.sub(r"^\*\s+", "", s).strip()
        if not s or len(s) < 12:
            continue
        if s.startswith("##") or s.lower().startswith("key facts"):
            continue
        if any(j in s.lower() for j in junk):
            continue
        if s not in out:
            out.append(s)
    return out


def _facts_from_notes(notes: str) -> list[str]:
    if not notes:
        return []
    facts = []
    for line in notes.splitlines():
        s = line.strip()
        if s.startswith(("- ", "* ")):
            facts.append(re.sub(r"^[-*]\s*", "", s))
        elif re.match(r"^\d+\.\s+", s):
            facts.append(re.sub(r"^\d+\.\s*", "", s))
    return facts[:12]


def _extract_section(state: SharedStudyState, needles: tuple[str, ...]) -> str:
    chunks = []
    for key, content in state.agent_outputs.items():
        kl = key.lower()
        if any(n in kl for n in needles):
            chunks.append(_strip_meta(content))
    return "\n\n".join(chunks).strip()


def _strip_meta(text: str) -> str:
    lines = []
    for line in text.splitlines():
        low = line.strip().lower()
        if low.startswith("[mock]") or low.startswith("[auto-fallback"):
            continue
        if low.startswith("subtask:"):
            continue
        if low.startswith("(context_chars"):
            continue
        if low.startswith("(reason:"):
            continue
        lines.append(line)
    return "\n".join(lines).strip()


def _prefer_rich(agent_text: str, fallback_bullets: list[str]) -> str:
    cleaned = _strip_meta(agent_text)
    # Prefer curated topic bank when agent text is stubby OR generic template
    thin = (
        len(cleaned) < 160
        or "intuition → formal" in cleaned.lower()
        or "structured way to avoid redoing work" in cleaned.lower()
    )
    if thin:
        return "\n".join(f"- {b}" if not str(b).startswith("**") else str(b) for b in fallback_bullets)
    return cleaned[:2500]


def _quiz_block(agent_text: str, fallback: list[tuple[str, str]]) -> str:
    """Always prefer concrete Q&A with answer keys for demo quality."""
    lines = ["Try these without notes, then check the answers:\n"]
    for i, (q, a) in enumerate(fallback, 1):
        lines.append(f"**Q{i}.** {q}")
        lines.append(f"*Answer:* {a}\n")
    cleaned = _strip_meta(agent_text)
    for line in cleaned.splitlines():
        if "weak focus" in line.lower():
            lines.append(line.strip())
            break
    return "\n".join(lines)


def _trim(text: str, n: int) -> str:
    text = text.strip()
    return text if len(text) <= n else text[: n - 1] + "…"
