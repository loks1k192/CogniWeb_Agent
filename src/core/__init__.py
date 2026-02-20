"""Core domain models and exceptions."""

from .exceptions import (
    AgentBaseException,
    ConfigurationError,
    NetworkError,
    BrowserError,
    SelectorError,
    LoopDetectedError,
    LLMError,
    ActionError,
    ValidationError,
    CaptchaDetectedError,
    AgentCriticalError,
    TimeoutError,
)
from .models import (
    AgentAction,
    ActionResult,
    TaskResult,
    PlanStep,
    Plan,
    VerificationResult,
)

__all__ = [
    # Exceptions
    "AgentBaseException",
    "ConfigurationError",
    "NetworkError",
    "BrowserError",
    "SelectorError",
    "LoopDetectedError",
    "LLMError",
    "ActionError",
    "ValidationError",
    "CaptchaDetectedError",
    "AgentCriticalError",
    "TimeoutError",
    # Models
    "AgentAction",
    "ActionResult",
    "TaskResult",
    "PlanStep",
    "Plan",
    "VerificationResult",
]
