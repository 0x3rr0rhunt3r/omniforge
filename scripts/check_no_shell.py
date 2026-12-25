#!/usr/bin/env python3
"""Guard against shell injection: fail if code can reach a shell.

Run from CI and locally. Exit code 1 means at least one forbidden pattern was
found; the offending path and line are printed.

Allow a deliberate exception on a single line with the marker:

    subprocess.run(argv, check=True)  # shell-guard: allow
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

# (pattern, human label). Keep this list small and unambiguous.
PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bshell\s*=\s*True\b"), "shell=True"),
    (re.compile(r"\bos\.system\s*\("), "os.system()"),
    (re.compile(r"\bos\.popen\s*\("), "os.popen()"),
    (re.compile(r"\bcommands\.getoutput\s*\("), "commands.getoutput()"),
    (re.compile(r"\bchild_process\.exec\s*\("), "child_process.exec()"),
    (re.compile(r"\bchild_process\.execSync\s*\("), "child_process.execSync()"),
    (re.compile(r"\bexecSync\s*\("), "execSync()"),
    (re.compile(r"\bshell\s*:\s*true\b"), "shell: true"),
]

SCANNED_SUFFIXES = {".py", ".ts", ".tsx", ".js", ".mjs", ".cjs"}

EXCLUDED_DIRS = {
    ".git",
    ".next",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    "__pycache__",
    "build",
    "coverage",
    "dist",
    "node_modules",
    "playwright-report",
    "test-results",
    "var",
    "venv",
}

ALLOW_MARKER = "shell-guard: allow"


def find_violations(root: Path) -> list[tuple[Path, int, str]]:
    """Return ``(relative path, line number, label)`` for every violation."""
    root = root.resolve()
    findings: list[tuple[Path, int, str]] = []
    self_path = Path(__file__).resolve()

    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix not in SCANNED_SUFFIXES:
            continue
        try:
            relative = path.relative_to(root)
        except ValueError:  # pragma: no cover - only if root is a file
            continue
        if any(part in EXCLUDED_DIRS for part in relative.parts):
            continue
        if path.resolve() == self_path:
            continue

        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue

        for number, line in enumerate(text.splitlines(), start=1):
            if ALLOW_MARKER in line:
                continue
            for pattern, label in PATTERNS:
                if pattern.search(line):
                    findings.append((relative, number, label))
                    break

    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Reject shell-based subprocess invocation.")
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="Repository root to scan (default: the parent of this script).",
    )
    args = parser.parse_args(argv)

    findings = find_violations(args.root)
    if not findings:
        print(f"shell-guard: clean ({args.root})")
        return 0

    print(f"shell-guard: {len(findings)} violation(s) found", file=sys.stderr)
    for path, line, label in findings:
        print(f"  {path}:{line}: {label}", file=sys.stderr)
    print(
        "\nUse an argument array instead of a shell string. If a finding is a false "
        f"positive, add '{ALLOW_MARKER}' to that line.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
