"""Job lifecycle rules.

The state machine is shared by the API (which may cancel or retry) and the
worker (which advances a job). Keeping it free of I/O makes every transition
testable without a database, and prevents the two processes from inventing
different rules.
"""

from __future__ import annotations

ACTIVE_STATUSES: tuple[str, ...] = ("queued", "validating", "running", "verifying")
TERMINAL_STATUSES: tuple[str, ...] = ("succeeded", "failed", "canceled", "expired")
ALL_STATUSES: tuple[str, ...] = ACTIVE_STATUSES + TERMINAL_STATUSES

#: Allowed forward transitions. ``failed -> queued`` is the only backwards edge
#: and exists solely for retries of transient failures.
ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "queued": frozenset({"validating", "canceled", "failed"}),
    "validating": frozenset({"running", "failed", "canceled"}),
    "running": frozenset({"verifying", "failed", "canceled"}),
    "verifying": frozenset({"succeeded", "failed", "canceled"}),
    "failed": frozenset({"queued", "expired"}),
    "succeeded": frozenset({"expired"}),
    "canceled": frozenset({"expired"}),
    "expired": frozenset(),
}

#: Errors that may be retried automatically. Validation, policy and output
#: invariant failures are never retried: repeating them only wastes CPU.
TRANSIENT_ERROR_CODES: frozenset[str] = frozenset(
    {
        "INTERNAL",
        "PROCESSING_TIMEOUT",
        "STORAGE_UNAVAILABLE",
        "WORKER_CRASHED",
    }
)


def can_transition(current: str, target: str) -> bool:
    return target in ALLOWED_TRANSITIONS.get(current, frozenset())


def ensure_transition(current: str, target: str) -> None:
    """Raise ``ValueError`` for an illegal transition (programmer error)."""
    if not can_transition(current, target):
        raise ValueError(f"illegal job transition: {current} -> {target}")


def is_active(status: str) -> bool:
    return status in ACTIVE_STATUSES


def is_terminal(status: str) -> bool:
    return status in TERMINAL_STATUSES


def is_retryable(error_code: str | None, attempts: int, max_attempts: int) -> bool:
    """A failed job may be retried only for transient causes, with budget left."""
    if error_code is None:
        return False
    return error_code in TRANSIENT_ERROR_CODES and attempts < max_attempts


def should_auto_retry(error_code: str | None, attempts: int, max_attempts: int) -> bool:
    return is_retryable(error_code, attempts, max_attempts)
