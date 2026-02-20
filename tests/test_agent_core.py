"""Unit tests for core agent logic.

Tests cover:
- Pydantic validation (models.py)
- ExecutorAgent logic (executor.py)
- LLM JSON parsing and function calling (llm.py)
- Smart loop detection (executor.py)
- New Pydantic models (Plan, PlanStep, VerificationResult)

All tests use mocks — no real API calls or browser launches.
"""

import json
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from pydantic import ValidationError

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

from src.core.models import AgentAction, ActionResult, PlanStep, Plan, VerificationResult
from src.core.exceptions import LoopDetectedError
from src.config.settings import Settings
from src.agent.executor import ExecutorAgent
from src.infrastructure.llm import LLMService, AGENT_TOOLS


# ============================================================================
# FIXTURES
# ============================================================================

@pytest.fixture
def mock_settings():
    return Settings(
        api_key="sk-test-key-not-real",
        api_base_url="https://api.test.com/v1",
        model_name="test-model",
        max_steps=50,
        temperature=0.1,
        loop_detection_window=3,
        max_identical_states=5,   # Default; 5-consecutive-failure check uses this
        rate_limit_seconds=0.0,   # No rate limiting in tests
        dom_element_limit=50,
        max_wait_seconds=30.0,
        security_confirmation_enabled=False,   # No prompts in tests
        use_function_calling=True,
    )


@pytest.fixture
def mock_browser():
    browser = AsyncMock()
    browser.element_map = {}
    browser.navigate = AsyncMock(return_value=ActionResult(success=True, message="Navigated"))
    browser.click_element_safe = AsyncMock(return_value=ActionResult(success=True, message="Clicked"))
    browser.get_current_url = AsyncMock(return_value="https://example.com")
    browser.get_page_title = AsyncMock(return_value="Test Page")
    browser.detect_captcha = AsyncMock(return_value=False)
    browser.page = AsyncMock()
    return browser


@pytest.fixture
def mock_llm():
    llm = AsyncMock()
    llm.generate_action = AsyncMock(return_value=AgentAction(
        thought="Test thought",
        tool="navigate",
        args={"url": "https://example.com"}
    ))
    return llm


@pytest.fixture
def mock_security():
    security = AsyncMock()
    security.check_action = AsyncMock(return_value=True)
    return security


@pytest.fixture
def mock_dom_processor():
    dom = AsyncMock()
    dom.get_interactive_elements = AsyncMock(return_value=[])
    return dom


@pytest.fixture
def executor(mock_settings, mock_browser, mock_llm, mock_security, mock_dom_processor):
    return ExecutorAgent(
        settings=mock_settings,
        browser=mock_browser,
        llm=mock_llm,
        security=mock_security,
        dom_processor=mock_dom_processor,
    )


# ============================================================================
# TEST: Pydantic Validation (models.py)
# ============================================================================

class TestAgentActionValidation:

    def test_valid_action(self):
        action = AgentAction(
            thought="Navigate to example",
            tool="navigate",
            args={"url": "https://example.com"}
        )
        assert action.tool == "navigate"
        assert action.args["url"] == "https://example.com"

    def test_invalid_tool_name(self):
        with pytest.raises(ValidationError) as exc_info:
            AgentAction(thought="Bad tool", tool="invalid_tool_name", args={})
        assert "navigate" in str(exc_info.value)

    def test_navigate_requires_url(self):
        with pytest.raises(ValidationError) as exc_info:
            AgentAction(thought="No URL", tool="navigate", args={})
        assert "requires 'url'" in str(exc_info.value)

    def test_click_element_requires_element_id(self):
        with pytest.raises(ValidationError) as exc_info:
            AgentAction(thought="No id", tool="click_element", args={})
        assert "requires 'element_id'" in str(exc_info.value)

    def test_type_text_requires_both_args(self):
        with pytest.raises(ValidationError):
            AgentAction(thought="No text", tool="type_text", args={"element_id": 1})
        with pytest.raises(ValidationError):
            AgentAction(thought="No id", tool="type_text", args={"text": "hello"})

    def test_scroll_validates_direction(self):
        with pytest.raises(ValidationError) as exc_info:
            AgentAction(thought="Bad direction", tool="scroll_page", args={"direction": "left"})
        assert "must be 'up' or 'down'" in str(exc_info.value)


