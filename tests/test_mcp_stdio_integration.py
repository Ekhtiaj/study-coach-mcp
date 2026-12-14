"""Genuine MCP stdio + cross-process SQLite collaboration integration tests.

These tests intentionally do NOT set MCP_FORCE_INPROC. Each call_mcp_tool
spawns a fresh orchestration server subprocess over stdio, then tears it down.
Persistence across calls therefore requires SQLite (ORCH_DB_PATH).
"""

from __future__ import annotations

import asyncio
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import orchestration_db
from core.mcp_bridge import call_mcp_tool, force_inproc_enabled


def _run(coro):
    return asyncio.run(coro)


def _mp_post_worker(i: int, session_id: str, db_path: str, q) -> None:
    """Module-level worker for Windows multiprocessing spawn."""
    os.environ["ORCH_DB_PATH"] = db_path
    # Ensure project root imports work in spawned process.
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from core import orchestration_db as odb  # local import for spawn

    try:
        st = odb.get_or_create_session(session_id)
        odb.post_message(
            st,
            from_agent="orchestrator",
            to_agent="concept_tutor",
            content=f"proc-concurrent-{i}",
            kind="handoff",
        )
        q.put(("ok", i))
    except BaseException as exc:  # noqa: BLE001
        q.put(("err", f"{type(exc).__name__}: {exc}"))


class TestGenuineStdioCrossProcess(unittest.TestCase):
    """Part 1: real stdio transport + SQLite survival across process boundaries."""

    def setUp(self) -> None:
        # Critical: do not use in-process shortcut.
        os.environ.pop("MCP_FORCE_INPROC", None)
        self.assertFalse(force_inproc_enabled())

        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db = Path(self._tmp.name) / "stdio_orch.db"
        os.environ["ORCH_DB_PATH"] = str(self.db)
        self.session_id = f"stdio_{uuid.uuid4().hex[:10]}"

    def tearDown(self) -> None:
        os.environ.pop("ORCH_DB_PATH", None)
        os.environ.pop("MCP_FORCE_INPROC", None)
        self._tmp.cleanup()

    def test_orch_db_path_config_and_schema_init(self) -> None:
        self.assertEqual(str(orchestration_db.db_path()), str(self.db))
        self.assertFalse(self.db.exists())
        # First write initializes schema via get_or_create
        orchestration_db.get_or_create_session(self.session_id, goal="g", topic="DP")
        self.assertTrue(self.db.exists())
        conn = sqlite3.connect(str(self.db))
        try:
            tables = {
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            self.assertIn("orch_sessions", tables)
            self.assertIn("orch_messages", tables)
        finally:
            conn.close()

    def test_missing_session_handling_and_isolation(self) -> None:
        missing = f"missing_{uuid.uuid4().hex[:8]}"
        self.assertFalse(orchestration_db.session_exists(missing))
        created = orchestration_db.get_or_create_session(missing, goal="new", topic="Bayes")
        self.assertTrue(orchestration_db.session_exists(missing))
        self.assertEqual(created.topic, "Bayes")
        self.assertEqual(created.compressed_facts, [])
        self.assertEqual(created.agent_messages, [])

        other = f"other_{uuid.uuid4().hex[:8]}"
        s_other = orchestration_db.get_or_create_session(other, goal="x", topic="Graphs")
        orchestration_db.share_fact(s_other, "BFS finds unweighted shortest paths.", "note_extractor")

        reload_missing = orchestration_db.get_or_create_session(missing)
        self.assertEqual(reload_missing.compressed_facts, [])
        reload_other = orchestration_db.get_or_create_session(other)
        self.assertTrue(any("BFS" in f for f in reload_other.compressed_facts))

    def test_message_ordering(self) -> None:
        s = orchestration_db.get_or_create_session(self.session_id, topic="DP")
        for i in range(3):
            orchestration_db.post_message(
                s,
                from_agent="orchestrator",
                to_agent="note_extractor",
                content=f"msg-{i}",
                kind="assignment",
            )
            # Reload to mimic separate writers observing persisted order.
            s = orchestration_db.get_or_create_session(self.session_id)
        contents = [m.content for m in s.agent_messages]
        self.assertEqual(contents, ["msg-0", "msg-1", "msg-2"])

    def test_stale_snapshot_concurrent_posts_preserve_all_messages(self) -> None:
        """Deliberately reproduce lost-update risk: N workers share one stale snapshot.

        All workers load the session once, wait on a barrier, then post using that
        stale in-memory object. Atomic INSERT must keep every message.
        """
        sid = f"stale_{uuid.uuid4().hex[:8]}"
        orchestration_db.get_or_create_session(sid, topic="OS")
        n = 12
        barrier = threading.Barrier(n)
        errors: list[BaseException] = []
        # One shared stale snapshot (the bug-prone pattern).
        stale = orchestration_db.get_or_create_session(sid)
        self.assertEqual(stale.agent_messages, [])

        def writer(i: int) -> None:
            try:
                barrier.wait(timeout=10)
                orchestration_db.post_message(
                    stale,
                    from_agent="orchestrator",
                    to_agent="quiz_tracker",
                    content=f"stale-concurrent-{i}",
                    kind="handoff",
                )
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=writer, args=(i,)) for i in range(n)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        final = orchestration_db.get_or_create_session(sid)
        contents = sorted(m.content for m in final.agent_messages)
        expected = sorted(f"stale-concurrent-{i}" for i in range(n))
        self.assertEqual(contents, expected)

    def test_multiprocess_concurrent_posts(self) -> None:
        """Separate OS processes posting into one ORCH_DB_PATH must not drop messages."""
        import multiprocessing as mp

        sid = f"proc_{uuid.uuid4().hex[:8]}"
        db = str(self.db)
        n = 6
        orchestration_db.get_or_create_session(sid, topic="Graphs")

        ctx = mp.get_context("spawn")
        q: mp.Queue = ctx.Queue()
        procs = [
            ctx.Process(target=_mp_post_worker, args=(i, sid, db, q)) for i in range(n)
        ]
        for p in procs:
            p.start()
        for p in procs:
            p.join(timeout=60)
            self.assertEqual(p.exitcode, 0, msg=f"worker exitcode={p.exitcode}")

        results = [q.get(timeout=5) for _ in range(n)]
        self.assertTrue(all(r[0] == "ok" for r in results), msg=str(results))
        final = orchestration_db.get_or_create_session(sid)
        contents = sorted(m.content for m in final.agent_messages)
        expected = sorted(f"proc-concurrent-{i}" for i in range(n))
        self.assertEqual(contents, expected)

    def test_stdio_tools_and_cross_process_persistence(self) -> None:
        """Spawn process A (stdio) → write → exit; spawn process B → read."""
        # --- Process A: decompose + select prove stdio tools work ---
        decomp = _run(
            call_mcp_tool(
                "decompose_task",
                {"goal": "Summarize Dynamic Programming notes", "topic_hint": "Dynamic Programming"},
            )
        )
        self.assertEqual(decomp["transport"], "stdio", msg=decomp)
        self.assertIn("subtasks", decomp["result"])
        self.assertGreaterEqual(len(decomp["result"]["subtasks"]), 1)

        select = _run(
            call_mcp_tool(
                "select_agent",
                {
                    "subtask_json": (
                        '{"id":"t1","description":"extract","required_skills":'
                        '["parsing","summarization","fact_extraction"]}'
                    ),
                    "mode": "dynamic",
                },
            )
        )
        self.assertEqual(select["transport"], "stdio", msg=select)
        self.assertIn("selected_agent_id", select["result"])

        # --- Process A continued: collaborate writes (still separate stdio spawns) ---
        post = _run(
            call_mcp_tool(
                "collaborate_agents",
                {
                    "session_id": self.session_id,
                    "action": "post_message",
                    "from_agent": "orchestrator",
                    "to_agent": "note_extractor",
                    "content": "Assigned subtask t1: extract key DP facts",
                    "kind": "assignment",
                    "related_subtask": "t1",
                    "topic": "Dynamic Programming",
                    "goal": "Summarize DP",
                },
            )
        )
        self.assertEqual(post["transport"], "stdio", msg=post)
        self.assertTrue(post["result"]["ok"])
        self.assertEqual(post["result"]["storage"], "sqlite")

        fact = _run(
            call_mcp_tool(
                "collaborate_agents",
                {
                    "session_id": self.session_id,
                    "action": "share_fact",
                    "from_agent": "note_extractor",
                    "fact": "Memoization stores computed subproblem results.",
                    "topic": "Dynamic Programming",
                },
            )
        )
        self.assertEqual(fact["transport"], "stdio", msg=fact)
        self.assertTrue(any("Memoization" in f for f in fact["result"]["facts"]))

        # First server process(es) have terminated with each call_mcp_tool context exit.
        # --- Process B: brand-new stdio spawn must recover SQLite state ---
        snap = _run(
            call_mcp_tool(
                "collaborate_agents",
                {"session_id": self.session_id, "action": "snapshot"},
            )
        )
        self.assertEqual(snap["transport"], "stdio", msg=snap)
        result = snap["result"]
        self.assertEqual(result["storage"], "sqlite")
        self.assertEqual(result["session_id"], self.session_id)
        self.assertTrue(any("Memoization" in f for f in result["facts"]))
        self.assertTrue(
            any("Assigned subtask t1" in m["content"] for m in result["messages"])
        )
        # ORCH_DB_PATH should be the temp DB used by this test
        self.assertEqual(Path(result["db_path"]), self.db)

        inbox = _run(
            call_mcp_tool(
                "collaborate_agents",
                {
                    "session_id": self.session_id,
                    "action": "read_inbox",
                    "from_agent": "note_extractor",
                    "to_agent": "note_extractor",
                },
            )
        )
        self.assertEqual(inbox["transport"], "stdio", msg=inbox)
        self.assertTrue(
            any("Assigned subtask t1" in m["content"] for m in inbox["result"]["messages"])
        )


