import json
import logging
import re
from typing import List, Dict, Any, Optional
import httpx
from openai import AsyncOpenAI
from tenacity import (
    AsyncRetrying,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type
)

from ..config import Settings
from ..core.exceptions import LLMError, NetworkError
from ..core.models import AgentAction, Plan, PlanStep, VerificationResult

logger = logging.getLogger(__name__)


# Tool definitions for OpenAI function calling.
# Each entry maps directly to an AgentAction.tool value.
AGENT_TOOLS: List[Dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "navigate",
            "description": "Navigate the browser to a URL.",
            "parameters": {
                "type": "object",
                "properties": {
                    "thought": {"type": "string", "description": "Reasoning for this action"},
                    "url": {"type": "string", "description": "Full URL to navigate to"},
                },
                "required": ["thought", "url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "click_element",
            "description": "Click an interactive element by its ID from the current observation.",
            "parameters": {
                "type": "object",
                "properties": {
                    "thought": {"type": "string"},
                    "element_id": {"type": "integer", "description": "Element ID from the current observation"},
                },
                "required": ["thought", "element_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "type_text",
            "description": "Type text into an input field.",
            "parameters": {
                "type": "object",
                "properties": {
                    "thought": {"type": "string"},
                    "element_id": {"type": "integer"},
                    "text": {"type": "string"},
                    "press_enter": {"type": "boolean", "default": False},
                },
                "required": ["thought", "element_id", "text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "select_option",
            "description": "Select an option from a dropdown element.",
            "parameters": {
                "type": "object",
                "properties": {
                    "thought": {"type": "string"},
                    "element_id": {"type": "integer"},
                    "value": {"type": "string", "description": "Option value to select"},
                },
                "required": ["thought", "element_id", "value"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "scroll_page",
            "description": "Scroll the page to reveal more content.",
            "parameters": {
                "type": "object",
                "properties": {
                    "thought": {"type": "string"},
                    "direction": {"type": "string", "enum": ["up", "down"]},
                },
                "required": ["thought", "direction"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "take_screenshot",
            "description": "Capture a screenshot of the current page state.",
            "parameters": {
                "type": "object",
                "properties": {
                    "thought": {"type": "string"},
                },
                "required": ["thought"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "wait",
            "description": "Wait for the page to update or an operation to complete.",
            "parameters": {
                "type": "object",
                "properties": {
                    "thought": {"type": "string"},
                    "seconds": {"type": "number", "description": "Seconds to wait"},
                },
                "required": ["thought", "seconds"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "go_back",
            "description": "Navigate to the previous page in browser history.",
            "parameters": {
                "type": "object",
                "properties": {
                    "thought": {"type": "string"},
                },
                "required": ["thought"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_dom",
            "description": "Search the current page observation for specific text or elements.",
            "parameters": {
                "type": "object",
                "properties": {
                    "thought": {"type": "string"},
                    "query": {"type": "string", "description": "Text or keyword to search for"},
                },
                "required": ["thought", "query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "store_context",
            "description": "Persist a data value found on the page for use in later steps.",
            "parameters": {
                "type": "object",
                "properties": {
                    "thought": {"type": "string"},
                    "key": {"type": "string", "description": "Data key name"},
                    "value": {"type": "string", "description": "Data value to store"},
                },
                "required": ["thought", "key", "value"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "done",
            "description": "Signal that the current step or task is complete.",
            "parameters": {
                "type": "object",
                "properties": {
                    "thought": {"type": "string"},
                    "summary": {"type": "string", "description": "Summary of what was accomplished"},
                },
                "required": ["thought", "summary"],
            },
        },
    },
]

VERIFY_TOOL: List[Dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "report_verification",
            "description": "Report whether a step's success criteria have been met.",
            "parameters": {
                "type": "object",
                "properties": {
                    "success": {"type": "boolean"},
                    "confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
                    "reasoning": {"type": "string"},
                    "should_retry": {"type": "boolean"},
                    "retry_hint": {"type": "string"},
                },
                "required": ["success", "confidence", "reasoning", "should_retry"],
            },
        },
    }
]

PLAN_TOOL: List[Dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "create_plan",
            "description": "Return the structured execution plan for a browser automation task.",
            "parameters": {
                "type": "object",
                "properties": {
                    "steps": {
                        "type": "array",
                        "description": "Sequential steps to complete the task",
                        "items": {
                            "type": "object",
                            "properties": {
                                "description": {
                                    "type": "string",
                                    "description": "Imperative sentence describing what to do"
                                },
                                "success_criteria": {
                                    "type": "string",
                                    "description": "Observable page state that confirms completion"
                                },
                            },
                            "required": ["description", "success_criteria"],
                        },
                        "minItems": 1,
                        "maxItems": 8,
                    }
                },
                "required": ["steps"],
            },
        },
    }
]


class LLMService:

    def __init__(self, settings: Settings):
        self.settings = settings
        self._http_client: Optional[httpx.AsyncClient] = None

        if settings.proxy_url:
            self._http_client = httpx.AsyncClient(
                proxy=settings.proxy_url,
                timeout=httpx.Timeout(settings.http_timeout)
            )

        self.client = AsyncOpenAI(
            api_key=settings.api_key,
            base_url=settings.api_base_url,
            http_client=self._http_client
        )

        self._connection_verified = False

    async def close(self) -> None:
        if self._http_client:
            await self._http_client.aclose()

    async def __aenter__(self) -> "LLMService":
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()
        return False

    async def generate_action(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.1
    ) -> AgentAction:
        """Request the next browser action from the LLM.

        Uses OpenAI function calling (tool_choice="required") when enabled,
        falling back to JSON text parsing for models without tool support.
        Retries on network/timeout errors using settings-driven backoff.
        """
        async for attempt in AsyncRetrying(
            stop=stop_after_attempt(self.settings.max_retry_attempts),
            wait=wait_exponential(multiplier=1, min=self.settings.retry_wait_min, max=self.settings.retry_wait_max),
            retry=retry_if_exception_type((NetworkError, httpx.TimeoutException)),
            reraise=True,
        ):
            with attempt:
                if self.settings.use_function_calling:
                    return await self._generate_action_tool_call(messages, temperature)
                return await self._generate_action_json(messages, temperature)

    async def _generate_action_tool_call(
        self,
        messages: List[Dict[str, str]],
        temperature: float
    ) -> AgentAction:
        try:
            response = await self.client.chat.completions.create(
                model=self.settings.model_name,
                messages=messages,
                temperature=temperature,
                max_tokens=self.settings.max_tokens,
                tools=AGENT_TOOLS,
                tool_choice="required",
            )
        except httpx.TimeoutException as e:
            raise NetworkError(f"Timeout connecting to LLM: {e}") from e
        except Exception as e:
            raise LLMError(f"LLM request failed: {e}", model_name=self.settings.model_name) from e

        self._connection_verified = True

        tool_calls = getattr(response.choices[0].message, "tool_calls", None)
        if not tool_calls:
            raise LLMError(
                "Model returned no tool calls despite tool_choice='required'",
                model_name=self.settings.model_name
            )

        call = tool_calls[0]
        tool_name = call.function.name
        try:
            args_dict: Dict[str, Any] = json.loads(call.function.arguments)
        except json.JSONDecodeError as e:
            raise LLMError(f"Invalid JSON in tool arguments: {e}", model_name=self.settings.model_name) from e

        thought = args_dict.pop("thought", "")
        return AgentAction(thought=thought, tool=tool_name, args=args_dict)

    async def _generate_action_json(
        self,
        messages: List[Dict[str, str]],
        temperature: float
    ) -> AgentAction:
        """Fallback: parse AgentAction from raw JSON text response."""
        try:
            response = await self.client.chat.completions.create(
                model=self.settings.model_name,
                messages=messages,
                temperature=temperature,
                max_tokens=self.settings.max_tokens,
            )
        except httpx.TimeoutException as e:
            raise NetworkError(f"Timeout connecting to LLM: {e}") from e
        except Exception as e:
            raise LLMError(f"LLM request failed: {e}", model_name=self.settings.model_name) from e

        self._connection_verified = True

        choices = getattr(response, "choices", [])
        content = choices[0].message.content if choices else None

        if not content or not content.strip():
            raise LLMError(
                f"Empty response from model {self.settings.model_name}",
                model_name=self.settings.model_name
            )

        json_str = self._extract_json_from_response(content)
        if not json_str:
            raise LLMError(
                f"No valid JSON found in LLM response. Content: {content[:200]}",
                model_name=self.settings.model_name
            )

        try:
            action_dict = json.loads(json_str)
        except json.JSONDecodeError as e:
            raise LLMError(f"JSON decode error: {e}", model_name=self.settings.model_name) from e

        return AgentAction.model_validate(action_dict)

    async def generate_plan(
        self,
        task: str,
        starting_url: Optional[str] = None,
    ) -> Plan:
        """Break a task into verifiable steps using a single LLM call.

        Primary path: function calling with PLAN_TOOL (structured output).
        Fallback: JSON text extraction for models without tool support.
        """
        url_hint = f"\nStarting URL: {starting_url}" if starting_url else ""
        system = (
            "You are a task planning agent for a web browser automation system. "
            "Given a task, break it into 2-8 sequential, independently verifiable steps. "
            "Each step must be completable by a browser agent that can navigate, click, type, scroll, and read pages. "
            "Do NOT reference specific websites, CSS selectors, or DOM classes."
        )
        user = f"Task: {task}{url_hint}"

        try:
            response = await self.client.chat.completions.create(
                model=self.settings.model_name,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                temperature=self.settings.planner_temperature,
                max_tokens=self.settings.max_tokens,
                tools=PLAN_TOOL,
                tool_choice={"type": "function", "function": {"name": "create_plan"}},
            )
        except httpx.TimeoutException as e:
            raise NetworkError(f"Timeout during planning: {e}") from e
        except Exception as e:
            raise LLMError(f"Planning request failed: {e}", model_name=self.settings.model_name) from e

        choices = getattr(response, "choices", [])
        if not choices:
            logger.error("Planning response has no choices. Full response: %s", response)
            raise LLMError("No choices in planning response", model_name=self.settings.model_name)

        # Primary path: parse structured tool call
        tool_calls = getattr(choices[0].message, "tool_calls", None)
        if tool_calls:
            try:
                data = json.loads(tool_calls[0].function.arguments)
            except json.JSONDecodeError as e:
                raise LLMError(f"Plan tool call JSON decode error: {e}", model_name=self.settings.model_name) from e
            raw_steps = data.get("steps", [])
            return Plan(
                task=task,
                steps=[
                    PlanStep(
                        step_number=i + 1,
                        description=s["description"],
                        success_criteria=s["success_criteria"],
                    )
                    for i, s in enumerate(raw_steps)
                ],
            )

        # Fallback path: text content parsing for models without tool support
        choice = choices[0]
        finish_reason = getattr(choice, "finish_reason", "unknown")
        message = getattr(choice, "message", None)
        content = getattr(message, "content", None) if message else None

        # Some reasoning-style models put output in a separate field instead of content
        if not content:
            content = (
                getattr(message, "reasoning", None)
                or getattr(message, "reasoning_content", None)
            ) if message else None
            if content:
                logger.warning("Used reasoning field for planning (finish_reason=%s)", finish_reason)

        if not content:
            logger.error(
                "Empty planning response from %s. finish_reason=%s, usage=%s, full_response=%s",
                self.settings.model_name, finish_reason,
                getattr(response, "usage", None), response
            )
            raise LLMError(
                f"Empty response during planning (finish_reason={finish_reason}). "
                "The model may be rate-limited or unavailable. "
                "Try a different MODEL_NAME in .env (e.g. meta-llama/llama-3.2-3b-instruct:free).",
                model_name=self.settings.model_name
            )

        json_str = self._extract_json_from_response(content)
        if not json_str:
            raise LLMError(f"No JSON in planning response: {content[:200]}", model_name=self.settings.model_name)

        try:
            data = json.loads(json_str)
        except json.JSONDecodeError as e:
            raise LLMError(f"Plan JSON decode error: {e}", model_name=self.settings.model_name) from e

        raw_steps = data.get("steps", data) if isinstance(data, dict) else data
        return Plan(
            task=task,
            steps=[
                PlanStep(
                    step_number=i + 1,
                    description=s["description"],
                    success_criteria=s["success_criteria"],
                )
                for i, s in enumerate(raw_steps)
            ],
        )

    async def verify_step(
        self,
        step_number: int,
        description: str,
        success_criteria: str,
        observation: str,
        executor_message: str,
        temperature: float = 0.1
    ) -> VerificationResult:
        """Assess whether a step's success criteria have been met."""
        system = (
            "You are a verification agent. Assess whether a browser automation step has been completed. "
            "Be conservative: only report success when the page state clearly matches the success criteria."
        )
        user = (
            f"Step: {description}\n"
            f"Success criteria: {success_criteria}\n\n"
            f"Current page observation:\n{observation}\n\n"
            f"Executor result: {executor_message}"
        )

        try:
            response = await self.client.chat.completions.create(
                model=self.settings.model_name,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                temperature=temperature,
                max_tokens=self.settings.verify_max_tokens,
                tools=VERIFY_TOOL,
                tool_choice="required",
            )
        except httpx.TimeoutException as e:
            raise NetworkError(f"Timeout during verification: {e}") from e
        except Exception as e:
            raise LLMError(f"Verification request failed: {e}", model_name=self.settings.model_name) from e

        tool_calls = getattr(response.choices[0].message, "tool_calls", None)
        if not tool_calls:
            # Graceful degradation: treat as uncertain failure
            logger.warning("Verifier returned no tool calls; defaulting to should_retry=False")
            return VerificationResult(
                step_number=step_number,
                success=False,
                confidence=0.0,
                reasoning="Verification call returned no structured output.",
                should_retry=False,
            )

        try:
            vdata = json.loads(tool_calls[0].function.arguments)
        except json.JSONDecodeError:
            return VerificationResult(
                step_number=step_number,
                success=False,
                confidence=0.0,
                reasoning="Could not parse verification response.",
                should_retry=False,
            )

        return VerificationResult(
            step_number=step_number,
            success=vdata.get("success", False),
            confidence=float(vdata.get("confidence", 0.0)),
            reasoning=vdata.get("reasoning", ""),
            should_retry=vdata.get("should_retry", False),
            retry_hint=vdata.get("retry_hint"),
        )

    def _extract_json_from_response(self, content: str) -> str:
        """Extract JSON from raw LLM text. Used as fallback when function calling is off."""
        if not content:
            return ""

        code_block_match = re.search(r"```(?:json)?\s*(\{.*?\}|\[.*?\])\s*```", content, re.DOTALL)
        if code_block_match:
            candidate = code_block_match.group(1).strip()
            try:
                json.loads(candidate)
                return candidate
            except json.JSONDecodeError:
                pass

        # Find outermost braces or brackets
        for open_ch, close_ch in (("{", "}"), ("[", "]")):
            first = content.find(open_ch)
            last = content.rfind(close_ch)
            if first != -1 and last != -1 and last > first:
                candidate = content[first:last + 1]
                candidate = re.sub(r",\s*([}\]])", r"\1", candidate)
                candidate = candidate.replace("\u2018", "'").replace("\u2019", "'")
                candidate = candidate.replace("\u201c", '"').replace("\u201d", '"')
                try:
                    json.loads(candidate)
                    return candidate
                except json.JSONDecodeError:
                    try:
                        cleaned = re.sub(r"\n", " ", candidate)
                        json.loads(cleaned)
                        return cleaned
                    except json.JSONDecodeError:
                        pass

        return ""