# ============================================================================
# TEST: New models (models.py)
# ============================================================================

class TestNewModels:

    def test_plan_step_defaults(self):
        step = PlanStep(step_number=1, description="Do something", success_criteria="It is done")
        assert step.status == "pending"
        assert step.result_summary is None

    def test_plan_total_steps_computed(self):
        plan = Plan(
            task="Test task",
            steps=[
                PlanStep(step_number=1, description="Step 1", success_criteria="Done 1"),
                PlanStep(step_number=2, description="Step 2", success_criteria="Done 2"),
            ]
        )
        assert plan.total_steps == 2

    def test_verification_result_confidence_range(self):
        with pytest.raises(ValidationError):
            VerificationResult(
                step_number=1, success=True, confidence=1.5,
                reasoning="Too high", should_retry=False
            )

    def test_verification_result_valid(self):
        vr = VerificationResult(
            step_number=1, success=True, confidence=0.9,
            reasoning="Looks good", should_retry=False
        )
        assert vr.success is True
        assert vr.retry_hint is None


# ============================================================================
# TEST: ExecutorAgent history trimming
# ============================================================================

class TestExecutorHistoryTrimming:

    def test_trim_preserves_system_prompt(self, executor):
        conversation = [{"role": "system", "content": "SYSTEM"}]
        for i in range(14):
            role = "user" if i % 2 == 0 else "assistant"
            conversation.append({"role": role, "content": f"msg{i}"})

        trimmed = executor._trim_history(conversation, window=5)

        assert len(trimmed) == 6
        assert trimmed[0]["role"] == "system"
        assert trimmed[0]["content"] == "SYSTEM"
        assert trimmed[-1]["content"] == "msg13"

    def test_no_trim_when_short(self, executor):
        conversation = [
            {"role": "system", "content": "SYS"},
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": "hello"},
        ]
        trimmed = executor._trim_history(conversation, window=10)
        assert len(trimmed) == 3


# ============================================================================
# TEST: LLM JSON parsing (fallback path)
# ============================================================================

class TestLLMJsonParsing:

    def test_extract_json_from_code_block(self, mock_settings):
        llm = LLMService(mock_settings)
        response = '```json\n{"tool": "navigate", "args": {"url": "https://example.com"}}\n```'
        result = llm._extract_json_from_response(response)
        assert '"navigate"' in result

    def test_extract_json_without_code_block(self, mock_settings):
        llm = LLMService(mock_settings)
        response = 'prefix {"tool": "click_element", "args": {"element_id": 42}} suffix'
        result = llm._extract_json_from_response(response)
        assert '"click_element"' in result
        assert '"element_id": 42' in result

    def test_extract_json_with_trailing_comma(self, mock_settings):
        llm = LLMService(mock_settings)
        response = '{"tool": "navigate", "args": {"url": "https://x.com",}}'
        result = llm._extract_json_from_response(response)
        parsed = json.loads(result)
        assert parsed["tool"] == "navigate"

    def test_extract_json_returns_empty_on_garbage(self, mock_settings):
        llm = LLMService(mock_settings)
        assert llm._extract_json_from_response("no json here at all") == ""

    def test_extract_json_handles_nested_braces(self, mock_settings):
        llm = LLMService(mock_settings)
        response = '```json\n{"tool": "store_context", "args": {"data": {"nested": "val"}}}\n```'
        result = llm._extract_json_from_response(response)
        parsed = json.loads(result)
        assert parsed["args"]["data"]["nested"] == "val"

    @pytest.mark.asyncio
    async def test_generate_action_uses_tool_calls(self, mock_settings):
        """Primary path: parse AgentAction from OpenAI tool_calls response."""
        llm = LLMService(mock_settings)

        fake_call = MagicMock()
        fake_call.function.name = "navigate"
        fake_call.function.arguments = json.dumps({"thought": "Go there", "url": "https://example.com"})

        fake_message = MagicMock()
        fake_message.tool_calls = [fake_call]

        fake_choice = MagicMock()
        fake_choice.message = fake_message

        fake_response = MagicMock()
        fake_response.choices = [fake_choice]

        with patch.object(llm.client.chat.completions, "create", new=AsyncMock(return_value=fake_response)):
            action = await llm._generate_action_tool_call(
                messages=[{"role": "user", "content": "test"}],
                temperature=0.1,
            )

        assert action.tool == "navigate"
        assert action.args["url"] == "https://example.com"
        assert action.thought == "Go there"


