# Experimental Validation

## 1. Dynamic selection under load (acceptance: dynamic selection method)
- Setup: dual-eligible synthetic tutors; strong tutor load **0.95**.
- Subtask: `load_test` (deep reasoning + step-by-step).
- `min_capability`: **0.6**
- `capability_only` selects: **strong_tutor**
- `dynamic` selects: **backup_tutor**
- Selection changed under load: **True**
- Dynamic used capability fallback: **False**

- capability_only reason: capability_only [deep_reasoning,step_by_step_explanation] → strong_tutor (0.950)
- dynamic reason: dynamic: 0.4*cap=0.80 -0.2*cost=0.13 -0.4*load=0.05 → backup_tutor (0.273)

## 2. Context consistency (acceptance: context maintenance method)
- Contradictory fact injected: Tabulation is the only valid DP approach.
- Conflict detected: **True** (kind=fact_conflict, total=1).
- Existing fact preserved: Memoization stores computed subproblem results.

## Interpretation
- Among agents that both clear the capability threshold, dynamic routing
  can shift work away from a saturated / expensive specialist while
  capability-only keeps the highest-skill agent.
- With default production profiles, many specialist skill sets admit only
  one eligible agent above min_capability; Stage B then has no choice.
- The shared state flags contradictory claims instead of silently
  overwriting them, preserving cross-agent consistency for the report.
