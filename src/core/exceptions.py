"""
Custom exception hierarchy for the browser agent.

Provides granular error types for different failure modes,
with structured context for debugging and clean separation
between retryable and fatal errors.
"""

from typing import Optional, Dict, Any
from pathlib import Path


class AgentBaseException(Exception):
    """Base exception for all agent errors."""
    
    def __init__(
        self,
        message: str,
        error_code: Optional[str] = None,
        context: Optional[Dict[str, Any]] = None
    ):
        super().__init__(message)
        self.message = message
        self.error_code = error_code or self.__class__.__name__
        self.context = context or {}
    
    def __str__(self) -> str:
        """String representation with error code."""
        if self.context:
            return f"[{self.error_code}] {self.message} | Context: {self.context}"
        return f"[{self.error_code}] {self.message}"


class ConfigurationError(AgentBaseException):
    """
    Raised when configuration is invalid or missing.
    
    Examples:
    - Missing required environment variables
    - Invalid configuration values
    - Conflicting settings
    
    This is a FATAL error - the application should not start.
    """
    pass


class NetworkError(AgentBaseException):
    """Network-related errors (HTTP, proxy, timeouts). Retryable with exponential backoff."""
    
    def __init__(
        self,
        message: str,
        url: Optional[str] = None,
        status_code: Optional[int] = None,
        **kwargs
    ):
        context = kwargs.get("context", {})
        context.update({
            "url": url,
            "status_code": status_code
        })
        super().__init__(message, context=context, **kwargs)


class BrowserError(AgentBaseException):
    """
    Browser/Playwright-related errors.
    
    Examples:
    - Browser crash
    - Page navigation failure
    - Context creation failure
    - Browser not installed
    
    Recovery strategy: Create new browser instance
    """
    pass


class SelectorError(AgentBaseException):
    """Element selector not found or ambiguous."""
    
    def __init__(
        self,
        message: str,
        selector: Optional[str] = None,
        **kwargs
    ):
        context = kwargs.get("context", {})
        context.update({"selector": selector})
        super().__init__(message, context=context, **kwargs)


class LoopDetectedError(AgentBaseException):
    """Agent is stuck in an infinite loop; requires verifier-triggered retry or user intervention."""
    
    def __init__(
        self,
        message: str,
        loop_count: int = 0,
        repeated_actions: Optional[list] = None,
        **kwargs
    ):
        context = kwargs.get("context", {})
        context.update({
            "loop_count": loop_count,
            "repeated_actions": repeated_actions or []
        })
        super().__init__(message, context=context, **kwargs)


class LLMError(AgentBaseException):
    """
    LLM API or parsing errors.
    
    Examples:
    - API rate limit exceeded
    - Invalid JSON in response
    - Model refused to respond
    - Token limit exceeded
    
    Recovery strategy: Retry with exponential backoff, fallback to simpler prompt
    """
    
    def __init__(
        self,
        message: str,
        model_name: Optional[str] = None,
        prompt_tokens: Optional[int] = None,
        **kwargs
    ):
        context = kwargs.get("context", {})
        context.update({
            "model_name": model_name,
            "prompt_tokens": prompt_tokens
        })
        super().__init__(message, context=context, **kwargs)


class ActionError(AgentBaseException):
    """
    Error executing browser action (click, type, etc.).
    
    Examples:
    - Element not interactable
    - Element detached from DOM
    - Action timeout
    - Invalid action parameters
    
    Recovery strategy: Wait for element, retry, or try alternative action
    """
    pass


class ValidationError(AgentBaseException):
    """
    Data validation error (Pydantic models, action schemas).
    
    Examples:
    - LLM returned invalid action structure
    - Missing required fields in action
    - Type mismatch in action parameters
    
    This is usually FATAL - indicates LLM is not following instructions
    """
    pass


class CaptchaDetectedError(AgentBaseException):
    """Captcha detected on page; pauses execution for manual user intervention."""
    
    def __init__(
        self,
        message: str,
        page_url: Optional[str] = None,
        **kwargs
    ):
        context = kwargs.get("context", {})
        context.update({"page_url": page_url})
        super().__init__(message, context=context, **kwargs)


class AgentCriticalError(AgentBaseException):
    """Unrecoverable error that captures diagnostics (screenshot + HTML dump) and initiates shutdown."""
    
    def __init__(
        self,
        message: str,
        screenshot_path: Optional[Path] = None,
        html_dump_path: Optional[Path] = None,
        **kwargs
    ):
        context = kwargs.get("context", {})
        context.update({
            "screenshot_path": str(screenshot_path) if screenshot_path else None,
            "html_dump_path": str(html_dump_path) if html_dump_path else None
        })
        super().__init__(message, context=context, **kwargs)


class TimeoutError(AgentBaseException):
    """
    Operation exceeded timeout.
    
    Examples:
    - Page load timeout
    - Element wait timeout
    - Action execution timeout
    
    Recovery strategy: Retry with longer timeout, or skip action
    """
    
    def __init__(
        self,
        message: str,
        timeout_seconds: Optional[float] = None,
        **kwargs
    ):
        context = kwargs.get("context", {})
        context.update({"timeout_seconds": timeout_seconds})
        super().__init__(message, context=context, **kwargs)
