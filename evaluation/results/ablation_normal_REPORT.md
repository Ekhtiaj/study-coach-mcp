# Ablation Study Report Draft

## Setup
- Tasks evaluated: **40**
- Mock mode: **True**
- Burst load simulation: **False**
- Strategies: `static_fixed`, `static_round_robin`, `capability_only`, `dynamic`
- Scope: full benchmark run (40 tasks).

## Metric definitions (kept separate)

| Metric | Meaning |
| --- | --- |
| `pipeline_success_rate` | Structural end-to-end control-plane success (decompose → select → execute → aggregate). |
| `task_completion_rate` | **Automated task-completion proxy** (keyword/structure). **Not** verified semantic correctness. |
| `selection_suitability` | Match to independent benchmark `expected_agents` (manual GT from task intent + skills + profiles). |
| `selection_accuracy` | Compatibility alias of selection suitability (%). |
| `capability_fallback_rate` | Share of routing decisions that used capability-threshold fallback. |
| `relative_cost_estimate` | Tokens × **relative** profile `cost_per_1k_tokens` weights. **Not** actual API invoice spend. |
| `estimated_api_cost` | Compatibility alias of `relative_cost_estimate` (same relative figure; unavailable when usage cannot be attributed). |

## Scoring Function
```
Stage A: exclude unavailable agents and agents with C(a,t) < min_capability (default 0.60)
Stage B: Score(a,t) = w_cap * C(a,t) - w_cost * K(a) - w_load * L(a)
```

## Summary Metrics

| strategy | pipeline_success_rate | task_completion_rate | selection_accuracy | selection_suitability | capability_fallback_rate | scheduling_overhead_ms | prompt_tokens | completion_tokens | total_tokens | execution_latency_sec | context_conflict_rate | relative_cost_estimate | estimated_api_cost | selections_note_extractor | selections_quiz_tracker | selections_concept_tutor |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| static_fixed | 80.0 | 80.0 | 99.17 | 99.17 | 0.0 | 0.0723 | 49545 | 11951 | 61517 | 2.1376 | 0.0 | 0.89393 | 0.89393 | 22 | 27 | 22 |
| static_round_robin | 80.0 | 80.0 | 54.17 | 54.17 | 0.0 | 0.0692 | 49541 | 10078 | 59652 | 1.7162 | 0.0 | 0.748494 | 0.748494 | 40 | 17 | 14 |
| capability_only | 80.0 | 80.0 | 99.17 | 99.17 | 0.0 | 0.1285 | 49545 | 11951 | 61517 | 2.1376 | 0.0 | 0.89393 | 0.89393 | 22 | 27 | 22 |
| dynamic | 80.0 | 80.0 | 99.17 | 99.17 | 0.0 | 0.1195 | 49545 | 11951 | 61517 | 2.1376 | 0.0 | 0.89393 | 0.89393 | 22 | 27 | 22 |

### Cost notes

- Profile `cost_per_1k_tokens` values (0.10 / 0.35 / 1.50) are **manually assigned relative weights** for routing research, not OpenRouter invoice prices.

## Charts
![Metrics bars](ablation_metrics_bars.png)

![Suitability vs overhead](ablation_accuracy_vs_overhead.png)

## Observations (auto-draft)
- Mock execution latency is modeled from agent base latency and load; use `--live` for wall-clock API latency.
- Acceptance evidence is in `EXPERIMENTS.md`: among dual-eligible agents, dynamic routing can shift under saturation; shared state detects contradictory claims.
- Default weights and min_capability=0.60 are initial research settings, not claimed optimal.
- Do not interpret `task_completion_rate` as human-verified correctness.
- Highest selection suitability: **static_fixed** (99.17%).
- Dynamic pipeline success: **80.0%**; completion proxy: **80.0%**.
- Dynamic vs capability_only completion proxy: 80.0% vs 80.0%.

## Files
- `ablation_raw.json` — per-task grades
- `summary_metrics.csv` — aggregated metrics table
- `ABLATION_REPORT.md` / `REPORT_DRAFT.md` — this document
