# Experimental Validation

Teacher minimum acceptance: validate at least one **dynamic selection** or **context consistency** method. This project validates **both**.

## 1. Dynamic selection under load (acceptance: dynamic selection method)
- Concept tutor load set to **0.95** (saturated).
- Subtask: `load_test` (deep reasoning + step-by-step).
- `capability_only` selects: **concept_tutor**
- `dynamic` selects: **note_extractor**
- Selection changed under load: **True**

- capability_only reason: capability_only [deep_reasoning,step_by_step_explanation] → concept_tutor (0.965)
- dynamic reason: dynamic: 0.4*cap=0.33 -0.2*cost=0.07 -0.4*load=0.05 → note_extractor (0.097)

Selection is exposed as the MCP tool `select_agent` (orchestration server).

## 2. Context consistency (acceptance: context maintenance method)
- Contradictory fact injected: Tabulation is the only valid DP approach.
- Conflict detected: **True** (kind=fact_conflict, total=1).
- Existing fact preserved: Memoization stores computed subproblem results.

Shared context + conflict checks run through `collaborate_agents` / `StateStore`.

## 3. MCP orchestration surface (acceptance: MCP tools for the pipeline)
Every student turn invokes MCP tools for:
1. `decompose_task` — task decomposition  
2. `select_agent` — capability / cost / load routing  
3. `collaborate_agents` — inter-agent messaging + shared facts  
4. `aggregate_results` — final student-facing answer  

Domain tools (notes / progress / verify) run per subtask.

## Interpretation
- Dynamic routing accounts for live load and cost, so it can shift work
  away from a saturated specialist — visible as a different selection
  while capability-only keeps choosing the same highest-skill agent.
- The shared state flags contradictory claims instead of silently
  overwriting them, preserving cross-agent consistency for the report.
- Control-plane steps are real MCP tools, matching the teacher’s
  “integrate MCP tools to complete decompose / select / collaborate / aggregate”
  acceptance wording.
