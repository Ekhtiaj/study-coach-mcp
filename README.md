# MCP Multi-Agent Smart Study & Exam Prep Coach

**Capability-Metadata-Driven Dynamic Agent Selection** · Engineering-Research Platform

Built against the teacher brief: *Multi-Agent Application Platform Design and Collaboration Mechanisms Based on MCP*.

## What this delivers

| Teacher requirement | How it is met |
|---------------------|---------------|
| ≥3 functionally distinct AI agents | `note_extractor`, `quiz_tracker`, `concept_tutor` |
| MCP tools for decompose / select / collaborate / aggregate | Orchestration MCP server: `decompose_task`, `select_agent`, `collaborate_agents`, `aggregate_results` |
| Dynamic selection **or** context consistency (experimental) | Both — see `evaluation/results/EXPERIMENTS.md` |
| Capability metadata + load/cost-aware routing | Two-stage: eligibility (`min_capability=0.60`) then `Score = w_cap·C − w_cost·K − w_load·L` (see `docs/dynamic_agent_selection.md`) |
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

Weights are applied automatically by the router. Ordinary users do not configure them in the UI. Scoring breakdowns remain visible in the Streamlit research view.

| Agent | Model | Skills | Cost / Latency |
|-------|-------|--------|----------------|
| `note_extractor` | `nvidia/nemotron-3.5-lightning:free` | parsing, summarization, fact_extraction | 0.10 / 0.8s |
| `quiz_tracker` | `nvidia/nemotron-3.5-super-vl:free` | quiz_generation, mastery_tracking, structured_qa | 0.35 / 1.3s |
| `concept_tutor` | `nvidia/nemotron-3-ultra-550b-a55b:free` | deep_reasoning, error_diagnosis, step_by_step_explanation, code_verification | 1.50 / 3.0s |

Routing strategies (Dynamic is the default for the app; others are for research):

1. `dynamic` — skills + cost + load
2. `capability_only` — skill match only
3. `static_round_robin` — cycle agents
4. `static_fixed` — hard-coded skill→agent rules

---

## Setup

```bat
cd F:\EngineeringPractice\study-coach-mcp
python -m venv .venv
.\.venv\Scripts\activate.bat
pip install -r requirements.txt
```

PowerShell: use `.\.venv\Scripts\Activate.ps1` instead of `activate.bat`.

Copy `.env.example` to `.env` and fill in OpenRouter API keys. Keys load automatically from `.env` (no shell exports needed).

The Streamlit app always uses **live** API calls. If a key is missing or the provider errors, the UI shows a clear error — it does not silently switch to mock answers.

---

## Run commands

### 1) Streamlit student workspace (main application)

```bat
streamlit run ui/streamlit_app.py
```

Chat-first: ask a question, then keep asking follow-ups. Conversations are saved under `study_sessions/` and can be resumed from the sidebar. Upload `.md` / `.txt` / `.pdf` notes.

Dynamic agent selection runs automatically. Optional research routing modes live under **Advanced / research settings** in the sidebar. Expand **Research view** after a turn to inspect routing scores, MCP tool traces, messaging, and latency.

### 2) Benchmark + ablation study

```bat
python evaluation/generate_benchmark.py
python evaluation/run_ablation.py --limit 4 --mock   # quick smoke (mock OK for research)
python evaluation/run_ablation.py --burst-load        # full 40-task study
python evaluation/run_sensitivity.py --limit 4 --mock  # weight sensitivity (separate study)
```

Mock mode remains available for reproducible experiments and offline testing via script flags / `StudyCoachOrchestrator(mock=True)`.

### 3) Acceptance experiments + offline self-check + routing unit tests

```bat
python evaluation/experiments.py
python scripts/self_check.py
python -m unittest tests.test_router -v
```

Selection algorithm details: `docs/dynamic_agent_selection.md`.

Outputs land in `evaluation/results/`:
- `ablation_raw.json` / `summary_metrics.csv` / charts
- `ABLATION_REPORT.md` / `REPORT_DRAFT.md`
- `experiments.json` / `EXPERIMENTS.md` (dynamic selection + context consistency)
- `sensitivity_raw.json` / `sensitivity_metrics.csv`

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
| `scripts/self_check.py` | Offline acceptance self-check |
| `study_notes/` | DP, graphs, OS deadlocks, Bayes samples |

---

## Research metrics

Kept separate on purpose:

1. **Pipeline success rate** — structural end-to-end control-plane success
2. **Task completion proxy** — automated keyword/structure check; **not** verified semantic correctness
3. **Selection suitability** — match to independent benchmark `expected_agents` (`selection_accuracy` is a CSV/plot alias)
4. **Capability fallback rate** — share of threshold-fallback routing decisions
5. **Scheduling overhead (ms)**
6. **Token consumption** (prompt + completion + total)
7. **Execution latency (s)**
8. **Context / state conflict rate (%)**
9. **Relative cost estimate** — tokens × profile `cost_per_1k_tokens` **weights** (0.10 / 0.35 / 1.50). These are research-relative values for routing comparison, **not** actual OpenRouter invoice spend. CSV may still label the column `estimated_api_cost` for compatibility.

Conversation saves under `study_sessions/` are local runtime data and are gitignored.
