"""Shared, topic-grounded study knowledge.

Used by the aggregator (to build polished guides) and the executor (to produce
accurate offline/mock answers and to ground follow-up questions). Keeping one
source of truth means every agent answers consistently about the same topic.
"""

from __future__ import annotations

from typing import Any

TOPIC_BANK: dict[str, dict[str, Any]] = {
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


def pick_bank(topic: str) -> dict[str, Any]:
    """Return the best-matching knowledge bank for a topic string."""
    if topic:
        for key, val in TOPIC_BANK.items():
            if key.lower() in topic.lower() or topic.lower() in key.lower():
                return val
    tl = (topic or "").lower()
    if "deadlock" in tl or "banker" in tl or "os " in tl:
        return TOPIC_BANK["Operating Systems Deadlocks"]
    if "bayes" in tl or "probab" in tl:
        return TOPIC_BANK["Bayes Theorem"]
    if "graph" in tl or "dijkstra" in tl or "bfs" in tl or "dfs" in tl:
        return TOPIC_BANK["Graph Algorithms"]
    return TOPIC_BANK["Dynamic Programming"]


def _bullets(items: list[str]) -> str:
    return "\n".join(f"- {x}" for x in items)


def answer_followup(topic: str, question: str) -> str:
    """Produce a focused, accurate answer to a follow-up question.

    This is deterministic and grounded in the curated topic bank, so offline
    demos and mock runs stay coherent and correct instead of returning generic
    filler. Live mode replaces this with the specialist LLM's answer.
    """
    bank = pick_bank(topic)
    explain: list[str] = list(bank["explain"])
    quiz: list[tuple[str, str]] = list(bank["quiz"])
    checklist: list[str] = list(bank["checklist"])
    blurb = str(bank["blurb"])
    q = (question or "").lower()
    label = topic or "this topic"

    if any(k in q for k in ("quiz", "test", "practice", "question", "drill", "assess", "exercise")):
        lines = [f"Here are practice questions on **{label}** with answer keys:"]
        for i, (qq, aa) in enumerate(quiz, 1):
            lines.append(f"**Q{i}.** {qq}")
            lines.append(f"*Answer:* {aa}")
        lines.append(f"\n_Tip:_ try them closed-book, then check against the answers above.")
        return "\n\n".join(lines)

    if any(k in q for k in ("simpler", "simple", "eli5", "plain", "beginner", "easy", "in simple")):
        return (
            f"**{label} — in plain terms**\n\n{blurb}\n\n"
            + _bullets(explain[:2])
            + "\n\nThink of it as a recipe you can follow step by step."
        )

    if any(k in q for k in ("example", "worked", "instance", "illustrate", "walk me", "show me")):
        examples = [e for e in explain if "worked" in e.lower() or "example" in e.lower()]
        chosen = examples or explain[-2:]
        return (
            f"**Worked walkthrough — {label}**\n\n"
            + _bullets(chosen)
            + "\n\n**Steps to reproduce on an exam:**\n"
            + _bullets([f"{i}. {c}" for i, c in enumerate(checklist, 1)])
        )

    if any(k in q for k in ("difference", "differ", "vs", "versus", "compare", "contrast", "better")):
        return f"**Key distinctions — {label}**\n\n" + _bullets(explain)

    if any(k in q for k in ("why", "reason", "intuition", "understand", "intuition behind")):
        return f"**Why this matters — {label}**\n\n{blurb}\n\n" + _bullets(explain[:3])

    if any(k in q for k in ("checklist", "exam", "revise", "review", "prepare", "summary", "summarize")):
        return (
            f"**Exam checklist — {label}**\n\n"
            + _bullets([f"[ ] {c}" for c in checklist])
            + f"\n\n{blurb}"
        )

    # Default: a focused, deep-but-concise explanation.
    return (
        f"**{label} — focused explanation**\n\n{blurb}\n\n"
        + _bullets(explain)
        + "\n\n**Exam checklist:**\n"
        + _bullets([f"[ ] {c}" for c in checklist])
    )
