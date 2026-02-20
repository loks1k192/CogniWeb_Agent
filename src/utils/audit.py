"""Audit logger — structured JSON transcript of agent actions.

Every action the agent takes is appended to a newline-delimited JSON file
in the ``audit/`` directory.  The log can be replayed or inspected after a
session to understand exactly what the agent did and why.

File name format: ``audit/session_YYYYMMDD_HHMMSS.jsonl``
"""

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

_AUDIT_DIR = Path("audit")


class AuditLogger:
    """Writes structured action records to a per-session JSONL file."""

    def __init__(self, session_id: Optional[str] = None) -> None:
        _AUDIT_DIR.mkdir(parents=True, exist_ok=True)
        sid = session_id or datetime.now().strftime("%Y%m%d_%H%M%S")
        self._path = _AUDIT_DIR / f"session_{sid}.jsonl"
        self._session_id = sid
        logger.info("Audit log: %s", self._path)

    @property
    def path(self) -> Path:
        return self._path

    def log_action(
        self,
        step: int,
        action_num: int,
        tool: str,
        args: Dict[str, Any],
        thought: str,
        result_success: bool,
        result_message: str,
    ) -> None:
        """Append one action record to the JSONL file."""
        record = {
            "ts": datetime.now().isoformat(),
            "session": self._session_id,
            "step": step,
            "action_num": action_num,
            "tool": tool,
            "args": args,
            "thought": thought,
            "success": result_success,
            "message": result_message,
        }
        self._write(record)

    def log_plan(self, task: str, steps: list) -> None:
        """Record the plan produced by PlannerAgent."""
        record = {
            "ts": datetime.now().isoformat(),
            "session": self._session_id,
            "event": "plan_created",
            "task": task,
            "steps": [
                {"n": s.step_number, "desc": s.description, "criteria": s.success_criteria}
                for s in steps
            ],
        }
        self._write(record)

    def log_step_result(self, step_number: int, status: str, verification_success: bool) -> None:
        """Record the final status of a plan step."""
        record = {
            "ts": datetime.now().isoformat(),
            "session": self._session_id,
            "event": "step_result",
            "step": step_number,
            "status": status,
            "verified": verification_success,
        }
        self._write(record)

    def log_task_result(self, success: bool, summary: str, total_actions: int, duration_s: float) -> None:
        """Record the final task outcome."""
        record = {
            "ts": datetime.now().isoformat(),
            "session": self._session_id,
            "event": "task_result",
            "success": success,
            "summary": summary,
            "total_actions": total_actions,
            "duration_s": round(duration_s, 2),
        }
        self._write(record)

    def _write(self, record: Dict[str, Any]) -> None:
        try:
            with self._path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError as e:
            logger.warning("Failed to write audit record: %s", e)
