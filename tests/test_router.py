"""Deterministic offline unit tests for dynamic agent selection."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agents.profiles import build_default_profiles
from agents.registry import AgentRegistry
from core.orchestrator import StudyCoachOrchestrator
from core.router import CapabilityRouter, score_agent, validate_weights
from core.schemas import AgentProfile, RoutingMode, Subtask


def _agent(
    agent_id: str,
    *,
    skills: dict[str, float],
    cost: float = 0.5,
    load: float = 0.0,
    available: bool = True,
) -> AgentProfile:
    return AgentProfile(
        agent_id=agent_id,
        role_title=agent_id,
        model="test/model",
        api_key_env="KEY_TEST",
        base_url_env="BASE_URL_TEST",
        system_prompt="test",
        skills=skills,
        cost_per_1k_tokens=cost,
        current_load=load,
        max_capacity=1.0,
        available=available,
    )


class TestWeightValidation(unittest.TestCase):
    def test_weights_must_sum_to_one(self) -> None:
        with self.assertRaises(ValueError):
            validate_weights(0.5, 0.5, 0.5)

    def test_weights_non_negative(self) -> None:
        with self.assertRaises(ValueError):
            validate_weights(0.7, 0.4, -0.1)


class TestDynamicSelection(unittest.TestCase):
    def test_strongest_capability_selected_when_other_factors_similar(self) -> None:
        reg = AgentRegistry(
            [
                _agent("a", skills={"parsing": 0.95}, cost=0.5, load=0.1),
                _agent("b", skills={"parsing": 0.70}, cost=0.5, load=0.1),
            ]
        )
        router = CapabilityRouter(reg, min_capability=0.60)
        d = router.route(Subtask(id="t1", description="", required_skills=["parsing"]))
        self.assertEqual(d.selected_agent_id, "a")
        self.assertFalse(d.used_capability_fallback)
        self.assertTrue(any(c.agent_id == "a" and c.eligible for c in d.candidates))

    def test_below_threshold_excluded_even_if_cheaper_and_idle(self) -> None:
        reg = AgentRegistry(
            [
                _agent("expert", skills={"deep_reasoning": 0.95}, cost=1.5, load=0.8),
                _agent("cheap", skills={"deep_reasoning": 0.40}, cost=0.05, load=0.0),
            ]
        )
        router = CapabilityRouter(reg, min_capability=0.60)
        d = router.route(
            Subtask(id="t1", description="", required_skills=["deep_reasoning"])
        )
        self.assertEqual(d.selected_agent_id, "expert")
        cheap = next(c for c in d.candidates if c.agent_id == "cheap")
        self.assertFalse(cheap.eligible)
        self.assertIn("min_capability", cheap.exclusion_reason)
        self.assertFalse(d.used_capability_fallback)

    def test_cheaper_preferred_among_similar_capability(self) -> None:
        reg = AgentRegistry(
            [
                _agent("pricey", skills={"quiz_generation": 0.90}, cost=1.50, load=0.1),
                _agent("budget", skills={"quiz_generation": 0.88}, cost=0.20, load=0.1),
            ]
        )
        router = CapabilityRouter(
            reg, w_cap=0.50, w_cost=0.40, w_load=0.10, min_capability=0.60
        )
        d = router.route(
            Subtask(id="t1", description="", required_skills=["quiz_generation"])
        )
        self.assertEqual(d.selected_agent_id, "budget")

    def test_less_loaded_preferred_when_capability_and_cost_similar(self) -> None:
        reg = AgentRegistry(
            [
                _agent("busy", skills={"summarization": 0.90}, cost=0.50, load=0.95),
                _agent("idle", skills={"summarization": 0.88}, cost=0.50, load=0.05),
            ]
        )
        router = CapabilityRouter(
            reg, w_cap=0.40, w_cost=0.20, w_load=0.40, min_capability=0.60
        )
        d = router.route(
            Subtask(id="t1", description="", required_skills=["summarization"])
        )
        self.assertEqual(d.selected_agent_id, "idle")

    def test_unavailable_agent_excluded(self) -> None:
        reg = AgentRegistry(
            [
                _agent("best", skills={"parsing": 0.99}, cost=0.1, load=0.0, available=False),
                _agent("ok", skills={"parsing": 0.80}, cost=0.5, load=0.0, available=True),
            ]
        )
        router = CapabilityRouter(reg, min_capability=0.60)
        d = router.route(Subtask(id="t1", description="", required_skills=["parsing"]))
        self.assertEqual(d.selected_agent_id, "ok")
        best = next(c for c in d.candidates if c.agent_id == "best")
        self.assertFalse(best.eligible)
        self.assertEqual(best.exclusion_reason, "unavailable")

    def test_no_agent_meets_threshold_uses_capability_fallback(self) -> None:
        reg = AgentRegistry(
            [
                _agent("a", skills={"deep_reasoning": 0.40}, cost=0.1, load=0.0),
                _agent("b", skills={"deep_reasoning": 0.55}, cost=1.0, load=0.0),
            ]
        )
        router = CapabilityRouter(reg, min_capability=0.60)
        d = router.route(
            Subtask(id="t1", description="", required_skills=["deep_reasoning"])
        )
        self.assertTrue(d.used_capability_fallback)
        self.assertEqual(d.selected_agent_id, "b")
        self.assertIn("capability_fallback", d.reason)
        self.assertEqual(d.breakdown.capability_match, 0.55)

    def test_identical_costs_normalization(self) -> None:
        reg = AgentRegistry(
            [
                _agent("a", skills={"parsing": 0.90}, cost=0.5, load=0.0),
                _agent("b", skills={"parsing": 0.80}, cost=0.5, load=0.0),
            ]
        )
        router = CapabilityRouter(reg, min_capability=0.60)
        d = router.route(Subtask(id="t1", description="", required_skills=["parsing"]))
        for c in d.candidates:
            if c.eligible:
                self.assertAlmostEqual(c.breakdown.cost_norm, 1.0)

    def test_zero_workload(self) -> None:
        a = _agent("a", skills={"parsing": 0.90}, cost=0.5, load=0.0)
        self.assertEqual(a.load_norm(), 0.0)
        bd = score_agent(a, Subtask(id="t", description="", required_skills=["parsing"]), max_cost=0.5)
        self.assertEqual(bd.load_norm, 0.0)

    def test_max_workload(self) -> None:
        a = _agent("a", skills={"parsing": 0.90}, cost=0.5, load=1.0)
        self.assertEqual(a.load_norm(), 1.0)

    def test_empty_registry_raises(self) -> None:
        router = CapabilityRouter(AgentRegistry([]))
        with self.assertRaises(ValueError):
            router.route(Subtask(id="t1", description="", required_skills=["parsing"]))

    def test_capability_only_still_works(self) -> None:
        reg = AgentRegistry(build_default_profiles())
        router = CapabilityRouter(reg)
        d = router.route(
            Subtask(
                id="t1",
                description="",
                required_skills=["deep_reasoning", "step_by_step_explanation"],
            ),
            mode=RoutingMode.CAPABILITY_ONLY,
        )
        self.assertEqual(d.selected_agent_id, "concept_tutor")
        self.assertEqual(d.mode, RoutingMode.CAPABILITY_ONLY)

    def test_round_robin_still_works(self) -> None:
        reg = AgentRegistry(build_default_profiles())
        router = CapabilityRouter(reg)
        ids = []
        for i in range(3):
            d = router.route(
                Subtask(id=f"t{i}", description="", required_skills=["parsing"]),
                mode=RoutingMode.STATIC_ROUND_ROBIN,
                subtask_index=i,
            )
            ids.append(d.selected_agent_id)
        self.assertEqual(len(set(ids)), 3)

    def test_static_fixed_still_works(self) -> None:
        reg = AgentRegistry(build_default_profiles())
        router = CapabilityRouter(reg)
        d = router.route(
            Subtask(id="t1", description="", required_skills=["quiz_generation"]),
            mode=RoutingMode.STATIC_FIXED,
        )
        self.assertEqual(d.selected_agent_id, "quiz_tracker")

    def test_round_robin_skips_unavailable(self) -> None:
        profiles = build_default_profiles()
        reg = AgentRegistry(profiles)
        reg.set_available("quiz_tracker", False)
        router = CapabilityRouter(reg)
        selected = []
        for i in range(4):
            d = router.route(
                Subtask(id=f"t{i}", description="", required_skills=["parsing"]),
                mode=RoutingMode.STATIC_ROUND_ROBIN,
                subtask_index=i,
            )
            selected.append(d.selected_agent_id)
            quiz = next(c for c in d.candidates if c.agent_id == "quiz_tracker")
            self.assertFalse(quiz.eligible)
            self.assertEqual(quiz.exclusion_reason, "unavailable")
        self.assertNotIn("quiz_tracker", selected)
        self.assertEqual(set(selected), {"note_extractor", "concept_tutor"})

    def test_static_fixed_fallback_when_mapped_unavailable(self) -> None:
        reg = AgentRegistry(build_default_profiles())
        reg.set_available("quiz_tracker", False)
        router = CapabilityRouter(reg)
        d = router.route(
            Subtask(id="t1", description="", required_skills=["quiz_generation"]),
            mode=RoutingMode.STATIC_FIXED,
        )
        self.assertNotEqual(d.selected_agent_id, "quiz_tracker")
        self.assertIn("static_fixed_fallback", d.reason)
        self.assertIn("unavailable", d.reason)
        quiz = next(c for c in d.candidates if c.agent_id == "quiz_tracker")
        self.assertFalse(quiz.eligible)

    def test_all_unavailable_raises_for_each_mode(self) -> None:
        reg = AgentRegistry(build_default_profiles())
        for a in reg.all():
            a.available = False
        router = CapabilityRouter(reg)
        st = Subtask(id="t1", description="", required_skills=["parsing"])
        for mode in RoutingMode:
            with self.assertRaises(ValueError):
                router.route(st, mode=mode, subtask_index=0)

    def test_score_breakdown_present(self) -> None:
        reg = AgentRegistry(build_default_profiles())
        router = CapabilityRouter(reg)
        d = router.route(
            Subtask(id="t1", description="", required_skills=["parsing", "summarization"])
        )
        self.assertGreaterEqual(len(d.candidates), 3)
        for c in d.candidates:
            self.assertIsNotNone(c.breakdown)
            self.assertTrue(hasattr(c.breakdown, "capability_match"))
            self.assertTrue(hasattr(c.breakdown, "cost_norm"))
            self.assertTrue(hasattr(c.breakdown, "load_norm"))
            self.assertTrue(hasattr(c.breakdown, "total"))


class TestLoadLifecycle(unittest.TestCase):
    def test_load_released_after_successful_mock_run(self) -> None:
        orch = StudyCoachOrchestrator(mock=True, note_filename="dynamic_programming.md")
        before = {a.agent_id: a.current_load for a in orch.registry.all()}
        orch.run("Summarize key DP facts from my notes")
        after = {a.agent_id: a.current_load for a in orch.registry.all()}
        for aid in before:
            self.assertAlmostEqual(before[aid], after[aid], places=5)

    def test_bump_and_release_symmetric(self) -> None:
        agent = _agent("a", skills={"parsing": 0.9}, load=0.20)
        delta = 0.18
        reserved = agent.reserve_load(delta)
        self.assertAlmostEqual(reserved, 0.18)
        self.assertAlmostEqual(agent.current_load, 0.38)
        agent.release_load(reserved)
        self.assertAlmostEqual(agent.current_load, 0.20)

    def test_near_capacity_reserves_only_remaining_room(self) -> None:
        agent = _agent("a", skills={"parsing": 0.9}, load=0.95)
        reserved = agent.reserve_load(0.18)
        self.assertAlmostEqual(reserved, 0.05)
        self.assertAlmostEqual(agent.current_load, 1.0)
        agent.release_load(reserved)
        self.assertAlmostEqual(agent.current_load, 0.95)

    def test_at_capacity_reserves_zero(self) -> None:
        agent = _agent("a", skills={"parsing": 0.9}, load=1.0)
        reserved = agent.reserve_load(0.18)
        self.assertEqual(reserved, 0.0)
        self.assertAlmostEqual(agent.current_load, 1.0)
        agent.release_load(reserved)
        self.assertAlmostEqual(agent.current_load, 1.0)

    def test_release_after_exception_restores_load(self) -> None:
        agent = _agent("a", skills={"parsing": 0.9}, load=0.95)
        before = agent.current_load
        reserved = agent.reserve_load(0.18)
        try:
            raise RuntimeError("simulated execution failure")
        except RuntimeError:
            pass
        finally:
            agent.release_load(reserved)
        self.assertAlmostEqual(agent.current_load, before)

    def test_sequential_tasks_do_not_accumulate_load(self) -> None:
        agent = _agent("a", skills={"parsing": 0.9}, load=0.10)
        for _ in range(5):
            reserved = agent.reserve_load(0.18)
            agent.release_load(reserved)
        self.assertAlmostEqual(agent.current_load, 0.10)


if __name__ == "__main__":
    unittest.main()
