"""Security gateway — guards critical browser actions.

Critical actions are those with irreversible side-effects: financial
transactions, data deletion, or sensitive form submission.

Modes
-----
* **Normal** (``SECURITY_CONFIRMATION_ENABLED=true``): blocks execution and
  waits for ``yes`` in the terminal before allowing the action.
* **Dry-run** (``SECURITY_DRY_RUN=true``): logs the action that *would* have
  been blocked, but lets it pass without prompting.  Useful for automated
  demos where a real payment must not be triggered.
* **Disabled** (``SECURITY_CONFIRMATION_ENABLED=false``): all actions pass
  through silently (suitable for tests and non-interactive runs).
"""

import logging
from typing import Optional

from ..config import Settings
from ..core.models import AgentAction

logger = logging.getLogger(__name__)


class SecurityGateway:
    """Guards critical browser actions behind a terminal confirmation prompt."""

    _CRITICAL_CLICK_KEYWORDS = frozenset({
        "submit", "pay", "purchase", "buy", "confirm", "delete",
        "remove", "send", "checkout", "transfer", "place order",
    })
    _CRITICAL_FIELD_KEYWORDS = frozenset({
        "card", "cvv", "ccv", "cvc", "credit", "billing", "expir",
    })
    _CRITICAL_URL_SUBSTRINGS = frozenset({
        "/checkout", "/payment", "/pay", "/delete", "/confirm",
        "/transfer", "/billing", "/purchase",
    })

    def __init__(self, settings: Settings) -> None:
        self.enabled = settings.security_confirmation_enabled
        self.dry_run = settings.security_dry_run

    async def check_action(
        self,
        action: AgentAction,
        element_text: str = "",
    ) -> bool:
        """Return ``True`` if the action may proceed, ``False`` to cancel.

        * Disabled mode: always returns ``True``.
        * Dry-run mode: logs the action and returns ``True`` (no prompt).
        * Normal mode: prompts the user; returns ``True`` only on ``yes``.
        """
        if not self.enabled:
            return True

        if not self._is_critical(action, element_text):
            return True

        description = self._describe(action, element_text)

        if self.dry_run:
            logger.warning(
                "[DRY-RUN] Critical action intercepted — skipping execution: %s (%s)",
                action.tool,
                description,
            )
            print(f"\n[DRY-RUN] Critical action would be blocked: {description}")
            return True

        print(f"\n[SECURITY] Confirmation required")
        print(f"  Action : {action.tool}")
        print(f"  Details: {description}")
        try:
            response = input("  Type 'yes' to proceed, anything else to cancel: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\n  Input interrupted — action cancelled.")
            return False

        approved = response == "yes"
        if not approved:
            logger.info("User cancelled security-sensitive action: %s", action.tool)
        return approved

    def _is_critical(self, action: AgentAction, element_text: str) -> bool:
        tool = action.tool
        args = action.args

        if tool == "click_element":
            text_lower = element_text.lower()
            return any(kw in text_lower for kw in self._CRITICAL_CLICK_KEYWORDS)

        if tool == "type_text":
            text_lower = element_text.lower()
            return any(kw in text_lower for kw in self._CRITICAL_FIELD_KEYWORDS)

        if tool == "navigate":
            url = args.get("url", "").lower()
            return any(sub in url for sub in self._CRITICAL_URL_SUBSTRINGS)

        return False

    def _describe(self, action: AgentAction, element_text: str) -> str:
        tool = action.tool
        args = action.args

        if tool == "navigate":
            return f"Navigate to {args.get('url', '(unknown URL)')}"
        if tool == "click_element":
            return f"Click element [{args.get('element_id')}] — \"{element_text}\""
        if tool == "type_text":
            return f"Type into field [{args.get('element_id')}] — \"{element_text}\""
        return f"{tool}({args})"
