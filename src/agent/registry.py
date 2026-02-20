"""Sub-agent registry.

Provides a central lookup table so the orchestrator and tests can
retrieve any sub-agent by its role without being coupled to concrete
class names.
"""

from typing import Dict, Type, Optional
from .base import SubAgentBase, AgentRole


class SubAgentRegistry:
    """Maps ``AgentRole`` values to registered sub-agent instances.

    Usage::

        registry = SubAgentRegistry()
        registry.register(planner_instance)
        registry.register(executor_instance)

        planner = registry.get(AgentRole.PLANNER)

    The registry is intentionally simple: one instance per role.  If a
    role is registered twice, the second registration overwrites the first
    (last-writer-wins).
    """

    def __init__(self) -> None:
        self._agents: Dict[AgentRole, SubAgentBase] = {}

    def register(self, agent: SubAgentBase) -> None:
        """Add or replace the agent for its declared role."""
        self._agents[agent.role] = agent

    def get(self, role: AgentRole) -> SubAgentBase:
        """Return the agent for *role*.

        Raises:
            KeyError: If no agent has been registered for *role*.
        """
        if role not in self._agents:
            raise KeyError(
                f"No agent registered for role '{role}'. "
                f"Registered roles: {list(self._agents.keys())}"
            )
        return self._agents[role]

    def get_optional(self, role: AgentRole) -> Optional[SubAgentBase]:
        """Return the agent for *role*, or ``None`` if not registered."""
        return self._agents.get(role)

    def registered_roles(self) -> list:
        """Return the list of currently registered roles."""
        return list(self._agents.keys())

    def __len__(self) -> int:
        return len(self._agents)

    def __repr__(self) -> str:
        roles = [r.value for r in self._agents]
        return f"SubAgentRegistry(roles={roles})"
