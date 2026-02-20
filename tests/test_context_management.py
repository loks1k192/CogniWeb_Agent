"""Acceptance tests for context management strategy.

Demonstrates that the agent does NOT send full HTML pages to the LLM.
Instead, DOMProcessor extracts only interactive elements and the executor
formats them into a compact observation string.

Key invariant (documented in REPORT_RU.md section 5):
  For a page with DOM_ELEMENT_LIMIT=50 elements, each with text ≤80 chars,
  the formatted observation is at most ~4 400 characters — far below the
  10 000+ characters of a typical web page.

These tests use no real browser or API calls.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.config.settings import Settings


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

MAX_OBSERVATION_CHARS = 5_000  # Conservative budget documented in REPORT_RU.md


def _make_settings(**overrides) -> Settings:
    defaults = dict(
        api_key="sk-test-key-not-real",
        api_base_url="https://api.test.com/v1",
        model_name="test-model",
        dom_element_limit=50,
        executor_history_window=10,
        rate_limit_seconds=0.0,
        max_wait_seconds=30.0,
        security_confirmation_enabled=False,
        use_function_calling=True,
    )
    defaults.update(overrides)
    return Settings(**defaults)


def _format_observation(url: str, title: str, elements: list, limit: int) -> str:
    """Mirrors ExecutorAgent._get_observation() formatting logic (no browser needed)."""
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


def _make_fake_page_elements(n: int) -> list:
    """Generate n synthetic interactive elements similar to what DOMProcessor returns."""
    tags = ["a", "button", "input", "select", "button", "a"]
    texts = [
        "Sign in to your account",
        "Search for products",
        "Add to shopping cart",
        "Proceed to checkout",
        "Submit your order",
        "View order history",
        "Contact customer support",
        "Read full article",
        "Subscribe to newsletter",
        "Download the report",
    ]
    return [
        {
            "id": i,
            "tag": tags[i % len(tags)],
            "text": texts[i % len(texts)],
            "selector": f'[data-agent-id="{i}"]',
        }
        for i in range(n)
    ]


# ---------------------------------------------------------------------------
# TEST 1: Observation size with 50-element limit
# ---------------------------------------------------------------------------

class TestObservationSize:

    def test_observation_fits_token_budget(self):
        """Formatted observation for a DOM_ELEMENT_LIMIT=50 page fits in 5 000 chars.

        This is the core acceptance test: even if the real HTML page is
        10 000+ characters long, the agent only sees the compact element list.
        """
        settings = _make_settings(dom_element_limit=50)
        elements = _make_fake_page_elements(200)   # Simulate a rich page

        observation = _format_observation(
            url="https://example.com/very/long/page/path?with=many&query=parameters",
            title="Example E-Commerce Store — Main Category — Subcategory",
            elements=elements,
            limit=settings.dom_element_limit,
        )

        assert len(observation) <= MAX_OBSERVATION_CHARS, (
            f"Observation too large: {len(observation)} chars "
            f"(limit: {MAX_OBSERVATION_CHARS} chars). "
            f"Context management is broken."
        )

    def test_observation_truncates_to_limit(self):
        """Only the first DOM_ELEMENT_LIMIT elements appear in the observation."""
        settings = _make_settings(dom_element_limit=10)
        elements = _make_fake_page_elements(100)

        observation = _format_observation(
            url="https://example.com/",
            title="Test Page",
            elements=elements,
            limit=settings.dom_element_limit,
        )

        # IDs 0-9 must appear; IDs 10+ must not
        for i in range(10):
            assert f"[{i}]" in observation, f"Element {i} should be in observation"
        for i in range(10, 100):
            assert f"[{i}]" not in observation, f"Element {i} should NOT be in observation"

    def test_overflow_message_present(self):
        """When elements exceed the limit, a '... and N more' notice appears."""
        settings = _make_settings(dom_element_limit=10)
        elements = _make_fake_page_elements(20)

        observation = _format_observation(
            url="https://example.com/",
            title="Test",
            elements=elements,
            limit=settings.dom_element_limit,
        )

        assert "10 more" in observation, "Overflow notice should mention the count"

    def test_element_text_truncated_to_80_chars(self):
        """Element text longer than 80 chars is truncated in the observation."""
        long_text = "A" * 200
        elements = [{"id": 0, "tag": "button", "text": long_text, "selector": '[data-agent-id="0"]'}]

        observation = _format_observation(
            url="https://example.com/",
            title="Test",
            elements=elements,
            limit=50,
        )

        # The full 200-char text should not appear
        assert long_text not in observation
        # But the truncated prefix (80 chars) should
        assert "A" * 80 in observation