# ============================================================================
# TEST: Smart loop detection (executor.py)
# ============================================================================

class TestSmartLoopDetection:

    def test_loop_detected_on_identical_failures(self, executor):
        action = AgentAction(thought="Click", tool="click_element", args={"element_id": 42})
        result = ActionResult(success=False, message="Not found")
        history: list = []

        executor._check_for_loops(action, result, history)
        executor._check_for_loops(action, result, history)

        with pytest.raises(LoopDetectedError) as exc_info:
            executor._check_for_loops(action, result, history)

        assert "stuck" in str(exc_info.value).lower()

    def test_no_loop_on_different_targets(self, executor):
        result = ActionResult(success=False, message="Failed")
        history: list = []

        for i in range(3):
            action = AgentAction(tool="click_element", args={"element_id": i})
            executor._check_for_loops(action, result, history)  # Should not raise

    def test_no_loop_on_successes(self, executor):
        action = AgentAction(tool="click_element", args={"element_id": 42})
        result = ActionResult(success=True, message="Clicked")
        history: list = []

        for _ in range(5):
            executor._check_for_loops(action, result, history)  # Should not raise

    def test_loop_detected_on_five_consecutive_failures(self, executor):
        result = ActionResult(success=False, message="Failed")
        history: list = []

        # 4 different actions failing — still not a loop yet
        for i in range(4):
            action = AgentAction(tool="navigate", args={"url": f"https://example{i}.com"})
            executor._check_for_loops(action, result, history)

        # 5th failure triggers the consecutive-failure rule
        action5 = AgentAction(tool="navigate", args={"url": "https://example4.com"})
        with pytest.raises(LoopDetectedError):
            executor._check_for_loops(action5, result, history)


# ============================================================================
# TEST: ActionResult Model
# ============================================================================

class TestActionResult:

    def test_success_result(self):
        result = ActionResult(success=True, message="Done")
        assert result.success is True
        assert result.error is None

    def test_failure_result_with_error(self):
        result = ActionResult(success=False, message="Failed", error="ElementNotFound")
        assert result.success is False
        assert result.error == "ElementNotFound"


# ============================================================================
# TEST: AGENT_TOOLS schema integrity
# ============================================================================

class TestFunctionCallingSchema:

    def test_all_tools_have_required_fields(self):
        for entry in AGENT_TOOLS:
            fn = entry["function"]
            assert "name" in fn, f"Missing name: {fn}"
            assert "description" in fn, f"Missing description in {fn['name']}"
            assert "parameters" in fn, f"Missing parameters in {fn['name']}"
            assert "thought" in fn["parameters"]["properties"], \
                f"'thought' missing from {fn['name']} parameters"

    def test_all_eleven_tools_defined(self):
        expected = {
            "navigate", "click_element", "type_text", "select_option",
            "scroll_page", "take_screenshot", "wait", "go_back",
            "query_dom", "store_context", "done",
        }
        defined = {entry["function"]["name"] for entry in AGENT_TOOLS}
        assert defined == expected


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
