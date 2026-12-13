"""Stdio MCP client bridge across notes / progress / verify / orchestration.

Transport modes
---------------
- ``stdio``: normal application path — real MCP over subprocess stdio.
- ``inproc``: intentional offline/research path when ``MCP_FORCE_INPROC=1``.
- Unexpected stdio failures raise; they do **not** silently fall back to
  in-process Python calls (Option 2 — approved for Phase 3).

Set ``MCP_FORCE_INPROC=1`` for mock experiments, ablations, and unit tests.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from mcp_servers import notes_server, orchestration_server, progress_server, verify_server

ROOT = Path(__file__).resolve().parents[1]

_INPROC: dict[str, Any] = {
    # Domain tools
    "list_study_notes": notes_server.list_study_notes,
    "read_study_note": notes_server.read_study_note,
    "search_notes": notes_server.search_notes,
    "record_quiz_result": progress_server.record_quiz_result,
    "get_weak_topics": progress_server.get_weak_topics,
    "get_topic_stats": progress_server.get_topic_stats,
    "verify_math_expression": verify_server.verify_math_expression,
    "check_complexity_snippet": verify_server.check_complexity_snippet,
    # Orchestration tools (teacher acceptance surface)
    "decompose_task": orchestration_server.decompose_task,
    "select_agent": orchestration_server.select_agent,
    "collaborate_agents": orchestration_server.collaborate_agents,
    "aggregate_results": orchestration_server.aggregate_results,
}

_SERVER_SCRIPTS = {
    "notes": ROOT / "mcp_servers" / "notes_server.py",
    "progress": ROOT / "mcp_servers" / "progress_server.py",
    "verify": ROOT / "mcp_servers" / "verify_server.py",
    "orchestration": ROOT / "mcp_servers" / "orchestration_server.py",
}

_TOOL_SERVER = {
    "list_study_notes": "notes",
    "read_study_note": "notes",
    "search_notes": "notes",
    "record_quiz_result": "progress",
    "get_weak_topics": "progress",
    "get_topic_stats": "progress",
    "verify_math_expression": "verify",
    "check_complexity_snippet": "verify",
    "decompose_task": "orchestration",
    "select_agent": "orchestration",
    "collaborate_agents": "orchestration",
    "aggregate_results": "orchestration",
}


def _params(server_key: str) -> StdioServerParameters:
    # Inherit the host environment (PATH / SystemRoot / etc. required on Windows),
    # then overlay project-specific MCP server settings.
    env = dict(os.environ)
    env.update(
        {
            "STUDY_NOTES_DIR": str(ROOT / "study_notes"),
            "PROGRESS_DB_PATH": str(ROOT / "study_progress.db"),
            "ORCH_DB_PATH": os.getenv(
                "ORCH_DB_PATH", str(ROOT / "study_orchestration.db")
            ),
            "PYTHONPATH": str(ROOT),
            "PYTHONUTF8": "1",
        }
    )
    return StdioServerParameters(
        command=sys.executable,
        args=[str(_SERVER_SCRIPTS[server_key])],
        cwd=str(ROOT),
        env=env,
    )


def _unwrap(result: Any) -> Any:
    structured = getattr(result, "structuredContent", None)
    if structured is not None:
        return structured
    texts = []
    for block in getattr(result, "content", None) or []:
        t = getattr(block, "text", None)
        if t is not None:
            texts.append(t)
    if not texts:
        return str(result)
    joined = "\n".join(texts)
    try:
        return json.loads(joined)
    except json.JSONDecodeError:
        return joined


def force_inproc_enabled() -> bool:
    return os.getenv("MCP_FORCE_INPROC") in {"1", "true", "True"}


async def call_mcp_tool(name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    """Call an MCP tool.

    - Intentional in-process: ``MCP_FORCE_INPROC=1`` → transport ``inproc``.
    - Normal app: stdio → transport ``stdio``.
    - Unexpected stdio failure: raises ``RuntimeError`` (no silent fallback).
    """
    arguments = arguments or {}
    server_key = _TOOL_SERVER.get(name)
    if not server_key:
        raise KeyError(f"Unknown MCP tool: {name}")

    if force_inproc_enabled():
        fn = _INPROC[name]
        payload = fn(**arguments) if arguments else fn()
        return {"tool": name, "transport": "inproc", "result": payload}

    try:
        async with stdio_client(_params(server_key)) as streams:
            async with ClientSession(*streams) as session:
                await session.initialize()
                result = await session.call_tool(name, arguments=arguments)
                if getattr(result, "isError", False):
                    raise RuntimeError(f"MCP tool error: {result}")
                return {"tool": name, "transport": "stdio", "result": _unwrap(result)}
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(
            f"MCP stdio failed for tool '{name}' on server '{server_key}': {exc}. "
            f"The normal application requires real MCP stdio. "
            f"Set MCP_FORCE_INPROC=1 only for intentional offline/research runs."
        ) from exc
