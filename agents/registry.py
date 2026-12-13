"""Dynamic agent registration, metadata CRUD, and load/capacity tracking."""

from __future__ import annotations

from copy import deepcopy

from core.schemas import AgentProfile


class AgentRegistry:
    """In-memory registry keyed by ``agent_id`` with metadata CRUD helpers."""

    def __init__(self, profiles: list[AgentProfile] | None = None) -> None:
        self._agents: dict[str, AgentProfile] = {}
        for p in profiles or []:
            self.register(p)

    def register(self, profile: AgentProfile) -> None:
        self._agents[profile.agent_id] = profile

    def unregister(self, agent_id: str) -> None:
        self._agents.pop(agent_id, None)

    def get(self, agent_id: str) -> AgentProfile:
        if agent_id not in self._agents:
            raise KeyError(f"Unknown agent: {agent_id}")
        return self._agents[agent_id]

    def update_metadata(self, agent_id: str, **fields: object) -> AgentProfile:
        agent = self.get(agent_id)
        data = agent.model_dump()
        data.update(fields)
        updated = AgentProfile.model_validate(data)
        self._agents[agent_id] = updated
        return updated

    def set_load(self, agent_id: str, load: float) -> None:
        agent = self.get(agent_id)
        agent.current_load = max(0.0, min(agent.max_capacity, load))

    def all(self) -> list[AgentProfile]:
        return list(self._agents.values())

    def available(self) -> list[AgentProfile]:
        """Agents currently marked available for routing."""
        return [a for a in self.all() if a.available]

    def set_available(self, agent_id: str, available: bool = True) -> None:
        agent = self.get(agent_id)
        agent.available = available

    def ids(self) -> list[str]:
        return list(self._agents.keys())

    def snapshot(self) -> list[AgentProfile]:
        return [deepcopy(a) for a in self.all()]
