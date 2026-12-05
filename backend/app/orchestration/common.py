"""Constants and exceptions shared by the workflow engine's parts."""

from __future__ import annotations

import re

OPEN_TASK = ("backlog", "pending", "in_progress", "waiting_approval", "waiting_job", "blocked")
MENTION = re.compile(r"@([A-Za-z0-9_-]{2,40})")


class EngineError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class Interrupted(Exception):
    """The human paused or cancelled the workflow while a step was running."""


class BudgetExceeded(Exception):
    pass


class AgentCallFailed(Exception):
    pass


class ManualReplyRequired(Exception):
    """Manual Chat: the call waits for the human to relay the prompt and import the reply."""

    def __init__(self, request_id: str):
        super().__init__(request_id)
        self.request_id = request_id


class WorkflowBlocked(Exception):
    """The Agent Gateway refused or stopped a call (quota, extra billing, sign-in). Pause, do not fail."""
