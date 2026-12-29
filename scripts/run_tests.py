#!/usr/bin/env python3
"""Run the test suite for CI, tolerating "no tests collected" for now.

The application tests are added by the main rewrite branch. Until then pytest
exits with code 5 ("no tests collected") when the tests/ directory is empty or
missing. Every other non-zero exit code is a real failure and is propagated.

Usage (from the project environment)::

    uv run --extra pack python scripts/run_tests.py
"""

from __future__ import annotations

import subprocess
import sys

PYTEST_NO_TESTS_COLLECTED = 5


def main() -> int:
    command = [sys.executable, "-m", "pytest"]
    print("+ " + " ".join(command), flush=True)
    exit_code = subprocess.call(command)
    if exit_code == PYTEST_NO_TESTS_COLLECTED:
        print(
            "[run_tests] pytest exited with code 5 (no tests collected); "
            "treating that as a pass because the test suite is not populated yet.",
            flush=True,
        )
        return 0
    if exit_code != 0:
        print(f"[run_tests] pytest failed with exit code {exit_code}", file=sys.stderr, flush=True)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