class TestTransportPolicyLive(unittest.TestCase):
    """Part 2: intentional inproc still works; unexpected failure still raises."""

    def tearDown(self) -> None:
        os.environ.pop("MCP_FORCE_INPROC", None)

    def test_intentional_inproc_still_works(self) -> None:
        os.environ["MCP_FORCE_INPROC"] = "1"
        trace = _run(call_mcp_tool("decompose_task", {"goal": "Quiz me on Bayes"}))
        self.assertEqual(trace["transport"], "inproc")
        self.assertIn("subtasks", trace["result"])

    def test_stdio_select_agent_without_force_inproc(self) -> None:
        os.environ.pop("MCP_FORCE_INPROC", None)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            os.environ["ORCH_DB_PATH"] = str(Path(tmp) / "t.db")
            try:
                trace = _run(
                    call_mcp_tool(
                        "select_agent",
                        {
                            "subtask_json": (
                                '{"id":"q1","description":"quiz",'
                                '"required_skills":["quiz_generation"]}'
                            ),
                            "mode": "capability_only",
                        },
                    )
                )
            finally:
                os.environ.pop("ORCH_DB_PATH", None)
        self.assertEqual(trace["transport"], "stdio", msg=trace)
        self.assertEqual(trace["result"]["selected_agent_id"], "quiz_tracker")


if __name__ == "__main__":
    unittest.main()
