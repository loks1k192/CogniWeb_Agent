import logging

from ..config import Settings
from ..core.models import ActionResult, PlanStep, VerificationResult
from ..core.exceptions import LLMError
from ..infrastructure import LLMService
from .base import SubAgentBase, AgentRole

logger = logging.getLogger(__name__)

# Errors where calling the LLM adds no value.
_SKIP_VERIFICATION_ERRORS = frozenset({"LoopDetected", "UserCancelled", "MaxActionsExceeded"})


class VerifierAgent(SubAgentBase):
    """Assesses whether a plan step's success criteria have been satisfied.

    Uses a dedicated LLM call with function calling so the verdict is always
    structured. Has a fast-path that skips the LLM when the executor
    reported a terminal error — avoiding a wasted rate-limited API call.
    """

    @property
    def role(self) -> AgentRole:
        return AgentRole.VERIFIER

    def __init__(self, settings: Settings, llm: LLMService) -> None:
        self.settings = settings
        self.llm = llm

    async def verify_step(
        self,
        step: PlanStep,
        observation: str,
        executor_result: ActionResult,
    ) -> VerificationResult:
        """Return a VerificationResult for the given step.

        Fast-path: if the executor hit a terminal error, returns failure
        without making an LLM call.
        """
        if executor_result.error in _SKIP_VERIFICATION_ERRORS:
            logger.info(
                "Step %d verification skipped (terminal error: %s)",
                step.step_number,
                executor_result.error,
            )
            return VerificationResult(
                step_number=step.step_number,
                success=False,
                confidence=1.0,
                reasoning=f"Executor ended with terminal error: {executor_result.error}",
                should_retry=False,
            )

        try:
            result = await self.llm.verify_step(
                step_number=step.step_number,
                description=step.description,
                success_criteria=step.success_criteria,
                observation=observation,
                executor_message=executor_result.message,
            )
            logger.info(
                "Step %d verification: success=%s confidence=%.2f",
                step.step_number,
                result.success,
                result.confidence,
            )
            return result
        except LLMError as e:
            logger.warning("Verification LLM call failed: %s — treating as uncertain failure.", e)
            return VerificationResult(
                step_number=step.step_number,
                success=False,
                confidence=0.0,
                reasoning=f"Verification failed: {e}",
                should_retry=True,
                retry_hint="Could not verify step completion. Retry the step.",
            )
