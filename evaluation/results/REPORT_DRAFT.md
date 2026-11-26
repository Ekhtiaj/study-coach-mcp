# Ablation Study Report Draft

## Setup
- Tasks evaluated: **4**
- Mock mode: **True**
- Burst load simulation: **True**
- Strategies: `static_fixed`, `static_round_robin`, `capability_only`, `dynamic`

## Scoring Function
```
Score(a,t) = w_cap * CapMatch(a,t) - w_cost * CostNorm(a) - w_load * LoadNorm(a)
```

## Summary Metrics

| strategy | task_completion_rate | selection_accuracy | scheduling_overhead_ms | prompt_tokens | completion_tokens | total_tokens | execution_latency_sec | context_conflict_rate |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| static_fixed | 100.0 | 100.0 | 0.0651 | 3607 | 763 | 4373 | 0.0 | 0.0 |
| static_round_robin | 100.0 | 100.0 | 0.0449 | 3607 | 765 | 4374 | 0.0 | 0.0 |
| capability_only | 100.0 | 100.0 | 0.0985 | 3607 | 763 | 4373 | 0.0 | 0.0 |
| dynamic | 100.0 | 100.0 | 0.1346 | 3607 | 763 | 4373 | 0.0 | 0.0 |

## Charts
![Metrics bars](ablation_metrics_bars.png)

![Accuracy vs overhead](ablation_accuracy_vs_overhead.png)

## Observations (auto-draft)
- Highest selection accuracy: **static_fixed** (100.0%).
- Dynamic vs capability_only completion: 100.0% vs 100.0%.
- Under burst load, `w_load` is expected to shift assignments away from saturated high-latency tutors compared to capability-only.

## Files
- `ablation_raw.json` — per-task grades
- `summary_metrics.csv` — aggregated 6-metric table
- `ABLATION_REPORT.md` / `REPORT_DRAFT.md` — this document
