"""Tests for SecurityGateway (src/security/gateway.py)."""

import pytest
from unittest.mock import patch

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

from src.core.models import AgentAction
from src.config.settings import Settings
from src.security.gateway import SecurityGateway


@pytest.fixture
def settings_with_security():
    return Settings(
        api_key="sk-test-key-not-real",
        api_base_url="https://api.test.com/v1",
        model_name="test-model",
        security_confirmation_enabled=True,
        rate_limit_seconds=0.0,
        dom_element_limit=50,
        max_wait_seconds=30.0,
        use_function_calling=True,
    )


@pytest.fixture
def settings_no_security():
    return Settings(
        api_key="sk-test-key-not-real",
        api_base_url="https://api.test.com/v1",
        model_name="test-model",
        security_confirmation_enabled=False,
        rate_limit_seconds=0.0,
        dom_element_limit=50,
        max_wait_seconds=30.0,
        use_function_calling=True,
    )


class TestSecurityGateway:

    @pytest.mark.asyncio
    async def test_allows_benign_navigate(self, settings_with_security):
        """Navigating to a normal URL should pass without prompting."""
        gw = SecurityGateway(settings_with_security)
        action = AgentAction(thought="go", tool="navigate", args={"url": "https://example.com/home"})
        result = await gw.check_action(action)
        assert result is True

    @pytest.mark.asyncio
    async def test_blocks_checkout_url(self, settings_with_security):
        """Navigating to a checkout URL requires user confirmation."""
        gw = SecurityGateway(settings_with_security)
        action = AgentAction(thought="pay", tool="navigate", args={"url": "https://shop.com/checkout"})
        with patch("builtins.input", return_value="no"):
            result = await gw.check_action(action)
        assert result is False

    @pytest.mark.asyncio
    async def test_allows_checkout_when_user_confirms(self, settings_with_security):
        gw = SecurityGateway(settings_with_security)
        action = AgentAction(thought="pay", tool="navigate", args={"url": "https://shop.com/checkout"})
        with patch("builtins.input", return_value="yes"):
            result = await gw.check_action(action)
        assert result is True

    @pytest.mark.asyncio
    async def test_disabled_gateway_always_allows(self, settings_no_security):
        """When security is disabled, all actions pass without prompting."""
        gw = SecurityGateway(settings_no_security)
        action = AgentAction(thought="pay", tool="navigate", args={"url": "https://shop.com/checkout"})
        # No patch on input — would raise an error if input() were called
        result = await gw.check_action(action)
        assert result is True

    @pytest.mark.asyncio
    async def test_click_on_submit_button_requires_confirmation(self, settings_with_security):
        gw = SecurityGateway(settings_with_security)
        action = AgentAction(thought="click submit", tool="click_element", args={"element_id": 7})
        with patch("builtins.input", return_value="yes"):
            result = await gw.check_action(action, element_text="Submit Application")
        assert result is True

    @pytest.mark.asyncio
    async def test_click_on_benign_button_passes_silently(self, settings_with_security):
        gw = SecurityGateway(settings_with_security)
        action = AgentAction(thought="click search", tool="click_element", args={"element_id": 3})
        # No patch on input — should not prompt
        result = await gw.check_action(action, element_text="Search")
        assert result is True

    @pytest.mark.asyncio
    async def test_user_cancels_returns_false(self, settings_with_security):
        gw = SecurityGateway(settings_with_security)
        action = AgentAction(thought="delete", tool="navigate", args={"url": "https://app.com/delete"})
        with patch("builtins.input", return_value="n"):
            result = await gw.check_action(action)
        assert result is False

    def test_is_critical_payment_url(self, settings_with_security):
        gw = SecurityGateway(settings_with_security)
        action = AgentAction(thought="x", tool="navigate", args={"url": "https://x.com/payment"})
        assert gw._is_critical(action, "") is True

    def test_is_critical_normal_url(self, settings_with_security):
        gw = SecurityGateway(settings_with_security)
        action = AgentAction(thought="x", tool="navigate", args={"url": "https://x.com/about"})
        assert gw._is_critical(action, "") is False

    def test_is_critical_delete_click(self, settings_with_security):
        gw = SecurityGateway(settings_with_security)
        action = AgentAction(thought="x", tool="click_element", args={"element_id": 1})
        assert gw._is_critical(action, "Delete account") is True

    def test_is_critical_innocuous_click(self, settings_with_security):
        gw = SecurityGateway(settings_with_security)
        action = AgentAction(thought="x", tool="click_element", args={"element_id": 1})
        assert gw._is_critical(action, "Read more") is False


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
