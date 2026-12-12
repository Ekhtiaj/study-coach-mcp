"""Study Coach — chat-first student workspace + research inspector.

Design goals (student perspective):
- Ask a question in plain English; get one clear, exam-ready answer.
- Keep asking follow-ups: the conversation (facts, topic, mastery) is retained.
- Conversations persist to disk and can be resumed after a restart.
- Advanced research tooling (routing, tools, conflicts) lives in its own view so
  it never gets in the way of studying.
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

from core.conversation import ConversationStore
from core.orchestrator import StudyCoachOrchestrator
from core.schemas import RoutingMode
from mcp_servers import progress_server

st.set_page_config(
    page_title="Study Coach — Smart Exam Prep",
    layout="wide",
    initial_sidebar_state="expanded",
)

NOTES_DIR = ROOT / "study_notes"

PRESETS = {
    "Full exam prep (notes + tutor + quiz)": (
        "Prepare me for tomorrow's Dynamic Programming exam: "
        "extract key facts, teach deeply, then quiz me"
    ),
    "Quick summary of my notes": (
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
    "dynamic": "Recommended — picks agents using skills + cost + current load.",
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


# --------------------------------------------------------------------------- #
# Styling
# --------------------------------------------------------------------------- #
def _inject_styles() -> None:
    st.markdown(
        """
        <style>
        .block-container { padding-top: 1.0rem; max-width: 1080px; }
        div[data-testid="stSidebar"] { background: #f4f7f5; }
        .hero-box {
            background: linear-gradient(135deg, #1f7a5c 0%, #2f9e75 45%, #3cb88a 100%);
            border: 1px solid #176b50; border-radius: 14px;
            padding: 1.05rem 1.35rem; margin-bottom: 0.9rem;
            box-shadow: 0 6px 18px rgba(31, 122, 92, 0.22);
        }
        .hero-box h1 {
            font-family: "Segoe UI", "Trebuchet MS", sans-serif;
            font-size: 1.55rem; margin: 0 0 0.35rem 0; color: #ffffff;
        }
        .hero-box p { margin: 0; color: #e8fff5; font-size: 0.96rem; line-height: 1.45; }
        .ctx-bar {
            background: #eef6f3; border: 1px solid #cfe0d8; border-radius: 10px;
            padding: 0.5rem 0.8rem; margin-bottom: 0.8rem;
            font-size: 0.85rem; color: #254840;
        }
        .ctx-pill {
            display: inline-block; background: #ffffff; border: 1px solid #b7dfc9;
            border-radius: 999px; padding: 0.12rem 0.55rem; margin-right: 0.4rem;
            font-size: 0.8rem; color: #1f5c46;
        }
        .hint { color: #2f5f4c; font-size: 0.9rem; }
        </style>
        """,
        unsafe_allow_html=True,
    )


def list_notes() -> list[str]:
    if not NOTES_DIR.exists():
        return []
    return sorted(
        p.name
        for p in NOTES_DIR.iterdir()
        if p.is_file() and p.suffix.lower() in {".md", ".txt", ".pdf"}
    )


# --------------------------------------------------------------------------- #
# Sidebar
# --------------------------------------------------------------------------- #
def _sidebar(store: ConversationStore) -> dict:
    state = st.session_state.get("state")
    with st.sidebar:
        st.header("Study Coach")
        st.caption("Settings, study material, and saved conversations.")

        st.markdown("### Study material")
        notes = list_notes()
        if not notes:
            st.warning("No notes found in study_notes/.")
        default_idx = 0
        current_note = state.note_filename if state else None
        if current_note in notes:
            default_idx = notes.index(current_note)
        labels = [f"{NOTE_LABELS.get(n, n)}" for n in notes]
        choice = st.selectbox(
            "Lecture note",
            options=list(range(len(notes))) if notes else [],
            index=default_idx if notes else 0,
            format_func=lambda i: labels[i],
            help="The agents read this note via the MCP notes tool.",
        )
        note = notes[choice] if notes else "dynamic_programming.md"

        with st.expander("Upload your own note (.md / .txt / .pdf)"):
            uploaded = st.file_uploader(
                "Upload", type=["md", "txt", "pdf"], label_visibility="collapsed"
            )
            if uploaded is not None:
                dest = NOTES_DIR / Path(uploaded.name).name
                dest.write_bytes(uploaded.getvalue())
                note = dest.name
                st.success(f"Saved `{note}`.")

        with st.expander("Preview note"):
            path = NOTES_DIR / note
            if path.exists() and path.suffix.lower() != ".pdf":
                st.code(path.read_text(encoding="utf-8")[:1500], language="markdown")
            elif path.exists():
                st.info("PDF selected — text is extracted via the MCP notes tool when you ask.")
            else:
                st.info("Note file not found.")

        # Live API is always used for normal study sessions. Mock remains
        # available to evaluation/ablation scripts via StudyCoachOrchestrator(mock=True).
        # Score weights use backend defaults (w_cap=0.60, w_cost=0.25, w_load=0.15).
        mode = RoutingMode.DYNAMIC.value
        with st.expander("Advanced / research settings", expanded=False):
            st.caption(
                "Normal study sessions use Dynamic routing automatically. "
                "Other modes are for research comparisons and ablation baselines."
            )
            mode = st.selectbox(
                "Routing mode",
                options=[m.value for m in RoutingMode],
                index=0,
                format_func=lambda m: {
                    "dynamic": "Dynamic (default)",
                    "capability_only": "Capability only",
                    "static_round_robin": "Round-robin (baseline)",
                    "static_fixed": "Fixed rules (baseline)",
                }.get(m, m),
                help="Research ablation modes. Leave as Dynamic for normal study use.",
            )
            st.caption(MODE_HELP.get(mode, ""))

        st.markdown("### Conversations")
        if st.button("Start a new conversation", use_container_width=True):
            st.session_state["state"] = None
            st.rerun()

        sessions = store.list_sessions()
        if sessions:
            ids = [s["session_id"] for s in sessions]
            label_map = {
                s["session_id"]: f"{s['topic']} · {s['turns']} turn(s)"
                for s in sessions
            }
            pick = st.selectbox(
                "Resume a saved conversation",
                options=ids,
                format_func=lambda i: label_map.get(i, i),
            )
            c1, c2 = st.columns(2)
            if c1.button("Resume", use_container_width=True):
                loaded = store.load(pick)
                if loaded is not None:
                    st.session_state["state"] = loaded
                    st.rerun()
            if c2.button("Delete", use_container_width=True):
                store.delete(pick)
                st.rerun()
        else:
            st.caption("No saved conversations yet.")

        st.markdown("### Agents")
        st.caption(
            "- note_extractor — reads & summarizes notes\n"
            "- concept_tutor — deep explanations\n"
            "- quiz_tracker — quizzes & weak topics"
        )

    return {
        "note": note,
        "mode": mode,
    }


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main() -> None:
    _inject_styles()
    store = ConversationStore()
    settings = _sidebar(store)

    state = st.session_state.get("state")
    _hero()

    if state is None:
        _welcome(settings)
    else:
        _context_bar(state, settings)
        _render_chat(state)

    # Research view (only once there is data)
    if state is not None:
        _research_view(state)

    pending = st.session_state.pop("pending", None)
    typed = st.chat_input("Ask a study question, or a follow-up about this session…")
    message = typed or pending
    if message:
        _handle_turn(message.strip(), settings, store)
        st.rerun()


def _hero() -> None:
    st.markdown(
        """
        <div class="hero-box">
          <h1>Study Coach</h1>
          <p>
            Ask a study question in plain English. The coach splits it into steps,
            picks the best specialist agent for each step, uses your notes and progress
            tools, and writes one clear study answer. Then keep asking follow-ups —
            it remembers the whole conversation.
          </p>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _welcome(settings: dict) -> None:
    st.markdown("#### Start a study session")
    st.caption(
        f"Using note: **{NOTE_LABELS.get(settings['note'], settings['note'])}** · "
        f"routing: **{settings['mode'].replace('_', ' ')}**"
    )
    st.write("Pick a quick start, or just type your own question below:")
    cols = st.columns(2)
    for i, (label, text) in enumerate(PRESETS.items()):
        if cols[i % 2].button(label, use_container_width=True, key=f"preset_{i}"):
            st.session_state["pending"] = text
    st.caption(
        "Follow-ups work too: after the first answer you can say "
        "“explain that simpler”, “give me an example”, or “quiz me on it”."
    )


def _context_bar(state, settings: dict) -> None:
    mode = settings["mode"].replace("_", " ")
    msgs = len(getattr(state, "agent_messages", []) or [])
    st.markdown(
        f"""
        <div class="ctx-bar">
          <span class="ctx-pill">Topic: {state.topic or '—'}</span>
          <span class="ctx-pill">Turn {len(state.turns)}</span>
          <span class="ctx-pill">Shared facts: {len(state.compressed_facts)}</span>
          <span class="ctx-pill">Agent msgs: {msgs}</span>
          <span class="ctx-pill">Routing: {mode}</span>
          <span class="ctx-pill">Session: {state.session_id}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.caption(
        "Context is kept for this session — ask follow-ups like "
        "“explain that simpler”, “give an example”, or “quiz me on it”."
    )


def _render_chat(state) -> None:
    for turn in state.turns:
        with st.chat_message("user"):
            st.markdown(turn.user)
        with st.chat_message("assistant"):
            st.markdown(turn.assistant)
            agents = ", ".join(turn.agents) if turn.agents else "—"
            st.caption(
                f"Turn {turn.turn} · agents: {agents} · "
                f"{turn.facts_carried} shared facts retained"
            )
    if state.turns:
        st.markdown("##### Ask a follow-up")
        cols = st.columns(3)
        suggestions = (
            "explain that simpler",
            "give me a worked example",
            "quiz me on that",
        )
        for i, text in enumerate(suggestions):
            if cols[i].button(text, use_container_width=True, key=f"follow_{i}"):
                st.session_state["pending"] = text



def _handle_turn(message: str, settings: dict, store: ConversationStore) -> None:
    if not message:
        st.error("Please type a question first.")
        return
    state = st.session_state.get("state")
    orch = StudyCoachOrchestrator(
        routing_mode=settings["mode"],
        mock=False,
        note_filename=settings["note"],
    )
    with st.spinner("Working: split the goal → pick agents → call tools → write the answer…"):
        try:
            if state is None:
                new_state = orch.run(message)
            else:
                new_state = orch.continue_(state, message)
        except Exception as exc:  # noqa: BLE001
            err = str(exc)
            if "Missing API key" in err or "api_key" in err.lower():
                st.error(
                    f"API key missing or invalid: {exc}\n\n"
                    "Add your OpenRouter keys to `.env` (see `.env.example`), "
                    "then restart Streamlit."
                )
            else:
                st.error(
                    f"Live API call failed: {exc}\n\n"
                    "Check your `.env` keys, model IDs, and OpenRouter account status. "
                    "The app does not fall back to mock answers during normal study use."
                )
            st.stop()
    st.session_state["state"] = new_state
    try:
        store.save(new_state)
    except Exception as exc:  # noqa: BLE001
        st.warning(f"Could not save conversation: {exc}")


# --------------------------------------------------------------------------- #
# Research view
# --------------------------------------------------------------------------- #
def _research_view(state) -> None:
    with st.expander("Research view — routing, messaging, tools, mastery", expanded=False):
        tab_route, tab_msg, tab_tools, tab_mastery, tab_sources = st.tabs(
            ["Routing", "Messaging", "Tools & timing", "Mastery", "Conflicts & sources"]
        )
        with tab_route:
            _tab_routing(state)
        with tab_msg:
            _tab_messaging(state)
        with tab_tools:
            _tab_tools(state)
        with tab_mastery:
            _mastery_panel()
        with tab_sources:
            _tab_sources(state)


def _tab_messaging(state) -> None:
    st.markdown("##### Inter-agent messages")
    st.caption("Assignments and handoffs via the MCP `collaborate_agents` tool.")
    msgs = getattr(state, "agent_messages", []) or []
    if msgs:
        rows = [
            {
                "From": m.from_agent,
                "To": m.to_agent,
                "Kind": m.kind,
                "Subtask": m.related_subtask or "—",
                "Content": m.content[:160],
            }
            for m in msgs[-40:]
        ]
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
    else:
        st.write("No inter-agent messages yet.")

    waves = getattr(state, "schedule_waves", []) or []
    if waves:
        st.markdown("##### Dependency schedule (waves)")
        st.write(" → ".join("[" + ", ".join(w) + "]" for w in waves))


def _tab_routing(state) -> None:
    st.markdown("##### Which agent handled each step?")
    st.caption("Capability-metadata scoring picks a specialist per subtask.")
    rows = [
        {
            "Step": d.subtask_id,
            "Chosen agent": d.selected_agent_id,
            "Mode": d.mode.value,
            "Score": round(d.score, 3),
            "Overhead (ms)": round(d.routing_overhead_ms, 3),
            "Why": d.reason,
        }
        for d in state.routing_log
    ]
    if rows:
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
    else:
        st.write("No routing log yet.")

    st.markdown("##### Candidate scores (everyone who competed)")
    for d in state.routing_log:
        with st.expander(f"Step {d.subtask_id} → winner {d.selected_agent_id}"):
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


def _tab_tools(state) -> None:
    tu = state.token_usage
    overhead = (
        sum(d.routing_overhead_ms for d in state.routing_log) / max(1, len(state.routing_log))
    )
    exec_s = sum(
        float(t.detail.get("execution_sec", 0) or 0)
        for t in state.telemetry
        if t.stage == "agent_output"
    )
    st.markdown("##### Performance snapshot")
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Prompt tokens", tu.prompt_tokens)
    c2.metric("Completion tokens", tu.completion_tokens)
    c3.metric("Total tokens", tu.total_tokens)
    c4.metric("Avg routing (ms)", f"{overhead:.3f}")
    c5.metric("Modeled exec (s)", f"{exec_s:.3f}")

    m1, m2 = st.columns(2)
    m1.metric("Context conflicts", len(state.conflict_log))
    m2.metric("API fallback used", "Yes" if state.used_fallback else "No")

    st.markdown("##### MCP tool calls")
    st.caption(
        "Orchestration (`decompose_task`, `select_agent`, `collaborate_agents`, "
        "`aggregate_results`) plus notes / progress / verify domain tools."
    )
    if state.tool_traces:
        pretty = [
            {
                "Tool": t.get("tool"),
                "Turn": t.get("turn", "—"),
                "Transport": t.get("transport"),
                "Result preview": str(t.get("result"))[:160],
            }
            for t in state.tool_traces[:40]
        ]
        st.dataframe(pd.DataFrame(pretty), use_container_width=True, hide_index=True)
        with st.expander("Full tool JSON"):
            st.json(state.tool_traces[:12])
    else:
        st.write("No MCP tools were called on this run.")


def _tab_sources(state) -> None:
    st.markdown("##### Conflicts detected across agents")
    if state.conflict_log:
        for c in state.conflict_log:
            st.write(f"- **{c.kind}** ({c.agent_id}): {c.detail}")
    else:
        st.write("No conflicts detected — agents stayed consistent.")

    st.markdown("##### Shared facts (compressed context)")
    if state.compressed_facts:
        for f in state.compressed_facts[:20]:
            st.markdown(f"- {f}")
    else:
        st.write("No facts stored for this session.")

    st.markdown("##### Provenance")
    st.write(f"- Note file: `{state.note_filename or 'n/a'}`")
    tools = sorted({t.get("tool") for t in state.tool_traces if t.get("tool")})
    st.write(f"- MCP tools used: {', '.join(tools) if tools else 'none'}")


def _mastery_panel() -> None:
    st.markdown("##### Topic mastery")
    st.caption("Saved in SQLite (`study_progress.db`) when quiz tools run.")
    try:
        stats = progress_server.get_topic_stats()
        if not stats:
            st.info("No mastery data yet. Ask for a quiz to start tracking.")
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
