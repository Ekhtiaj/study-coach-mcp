#!/usr/bin/env python3
"""CLI entry point — live, --mock, compare-modes, and benchmark smoke helpers."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.tree import Tree

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.orchestrator import StudyCoachOrchestrator  # noqa: E402
from core.schemas import RoutingMode, SharedStudyState  # noqa: E402

console = Console()
DEFAULT_GOAL = (
    "Prepare me for tomorrow's Dynamic Programming exam: "
    "extract key facts from my notes, teach the core concepts deeply, "
    "then quiz me and track weak topics."
)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="MCP Multi-Agent Study Coach CLI")
    p.add_argument("goal", nargs="?", default=DEFAULT_GOAL)
    p.add_argument("--topic", default=None)
    p.add_argument("--mode", choices=[m.value for m in RoutingMode], default=None)
    p.add_argument("--mock", action="store_true", help="Skip live LLM calls")
    p.add_argument("--note", default="dynamic_programming.md")
    p.add_argument("--compare-modes", action="store_true")
    p.add_argument(
        "--experiment",
        action="store_true",
        help="Run dynamic-selection and context-consistency experiments",
    )
    p.add_argument(
        "--chat",
        action="store_true",
        help="Interactive multi-turn chat; context is retained between messages",
    )
    p.add_argument("--json", action="store_true")
    p.add_argument(
        "--benchmark",
        action="store_true",
        help="Smoke-run first task from benchmark_tasks.json",
    )
    return p


def resolve_mode(cli: str | None) -> RoutingMode:
    return RoutingMode(cli or os.getenv("DEFAULT_ROUTING_MODE", "dynamic"))


def print_state(state: SharedStudyState) -> None:
    console.print(
        Panel.fit(
            f"[bold]Session[/] {state.session_id}\n"
            f"[bold]Goal[/] {state.goal}\n"
            f"[bold]Topic[/] {state.topic}\n"
            f"[bold]Facts[/] {len(state.compressed_facts)} | "
            f"[bold]Conflicts[/] {len(state.conflict_log)} | "
            f"[bold]Tokens[/] {state.token_usage.total_tokens}\n"
            f"[bold]Mock[/] {state.mock} | [bold]Fallback[/] {state.used_fallback}",
            title="StudyCoach Result",
            border_style="cyan",
        )
    )
    if state.compressed_facts:
        tree = Tree("[bold]Compressed facts")
        for f in state.compressed_facts[:10]:
            tree.add(f)
        console.print(tree)

    if state.routing_log:
        table = Table(title="Routing Log", show_lines=True)
        for col in ("Subtask", "Agent", "Mode", "Score", "ms", "Reason"):
            table.add_column(col)
        for d in state.routing_log:
            table.add_row(
                d.subtask_id,
                d.selected_agent_id,
                d.mode.value,
                f"{d.score:.3f}",
                f"{d.routing_overhead_ms:.3f}",
                d.reason[:80],
            )
        console.print(table)

    if state.aggregated_response:
        console.print(
            Panel(
                state.aggregated_response[:3000],
                title="Aggregated Study Response",
                border_style="green",
            )
        )


def _chat_loop(orch: StudyCoachOrchestrator) -> int:
    """Interactive multi-turn chat. Context is retained for follow-up questions."""
    console.rule("[bold]Study Coach[/] · interactive chat · type 'exit' to quit")
    state: SharedStudyState | None = None
    while True:
        try:
            msg = console.input("[bold cyan]You:[/] ").strip()
        except (EOFError, KeyboardInterrupt):
            console.print("")
            break
        if msg.lower() in {"exit", "quit", ":q"}:
            break
        if not msg:
            continue
        try:
            if state is None:
                state = orch.run(msg)
            else:
                state = orch.continue_(state, msg)
        except Exception as exc:  # noqa: BLE001
            console.print(f"[red]Error:[/] {exc}")
            continue
        console.print(
            Panel(
                state.aggregated_response[:4000],
                title=f"Study Coach · turn {len(state.turns)} · {state.topic}",
                border_style="green",
            )
        )
        console.print(
            f"[dim]Context retained · facts={len(state.compressed_facts)} · "
            f"session={state.session_id} · ask a follow-up anytime[/]"
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    mode = resolve_mode(args.mode)
    goal = args.goal
    note = args.note
    topic = args.topic

    if args.benchmark:
        bench = ROOT / "evaluation" / "benchmark_tasks.json"
        if not bench.exists():
            from evaluation.generate_benchmark import main as gen

            gen()
        tasks = json.loads(bench.read_text(encoding="utf-8"))
        goal = tasks[0]["prompt"]
        note = tasks[0]["note_file"]
        topic = tasks[0]["topic"]
        args.mock = True

    if args.experiment:
        from evaluation.experiments import main as experiment_main

        return experiment_main()

    orch = StudyCoachOrchestrator(
        routing_mode=mode, mock=args.mock, note_filename=note
    )

    if args.chat:
        return _chat_loop(orch)

    if args.compare_modes:
        report = orch.compare_modes(goal, topic=topic)
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            for m, rows in report["modes"].items():
                table = Table(title=f"mode={m}")
                table.add_column("Subtask")
                table.add_column("Agent")
                table.add_column("Score")
                table.add_column("ms")
                for r in rows:
                    table.add_row(
                        r["subtask"],
                        r["agent"],
                        f"{r['score']:.3f}",
                        f"{r['routing_overhead_ms']:.3f}",
                    )
                console.print(table)
        return 0

    banner = "MOCK" if args.mock else "LIVE"
    console.rule(f"[bold]Study Coach MCP[/] · {banner} · {mode.value}")
    state = orch.run(goal, topic=topic)
    if args.json:
        print(json.dumps(state.model_dump(mode="json"), indent=2))
    else:
        print_state(state)
        console.print(
            "\n[dim]UI: streamlit run ui/streamlit_app.py  |  "
            "Ablation: python evaluation/run_ablation.py --limit 4 --mock[/]"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
