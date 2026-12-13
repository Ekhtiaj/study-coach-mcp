# Dynamic Agent Selection

Design, implementation, and evaluation notes for the Study Coach MCP platform.

This document describes a **capability-aware, cost-aware, and workload-aware**
selection mechanism. Weighted scoring itself is not claimed as a novel algorithm;
the research contribution is the **design, MCP integration, and experimental
comparison** of this mechanism against simpler baselines inside a multi-agent
study-coach platform.

## Why capability filtering is needed

A single weighted score can let a cheap, idle, but **insufficiently skilled**
agent outrank a true specialist. Stage A (eligibility filtering) prevents cost
and load from overriding basic competence.

## Capability matching

For agent `a` and subtask `t` with required skills `S`:

```text
C(a,t) = (1/|S|) * Σ_{s ∈ S} skill_a(s)     # missing skill → 0.0
```

If `S` is empty, `C(a,t) = 0.5` (neutral prior) and **Stage A is skipped** so
all available agents enter Stage B.

## Cost and workload normalization

```text
K(a) = cost_per_1k_tokens(a) / max_cost      # max over available agents
L(a) = min(1, current_load(a) / max_capacity(a))
```

Edge cases:
- Identical costs → all `K = 1.0` (relative tie; capability/load decide).
- `max_cost = 0` → `K = 0.0` (no cost signal).
- Zero load → `L = 0.0`; saturated capacity → `L = 1.0`.
- Unavailable agents are excluded before scoring.
- Empty registry → hard error (no silent selection).

## Two-stage dynamic selection

**Stage A — Eligibility**

- Exclude unavailable agents.
- Exclude agents with `C(a,t) < min_capability` (default **0.60**).
- Default threshold is an **initial research configuration**, not claimed optimal.
- Configurable as a constructor/experiment parameter only (no normal UI control).

**Stage B — Utility among eligible agents**

```text
Score(a,t) = w_cap * C(a,t) - w_cost * K(a) - w_load * L(a)
```

Default weights (sum to 1; non-negative; **not claimed optimal**):

| Weight | Default |
|--------|---------|
| `w_cap`  | 0.60 |
| `w_cost` | 0.25 |
| `w_load` | 0.15 |

Select `arg max` Score among eligible candidates. Full per-candidate breakdowns
are retained on `RoutingDecision.candidates`.

## Fallback when no agent meets the threshold

If every available agent fails Stage A:

1. Select the **available** agent with the highest `C(a,t)`.
2. Set `used_capability_fallback = True`.
3. Record the capability score and an explicit `capability_fallback` reason.

Fallback selections are distinguishable in evaluation via
`capability_fallback_rate` / `used_capability_fallback`.

## Workload lifecycle

Load represents **current in-flight workload**, not cumulative completed work:

1. On assignment: `bump_load(delta)`
2. After success, failure, or exception: `release_load(delta)` (same delta, in `finally`)

## Comparison strategies (preserved)

| Mode | Behavior |
|------|----------|
| `dynamic` | Stage A + Stage B scoring |
| `capability_only` | Max `C(a,t)` among available (no cost/load; no threshold) |
| `static_round_robin` | Rotate agents by index |
| `static_fixed` | Vote via skill→agent map |

## Evaluation

- **Selection suitability**: compare selected agents to manually reviewed
  `expected_agents` derived from task intent, required skills, and capability
  profiles — **not** from router outputs.
- **Task completion**: pipeline finished + keyword soft check.
- **Capability fallback rate**: share of routing decisions that used Stage A fallback.
- Baselines: all four routing modes on the same benchmark.
- Weight sensitivity: separate experiment (`evaluation/run_sensitivity.py`).

## Reproduce

```bat
python -m unittest tests.test_router -v
python scripts/self_check.py
python evaluation/generate_benchmark.py
python evaluation/run_ablation.py --limit 4 --mock
python evaluation/run_sensitivity.py --limit 4 --mock
```
