"""Streamlit Demo & Routing Inspector — user-friendly guided layout.

Page map
--------
1. Top: what this app does + quick how-to
2. Sidebar: run settings (mode, weights, mock) — always findable
3. Main Step 1–3: pick notes → write goal → run
4. Results tabs: Study Guide | Who was chosen | Tools & timing | Mastery
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.orchestrator import StudyCoachOrchestrator
from core.schemas import RoutingMode
from mcp_servers import progress_server

st.set_page_config(
    page_title="Study Coach — Smart Exam Prep",
    page_icon="📘",
    layout="wide",
    initial_sidebar_state="expanded",
)

NOTES_DIR = ROOT / "study_notes"

PRESETS = {
    "Full exam prep (notes + tutor + quiz)": (
        "Prepare me for tomorrow's Dynamic Programming exam: "
        "extract key facts, teach deeply, then quiz me"
    ),
    "Quick summary only": (
        "Summarize my deadlock notes into Coffman conditions and Banker's keywords"
    ),
    "Deep explanation + math check": (
        "Explain Bayes theorem step-by-step and verify a posterior calculation"
    ),
    "Quiz & track weak topics": (
        "Create a mastery quiz on Dijkstra and track weak topics"
    ),
}

MODE_HELP = {
    "dynamic": "Best for demos — picks agents using skills + cost + current load.",
    "capability_only": "Ignores cost/load; only skill match (ablation baseline).",
    "static_round_robin": "Cycles agents in order — ignores capability metadata.",
    "static_fixed": "Hard-coded skill→agent rules (classic static baseline).",
}

NOTE_LABELS = {
    "dynamic_programming.md": "Dynamic Programming",
    "graph_algorithms.md": "Graph Algorithms",
    "operating_systems_deadlocks.md": "OS — Deadlocks",
    "probability_bayes_theorem.md": "Probability — Bayes",
}


def list_notes() -> list[str]:
    return sorted(p.name for p in NOTES_DIR.glob("*.md"))


def _inject_styles() -> None:
    st.markdown(
        """
        <style>
        .block-container { padding-top: 1.2rem; max-width: 1200px; }
        div[data-testid="stSidebar"] { background: #f4f7f5; }
        .hero-box {
            background: linear-gradient(135deg, #1f7a5c 0%, #2f9e75 45%, #3cb88a 100%);
            border: 1px solid #176b50;
            border-radius: 14px;
            padding: 1.15rem 1.4rem;
            margin-bottom: 1rem;
            box-shadow: 0 6px 18px rgba(31, 122, 92, 0.22);
        }
        .hero-box h1 {
            font-family: "Segoe UI", "Trebuchet MS", sans-serif;
            font-size: 1.7rem;
            margin: 0 0 0.4rem 0;
            color: #ffffff;
        }
        .hero-box p { margin: 0; color: #e8fff5; font-size: 0.98rem; line-height: 1.45; }
        .step-card {
            background: linear-gradient(180deg, #e5f6ee 0%, #d4efdf 100%);
            border: 1px solid #8fcdb0;
            border-left: 5px solid #1f7a5c;
            border-radius: 10px;
            padding: 0.9rem 1rem;
            margin-bottom: 0.75rem;
        }
        .step-card strong { color: #145c45; }
        .step-num {
            display: inline-block;
            background: #1f7a5c;
            color: white;
            font-weight: 700;
            font-size: 0.75rem;
            border-radius: 999px;
            padding: 0.15rem 0.55rem;
            margin-right: 0.4rem;
        }
        .hint { color: #2f5f4c; font-size: 0.9rem; }
        .guide-box {
            background: #f3fbf7;
            border: 1px solid #b7dfc9;
            border-radius: 12px;
            padding: 1rem 1.15rem;
            margin-top: 0.35rem;
        }
        .map-chip {
            display: inline-block;
            background: #eef6f3;
            border: 1px solid #cfe0d8;
            border-radius: 8px;
            padding: 0.25rem 0.55rem;
            margin: 0.15rem 0.25rem 0.15rem 0;
            font-size: 0.82rem;
            color: #254840;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def main() -> None:
    _inject_styles()
    _hero()
    note, goal, mock, mode, w_cap, w_cost, w_load = _sidebar_and_workspace()

    # Results
    state_obj = st.session_state.get("last_obj")
    if state_obj is None:
        _empty_state()
        return

    st.markdown("---")
    st.markdown("### Results")
    st.caption(
        "Your run finished. Use the tabs below — start with **Study Guide**, "
        "then open **Who was chosen?** to see the research routing decision."
    )

    tab_guide, tab_route, tab_tools, tab_mastery = st.tabs(
        [
            "1 · Study Guide",
            "2 · Who was chosen?",
            "3 · Tools & timing",
            "4 · Mastery progress",
        ]
    )

    with tab_guide:
        _tab_study_guide(state_obj)
    with tab_route:
        _tab_routing(state_obj)
    with tab_tools:
        _tab_tools(state_obj)
    with tab_mastery:
        _mastery_panel(show_title=False)


def _hero() -> None:
    st.markdown(
        """
        <div class="hero-box">
          <h1>Study Coach</h1>
          <p>
            Ask a study goal → the system breaks it into steps → picks the best specialist agent
            for each step → uses your notes & progress tools → returns one study guide.
          </p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    with st.expander("How do I use this page? (click to open)", expanded=True):
        st.markdown(
            """
**Follow these 3 steps on every run:**

1. **Choose your lecture note** (or upload one) in the main area below.
2. **Write what you want** — pick a ready-made goal, or type your own.
3. Click **Run Study Coach**. Results appear in tabs under the button.

**Where are the advanced options?**  
Open the **left sidebar** → *Run settings* (routing mode, score weights, Mock/Live).

| Chip | Meaning |
|------|---------|
| Sidebar | Mode, weights, Mock vs Live API |
| Main steps | Notes + goal + Run button |
| Results tabs | Guide, routing, tools, mastery |
            """
        )
        st.markdown(
            '<span class="map-chip">Sidebar = settings</span>'
            '<span class="map-chip">Main = your homework goal</span>'
            '<span class="map-chip">Tabs = results</span>',
            unsafe_allow_html=True,
        )


def _sidebar_and_workspace():
    with st.sidebar:
        st.header("Run settings")
        st.caption("These stay here so you always know where to find them.")

        st.markdown("**A. Safety mode**")
        mock = st.toggle(
            "Mock mode (no live API calls)",
            value=True,
            help="Keep ON for classroom demos. Turn OFF only if OpenRouter keys work.",
        )
        if mock:
            st.success("Mock ON — safe & fast for demos.")
        else:
            st.warning("Live mode — may hit free-tier rate limits (429).")

        st.markdown("**B. How agents are chosen**")
        mode = st.selectbox(
            "Routing mode",
            options=[m.value for m in RoutingMode],
            index=0,
            format_func=lambda m: {
                "dynamic": "Dynamic (recommended)",
                "capability_only": "Capability only",
                "static_round_robin": "Round-robin (baseline)",
                "static_fixed": "Fixed rules (baseline)",
            }.get(m, m),
            help="Research ablation modes. Use Dynamic unless comparing baselines.",
        )
        st.info(MODE_HELP.get(mode, ""))

        st.markdown("**C. Score weights** (for Dynamic mode)")
        with st.expander("Adjust w_cap / w_cost / w_load", expanded=False):
            st.caption("Score = capability − cost − load  (higher wins)")
            w_cap = st.slider("Capability weight (w_cap)", 0.0, 1.0, 0.60, 0.05)
            w_cost = st.slider("Cost weight (w_cost)", 0.0, 1.0, 0.25, 0.05)
            w_load = st.slider("Load weight (w_load)", 0.0, 1.0, 0.15, 0.05)
            total = w_cap + w_cost + w_load
            st.caption(f"Current sum of weights: {total:.2f} (does not need to be 1.0)")

        st.markdown("---")
        st.markdown("**Agents in this system**")
        st.markdown(
            """
- **note_extractor** — reads & summarizes notes  
- **concept_tutor** — deep explanations  
- **quiz_tracker** — quizzes & weak topics  
            """
        )

    # ---- Main workspace: numbered steps ----
    st.markdown("### Set up your study session")

    c1, c2 = st.columns(2, gap="large")

    with c1:
        st.markdown(
            '<div class="step-card"><span class="step-num">1</span>'
            "<strong>Pick a lecture note</strong>"
            '<p class="hint">This is the material the agents will read via MCP tools.</p></div>',
            unsafe_allow_html=True,
        )
        notes = list_notes()
        display = [f"{NOTE_LABELS.get(n, n)}  ({n})" for n in notes]
        choice = st.selectbox(
            "Available notes",
            options=list(range(len(notes))) if notes else [],
            format_func=lambda i: display[i],
            label_visibility="collapsed",
        )
        note = notes[choice] if notes else "dynamic_programming.md"

        with st.expander("Upload your own note (.md / .txt)"):
            uploaded = st.file_uploader(
                "Upload",
                type=["md", "txt"],
                label_visibility="collapsed",
            )
            if uploaded is not None:
                dest = NOTES_DIR / Path(uploaded.name).name
                dest.write_bytes(uploaded.getvalue())
                note = dest.name
                st.success(f"Saved as `{note}` — it will be used for this run.")

        with st.expander("Preview selected note"):
            path = NOTES_DIR / note
            if path.exists():
                st.code(path.read_text(encoding="utf-8")[:1800], language="markdown")
            else:
                st.warning("Note file not found.")

    with c2:
        st.markdown(
            '<div class="step-card"><span class="step-num">2</span>'
            "<strong>What do you want to study?</strong>"
            '<p class="hint">Pick a ready-made goal, or write your own in plain English.</p></div>',
            unsafe_allow_html=True,
        )
        preset_name = st.selectbox(
            "Quick-start goals",
            options=["Type my own…"] + list(PRESETS.keys()),
            key="preset_choice",
        )
        prev_preset = st.session_state.get("_prev_preset")
        if "goal_text" not in st.session_state:
            st.session_state["goal_text"] = (
                "" if preset_name == "Type my own…" else PRESETS[preset_name]
            )
        elif preset_name != prev_preset and preset_name != "Type my own…":
            # Only overwrite the box when the preset dropdown actually changes
            st.session_state["goal_text"] = PRESETS[preset_name]
        st.session_state["_prev_preset"] = preset_name

        goal = st.text_area(
            "Your study goal",
            key="goal_text",
            height=130,
            placeholder="Example: Explain knapsack DP and then quiz me on weak points…",
        )

    st.markdown(
        '<div class="step-card"><span class="step-num">3</span>'
        "<strong>Run the coach</strong>"
        '<p class="hint">Checks settings in the sidebar, then starts decompose → route → tools → agents.</p></div>',
        unsafe_allow_html=True,
    )

    meta1, meta2, meta3 = st.columns(3)
    meta1.metric("Note", NOTE_LABELS.get(note, note))
    meta2.metric("Routing", mode.replace("_", " "))
    meta3.metric("API", "Mock (safe)" if mock else "Live OpenRouter")

    run = st.button(
        "Run Study Coach",
        type="primary",
        use_container_width=True,
        help="Starts the full multi-agent pipeline",
    )

    if run:
        if not (goal or "").strip():
            st.error("Step 2 is empty — write a study goal (or pick a quick-start goal).")
        else:
            with st.spinner(
                "Working… 1) split goal into steps  2) pick agents  3) call tools  4) write guide"
            ):
                orch = StudyCoachOrchestrator(
                    routing_mode=mode,
                    mock=mock,
                    note_filename=note,
                    w_cap=w_cap,
                    w_cost=w_cost,
                    w_load=w_load,
                )
                state = orch.run(goal.strip())
                st.session_state["last_obj"] = state
                st.session_state["last_state"] = state.model_dump(mode="json")
                st.success("Done — scroll to **Results** tabs below.")
                st.rerun()

    return note, goal, mock, mode, w_cap, w_cost, w_load


def _empty_state() -> None:
    st.info(
        "No results yet. Complete **Steps 1–3** above, then click **Run Study Coach**."
    )
    st.markdown("#### Meanwhile — your mastery history")
    _mastery_panel(show_title=False)


def _tab_study_guide(state_obj) -> None:
    st.markdown("#### Your combined study guide")
    st.caption(
        "A polished exam-prep guide built from notes + tutor + quiz "
        "(not a raw dump of agent logs)."
    )
    st.markdown('<div class="guide-box">', unsafe_allow_html=True)
    st.markdown(state_obj.aggregated_response)
    st.markdown("</div>", unsafe_allow_html=True)

    with st.expander("Compressed memory used between agents"):
        st.caption("Short facts shared across steps so later agents don’t re-read whole files.")
        if state_obj.compressed_facts:
            for f in state_obj.compressed_facts[:20]:
                st.markdown(f"- {f}")
        else:
            st.write("No facts stored for this run.")

    with st.expander("Raw agent outputs (advanced / debugging)"):
        for key, content in state_obj.agent_outputs.items():
            st.markdown(f"**{key}**")
            st.write(content)
            st.divider()



def _tab_routing(state_obj) -> None:
    st.markdown("#### Which agent handled each step?")
    st.caption(
        "This is the research focus: capability-metadata scoring picks a specialist per subtask."
    )
    rows = [
        {
            "Step": d.subtask_id,
            "Chosen agent": d.selected_agent_id,
            "Mode": d.mode.value,
            "Score": round(d.score, 3),
            "Overhead (ms)": round(d.routing_overhead_ms, 3),
            "Why": d.reason,
        }
        for d in state_obj.routing_log
    ]
    if rows:
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
    else:
        st.write("No routing log.")

    st.markdown("#### Candidate scores (everyone who competed)")
    for d in state_obj.routing_log:
        with st.expander(f"Step `{d.subtask_id}` → winner **{d.selected_agent_id}**"):
            cdf = pd.DataFrame(
                [
                    {
                        "Agent": c.agent_id,
                        "Total score": round(c.score, 3),
                        "Skill match": round(c.breakdown.capability_match, 3),
                        "Cost (norm)": round(c.breakdown.cost_norm, 3),
                        "Load (norm)": round(c.breakdown.load_norm, 3),
                    }
                    for c in d.candidates
                ]
            )
            st.dataframe(cdf, use_container_width=True, hide_index=True)
            st.caption(d.reason)


def _tab_tools(state_obj) -> None:
    tu = state_obj.token_usage
    overhead = (
        sum(d.routing_overhead_ms for d in state_obj.routing_log)
        / max(1, len(state_obj.routing_log))
    )
    exec_s = sum(
        float(t.detail.get("execution_sec", 0) or 0)
        for t in state_obj.telemetry
        if t.stage == "agent_output"
    )

    st.markdown("#### Performance snapshot")
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Prompt tokens", tu.prompt_tokens)
    c2.metric("Completion tokens", tu.completion_tokens)
    c3.metric("Total tokens", tu.total_tokens)
    c4.metric("Avg routing (ms)", f"{overhead:.3f}")
    c5.metric("Execution (s)", f"{exec_s:.3f}")

    m1, m2 = st.columns(2)
    m1.metric("Context conflicts", len(state_obj.conflict_log))
    m2.metric("API fallback used", "Yes" if state_obj.used_fallback else "No")

    st.markdown("#### MCP tool calls")
    st.caption("Filesystem notes, SQLite mastery, and math/code verification servers.")
    if state_obj.tool_traces:
        pretty = []
        for t in state_obj.tool_traces[:20]:
            pretty.append(
                {
                    "Tool": t.get("tool"),
                    "Transport": t.get("transport"),
                    "Result preview": str(t.get("result"))[:160],
                }
            )
        st.dataframe(pd.DataFrame(pretty), use_container_width=True, hide_index=True)
        with st.expander("Full tool JSON"):
            st.json(state_obj.tool_traces[:12])
    else:
        st.write("No MCP tools were called on this run.")

    if state_obj.conflict_log:
        with st.expander("Conflict details"):
            for c in state_obj.conflict_log:
                st.write(f"- **{c.kind}** ({c.agent_id}): {c.detail}")


def _mastery_panel(*, show_title: bool = True) -> None:
    if show_title:
        st.markdown("#### Topic mastery")
    st.caption("Saved in SQLite (`study_progress.db`) when quiz tools run.")
    try:
        stats = progress_server.get_topic_stats()
        if not stats:
            st.info("No mastery data yet. Run a goal that includes a quiz (e.g. full exam prep).")
            return
        df = pd.DataFrame(stats)
        st.dataframe(df, use_container_width=True, hide_index=True)
        if "accuracy" in df.columns and "topic" in df.columns:
            st.markdown("Accuracy by topic")
            st.bar_chart(df.set_index("topic")[["accuracy"]])
    except Exception as exc:  # noqa: BLE001
        st.warning(f"Could not read mastery DB: {exc}")


if __name__ == "__main__":
    main()
