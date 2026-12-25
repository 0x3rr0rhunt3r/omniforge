"""Job state machine and retry policy."""

from __future__ import annotations

from itertools import pairwise

import pytest

from app.domain import state


def test_every_status_is_covered_by_the_transition_table() -> None:
    assert set(state.ALLOWED_TRANSITIONS) == set(state.ALL_STATUSES)


def test_queued_can_only_advance_to_validating_cancel_or_fail() -> None:
    assert state.can_transition("queued", "validating")
    assert state.can_transition("queued", "canceled")
    assert not state.can_transition("queued", "succeeded")
    assert not state.can_transition("queued", "running")


def test_happy_path_is_walkable() -> None:
    path = ["queued", "validating", "running", "verifying", "succeeded"]
    for current, target in pairwise(path):
        state.ensure_transition(current, target)


def test_terminal_states_do_not_move_except_expiry() -> None:
    for terminal in ("succeeded", "failed", "canceled"):
        assert state.can_transition(terminal, "expired")
        assert not state.can_transition(terminal, "running")
    assert not state.can_transition("expired", "queued")


def test_illegal_transition_raises() -> None:
    with pytest.raises(ValueError, match="illegal job transition"):
        state.ensure_transition("expired", "queued")


def test_retry_requires_a_transient_code_and_budget() -> None:
    assert state.is_retryable("INTERNAL", attempts=1, max_attempts=3)
    assert state.is_retryable("PROCESSING_TIMEOUT", attempts=2, max_attempts=3)
    assert not state.is_retryable("INTERNAL", attempts=3, max_attempts=3)
    assert not state.is_retryable("FILE_CORRUPT", attempts=1, max_attempts=3)
    assert not state.is_retryable(None, attempts=1, max_attempts=3)


def test_active_and_terminal_partition_the_status_set() -> None:
    assert set(state.ACTIVE_STATUSES).isdisjoint(state.TERMINAL_STATUSES)
    assert set(state.ACTIVE_STATUSES) | set(state.TERMINAL_STATUSES) == set(state.ALL_STATUSES)
