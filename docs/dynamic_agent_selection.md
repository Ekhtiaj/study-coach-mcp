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
K(a) = cost_per_1k_tokens(a) / max_cost      # relative profile weights, not invoice prices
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

1. On assignment: `reserved = reserve_load(requested_delta)`  
   (only the room under `max_capacity` is reserved; near-full agents may reserve less)
2. After success, failure, or exception: `release_load(reserved)` in `finally`  
   (exactly the reserved amount — never over-release)

## Comparison strategies (preserved)

All four strategies exclude unavailable agents and error if none remain.

| Mode | Behavior |
|------|----------|
| `dynamic` | Stage A + Stage B scoring + capability fallback |
| `capability_only` | Max `C(a,t)` among available (no cost/load; no threshold) |
| `static_round_robin` | Rotate **only among available** agents |
| `static_fixed` | Vote via skill→agent map; if mapped agent is unavailable, explicit available-agent fallback |

## MCP transport and collaboration

- Normal app: real MCP **stdio** (`transport=stdio`). Unexpected stdio failure **raises** (no silent in-process substitute).
- Offline/research: set `MCP_FORCE_INPROC=1` (`transport=inproc`).
- MCP `collaborate_agents` persists sessions/messages/facts in SQLite (`ORCH_DB_PATH`, default `study_orchestration.db`) so state survives separate stdio process invocations.
- Host-side `AgentMessageBus` / `StateStore` remain for the application process lifetime and are complementary to MCP SQLite storage.

## Evaluation

Metrics are kept separate on purpose:

- **pipeline_success**: control-plane + execution finished structurally.
- **task_completion_proxy**: automated keyword/structure proxy — **not** verified semantic correctness.
- **selection_suitability**: match to independent `expected_agents` (manual GT; never derived from router output).
- **capability_fallback_rate**, tokens, per-agent estimated cost (or `unavailable`), latency, overhead, conflicts.

## Reproduce

```bat
python -m unittest tests.test_router tests.test_mcp_and_eval -v
python scripts/self_check.py
python evaluation/generate_benchmark.py
python evaluation/run_ablation.py --limit 4 --mock
python evaluation/run_sensitivity.py --limit 4 --mock
```
