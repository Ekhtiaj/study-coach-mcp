# Ablation Study Report Draft

## Setup
- Tasks evaluated: **4**
- Mock mode: **True**
- Burst load simulation: **False**
- Strategies: `static_fixed`, `static_round_robin`, `capability_only`, `dynamic`

## Scoring Function
```
Stage A: exclude unavailable agents and agents with C(a,t) < min_capability (default 0.60)
Stage B: Score(a,t) = w_cap * C(a,t) - w_cost * K(a) - w_load * L(a)
```

- Selection suitability uses manually reviewed `expected_agents` (task intent +
  required skills + capability profiles), not router self-labels.
- `selection_accuracy` in CSV/plots is the suitability percentage (compat alias).
- Capability fallback rate is reported separately when present in metrics.

## Summary Metrics

| strategy | task_completion_rate | selection_accuracy | selection_suitability | capability_fallback_rate | scheduling_overhead_ms | prompt_tokens | completion_tokens | total_tokens | execution_latency_sec | context_conflict_rate | estimated_api_cost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| static_fixed | 100.0 | 100.0 | 100.0 | 0.0 | 0.0505 | 5616 | 1149 | 6769 | 1.566 | 0.0 | 0.634425 |
| static_round_robin | 100.0 | 100.0 | 100.0 | 0.0 | 0.0416 | 5615 | 1136 | 6756 | 1.566 | 0.0 | 0.632312 |
| capability_only | 100.0 | 100.0 | 100.0 | 0.0 | 0.0982 | 5616 | 1149 | 6769 | 1.566 | 0.0 | 0.634425 |
| dynamic | 100.0 | 100.0 | 100.0 | 0.0 | 0.1089 | 5616 | 1149 | 6769 | 1.566 | 0.0 | 0.634425 |

## Charts
![Metrics bars](ablation_metrics_bars.png)

![Accuracy vs overhead](ablation_accuracy_vs_overhead.png)

## Observations (auto-draft)
- Mock execution latency is modeled from agent base latency and load; use `--live` for wall-clock API latency.
- Acceptance evidence is in `EXPERIMENTS.md`: among dual-eligible agents, dynamic routing can shift under saturation; shared state detects contradictory claims.
- Default weights and min_capability=0.60 are initial research settings, not claimed optimal.
- Highest selection accuracy: **static_fixed** (100.0%).
- Dynamic vs capability_only completion: 100.0% vs 100.0%.
- Under burst load, `w_load` is expected to shift assignments away from saturated high-latency tutors compared to capability-only.

## Files
- `ablation_raw.json` — per-task grades
- `summary_metrics.csv` — aggregated 6-metric table
- `ABLATION_REPORT.md` / `REPORT_DRAFT.md` — this document
