import logging
from typing import Optional

from ..config import Settings
from ..core.models import Plan
from ..core.exceptions import LLMError
from ..infrastructure import LLMService
from .base import SubAgentBase, AgentRole

logger = logging.getLogger(__name__)


class PlannerAgent(SubAgentBase):
    """Decomposes a high-level task into ordered, verifiable steps.

    Makes a single LLM call at the start of a task run. Does not interact
    with the browser — its only dependency is the LLM service.
    """

    @property
    def role(self) -> AgentRole:
        return AgentRole.PLANNER

    def __init__(self, settings: Settings, llm: LLMService) -> None:
        self.settings = settings
        self.llm = llm

    async def create_plan(self, task: str, starting_url: Optional[str] = None) -> Plan:
        """Return a structured execution plan for the given task.

        Raises:
            LLMError: If the LLM call fails or the response cannot be parsed.
        """
        logger.info("Planning task: %s", task[:80])
        plan = await self.llm.generate_plan(task, starting_url)
        logger.info("Plan created: %d step(s)", plan.total_steps)
        for step in plan.steps:
            logger.info("  Step %d: %s", step.step_number, step.description)
        return plan
