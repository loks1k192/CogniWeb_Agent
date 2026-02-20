"""Integration tests for demo HTML fixtures.

These tests require:
  1. Playwright chromium to be installed  (playwright install chromium)
  2. The fixture server to be running     (python demo/serve.py)

Run with:
    pytest tests/test_demo_fixtures.py -v -m integration

They are excluded from the default test run (no -m flag) because they need
an external process (the HTTP server) and a real browser.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.config.settings import Settings
from src.core.models import AgentAction
from src.security.gateway import SecurityGateway
from src.utils.dom import DOMProcessor

BASE_URL = "http://localhost:8765"


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _make_settings() -> Settings:
    """Minimal Settings that work without a real .env file."""
    return Settings(
        api_key="sk-test-key-not-real",
        api_base_url="https://api.test.com/v1",
        model_name="test-model",
        security_confirmation_enabled=True,
        rate_limit_seconds=0.0,
        dom_element_limit=100,
        max_wait_seconds=30.0,
        use_function_calling=True,
    )


# ---------------------------------------------------------------------------
# mail.html — DOM extraction
# ---------------------------------------------------------------------------

@pytest.mark.integration
@pytest.mark.asyncio
async def test_mail_dom_extraction():
    """DOMProcessor must find at least 10 interactive elements in the inbox.

    mail.html contains: 10 email checkboxes, 1 "select all" checkbox,
    5 toolbar buttons, 1 search input, 1 compose button → well over 10.
    """
    from playwright.async_api import async_playwright

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto(f"{BASE_URL}/mail.html", wait_until="domcontentloaded")

        proc = DOMProcessor()
        elements = await proc.get_interactive_elements(page)

        await browser.close()

    assert len(elements) >= 10, (
        f"Expected ≥10 interactive elements in mail.html, got {len(elements)}"
    )


# ---------------------------------------------------------------------------
# food.html — DOM extraction
# ---------------------------------------------------------------------------

@pytest.mark.integration
@pytest.mark.asyncio
async def test_food_dom_extraction():
    """DOMProcessor must find at least 5 interactive elements in the food page.

    food.html contains: 6 'Add to cart' buttons, category tabs, promo input,
    checkout button, pay button → well over 5.
    """
    from playwright.async_api import async_playwright

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto(f"{BASE_URL}/food.html", wait_until="domcontentloaded")

        proc = DOMProcessor()
        elements = await proc.get_interactive_elements(page)

        await browser.close()

    assert len(elements) >= 5, (
        f"Expected ≥5 interactive elements in food.html, got {len(elements)}"
    )


# ---------------------------------------------------------------------------
# food.html — SecurityGateway flags "Pay Now" as critical
# ---------------------------------------------------------------------------

@pytest.mark.integration
def test_food_pay_is_critical():
    """SecurityGateway._is_critical() must return True for a click on 'Pay Now'.

    The keyword 'pay' is in _CRITICAL_CLICK_KEYWORDS, so any button whose
    visible text contains 'pay' (case-insensitive) is treated as critical.
    This test does not need a browser — it validates the gateway logic
    against the element text that would be extracted from food.html.
    """
    settings = _make_settings()
    gw = SecurityGateway(settings)
    action = AgentAction(
        thought="Click the Pay Now button to complete the order",
        tool="click_element",
        args={"element_id": 42},
    )
    assert gw._is_critical(action, element_text="Pay Now") is True


# ---------------------------------------------------------------------------
# food.html — SecurityGateway flags "Proceed to Checkout" as critical
# ---------------------------------------------------------------------------

@pytest.mark.integration
def test_food_checkout_is_critical():
    """'Proceed to Checkout' contains 'checkout' — must be flagged critical."""
    settings = _make_settings()
    gw = SecurityGateway(settings)
    action = AgentAction(
        thought="Click checkout button",
        tool="click_element",
        args={"element_id": 41},
    )
    assert gw._is_critical(action, element_text="Proceed to Checkout") is True


# ---------------------------------------------------------------------------
# jobs.html — DOM extraction
# ---------------------------------------------------------------------------

@pytest.mark.integration
@pytest.mark.asyncio
async def test_jobs_dom_extraction():
    """DOMProcessor must find at least 5 interactive elements in the jobs page.

    jobs.html has: search input, location input, experience select,
    search button, filter chips, sort select, 5×Apply Now, 5×Save → many more.
    """
    from playwright.async_api import async_playwright

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto(f"{BASE_URL}/jobs.html", wait_until="domcontentloaded")

        proc = DOMProcessor()
        elements = await proc.get_interactive_elements(page)

        await browser.close()

    assert len(elements) >= 5, (
        f"Expected ≥5 interactive elements in jobs.html, got {len(elements)}"
    )


# ---------------------------------------------------------------------------
# jobs.html — "Apply Now" is NOT a critical action
# ---------------------------------------------------------------------------

@pytest.mark.integration
def test_jobs_apply_not_critical():
    """SecurityGateway._is_critical() must return False for 'Apply Now'.

    Applying for a job is not a financial/destructive action — none of
    the critical keywords (pay, delete, submit, buy, etc.) appear in
    'Apply Now'.
    """
    settings = _make_settings()
    gw = SecurityGateway(settings)
    action = AgentAction(
        thought="Click Apply Now to open the application form",
        tool="click_element",
        args={"element_id": 15},
    )
    assert gw._is_critical(action, element_text="Apply Now") is False


if __name__ == "__main__":
    pytest.main([__file__, "-v", "-m", "integration"])
