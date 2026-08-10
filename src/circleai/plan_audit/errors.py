"""Audit violation and report types for RepoPlan end-state checks."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AuditViolation:
    """Single invariant violation from a PlanAuditor or related check."""

    check: str
    message: str
    path: str | None = None


@dataclass(frozen=True)
class AuditReport:
    """Aggregate audit outcome; empty violations means clean."""

    violations: tuple[AuditViolation, ...]

    @property
    def ok(self) -> bool:
        return not self.violations

    def assert_clean(self) -> None:
        if self.violations:
            lines = "\n".join(f"  [{v.check}] {v.message}" for v in self.violations)
            raise AssertionError(f"Audit failed with {len(self.violations)} violation(s):\n{lines}")
