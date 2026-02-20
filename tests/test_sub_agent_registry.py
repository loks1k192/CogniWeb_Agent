"""Tests for sub-agent registry and base interface.

Covers:
- SubAgentBase abstract contract
- SubAgentRegistry CRUD operations
- AgentRole enum values
- All three pipeline agents satisfy the contract
- Security dry-run mode
- AuditLogger basic functionality
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.agent.base import AgentRole, SubAgentBase
from src.agent.registry import SubAgentRegistry
from src.core.models import AgentAction
from src.config.settings import Settings


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_settings(**overrides) -> Settings:
    defaults = dict(
        api_key="sk-test-key-not-real",
        api_base_url="https://api.test.com/v1",
        model_name="test-model",
        security_confirmation_enabled=True,
        security_dry_run=False,
        rate_limit_seconds=0.0,
        dom_element_limit=50,
        max_wait_seconds=30.0,
        use_function_calling=True,
    )
    defaults.update(overrides)
    return Settings(**defaults)


# ---------------------------------------------------------------------------
# TEST: AgentRole enum
# ---------------------------------------------------------------------------

class TestAgentRole:

    def test_planner_value(self):
        assert AgentRole.PLANNER == "planner"

    def test_executor_value(self):
        assert AgentRole.EXECUTOR == "executor"

    def test_verifier_value(self):
        assert AgentRole.VERIFIER == "verifier"

    def test_all_three_roles_exist(self):
        roles = {r.value for r in AgentRole}
        assert roles == {"planner", "executor", "verifier"}


# ---------------------------------------------------------------------------
# TEST: SubAgentBase contract
# ---------------------------------------------------------------------------

class TestSubAgentBase:

    def test_cannot_instantiate_abstract_class(self):
        """SubAgentBase must be abstract — direct instantiation must fail."""
        with pytest.raises(TypeError):
            SubAgentBase()  # type: ignore[abstract]

    def test_concrete_subclass_must_implement_role(self):
        """A subclass that does not implement role() cannot be instantiated."""
        class MissingRole(SubAgentBase):
            pass

        with pytest.raises(TypeError):
            MissingRole()

    def test_concrete_subclass_with_role_works(self):
        """A properly implemented sub-agent can be instantiated."""
        class DummyAgent(SubAgentBase):
            @property
            def role(self) -> AgentRole:
                return AgentRole.PLANNER

        agent = DummyAgent()
        assert agent.role == AgentRole.PLANNER


# ---------------------------------------------------------------------------
# TEST: SubAgentRegistry
# ---------------------------------------------------------------------------

class TestSubAgentRegistry:

    def _make_dummy(self, role: AgentRole) -> SubAgentBase:
        class Dummy(SubAgentBase):
            def __init__(self, r: AgentRole):
                self._role = r

            @property
            def role(self) -> AgentRole:
                return self._role

        return Dummy(role)

    def test_empty_registry(self):
        reg = SubAgentRegistry()
        assert len(reg) == 0
        assert reg.registered_roles() == []

    def test_register_and_get(self):
        reg = SubAgentRegistry()
        dummy = self._make_dummy(AgentRole.PLANNER)
        reg.register(dummy)
        assert reg.get(AgentRole.PLANNER) is dummy

    def test_get_missing_role_raises(self):
        reg = SubAgentRegistry()
        with pytest.raises(KeyError):
            reg.get(AgentRole.PLANNER)

    def test_get_optional_returns_none(self):
        reg = SubAgentRegistry()
        assert reg.get_optional(AgentRole.EXECUTOR) is None

    def test_get_optional_returns_agent(self):
        reg = SubAgentRegistry()
        dummy = self._make_dummy(AgentRole.EXECUTOR)
        reg.register(dummy)
        assert reg.get_optional(AgentRole.EXECUTOR) is dummy

    def test_register_overwrites(self):
        reg = SubAgentRegistry()
        first = self._make_dummy(AgentRole.VERIFIER)
        second = self._make_dummy(AgentRole.VERIFIER)
        reg.register(first)
        reg.register(second)
        assert reg.get(AgentRole.VERIFIER) is second
        assert len(reg) == 1

    def test_len_counts_unique_roles(self):
        reg = SubAgentRegistry()
        for role in AgentRole:
            reg.register(self._make_dummy(role))
        assert len(reg) == 3

    def test_registered_roles_list(self):
        reg = SubAgentRegistry()
        reg.register(self._make_dummy(AgentRole.PLANNER))
        reg.register(self._make_dummy(AgentRole.VERIFIER))
        assert set(reg.registered_roles()) == {AgentRole.PLANNER, AgentRole.VERIFIER}

    def test_repr_includes_role_names(self):
        reg = SubAgentRegistry()
        reg.register(self._make_dummy(AgentRole.EXECUTOR))
        assert "executor" in repr(reg)


# ---------------------------------------------------------------------------
# TEST: Pipeline agents satisfy SubAgentBase contract
# ---------------------------------------------------------------------------

class TestPipelineAgentsContract:

    def test_planner_role(self):
        from unittest.mock import MagicMock
        from src.agent.planner import PlannerAgent
        settings = _make_settings()
        agent = PlannerAgent(settings, MagicMock())
        assert isinstance(agent, SubAgentBase)
        assert agent.role == AgentRole.PLANNER

    def test_executor_role(self):
        from unittest.mock import AsyncMock, MagicMock
        from src.agent.executor import ExecutorAgent
        settings = _make_settings()
        browser = AsyncMock()
        browser.element_map = {}
        agent = ExecutorAgent(settings, browser, MagicMock(), MagicMock(), MagicMock())
        assert isinstance(agent, SubAgentBase)
        assert agent.role == AgentRole.EXECUTOR

    def test_verifier_role(self):
        from unittest.mock import MagicMock
        from src.agent.verifier import VerifierAgent
        settings = _make_settings()
        agent = VerifierAgent(settings, MagicMock())
        assert isinstance(agent, SubAgentBase)
        assert agent.role == AgentRole.VERIFIER


# ---------------------------------------------------------------------------
# TEST: Security dry-run mode
# ---------------------------------------------------------------------------

class TestSecurityDryRun:

    @pytest.mark.asyncio
    async def test_dry_run_passes_critical_action_without_prompting(self):
        """In dry-run mode, critical actions are allowed without user input."""
        from src.security.gateway import SecurityGateway
        settings = _make_settings(security_dry_run=True)
        gw = SecurityGateway(settings)
        action = AgentAction(
            thought="click pay",
            tool="click_element",
            args={"element_id": 5},
        )
        # Should NOT call input() — if it did, the test would hang or error
        result = await gw.check_action(action, element_text="Pay Now")
        assert result is True

    @pytest.mark.asyncio
    async def test_dry_run_false_prompts_for_critical_action(self):
        """Without dry-run, a critical action triggers the terminal prompt."""
        from src.security.gateway import SecurityGateway
        from unittest.mock import patch
        settings = _make_settings(security_dry_run=False)
        gw = SecurityGateway(settings)
        action = AgentAction(
            thought="click pay",
            tool="click_element",
            args={"element_id": 5},
        )
        with patch("builtins.input", return_value="yes"):
            result = await gw.check_action(action, element_text="Pay Now")
        assert result is True

    @pytest.mark.asyncio
    async def test_dry_run_logs_intercepted_action(self, caplog):
        """Dry-run must emit a WARNING log for intercepted critical actions."""
        import logging
        from src.security.gateway import SecurityGateway
        settings = _make_settings(security_dry_run=True)
        gw = SecurityGateway(settings)
        action = AgentAction(
            thought="delete",
            tool="navigate",
            args={"url": "https://app.com/delete"},
        )
        with caplog.at_level(logging.WARNING, logger="src.security.gateway"):
            await gw.check_action(action)
        assert any("DRY-RUN" in r.message for r in caplog.records)


# ---------------------------------------------------------------------------
# TEST: AuditLogger
# ---------------------------------------------------------------------------

class TestAuditLogger:

    def test_creates_jsonl_file(self, tmp_path, monkeypatch):
        """AuditLogger creates a JSONL file in the audit directory."""
        import json
        from src.utils.audit import AuditLogger, _AUDIT_DIR
        monkeypatch.chdir(tmp_path)

        logger = AuditLogger(session_id="test123")
        logger.log_action(
            step=1,
            action_num=1,
            tool="navigate",
            args={"url": "https://example.com"},
            thought="Go to site",
            result_success=True,
            result_message="Navigated",
        )

        assert logger.path.exists()
        lines = logger.path.read_text(encoding="utf-8").strip().split("\n")
        assert len(lines) == 1
        record = json.loads(lines[0])
        assert record["tool"] == "navigate"
        assert record["success"] is True

    def test_log_task_result(self, tmp_path, monkeypatch):
        """log_task_result appends a task_result record."""
        import json
        from src.utils.audit import AuditLogger
        monkeypatch.chdir(tmp_path)

        logger = AuditLogger(session_id="test_task")
        logger.log_task_result(
            success=True,
            summary="All done",
            total_actions=5,
            duration_s=12.3,
        )

        lines = logger.path.read_text(encoding="utf-8").strip().split("\n")
        record = json.loads(lines[0])
        assert record["event"] == "task_result"
        assert record["success"] is True
        assert record["total_actions"] == 5


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
