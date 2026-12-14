# Final Research Report — Dynamic Agent Selection & Collaboration

## 1. Experimental setup

- Platform: MCP multi-agent Study Coach (`note_extractor`, `quiz_tracker`, `concept_tutor`).
- Primary mechanism: capability-threshold filtering + weighted scoring
  `Score = w_cap·C − w_cost·K − w_load·L` (defaults 0.60 / 0.25 / 0.15; min_capability=0.60).
- Mode: **mock offline** (MCP_FORCE_INPROC=1). Latency is **modeled**, not wall-clock API latency.
- Relative cost uses profile weights 0.10 / 0.35 / 1.50 — **not** OpenRouter invoice prices.
- Task completion rate is an **automated keyword/structure proxy**, not verified semantic correctness.

- Benchmark size: **40** tasks.
- Categories: `deep_concept` (10), `multi_step_exam_prep` (10), `note_extraction` (10), `quiz_mastery` (10).
- Ground truth `expected_agents`: manually reviewed from task intent + skills + profiles
  (independent of router outputs).

## 2. Experiments executed

| ID | Condition | Description |
| --- | --- | --- |
| A | Normal workload | Four strategies on full benchmark |
| B | High workload | concept_tutor load=0.95, quiz_tracker load=0.55 |
| C | Capability differences | Per-category suitability breakdown from A/B |
| D | Weight sensitivity | Dynamic only; weight configs A/B/C |
| E | Collaboration / context | Focused messaging + conflict detection checks |

## 3. Experiment A — Normal workload (four strategies)

| strategy | pipeline% | completion_proxy% | suitability% | cap_fallback% | overhead_ms | latency_s | rel_cost | sel_note | sel_quiz | sel_tutor |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| static_fixed | 80.0 | 80.0 | 99.17 | 0.0 | 0.0723 | 2.1376 | 0.89393 | 22 | 27 | 22 |
| static_round_robin | 80.0 | 80.0 | 54.17 | 0.0 | 0.0692 | 1.7162 | 0.748494 | 40 | 17 | 14 |
| capability_only | 80.0 | 80.0 | 99.17 | 0.0 | 0.1285 | 2.1376 | 0.89393 | 22 | 27 | 22 |
| dynamic | 80.0 | 80.0 | 99.17 | 0.0 | 0.1195 | 2.1376 | 0.89393 | 22 | 27 | 22 |

## 4. Experiment B — High workload

| strategy | pipeline% | completion_proxy% | suitability% | cap_fallback% | overhead_ms | latency_s | rel_cost | sel_note | sel_quiz | sel_tutor |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| static_fixed | 80.0 | 80.0 | 99.17 | 0.0 | 0.0679 | 2.7377 | 0.89393 | 22 | 27 | 22 |
| static_round_robin | 80.0 | 80.0 | 54.17 | 0.0 | 0.0704 | 2.097 | 0.748494 | 40 | 17 | 14 |
| capability_only | 80.0 | 80.0 | 99.17 | 0.0 | 0.1357 | 2.7377 | 0.89393 | 22 | 27 | 22 |
| dynamic | 80.0 | 80.0 | 99.17 | 0.0 | 0.159 | 2.7377 | 0.89393 | 22 | 27 | 22 |

## 5. Experiment C — Capability / category differences (from A)

### Strategy `dynamic`

| category | n | pipeline% | completion_proxy% | suitability% |
| --- | --- | --- | --- | --- |
| deep_concept | 10 | 20.0 | 20.0 | 100.0 |
| multi_step_exam_prep | 10 | 100.0 | 100.0 | 96.67 |
| note_extraction | 10 | 100.0 | 100.0 | 100.0 |
| quiz_mastery | 10 | 100.0 | 100.0 | 100.0 |

### Strategy `capability_only`

| category | n | pipeline% | completion_proxy% | suitability% |
| --- | --- | --- | --- | --- |
| deep_concept | 10 | 20.0 | 20.0 | 100.0 |
| multi_step_exam_prep | 10 | 100.0 | 100.0 | 96.67 |
| note_extraction | 10 | 100.0 | 100.0 | 100.0 |
| quiz_mastery | 10 | 100.0 | 100.0 | 100.0 |

### Strategy `static_fixed`

| category | n | pipeline% | completion_proxy% | suitability% |
| --- | --- | --- | --- | --- |
| deep_concept | 10 | 20.0 | 20.0 | 100.0 |
| multi_step_exam_prep | 10 | 100.0 | 100.0 | 96.67 |
| note_extraction | 10 | 100.0 | 100.0 | 100.0 |
| quiz_mastery | 10 | 100.0 | 100.0 | 100.0 |

### Strategy `static_round_robin`

| category | n | pipeline% | completion_proxy% | suitability% |
| --- | --- | --- | --- | --- |
| deep_concept | 10 | 20.0 | 20.0 | 20.0 |
| multi_step_exam_prep | 10 | 100.0 | 100.0 | 96.67 |
| note_extraction | 10 | 100.0 | 100.0 | 100.0 |
| quiz_mastery | 10 | 100.0 | 100.0 | 0.0 |

## 6. Experiment D — Weight sensitivity (dynamic only)

| config | w_cap | w_cost | w_load | pipeline% | completion_proxy% | suitability% | cap_fallback% | rel_cost | latency_s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A_default | 0.6 | 0.25 | 0.15 | 80.0 | 80.0 | 99.17 | 0.0 | 0.89393 | 2.7377 |
| B_cap_heavy | 0.7 | 0.15 | 0.15 | 80.0 | 80.0 | 99.17 | 0.0 | 0.89393 | 2.7377 |
| C_balanced_penalties | 0.5 | 0.25 | 0.25 | 80.0 | 80.0 | 99.17 | 0.0 | 0.89393 | 2.7377 |

## 7. Collaboration and context consistency

- Dynamic selection under synthetic dual-eligible load changed: **True** (capability_only=`strong_tutor`, dynamic=`backup_tutor`).
- Contradiction detection: **True** (kind=`fact_conflict`).
- Cross-process MCP message/fact persistence is covered by
  `tests/test_mcp_stdio_integration.py` (stdio + SQLite).

## 8. Observations

- With default profiles and min_capability=0.60, many single-skill specialist
  tasks admit only one eligible agent, so Dynamic and Capability-only often
  match on selection suitability. Round-robin is expected to score lower on
  suitability because it ignores skills.
- Stage-B cost/load effects appear primarily when ≥2 agents clear the threshold
  (shown in the synthetic dual-eligible experiment) or under burst conditions
  that redistribute multi-step assignments.
- Do not treat mock completion_proxy as human-verified answer quality.
- Do not treat relative_cost_estimate as billed API spend.

## 9. Limitations

1. Mock execution: latency modeled; tokens estimated in mock mode.
2. Completion metric is an automated proxy only.
3. Relative profile costs are research weights, not market prices.
4. Default skill profiles make Stage B inactive for many specialist tasks.
5. Full live-API replication was not required for this offline research suite.

## 10. Reproducibility commands

```bat
python evaluation/generate_benchmark.py
python evaluation/run_research_suite.py
python evaluation/run_ablation.py --tag normal --experiment A_normal_workload
python evaluation/run_ablation.py --burst-load --tag burst --experiment B_high_workload --skip-focused-experiments
python evaluation/run_sensitivity.py --burst-load --tag full
```

## Files

- `ablation_normal_raw.json` / `ablation_burst_raw.json`
- `sensitivity_full_raw.json` (or `sensitivity_raw.json`)
- `category_breakdown.json`
- `FINAL_RESEARCH_REPORT.md` (this document)
