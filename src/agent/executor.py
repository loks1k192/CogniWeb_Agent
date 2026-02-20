import asyncio
import re
import logging
import random
import time
from datetime import datetime
from typing import Optional, Dict, Any, List

from ..config import Settings
from ..core.models import AgentAction, ActionResult, PlanStep
from ..core.exceptions import (
    LoopDetectedError,
    CaptchaDetectedError,
    LLMError,
)
from ..infrastructure import BrowserService, LLMService
from ..security import SecurityGateway
from ..utils import DOMProcessor
from .base import SubAgentBase, AgentRole

logger = logging.getLogger(__name__)


class ExecutorAgent(SubAgentBase):
    """Runs the ReAct loop (Observe → Think → Act) for a single plan step.

    Each call to execute_step() is stateless from the caller's perspective:
    conversation history and action history are reset at the start of every step.
    The context_data dict is shared and mutated in place across steps.
    """

    @property
    def role(self) -> AgentRole:
        return AgentRole.EXECUTOR

    def __init__(
        self,
        settings: Settings,
        browser: BrowserService,
        llm: LLMService,
        security: SecurityGateway,
        dom_processor: DOMProcessor,
    ) -> None:
        self.settings = settings
        self.browser = browser
        self.llm = llm
        self.security = security
        self.dom_processor = dom_processor

        self._last_observation: str = ""
        self._last_call_time: float = 0.0
        self._element_texts: Dict[int, str] = {}  # id → display text, refreshed on every observation

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def execute_step(
        self,
        step: PlanStep,
        context_data: Dict[str, Any],
        max_actions: int = 15,
        hint: Optional[str] = None,
    ) -> ActionResult:
        """Execute one plan step, returning when done() is called or the limit is reached."""
        conversation: List[Dict[str, str]] = [
            {"role": "system", "content": self._build_system_prompt(step, hint)},
        ]
        action_history: List[tuple] = []
        previous_observation: str = ""

        for action_count in range(1, max_actions + 1):
            logger.info("Step %d — action %d/%d", step.step_number, action_count, max_actions)

            try:
                observation = await self._get_observation()
                self._last_observation = observation
                previous_observation = observation

                conversation.append({"role": "user", "content": f"Current page observation:\n{observation}"})

                action = await self._call_llm_with_rate_limit(conversation)

                args_str = self._format_args(action)
                print(f"\n  [{step.step_number}:{action_count}] {action.tool}({args_str})")
                print(f"         Thought: {action.thought}")

                if action.tool == "done":
                    return ActionResult(
                        success=True,
                        message=action.args.get("summary", "Step completed"),
                        data={"actions_taken": action_count},
                    )

                element_text = self._resolve_element_text(action)
                allowed = await self.security.check_action(action, element_text)
                if not allowed:
                    conversation.append({
                        "role": "assistant",
                        "content": "Action cancelled by user. Choose a different approach.",
                    })
                    action_history.append((action.tool, "", False))
                    continue

                result = await self._execute_action(action, context_data, previous_observation)

                conversation.append({
                    "role": "assistant",
                    "content": f"Action: {action.tool} | Result: {result.message}",
                })

                status_mark = "OK " if result.success else "ERR"
                print(f"         [{status_mark}] {result.message[:120]}")

                self._check_for_loops(action, result, action_history)

                if self.settings.agent_step_delay > 0:
                    jitter = random.uniform(
                        self.settings.agent_step_delay * 0.5,
                        self.settings.agent_step_delay * 1.5,
                    )
                    await asyncio.sleep(jitter)

            except CaptchaDetectedError:
                print("  [CAPTCHA] Detected. Please solve it manually in the browser window.")
                while await self.browser.detect_captcha():
                    await asyncio.sleep(self.settings.captcha_wait_seconds)
                print("  [CAPTCHA] Resolved. Resuming execution.")

            except LLMError as e:
                if "No valid JSON" in str(e) or "truncated" in str(e).lower():
                    logger.warning("Context too long — trimming and retrying.")
                    if conversation and conversation[-1]["role"] == "user":
                        conversation.pop()
                    conversation.append({
                        "role": "user",
                        "content": (
                            f"Current URL: {await self.browser.get_current_url()}\n"
                            "Context window was too long. Take a simple next action (navigate, click, type, or done)."
                        ),
                    })
                    try:
                        action = await self.llm.generate_action(
                            messages=self._trim_history(conversation, window=2),
                            temperature=self.settings.temperature,
                        )
                        result = await self._execute_action(action, context_data, previous_observation)
                        conversation.append({
                            "role": "assistant",
                            "content": f"Action: {action.tool} | Result: {result.message}",
                        })
                    except LLMError:
                        conversation.append({"role": "assistant", "content": "Error: could not recover. Continuing."})
                else:
                    logger.warning("LLM error: %s", e)
                    conversation.append({"role": "assistant", "content": f"Error: {e}. Continuing."})

            except LoopDetectedError as e:
                return ActionResult(
                    success=False,
                    message=str(e),
                    error="LoopDetected",
                    data={"actions_taken": action_count},
                )

        return ActionResult(
            success=False,
            message=f"Step {step.step_number} exceeded {max_actions} action limit without completing.",
            error="MaxActionsExceeded",
            data={"actions_taken": max_actions},
        )

    def get_last_observation(self) -> str:
        """Return the most recent page observation (for VerifierAgent)."""
        return self._last_observation

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _build_system_prompt(self, step: PlanStep, hint: Optional[str]) -> str:
        hint_section = f"\nHint from previous attempt: {hint}" if hint else ""
        return (
            f"You are an autonomous web browser agent executing a specific step.\n\n"
            f"Step {step.step_number}: {step.description}\n"
            f"Success criteria: {step.success_criteria}{hint_section}\n\n"
            "Available tools:\n"
            "- navigate(url): Go to a URL\n"
            "- click_element(element_id): Click an element by ID\n"
            "- type_text(element_id, text, press_enter): Type into a field\n"
            "- select_option(element_id, value): Choose a dropdown option\n"
            "- scroll_page(direction): Scroll 'up' or 'down'\n"
            "- take_screenshot(): Capture the current page\n"
            "- wait(seconds): Pause for page updates\n"
            "- go_back(): Navigate to the previous page\n"
            "- query_dom(query): Search page text for keywords\n"
            "- store_context(key, value): Persist data for later steps\n"
            "- done(summary): Call this when the success criteria are met\n\n"
            "Rules:\n"
            "1. Element IDs are valid only for the current observation. After any page change, observe again.\n"
            "2. If an element ID is invalid, the page changed — do not retry with the same ID.\n"
            "3. Call done() as soon as the success criteria are met.\n"
            "4. Do not plan beyond this step."
        )

    async def _call_llm_with_rate_limit(self, conversation: List[Dict[str, str]]) -> AgentAction:
        """Enforce minimum gap between API calls to respect rate limits."""
        elapsed = time.time() - self._last_call_time
        if elapsed < self.settings.rate_limit_seconds:
            wait = self.settings.rate_limit_seconds - elapsed
            print(f"  [WAIT ] Rate limit — pausing {wait:.1f}s...")
            await asyncio.sleep(wait)

        action = await self.llm.generate_action(
            messages=self._trim_history(conversation),
            temperature=self.settings.temperature,
        )
        self._last_call_time = time.time()
        return action

    def _trim_history(self, conversation: List[Dict[str, str]], window: Optional[int] = None) -> List[Dict[str, str]]:
        """Keep system prompt plus the last `window` messages."""
        w = window if window is not None else self.settings.executor_history_window
        if len(conversation) <= w + 1:
            return conversation
        return [conversation[0]] + conversation[-w:]

    async def _get_observation(self) -> str:
        """Build a formatted observation from the live DOM."""
        if await self.browser.detect_captcha():
            raise CaptchaDetectedError("Captcha detected on page")

        url = await self.browser.get_current_url()
        title = await self.browser.get_page_title()
        elements = await self.dom_processor.get_interactive_elements(self.browser.page)

        self.browser.element_map.clear()
        self._element_texts.clear()
        for elem in elements:
            self.browser.element_map[elem["id"]] = elem["selector"]
            self._element_texts[elem["id"]] = elem.get("text", "")

        limit = self.settings.dom_element_limit
        lines = [
            f"URL: {url}",
            f"Title: {title}",
            f"\nInteractive Elements ({len(elements)} total):",
            "",
        ]
        for elem in elements[:limit]:
            preview = elem["text"][:80] if elem["text"] else ""
            lines.append(f"[{elem['id']}] {elem['tag'].upper()} {preview}")

        if len(elements) > limit:
            lines.append(f"\n... and {len(elements) - limit} more elements (scroll to reveal)")

        return "\n".join(lines)

    def _resolve_element_text(self, action: AgentAction) -> str:
        """Look up the display text of an element for security checks."""
        if action.tool not in ("click_element", "type_text", "select_option"):
            return ""
        element_id = action.args.get("element_id")
        if element_id is None:
            return ""
        try:
            return self._element_texts.get(int(element_id), "")
        except (TypeError, ValueError):
            return ""

    def _format_args(self, action: AgentAction) -> str:
        """Format action arguments as a concise string for terminal output."""
        tool = action.tool
        args = action.args

        if tool == "navigate":
            return f'url="{args.get("url", "")}"'
        if tool in ("click_element", "select_option", "type_text"):
            eid = args.get("element_id", "?")
            label = self._element_texts.get(int(eid), "") if isinstance(eid, (int, float)) else ""
            label_part = f'  "{label[:40]}"' if label else ""
            if tool == "type_text":
                text = str(args.get("text", ""))
                text_preview = text[:40] + ("..." if len(text) > 40 else "")
                return f"element_id={eid}{label_part}  text=\"{text_preview}\""
            if tool == "select_option":
                return f'element_id={eid}{label_part}  value="{args.get("value", "")}"'
            return f"element_id={eid}{label_part}"
        if tool == "scroll_page":
            return f'direction="{args.get("direction", "down")}"'
        if tool == "wait":
            return f'seconds={args.get("seconds", 1)}'
        if tool == "query_dom":
            return f'query="{args.get("query", "")}"'
        if tool == "store_context":
            key = args.get("key", "")
            val = str(args.get("value", ""))[:30]
            return f'key="{key}"  value="{val}"'
        if tool == "done":
            summary = args.get("summary", "")[:60]
            return f'summary="{summary}"'
        return str(args)

    async def _execute_action(
        self,
        action: AgentAction,
        context_data: Dict[str, Any],
        previous_observation: str,
    ) -> ActionResult:
        tool = action.tool
        args = action.args

        if tool == "navigate":
            url = args.get("url", "")
            if not url:
                return ActionResult(success=False, message="navigate requires 'url'", error="MissingUrl")
            return await self.browser.navigate(url)

        if tool == "click_element":
            element_id = args.get("element_id")
            if element_id is None:
                return ActionResult(success=False, message="click_element requires 'element_id'", error="MissingElementId")
            try:
                element_id = int(element_id)
            except (TypeError, ValueError):
                return ActionResult(
                    success=False,
                    message=f"element_id must be numeric, got {type(element_id).__name__}: {element_id}",
                    error="InvalidType",
                )
            if element_id not in self.browser.element_map:
                return self._invalid_element_error(element_id)
            result = await self.browser.click_element_safe(element_id)
            if result.success:
                # Refresh observation after a successful click
                obs = await self._get_observation()
                self._last_observation = obs
            return result

        if tool == "type_text":
            element_id = args.get("element_id")
            text = args.get("text", "")
            press_enter = str(args.get("press_enter", "False")).lower() == "true"
            if element_id is None:
                return ActionResult(success=False, message="type_text requires 'element_id'", error="MissingElementId")
            try:
                element_id = int(element_id)
            except (TypeError, ValueError):
                return ActionResult(
                    success=False,
                    message=f"element_id must be numeric, got {type(element_id).__name__}",
                    error="InvalidType",
                )
            if not text:
                return ActionResult(success=False, message="type_text requires 'text'", error="MissingText")
            if element_id not in self.browser.element_map:
                return self._invalid_element_error(element_id)
            return await self.browser.type_text(element_id, text, press_enter)

        if tool == "select_option":
            element_id = args.get("element_id")
            value = args.get("value", "")
            if element_id is None:
                return ActionResult(success=False, message="select_option requires 'element_id'", error="MissingElementId")
            try:
                element_id = int(element_id)
            except (TypeError, ValueError):
                return ActionResult(
                    success=False,
                    message=f"element_id must be numeric, got {type(element_id).__name__}",
                    error="InvalidType",
                )
            if element_id not in self.browser.element_map:
                return self._invalid_element_error(element_id)
            return await self.browser.select_option(element_id, value)

        if tool == "scroll_page":
            direction = args.get("direction", "down")
            if direction not in ("up", "down"):
                return ActionResult(success=False, message="direction must be 'up' or 'down'", error="InvalidDirection")
            try:
                await self.browser.scroll(direction)
                await asyncio.sleep(0.5)
                return ActionResult(success=True, message=f"Scrolled {direction}")
            except Exception as e:
                return ActionResult(success=False, message=f"Scroll failed: {e}", error=str(e))

        if tool == "take_screenshot":
            try:
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                path = self.settings.screenshot_dir / f"screenshot_{timestamp}.png"
                await self.browser.page.screenshot(path=str(path))
                return ActionResult(success=True, message=f"Screenshot saved: {path}", data={"path": str(path)})
            except Exception as e:
                return ActionResult(success=False, message=f"Screenshot failed: {e}", error=str(e))

        if tool == "wait":
            requested = args.get("seconds", 1)
            if not isinstance(requested, (int, float)):
                return ActionResult(
                    success=False,
                    message=f"wait requires numeric 'seconds', got {type(requested).__name__}",
                    error="InvalidType",
                )
            cap = self.settings.max_wait_seconds
            seconds = max(0.5, min(float(requested), cap))
            if requested > cap:
                print(f"  Wait capped: {requested}s → {cap}s")
            await asyncio.sleep(seconds)
            try:
                await self.browser.page.wait_for_load_state("networkidle", timeout=5000)
            except Exception:
                pass
            return ActionResult(success=True, message=f"Waited {seconds}s")

        if tool == "go_back":
            try:
                await self.browser.page.go_back(timeout=self.settings.page_load_timeout)
                return ActionResult(success=True, message="Navigated back")
            except Exception as e:
                return ActionResult(success=False, message=f"go_back failed: {e}", error=str(e))

        if tool == "query_dom":
            query = args.get("query", "").strip()
            if not previous_observation:
                return ActionResult(success=False, message="No observation yet. Navigate first.", error="NoObservation")
            if not query:
                return ActionResult(success=False, message="query_dom requires 'query'", error="MissingQuery")
            keywords = re.split(r"[\s,;]+", query)
            all_matches = []
            for kw in keywords:
                kw_lower = kw.lower()
                hits = [line.strip() for line in previous_observation.split("\n") if kw_lower in line.lower()]
                if hits:
                    all_matches.append({"keyword": kw, "matches": hits[:10], "total_count": len(hits)})
            if all_matches:
                parts = [f"{m['keyword']} ({m['total_count']} match(es)):\n" + "\n".join(m["matches"]) for m in all_matches]
                return ActionResult(success=True, message="\n\n".join(parts), data={"matches": all_matches})
            return ActionResult(success=False, message=f"No keywords from '{query}' found on page.", error="NotFound")

        if tool == "store_context":
            stored: Dict[str, Any] = {}
            if "key" in args and "value" in args:
                key = args.get("key", "").strip()
                if not key:
                    return ActionResult(success=False, message="store_context requires 'key'", error="MissingKey")
                context_data[key] = args["value"]
                stored[key] = args["value"]
            else:
                skip = {"tool", "thought", "reasoning"}
                for k, v in args.items():
                    if k not in skip and k.strip():
                        context_data[k] = v
                        stored[k] = v
                if not stored:
                    return ActionResult(success=False, message="store_context requires at least one key-value pair", error="NoDataProvided")
            summary = ", ".join(stored.keys())
            return ActionResult(success=True, message=f"Stored: {summary}", data={"stored": stored})

        return ActionResult(success=False, message=f"Unknown tool: {tool}", error="UnknownTool")

    def _invalid_element_error(self, element_id: int) -> ActionResult:
        return ActionResult(
            success=False,
            message=(
                f"Invalid element ID: {element_id}. The page has changed — "
                "element IDs from the previous observation are no longer valid. "
                "Observe the current page to get fresh IDs."
            ),
            error="InvalidElementId",
        )

    def _check_for_loops(
        self,
        action: AgentAction,
        result: ActionResult,
        action_history: List[tuple],
    ) -> None:
        """Raise LoopDetectedError when the agent is clearly stuck.

        Two independent checks:
        1. Same tool + same target fails loop_detection_window times in a row.
        2. Any max_identical_states consecutive actions all fail (regardless of target).
        """
        target = action.args.get("element_id", action.args.get("url", ""))
        signature = (action.tool, target, result.success)
        action_history.append(signature)

        # Keep enough history for whichever check has the larger window.
        max_window = max(self.settings.loop_detection_window, self.settings.max_identical_states)
        if len(action_history) > max_window:
            action_history.pop(0)

        # Check 1: Same action on the same target failing repeatedly.
        window = self.settings.loop_detection_window
        if len(action_history) >= window:
            recent = action_history[-window:]
            if len(set(recent)) == 1:
                tool, tgt, success = recent[0]
                if not success and tool in ("click_element", "type_text", "select_option"):
                    raise LoopDetectedError(
                        f"Stuck: '{tool}' on target '{tgt}' failed {window} consecutive times.",
                        loop_count=window,
                    )

        # Check 2: Any consecutive all-failure streak exceeds max_identical_states.
        threshold = self.settings.max_identical_states
        if len(action_history) >= threshold:
            if all(not ok for _, _, ok in action_history[-threshold:]):
                tools = [t for t, _, _ in action_history[-threshold:]]
                raise LoopDetectedError(
                    f"Stuck: last {threshold} actions all failed. Actions: {tools}",
                    loop_count=threshold,
                )
