# MCP Multi-Agent Smart Study & Exam Prep Coach

**Capability-Metadata-Driven Dynamic Agent Selection** · Engineering-Research Platform

Built against the teacher brief: *Multi-Agent Application Platform Design and Collaboration Mechanisms Based on MCP*.

## What this delivers

| Teacher requirement | How it is met |
|---------------------|---------------|
| ≥3 functionally distinct AI agents | `note_extractor`, `quiz_tracker`, `concept_tutor` |
| MCP tools for decompose / select / collaborate / aggregate | Orchestration MCP server: `decompose_task`, `select_agent`, `collaborate_agents`, `aggregate_results` |
| Dynamic selection **or** context consistency (experimental) | Both — see `evaluation/results/EXPERIMENTS.md` |
| Capability metadata + load/cost-aware routing | `Score = w_cap·Cap − w_cost·Cost − w_load·Load` |
| Shared context, facts, compression, conflict detection | `core/state_store.py` |
| Inter-agent messaging | `core/messaging.py` + MCP `collaborate_agents` |
| Benchmark + ablation report | 40-task suite + `ABLATION_REPORT.md` / `REPORT_DRAFT.md` |
| Student-friendly multi-turn UI | Streamlit chat; follow-ups retain topic / facts / history |

Also includes:
- 3 domain MCP stdio servers (notes+PDF, mastery SQLite, math/code verify)
- Dependency-aware wave scheduling (`depends_on`)
- Persistent conversations under `study_sessions/`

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
python main.py --mock --chat        # multi-turn: follow-ups keep context
python main.py --mock --experiment  # acceptance experiments
```

### 2) Streamlit student workspace (UI)
```bat
streamlit run ui/streamlit_app.py
```
Chat-first: ask a question, then keep asking follow-ups. Conversations are saved
under `study_sessions/` and can be resumed from the sidebar. Upload `.md` / `.txt` / `.pdf` notes.

### 3) Benchmark + ablation study
```bat
python evaluation/generate_benchmark.py
python evaluation/run_ablation.py --limit 4 --mock   # quick smoke
python evaluation/run_ablation.py --burst-load        # full 40-task study
```

### 4) Offline acceptance self-check
```bat
python scripts/self_check.py
```

Outputs land in `evaluation/results/`:
- `ablation_raw.json` / `summary_metrics.csv` / charts
- `ABLATION_REPORT.md` / `REPORT_DRAFT.md`
- `experiments.json` / `EXPERIMENTS.md` (dynamic selection + context consistency)

---

## MCP servers

| Server | Tools |
|--------|-------|
| `mcp_servers/notes_server.py` | `list_study_notes`, `read_study_note`, `search_notes` |
| `mcp_servers/progress_server.py` | `record_quiz_result`, `get_weak_topics`, `get_topic_stats` |
| `mcp_servers/verify_server.py` | `verify_math_expression`, `check_complexity_snippet` |
| `mcp_servers/orchestration_server.py` | `decompose_task`, `select_agent`, `collaborate_agents`, `aggregate_results` |

The orchestrator calls the **orchestration** tools for every turn, then domain tools per subtask.

---

## Folder map

| Path | Role |
|------|------|
| `mcp_servers/` | notes / progress / verify / orchestration MCP servers |
| `agents/` | registry, profiles, resilient executor |
| `core/` | schemas, decomposer, router, messaging, scheduler, state, orchestrator |
| `evaluation/` | 40-task benchmark, metrics, ablation, plots, acceptance experiments |
| `ui/streamlit_app.py` | Chat-first student UI + research inspector |
| `study_notes/` | DP, graphs, OS deadlocks, Bayes samples |

---

## Research metrics

1. Task Completion Rate (%)
2. Selection Accuracy (%)
3. Scheduling Overhead (ms)
4. Token Consumption (prompt + completion + total)
5. Execution Latency (s)
6. Context / State Conflict Rate (%)
