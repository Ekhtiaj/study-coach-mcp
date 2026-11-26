# MCP Multi-Agent Smart Study & Exam Prep Coach

**Capability-Metadata-Driven Dynamic Agent Selection** · Engineering-Research Platform

Includes:
- 3 MCP stdio servers (notes, mastery SQLite, math/code verify)
- Dynamic router with ablation modes (`dynamic`, `capability_only`, `static_round_robin`, `static_fixed`)
- Shared study state with conflict detection
- **40-task** benchmark + automated ablation runner + charts/report
- **Streamlit** Student Workspace + Routing Inspector UI

---

## Scoring function

```text
Score(a, t) = w_cap * CapMatch(a, t) - w_cost * CostNorm(a) - w_load * LoadNorm(a)
defaults: w_cap=0.60, w_cost=0.25, w_load=0.15
```

| Agent | Model | Skills | Cost / Latency |
|-------|-------|--------|----------------|
| `note_extractor` | `nvidia/nemotron-3.5-lightning:free` | parsing, summarization, fact_extraction | 0.10 / 0.8s |
| `quiz_tracker` | `google/gemma-4-26b-a4b-it:free` | quiz_generation, mastery_tracking, structured_qa | 0.35 / 1.3s |
| `concept_tutor` | `nvidia/nemotron-3-ultra-550b-a55b:free` | deep_reasoning, error_diagnosis, step_by_step_explanation, code_verification | 1.50 / 3.0s |

---

## Setup

```bat
cd F:\EngineeringPractice\study-coach-mcp
python -m venv .venv
.\.venv\Scripts\activate.bat
pip install -r requirements.txt
```

PowerShell: use `.\.venv\Scripts\Activate.ps1` instead of `activate.bat`.

Keys load automatically from `.env` (no shell exports needed).

---

## Run commands

### 1) Live / mock CLI demo
```bat
python main.py --mock
python main.py
python main.py --compare-modes
```

### 2) Streamlit visual demo (UI)
```bat
streamlit run ui/streamlit_app.py
```

### 3) Benchmark + ablation study
```bat
python evaluation/generate_benchmark.py
python evaluation/run_ablation.py --limit 4 --mock
python evaluation/run_ablation.py --burst-load
```

Outputs land in `evaluation/results/`:
- `ablation_raw.json`
- `summary_metrics.csv`
- `ablation_metrics_bars.png`
- `ABLATION_REPORT.md` / `REPORT_DRAFT.md`

---

## Folder map

| Path | Role |
|------|------|
| `mcp_servers/` | notes / progress / verify MCP servers (stdio) |
| `agents/` | registry, profiles, resilient executor |
| `core/` | schemas, decomposer, router, state store, orchestrator |
| `evaluation/` | 40-task benchmark, metrics, ablation, plots |
| `ui/streamlit_app.py` | Split-screen demo + routing inspector |
| `study_notes/` | DP, graphs, OS deadlocks, Bayes samples |

---

## Research metrics

1. Task Completion Rate (%)
2. Selection Accuracy (%)
3. Scheduling Overhead (ms)
4. Token Consumption (prompt + completion + total)
5. Execution Latency (s)
6. Context / State Conflict Rate (%)
