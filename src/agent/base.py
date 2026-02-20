"""Abstract base class for all sub-agents in the pipeline.

All specialised agents (Planner, Executor, Verifier) implement this
interface so the registry and orchestrator can treat them uniformly.
"""

from abc import ABC, abstractmethod
from enum import Enum


class AgentRole(str, Enum):
    """Well-known roles in the Plan → Execute → Verify pipeline."""

    PLANNER = "planner"
    EXECUTOR = "executor"
    VERIFIER = "verifier"


class SubAgentBase(ABC):
    """Minimal contract that every sub-agent must satisfy.

    Design goals:
    - Role-based identity: each agent declares what it does.
    - No shared state: agents are pure functions from inputs to outputs.
    - Dependency-injected: every agent receives its deps via ``__init__``.
    """

    @property
    @abstractmethod
    def role(self) -> AgentRole:
        """Return the agent's canonical role in the pipeline."""
