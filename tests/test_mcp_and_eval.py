"""Offline tests for MCP transport policy, SQLite collaboration, and evaluation."""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import orchestration_db
from core.mcp_bridge import call_mcp_tool, force_inproc_enabled
from core.schemas import (
    RoutingDecision,
    RoutingMode,
    ScoreBreakdown,
    SharedStudyState,
    TelemetryEvent,
    TokenUsage,
)
from core.state_store import StateStore
from evaluation.evaluator import aggregate_metrics, grade_task


class TestMcpTransport(unittest.TestCase):
    def tearDown(self) -> None:
        os.environ.pop("MCP_FORCE_INPROC", None)

    def test_force_inproc_identifiable(self) -> None:
        os.environ["MCP_FORCE_INPROC"] = "1"
        self.assertTrue(force_inproc_enabled())
        trace = asyncio.run(call_mcp_tool("decompose_task", {"goal": "Summarize DP notes"}))
        self.assertEqual(trace["transport"], "inproc")
        self.assertIn("subtasks", trace["result"])

    def test_unexpected_stdio_failure_raises(self) -> None:
        os.environ.pop("MCP_FORCE_INPROC", None)
        with patch("core.mcp_bridge.stdio_client", side_effect=OSError("spawn failed")):
            with self.assertRaises(RuntimeError) as ctx:
                asyncio.run(call_mcp_tool("decompose_task", {"goal": "x"}))
            msg = str(ctx.exception)
            self.assertIn("MCP stdio failed", msg)
            self.assertIn("decompose_task", msg)
            self.assertNotIn("inproc_fallback", msg)


