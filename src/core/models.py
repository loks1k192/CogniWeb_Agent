"""Pydantic models for structured agent data."""

from typing import Optional, Any, Dict, List, Literal
from datetime import datetime
from pydantic import BaseModel, Field, field_validator, computed_field


# ===== Agent Actions =====

class AgentAction(BaseModel):
    """A single action the agent wants to take."""

    thought: str = Field(default="Thinking...", min_length=0)
    tool: Literal[
        "navigate",
        "click_element",
        "type_text",
        "select_option",
        "scroll_page",
        "take_screenshot",
        "wait",
        "go_back",
        "query_dom",
        "store_context",
        "done",
    ] = Field(default="wait")
    args: Dict[str, Any] = Field(default_factory=dict)

    @field_validator("tool")
    @classmethod
    def validate_tool(cls, v: str) -> str:
        valid_tools = [
            "navigate", "click_element", "type_text", "select_option",
            "scroll_page", "take_screenshot", "wait", "go_back",
            "query_dom", "store_context", "done",
        ]
        if v not in valid_tools:
            raise ValueError(f"Invalid tool '{v}'. Valid tools: {valid_tools}")
        return v

    @field_validator("args")
    @classmethod
    def validate_args(cls, v: Dict[str, Any], info) -> Dict[str, Any]:
        tool = info.data.get("tool")
        if tool == "click_element" and "element_id" not in v:
            raise ValueError("click_element requires 'element_id' in args")
        elif tool == "type_text" and ("element_id" not in v or "text" not in v):
            raise ValueError("type_text requires 'element_id' and 'text' in args")
        elif tool == "select_option" and ("element_id" not in v or "value" not in v):
            raise ValueError("select_option requires 'element_id' and 'value' in args")
        elif tool == "navigate" and "url" not in v:
            raise ValueError("navigate requires 'url' in args")
        elif tool == "scroll_page" and "direction" in v and v["direction"] not in ["up", "down"]:
            raise ValueError("scroll_page direction must be 'up' or 'down'")
        return v


class ActionResult(BaseModel):
    """Result of executing a single browser action."""

    success: bool
    message: str
    data: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    warning: Optional[str] = None
    execution_time_ms: Optional[int] = None


class TaskResult(BaseModel):
    """Final outcome of a complete task run."""

    success: bool
    summary: str
    steps_taken: int = Field(..., ge=0)
    total_duration_seconds: float = Field(..., ge=0.0)
    final_url: Optional[str] = None
    error: Optional[str] = None
    context_data: Dict[str, Any] = Field(default_factory=dict)


class PlanStep(BaseModel):
    """A single verifiable step in an execution plan."""

    step_number: int = Field(..., ge=1)
    description: str = Field(..., description="What the executor must accomplish")
    success_criteria: str = Field(..., description="Observable state that confirms completion")
    status: Literal["pending", "in_progress", "completed", "failed"] = "pending"
    result_summary: Optional[str] = None


class Plan(BaseModel):
    """Structured task decomposition produced by PlannerAgent."""

    task: str
    steps: List[PlanStep]
    created_at: datetime = Field(default_factory=datetime.now)

    @computed_field
    @property
    def total_steps(self) -> int:
        return len(self.steps)


class VerificationResult(BaseModel):
    """Step completion assessment produced by VerifierAgent."""

    step_number: int
    success: bool
    confidence: float = Field(..., ge=0.0, le=1.0)
    reasoning: str
    should_retry: bool
    retry_hint: Optional[str] = None




