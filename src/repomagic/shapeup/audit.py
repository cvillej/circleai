"""Shape Up audit — cross-check Postgres state against docs and closeout evidence."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from repomagic.shapeup.models import (
    Bet,
    BetDecision,
    CircuitBreaker,
    Cycle,
    CyclePhase,
    DecisionLog,
    HillUpdate,
    Scope,
    ScopeStatus,
)

_P3_SCOPE_IN_STRIKETHROUGH_PARENS = re.compile(r"~~.*?\(P3 scope (\d+)\)~~")
_P3_SCOPE_STRIKETHROUGH = re.compile(r"~~P3 scope (\d+)~~")
_SHAPING_ARTIFACT_HEADER = re.compile(r"This is a shaping artifact \(P3 scope (\d+)\)")

_ARCHITECTURE_NAME_SCOPE_MAP: tuple[tuple[str, int], ...] = (
    ("MCP tool families", 16),
    ("Entry/sink discovery model", 17),
    ("Stage interface contracts", 22),
)

_STALE_SHAPING_DOC_PATHS = (
    "MCP_TOOL_CONTRACT.md",
    "ENTRY_SINK_DISCOVERY.md",
    "STAGE_IR.md",
)


@dataclass(frozen=True)
class AuditFinding:
    kind: str
    severity: str
    message: str
    scope_id: int | None = None


def default_docs_root() -> Path:
    return Path(__file__).resolve().parents[3] / "docs"


def parse_docs_done_scope_ids(text: str, *, doc_path: str = "") -> set[int]:
    """Extract scope ids marked done in markdown text."""
    found: set[int] = set()
    for pattern in (_P3_SCOPE_IN_STRIKETHROUGH_PARENS, _P3_SCOPE_STRIKETHROUGH):
        found.update(int(scope_id) for scope_id in pattern.findall(text))

    if doc_path.endswith("ARCHITECTURE.md"):
        for prefix, scope_id in _ARCHITECTURE_NAME_SCOPE_MAP:
            for line in text.splitlines():
                if "~~" not in line or prefix not in line:
                    continue
                if re.search(rf"~~[^~]*{re.escape(prefix)}[^~]*~~", line):
                    found.add(scope_id)
    return found


def parse_docs_done_scope_ids_from_root(docs_root: Path) -> dict[int, list[str]]:
    """Return scope id -> doc paths that mark it done."""
    result: dict[int, list[str]] = {}
    if not docs_root.is_dir():
        return result
    for md_path in sorted(docs_root.glob("*.md")):
        rel = f"docs/{md_path.name}"
        for scope_id in parse_docs_done_scope_ids(
            md_path.read_text(encoding="utf-8"),
            doc_path=md_path.name,
        ):
            result.setdefault(scope_id, []).append(rel)
    return result


def parse_stale_shaping_artifact_scope_ids(text: str) -> set[int]:
    return {int(scope_id) for scope_id in _SHAPING_ARTIFACT_HEADER.findall(text)}


def audit_shapeup(
    session: Session,
    *,
    docs_root: Path | None = None,
    strict: bool = False,
) -> list[AuditFinding]:
    """Run full Shape Up audit; errors block doctor, warnings are advisory."""
    root = docs_root or default_docs_root()
    findings: list[AuditFinding] = []

    shaped_or_built = session.scalars(
        select(DecisionLog).where(
            DecisionLog.subject_type == "scope",
            DecisionLog.kind.in_(("shaped", "built")),
        )
    ).all()
    for entry in shaped_or_built:
        scope = session.get(Scope, entry.subject_id)
        if scope is None:
            continue
        if scope.status == ScopeStatus.UNSTARTED:
            findings.append(
                AuditFinding(
                    kind="decision_without_done",
                    severity="error",
                    message=(
                        f"Scope {scope.id} ({scope.name}) has decision "
                        f"{entry.kind!r} but status is unstarted"
                    ),
                    scope_id=scope.id,
                )
            )

    for scope in session.scalars(select(Scope)).all():
        latest = session.scalar(
            select(HillUpdate)
            .where(HillUpdate.scope_id == scope.id)
            .order_by(HillUpdate.recorded_at.desc(), HillUpdate.id.desc())
            .limit(1)
        )
        if latest is None:
            continue
        if latest.position_pct == 100 and scope.status != ScopeStatus.DONE:
            findings.append(
                AuditFinding(
                    kind="hill_done_status_mismatch",
                    severity="error",
                    message=(
                        f"Scope {scope.id} ({scope.name}) has hill at 100% "
                        f"but status is {scope.status.value}"
                    ),
                    scope_id=scope.id,
                )
            )

    for cycle in session.scalars(
        select(Cycle).where(Cycle.phase == CyclePhase.BUILDING)
    ).all():
        if cycle.name.startswith("cycle-test-"):
            continue
        in_progress = session.scalar(
            select(Bet.id)
            .where(
                Bet.cycle_id == cycle.id,
                Bet.decision == BetDecision.BET,
                Bet.circuit_breaker == CircuitBreaker.IN_PROGRESS,
            )
            .limit(1)
        )
        if in_progress is None:
            findings.append(
                AuditFinding(
                    kind="empty_building_cycle",
                    severity="error",
                    message=(
                        f"Building cycle {cycle.name} has no in-progress bets "
                        "— cooldown or activate work"
                    ),
                )
            )

    docs_done = parse_docs_done_scope_ids_from_root(root)
    for scope_id, doc_paths in sorted(docs_done.items()):
        scope = session.get(Scope, scope_id)
        if scope is None:
            continue
        if scope.status != ScopeStatus.DONE:
            doc_list = ", ".join(doc_paths)
            findings.append(
                AuditFinding(
                    kind="docs_done_status_unclosed",
                    severity="error",
                    message=(
                        f"Scope {scope.id} ({scope.name}) is marked done in "
                        f"{doc_list} but status is {scope.status.value} "
                        f"— run scope close {scope.id}"
                    ),
                    scope_id=scope.id,
                )
            )

    for scope in session.scalars(select(Scope)).all():
        if scope.status != ScopeStatus.DONE:
            continue
        has_closeout_decision = session.scalar(
            select(DecisionLog.id)
            .where(
                DecisionLog.subject_type == "scope",
                DecisionLog.subject_id == scope.id,
                DecisionLog.kind.in_(("shaped", "built")),
            )
            .limit(1)
        )
        if has_closeout_decision is None:
            findings.append(
                AuditFinding(
                    kind="scope_done_without_decision",
                    severity="warning" if not strict else "error",
                    message=(
                        f"Scope {scope.id} ({scope.name}) is done but has no "
                        f"shaped/built decision — backfill with decision record"
                    ),
                    scope_id=scope.id,
                )
            )

    if root.is_dir():
        for doc_name in _STALE_SHAPING_DOC_PATHS:
            doc_path = root / doc_name
            if not doc_path.is_file():
                continue
            text = doc_path.read_text(encoding="utf-8")
            for scope_id in parse_stale_shaping_artifact_scope_ids(text):
                scope = session.get(Scope, scope_id)
                if scope is None or scope.status != ScopeStatus.DONE:
                    continue
                findings.append(
                    AuditFinding(
                        kind="docs_narrative_stale",
                        severity="warning" if not strict else "error",
                        message=(
                            f"docs/{doc_name} still says 'shaping artifact' for "
                            f"scope {scope_id} ({scope.name}) which is done"
                        ),
                        scope_id=scope_id,
                    )
                )

    return findings


def audit_errors(findings: list[AuditFinding]) -> list[AuditFinding]:
    return [finding for finding in findings if finding.severity == "error"]
