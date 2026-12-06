"""Execution lifecycle state machine (AGT-003).

Transitions are validated in code and applied with a row lock, so concurrent requests (cancel while a worker
completes, two workers resuming) cannot produce an invalid history.
"""

from __future__ import annotations

from nexus_agents.models import TERMINAL

TRANSITIONS: dict[str, frozenset[str]] = {
    "CREATED": frozenset({"QUEUED", "CANCELLED"}),
    "QUEUED": frozenset({"RUNNING", "CANCELLED", "TIMED_OUT"}),
    "RUNNING": frozenset(
        {
            "WAITING_FOR_TOOL",
            "WAITING_FOR_APPROVAL",
            "PAUSED",
            "RETRYING",
            "COMPLETED",
            "FAILED",
            "CANCELLED",
            "TIMED_OUT",
        }
    ),
    "WAITING_FOR_TOOL": frozenset({"RUNNING", "RETRYING", "FAILED", "CANCELLED", "TIMED_OUT"}),
    # Approvals arrive with Phase 5; the state exists so the contract does not change then.
    "WAITING_FOR_APPROVAL": frozenset({"RUNNING", "FAILED", "CANCELLED", "TIMED_OUT"}),
    "PAUSED": frozenset({"QUEUED", "CANCELLED", "TIMED_OUT"}),
    "RETRYING": frozenset({"RUNNING", "FAILED", "CANCELLED", "TIMED_OUT"}),
    "COMPLETED": frozenset(),
    # A failed execution can be retried explicitly; it resumes from its last checkpoint (AGT-005).
    "FAILED": frozenset({"QUEUED"}),
    "CANCELLED": frozenset(),
    "TIMED_OUT": frozenset(),
}


class InvalidTransitionError(ValueError):
    def __init__(self, current: str, target: str) -> None:
        super().__init__(f"An execution cannot move from {current} to {target}.")
        self.current = current
        self.target = target


def check(current: str, target: str) -> None:
    if target not in TRANSITIONS.get(current, frozenset()):
        raise InvalidTransitionError(current, target)


def is_terminal(status: str) -> bool:
    """Workers stop at these states; only an explicit retry moves a failed execution on."""
    return status in TERMINAL
