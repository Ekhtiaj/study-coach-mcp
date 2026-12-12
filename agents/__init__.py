"""Agent registry, profiles, and resilient executors.

Submodules are imported lazily to keep ``core.schemas`` and ``agents.profiles``
usable without an eager circular import through the orchestrator.
"""

__all__ = [
    "AgentRegistry",
    "AgentExecutor",
    "build_default_profiles",
    "build_client",
]


def __getattr__(name: str):
    if name == "AgentRegistry":
        from agents.registry import AgentRegistry

        return AgentRegistry
    if name == "AgentExecutor":
        from agents.executor import AgentExecutor

        return AgentExecutor
    if name == "build_default_profiles":
        from agents.profiles import build_default_profiles

        return build_default_profiles
    if name == "build_client":
        from agents.profiles import build_client

        return build_client
    raise AttributeError(name)
