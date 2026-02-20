import logging
from datetime import datetime
from typing import Optional, Dict, Any

from ..config import Settings
from ..core.models import TaskResult
from ..infrastructure import BrowserService, LLMService
from ..security import SecurityGateway
from ..utils import DOMProcessor, AuditLogger
from .base import AgentRole
from .registry import SubAgentRegistry
from .planner import PlannerAgent
from .executor import ExecutorAgent
from .verifier import VerifierAgent

logger = logging.getLogger(__name__)


class AgentOrchestrator:
    """Coordinates the three-phase execution pipeline: Plan → Execute → Verify.

    This class is intentionally thin. All decision-making logic lives in the
    specialised sub-agents stored in ``self.registry``.

    Sub-agent registry
    ------------------
    The orchestrator builds a ``SubAgentRegistry`` at construction time and
    retrieves agents by role.  This makes the pipeline composition explicit and
    allows tests to substitute any agent without touching the orchestrator.

    Registry roles:
      AgentRole.PLANNER  → PlannerAgent
      AgentRole.EXECUTOR → ExecutorAgent
      AgentRole.VERIFIER → VerifierAgent
    """

    def __init__(
        self,
        settings: Settings,
        browser: BrowserService,
        llm: LLMService,
    ) -> None:
        self.settings = settings
        self.browser = browser

        security = SecurityGateway(settings)
        dom_processor = DOMProcessor(settings)

        # Build and populate the sub-agent registry.
        self.registry = SubAgentRegistry()
        self.registry.register(PlannerAgent(settings, llm))
        self.registry.register(ExecutorAgent(settings, browser, llm, security, dom_processor))
        self.registry.register(VerifierAgent(settings, llm))

        # Convenience references (avoids repeated registry.get() calls).
        self.planner: PlannerAgent = self.registry.get(AgentRole.PLANNER)  # type: ignore[assignment]
        self.executor: ExecutorAgent = self.registry.get(AgentRole.EXECUTOR)  # type: ignore[assignment]
        self.verifier: VerifierAgent = self.registry.get(AgentRole.VERIFIER)  # type: ignore[assignment]

        self.context_data: Dict[str, Any] = {}
        self.audit = AuditLogger()
        logger.info("AgentOrchestrator ready — registry: %s", self.registry)

    async def run(self, task: str, starting_url: Optional[str] = None) -> TaskResult:
        """Execute a task end-to-end and return a structured result.

        Phases:
          1. Plan  — PlannerAgent decomposes the task into steps.
          2. Execute — ExecutorAgent runs each step's ReAct loop.
          3. Verify — VerifierAgent confirms the step's success criteria.
             One retry is attempted when the verifier says should_retry=True.
        """
        start = datetime.now()

        if starting_url:
            logger.info("Navigating to starting URL: %s", starting_url)
            await self.browser.navigate(starting_url)

        # Phase 1: Plan
        plan = await self.planner.create_plan(task, starting_url)
        self.audit.log_plan(task, plan.steps)
        print(f"\n[Plan] {plan.total_steps} step(s) for: {task[:60]}")
        for step in plan.steps:
            print(f"  {step.step_number}. {step.description}")

        action_budget = max(5, self.settings.max_steps // plan.total_steps)
        total_actions = 0

        # Phases 2 + 3: Execute and verify each step
        for step in plan.steps:
            step.status = "in_progress"
            print(f"\n[Step {step.step_number}/{plan.total_steps}] {step.description}")

            result = await self.executor.execute_step(
                step=step,
                context_data=self.context_data,
                max_actions=action_budget,
            )
            total_actions += (result.data or {}).get("actions_taken", 0)

            observation = self.executor.get_last_observation()
            verification = await self.verifier.verify_step(step, observation, result)

            if verification.success:
                step.status = "completed"
                print(f"  [DONE] Step {step.step_number} verified (confidence {verification.confidence:.0%})")
            elif verification.should_retry and verification.retry_hint:
                print(f"  [RETRY] {verification.retry_hint}")
                step.status = "in_progress"
                retry_result = await self.executor.execute_step(
                    step=step,
                    context_data=self.context_data,
                    max_actions=self.settings.executor_retry_budget,
                    hint=verification.retry_hint,
                )
                total_actions += (retry_result.data or {}).get("actions_taken", 0)
                obs2 = self.executor.get_last_observation()
                v2 = await self.verifier.verify_step(step, obs2, retry_result)
                step.status = "completed" if v2.success else "failed"
                print(f"  [{'DONE' if v2.success else 'FAIL'}] Step {step.step_number} after retry")
            else:
                step.status = "failed"
                print(f"  [FAIL] Step {step.step_number}: {verification.reasoning}")

            self.audit.log_step_result(
                step_number=step.step_number,
                status=step.status,
                verification_success=verification.success,
            )

        elapsed = (datetime.now() - start).total_seconds()
        completed = sum(1 for s in plan.steps if s.status == "completed")
        success = completed == plan.total_steps

        summary = (
            f"Completed {completed}/{plan.total_steps} step(s) in {elapsed:.1f}s."
            if not success
            else f"All {plan.total_steps} step(s) completed in {elapsed:.1f}s."
        )

        self.audit.log_task_result(
            success=success,
            summary=summary,
            total_actions=total_actions,
            duration_s=elapsed,
        )

        return TaskResult(
            success=success,
            summary=summary,
            steps_taken=total_actions,
            total_duration_seconds=elapsed,
            final_url=await self.browser.get_current_url(),
            context_data=self.context_data.copy(),
            error=None if success else "StepFailed",
        )