class TestOrchestrationSqlite(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db = Path(self._tmp.name) / "orch_test.db"
        os.environ["ORCH_DB_PATH"] = str(self.db)

    def tearDown(self) -> None:
        os.environ.pop("ORCH_DB_PATH", None)
        self._tmp.cleanup()

    def test_messages_and_facts_persist_across_reloads(self) -> None:
        sid = "persist_demo"
        self.assertFalse(orchestration_db.session_exists(sid))
        s1 = orchestration_db.get_or_create_session(sid, goal="g", topic="DP")
        self.assertTrue(orchestration_db.session_exists(sid))
        orchestration_db.post_message(
            s1,
            from_agent="orchestrator",
            to_agent="note_extractor",
            content="Assigned extract",
            kind="assignment",
        )
        orchestration_db.share_fact(s1, "Memoization stores subproblem results.", "note_extractor")

        # Simulate a brand-new stdio process: load again from SQLite.
        s2 = orchestration_db.get_or_create_session(sid)
        inbox = orchestration_db.read_inbox(s2, "note_extractor", unread_only=False, mark_read=False)
        self.assertTrue(any("Assigned extract" in m.content for m in inbox))
        self.assertTrue(any("Memoization" in f for f in s2.compressed_facts))

        snap = orchestration_db.snapshot(s2)
        self.assertEqual(snap["storage"], "sqlite")
        self.assertGreaterEqual(len(snap["messages"]), 1)
        self.assertGreaterEqual(len(snap["facts"]), 1)

    def test_session_isolation(self) -> None:
        a = orchestration_db.get_or_create_session("iso_a", topic="A")
        b = orchestration_db.get_or_create_session("iso_b", topic="B")
        orchestration_db.share_fact(a, "Fact only in A", "note_extractor")
        orchestration_db.share_fact(b, "Fact only in B", "quiz_tracker")
        ra = orchestration_db.get_or_create_session("iso_a")
        rb = orchestration_db.get_or_create_session("iso_b")
        self.assertEqual(ra.compressed_facts, ["Fact only in A"])
        self.assertEqual(rb.compressed_facts, ["Fact only in B"])

    def test_collaborate_tool_uses_sqlite_under_inproc(self) -> None:
        os.environ["MCP_FORCE_INPROC"] = "1"
        sid = "tool_persist"
        post = asyncio.run(
            call_mcp_tool(
                "collaborate_agents",
                {
                    "session_id": sid,
                    "action": "post_message",
                    "from_agent": "orchestrator",
                    "to_agent": "quiz_tracker",
                    "content": "Please generate a quiz",
                    "kind": "assignment",
                },
            )
        )
        self.assertEqual(post["transport"], "inproc")
        self.assertTrue(post["result"]["ok"])

        # Fresh logical reload via another tool call
        inbox = asyncio.run(
            call_mcp_tool(
                "collaborate_agents",
                {
                    "session_id": sid,
                    "action": "read_inbox",
                    "from_agent": "quiz_tracker",
                    "to_agent": "quiz_tracker",
                },
            )
        )
        msgs = inbox["result"]["messages"]
        self.assertTrue(any("quiz" in m["content"].lower() for m in msgs))

        fact = asyncio.run(
            call_mcp_tool(
                "collaborate_agents",
                {
                    "session_id": sid,
                    "action": "share_fact",
                    "from_agent": "note_extractor",
                    "fact": "Optimal substructure is required for DP.",
                },
            )
        )
        self.assertIn("Optimal substructure", " ".join(fact["result"]["facts"]))

        snap = asyncio.run(
            call_mcp_tool(
                "collaborate_agents",
                {"session_id": sid, "action": "snapshot"},
            )
        )
        self.assertEqual(snap["result"]["storage"], "sqlite")
        self.assertGreaterEqual(len(snap["result"]["messages"]), 1)


class TestEvaluationMetrics(unittest.TestCase):
    def _state_with_pipeline(self, *, keywords_in_answer: bool = True) -> SharedStudyState:
        store = StateStore()
        state = store.create(goal="Summarize DP", topic="Dynamic Programming", mock=True)
        state.schedule_waves = [["t1_extract"]]
        state.routing_log.append(
            RoutingDecision(
                subtask_id="t1_extract",
                selected_agent_id="note_extractor",
                mode=RoutingMode.DYNAMIC,
                score=0.5,
                breakdown=ScoreBreakdown(
                    capability_match=0.9, cost_norm=0.1, load_norm=0.1, total=0.5
                ),
            )
        )
        state.tool_traces.extend(
            [
                {"tool": "decompose_task", "transport": "inproc", "result": {}},
                {"tool": "select_agent", "transport": "inproc", "result": {}},
                {"tool": "read_study_note", "transport": "inproc", "result": {}},
                {"tool": "aggregate_results", "transport": "inproc", "result": {}},
            ]
        )
        answer = (
            "Key facts: optimal substructure, memoization, transition."
            if keywords_in_answer
            else "Hello world."
        )
        store.record_output(
            state,
            "t1:note_extractor:t1_extract",
            answer,
            TokenUsage(prompt_tokens=100, completion_tokens=50, total_tokens=150),
            0.5,
            "note_extractor",
        )
        state.aggregated_response = answer
        return state

    def test_pipeline_success_not_automatic_completion(self) -> None:
        state = self._state_with_pipeline(keywords_in_answer=False)
        task = {
            "task_id": "NE01",
            "expected_agents": ["note_extractor"],
            "expected_tools": ["read_study_note"],
            "validation_keywords": ["optimal substructure", "memoization", "transition"],
        }
        grade = grade_task(state, task)
        self.assertTrue(grade["pipeline_success"])
        self.assertFalse(grade["task_completion_proxy"])
        self.assertIn("not verified semantic", grade["task_completion_proxy_note"].lower())

    def test_selection_suitability_uses_independent_gt(self) -> None:
        state = self._state_with_pipeline()
        task = {
            "task_id": "QZ01",
            "expected_agents": ["quiz_tracker"],  # independent GT, not what router chose
            "expected_tools": ["read_study_note"],
            "validation_keywords": ["memoization"],
        }
        grade = grade_task(state, task)
        self.assertEqual(grade["selected_agents"], ["note_extractor"])
        self.assertEqual(grade["expected_agents"], ["quiz_tracker"])
        self.assertEqual(grade["selection_suitability"], 0.0)

    def test_cost_from_per_agent_telemetry_not_equal_split(self) -> None:
        store = StateStore()
        state = store.create(goal="g", topic="DP", mock=True)
        state.routing_log.append(
            RoutingDecision(
                subtask_id="t1",
                selected_agent_id="note_extractor",
                mode=RoutingMode.DYNAMIC,
                score=1.0,
                breakdown=ScoreBreakdown(
                    capability_match=1, cost_norm=0, load_norm=0, total=1
                ),
            )
        )
        state.routing_log.append(
            RoutingDecision(
                subtask_id="t2",
                selected_agent_id="concept_tutor",
                mode=RoutingMode.DYNAMIC,
                score=1.0,
                breakdown=ScoreBreakdown(
                    capability_match=1, cost_norm=0, load_norm=0, total=1
                ),
            )
        )
        # 1000 tokens on cheap note_extractor (0.10) and 1000 on expensive tutor (1.50)
        store.record_output(
            state,
            "k1",
            "facts memoization",
            TokenUsage(prompt_tokens=500, completion_tokens=500, total_tokens=1000),
            0.2,
            "note_extractor",
        )
        store.record_output(
            state,
            "k2",
            "explain memoization",
            TokenUsage(prompt_tokens=500, completion_tokens=500, total_tokens=1000),
            0.2,
            "concept_tutor",
        )
        state.aggregated_response = "memoization explanation"
        state.tool_traces = [
            {"tool": "decompose_task"},
            {"tool": "select_agent"},
            {"tool": "aggregate_results"},
        ]
        grade = grade_task(
            state,
            {
                "expected_agents": ["note_extractor", "concept_tutor"],
                "validation_keywords": ["memoization"],
            },
        )
        # 1.0 * 0.10 + 1.0 * 1.50 = 1.60  (not equal-split of totals)
        self.assertAlmostEqual(grade["relative_cost_estimate"], 1.60, places=4)
        self.assertAlmostEqual(grade["estimated_api_cost"], 1.60, places=4)
        self.assertIn("relative", grade["relative_cost_estimate_note"].lower())
        self.assertIn("not actual", grade["relative_cost_estimate_note"].lower())

    def test_missing_usage_reports_unavailable(self) -> None:
        state = SharedStudyState(session_id="x", goal="g")
        state.aggregated_response = "something long enough to look like an answer " * 3
        state.tool_traces = [
            {"tool": "decompose_task"},
            {"tool": "select_agent"},
            {"tool": "aggregate_results"},
        ]
        state.agent_outputs = {"k": "x"}
        # No agent_output telemetry with tokens
        grade = grade_task(state, {"expected_agents": [], "validation_keywords": []})
        self.assertIsNone(grade["relative_cost_estimate"])
        self.assertIsNone(grade["estimated_api_cost"])
        self.assertIn("unavailable", grade["relative_cost_estimate_note"])

    def test_aggregate_keeps_metrics_separate(self) -> None:
        rows = [
            {
                "pipeline_success": True,
                "task_completion_proxy": False,
                "completed": False,
                "selection_suitability": 1.0,
                "selection_accuracy": 1.0,
                "capability_fallback_rate": 0.0,
                "scheduling_overhead_ms": 1.0,
                "prompt_tokens": 10,
                "completion_tokens": 5,
                "total_tokens": 15,
                "execution_latency_sec": 0.5,
                "context_conflict_rate": 0.0,
                "estimated_api_cost": 0.2,
            },
            {
                "pipeline_success": True,
                "task_completion_proxy": True,
                "completed": True,
                "selection_suitability": 0.0,
                "selection_accuracy": 0.0,
                "capability_fallback_rate": 1.0,
                "scheduling_overhead_ms": 3.0,
                "prompt_tokens": 10,
                "completion_tokens": 5,
                "total_tokens": 15,
                "execution_latency_sec": 1.5,
                "context_conflict_rate": 0.0,
                "estimated_api_cost": None,
            },
        ]
        m = aggregate_metrics(rows)
        self.assertEqual(m.pipeline_success_rate, 100.0)
        self.assertEqual(m.task_completion_rate, 50.0)
        self.assertEqual(m.selection_suitability, 50.0)
        self.assertAlmostEqual(m.relative_cost_estimate, 0.2)
        self.assertAlmostEqual(m.estimated_api_cost, 0.2)


if __name__ == "__main__":
    unittest.main()
