"""Repository-wide safety gate: no shell-based subprocess invocation."""

from __future__ import annotations

from pathlib import Path

from scripts.check_no_shell import find_violations

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_no_shell_invocation_anywhere() -> None:
    findings = find_violations(REPO_ROOT)

    assert findings == [], "shell-based invocation found:\n" + "\n".join(
        f"{path}:{line}: {label}" for path, line, label in findings
    )
