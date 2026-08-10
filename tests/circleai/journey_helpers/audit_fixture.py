"""PlanAuditor fixtures for C14 contract tests and journey tests (T02+)."""

from __future__ import annotations

from pathlib import Path

import pytest

from circleai.plan_audit import PlanAuditor


@pytest.fixture
def assert_plan_consistent(temp_git_repo: Path):
    """Teardown hook: assert RepoPlan SOR invariants after a test body runs."""
    yield
    PlanAuditor(temp_git_repo).assert_clean()
