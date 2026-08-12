"""Parse Shape Up pg_dump COPY blocks from a SQL file."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any


@dataclass
class ShapeUpPitch:
    id: int
    external_id: str | None
    title: str
    problem: str
    appetite: str
    solution_md: str | None
    rabbit_holes_md: str | None
    no_gos_md: str | None
    done_when_md: str | None
    status: str
    horizon_id: int


@dataclass
class ShapeUpBet:
    id: int
    pitch_id: int
    cycle_id: int
    decided_at: datetime
    decision: str
    circuit_breaker: str
    notes: str | None


@dataclass
class ShapeUpScope:
    id: int
    bet_id: int
    name: str
    description: str | None
    status: str
    sort_order: int


@dataclass
class ShapeUpSnapshot:
    pitches: dict[int, ShapeUpPitch] = field(default_factory=dict)
    bets: dict[int, ShapeUpBet] = field(default_factory=dict)
    scopes: dict[int, ShapeUpScope] = field(default_factory=dict)
    pitch_deps: dict[str, list[str]] = field(default_factory=dict)
    pitch_id_by_external: dict[str, int] = field(default_factory=dict)
    bets_by_pitch: dict[int, list[ShapeUpBet]] = field(default_factory=dict)
    scopes_by_bet: dict[int, list[ShapeUpScope]] = field(default_factory=dict)


_COPY_HEADER = re.compile(
    r"^COPY shapeup\.(\w+) \(([^)]+)\) FROM stdin;\s*$",
    re.MULTILINE,
)


def _parse_field(value: str) -> Any:
    if value == r"\N":
        return None
    return value


def _parse_ts(value: str | None) -> datetime:
    if value is None:
        return datetime.now(tz=UTC)
    # pg_dump: 2026-08-09 16:09:44.416446+00
    normalized = value.replace(" ", "T").replace("+00", "+00:00")
    if normalized.endswith("+00:00:00"):
        normalized = normalized[:-3]
    return datetime.fromisoformat(normalized)


def parse_copy_blocks(sql_text: str) -> dict[str, list[dict[str, Any]]]:
    """Return table name → list of row dicts from COPY sections."""
    tables: dict[str, list[dict[str, Any]]] = {}
    pos = 0
    while True:
        match = _COPY_HEADER.search(sql_text, pos)
        if not match:
            break
        table = match.group(1)
        columns = [c.strip() for c in match.group(2).split(",")]
        start = match.end()
        end = sql_text.find("\n\\.\n", start)
        if end == -1:
            break
        block = sql_text[start:end]
        rows: list[dict[str, Any]] = []
        for line in block.splitlines():
            if not line.strip():
                continue
            parts = line.split("\t")
            row = {
                col: _parse_field(parts[i]) if i < len(parts) else None
                for i, col in enumerate(columns)
            }
            rows.append(row)
        tables[table] = rows
        pos = end + 4
    return tables


def load_shapeup_snapshot(sql_path: str | bytes) -> ShapeUpSnapshot:
    """Load a Shape Up snapshot from a pg_dump SQL file."""
    text = sql_path if isinstance(sql_path, str) and "\n" in sql_path else None
    if text is None:
        from pathlib import Path

        text = Path(sql_path).read_text(encoding="utf-8")

    tables = parse_copy_blocks(text)
    snapshot = ShapeUpSnapshot()

    for row in tables.get("pitch", []):
        pitch = ShapeUpPitch(
            id=int(row["id"]),
            external_id=row.get("external_id"),
            title=row["title"] or "",
            problem=row["problem"] or "",
            appetite=(row.get("appetite") or "small_batch").lower(),
            solution_md=row.get("solution_md"),
            rabbit_holes_md=row.get("rabbit_holes_md"),
            no_gos_md=row.get("no_gos_md"),
            done_when_md=row.get("done_when_md"),
            status=(row.get("status") or "RAW").upper(),
            horizon_id=int(row["horizon_id"]),
        )
        snapshot.pitches[pitch.id] = pitch
        if pitch.external_id:
            snapshot.pitch_id_by_external[pitch.external_id] = pitch.id

    for row in tables.get("bet", []):
        bet = ShapeUpBet(
            id=int(row["id"]),
            pitch_id=int(row["pitch_id"]),
            cycle_id=int(row["cycle_id"]),
            decided_at=_parse_ts(row.get("decided_at")),
            decision=(row.get("decision") or "BET").upper(),
            circuit_breaker=(row.get("circuit_breaker") or "IN_PROGRESS").upper(),
            notes=row.get("notes"),
        )
        snapshot.bets[bet.id] = bet
        snapshot.bets_by_pitch.setdefault(bet.pitch_id, []).append(bet)

    for row in tables.get("scope", []):
        scope = ShapeUpScope(
            id=int(row["id"]),
            bet_id=int(row["bet_id"]),
            name=row["name"] or "",
            description=row.get("description"),
            status=(row.get("status") or "UNSTARTED").upper(),
            sort_order=int(row.get("sort_order") or 0),
        )
        snapshot.scopes[scope.id] = scope
        snapshot.scopes_by_bet.setdefault(scope.bet_id, []).append(scope)

    for row in tables.get("pitch_dependency", []):
        pitch_id = int(row["pitch_id"])
        dep_id = int(row["depends_on_pitch_id"])
        child = snapshot.pitches.get(pitch_id)
        parent = snapshot.pitches.get(dep_id)
        if child and child.external_id and parent and parent.external_id:
            snapshot.pitch_deps.setdefault(child.external_id, []).append(parent.external_id)

    for scopes in snapshot.scopes_by_bet.values():
        scopes.sort(key=lambda s: s.sort_order)

    return snapshot
