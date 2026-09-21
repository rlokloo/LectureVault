from __future__ import annotations

import pytest


@pytest.hookimpl(trylast=True)
def pytest_terminal_summary(terminalreporter, exitstatus, config) -> None:
    """Always show explicit pass/skip/fail/error counts, even under -qq."""
    stats = terminalreporter.stats
    passed = len(stats.get("passed", ()))
    skipped = len(stats.get("skipped", ()))
    failed = len(stats.get("failed", ()))
    errors = len(stats.get("error", ()))
    terminalreporter.write_line(
        f"LectureVault test summary: {passed} passed, {skipped} skipped, "
        f"{failed} failed, {errors} errors"
    )
