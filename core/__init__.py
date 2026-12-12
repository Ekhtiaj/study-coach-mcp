"""Core orchestration, routing, and shared-state modules.

Exports are lazily resolved so that importing ``core.schemas`` (used widely)
does not eagerly import the orchestrator and create an import cycle.
"""

__all__ = [
    "StudyCoachOrchestrator",
    "Subtask",
    "DecompositionPlan",
    "RoutingDecision",
    "SharedStudyState",
]


def __getattr__(name: str):
    if name == "StudyCoachOrchestrator":
        from core.orchestrator import StudyCoachOrchestrator

        return StudyCoachOrchestrator
    if name == "Subtask":
        from core.schemas import Subtask

        return Subtask
    if name == "DecompositionPlan":
        from core.schemas import DecompositionPlan

        return DecompositionPlan
    if name == "RoutingDecision":
        from core.schemas import RoutingDecision

        return RoutingDecision
    if name == "SharedStudyState":
        from core.schemas import SharedStudyState

        return SharedStudyState
    raise AttributeError(name)
