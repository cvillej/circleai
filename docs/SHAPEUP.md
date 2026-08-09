# Shape Up project tracking

Local Postgres + Alembic schema `shapeup` + CLI for planning repomagic using [Basecamp Shape Up](https://basecamp.com/shapeup) concepts (horizons, cycles, pitches, bets, scopes, hill chart). For a process overview and flow diagrams see [SHAPEUP_SDLC.md](./SHAPEUP_SDLC.md).

## Quick start

```bash
# 1. Configuration (required)
cp .env.example .env

# 2. Start Postgres (from repo root)
docker compose --env-file .env -f docker/compose.yml up -d

# 3. Python env
uv sync --extra dev

# 4. Migrate
uv run alembic upgrade head

# 5. Seed project plan (idempotent)
uv run repomagic-shapeup seed

# 6. Apply plan audit corrections (existing DBs; idempotent)
uv run repomagic-shapeup apply-audit

# 7. What’s next (primary)
uv run repomagic-shapeup next
uv run repomagic-shapeup status
```

Configuration is loaded from `.env` only. See [CONFIGURATION.md](./CONFIGURATION.md).

## What’s next (`next`)

**Agents and humans:** answer “what work is next?” with one command:

```bash
uv run repomagic-shapeup next
```

Output always includes:

| Field | Meaning |
|-------|---------|
| **Answer** | Product work in plain language (build/shape this scope or pitch) |
| **Gate** | Optional process step (`cycle activate` or `bet place`) — not the user-facing answer |
| **Mode** | `building_scopes` \| `activate_stopped` \| `place_bet` \| `shaping` \| `cooldown_hygiene` \| `idle` |
| **Why** | Rule-based reason (not chat history) |
| **Focus cycle / Pitch / Bet / Scope** | Context ids when relevant |
| **Blocked by** | Unfinished pitch dependencies |
| **Hygiene** | e.g. empty building cycles, ephemeral `cycle-test-*` still open |

Selection priority:

1. Open scopes on **IN_PROGRESS** H1 bets (any non-closed cycle; test cycles ranked last)
2. **STOPPED** bets whose pitch dependencies are all `DONE` → **Answer** = first open scope; **Gate** = activate cycle
3. **SHAPED** H1 pitches with deps met and no open bet → **Answer** = pitch work; **Gate** = place bet (do not auto-run)
4. Otherwise shaping / cooldown / idle with an explicit reason

**Agent UX:** answer with **Answer** (the work). Auto-run **Gate** only for `cycle activate` (unlock already-decided bets). Never auto-run `bet place`.

`cycle activate` moves the cycle to **building** and activates **only the next** deps-satisfied STOPPED bet on that cycle (same ordering as `next`), so pre-seeded backlog bets do not all unlock at once.

Pitch sequencing is stored in `shapeup.pitch_dependency` (seeded: P3←P1/P2, P4←P3; post-P7 conveyor **P14→P18→P19→P16→P17→P20** via `ensure_post_p7_backlog_plan`; post-P20 conveyor **P21→P22→P23** via `ensure_post_p20_backlog_plan`). Add edges with `pitch depend --pitch P3 --on P1`.

`status` uses the same **focus cycle** helper as `next` (actionable work preferred over empty BUILDING/test cycles).

## Horizons

| Code | Meaning |
|------|---------|
| H1 | Committed now |
| H2 | Shaped / next betting table |
| H3 | Strategic intent (not a backlog) |

## CLI overview

| Command | Purpose |
|---------|---------|
| `repomagic-shapeup next` | **Deterministic “what’s next”** (primary SoT) |
| `repomagic-shapeup cycle current` | Focus / active cycle |
| `repomagic-shapeup cycle list` | All cycles |
| `repomagic-shapeup cycle create --name … --starts-on … --ends-on … --phase shaping` | Create a cycle |
| `repomagic-shapeup cycle set-phase --name … --phase building` | Set cycle phase |
| `repomagic-shapeup cycle activate --name …` | Building + activate STOPPED bets |
| `repomagic-shapeup status` | In-progress H1 bets on focus cycle |
| `repomagic-shapeup pitch list` | Pitches (optional `--horizon H1`) |
| `repomagic-shapeup pitch show P0` | Pitch detail |
| `repomagic-shapeup pitch depend --pitch P3 --on P1` | Record pitch dependency |
| `repomagic-shapeup pitch set-horizon --external-id H2-dual-store --horizon H1` | Move pitch between horizons |
| `repomagic-shapeup bet place --pitch P3 --cycle cycle-2` | Place a bet |
| `repomagic-shapeup bet ship --pitch P1` | Mark in-progress bet shipped |
| `repomagic-shapeup scope add --pitch P0 --name "..."` | Add scope to active bet |
| `repomagic-shapeup scope done --scope-id 1` | Mark scope complete |
| `repomagic-shapeup scope close 1 --note "…"` | Mark done + optional decision + show next work |
| `repomagic-shapeup scope close-from-commit-msg PATH` | Close scopes from `Closes-Scope:` trailers (git hook) |
| `repomagic-shapeup hooks install` | Set `core.hooksPath` to `.githooks` |
| `repomagic-shapeup doctor` | Report plan desync **errors** only (non-zero exit if findings) |
| `repomagic-shapeup audit` | Full audit: errors + warnings across DB and docs; `--strict` elevates warnings |
| `repomagic-shapeup hill update --scope-id 1 --phase uphill` | Record hill movement |
| `repomagic-shapeup decision record ...` | Append decision log entry |
| `repomagic-shapeup decision list --scope-id 1` | List decision log entries for debugging closeout |
| `repomagic-shapeup seed` | Load repomagic plan (P0–P4) + default deps |
| `repomagic-shapeup apply-audit` | Apply plan audit corrections (idempotent) |

## Python API

```python
from repomagic.shapeup.db import session_scope
from repomagic.shapeup.service import ShapeUpService

with session_scope() as session:
    svc = ShapeUpService(session)
    rec = svc.whats_next()
    print(rec.mode, rec.work, rec.gate)
    summary = svc.status()
```

## Conventions

See [AGENT_NOTES.md](./AGENT_NOTES.md) for schema layout, 3NF policy, and agent rules.

Schema reference: [`schema/shapeup/`](../schema/shapeup/).

## Cycle rhythm

Default: **6 weeks building + 2 weeks cool-down**. Adjust dates per row in `shapeup.cycle`.

## Seeded plan

After `seed`, the DB contains:

- **P0** — tracking substrate (shipped on `cycle-0-substrate`)
- **P1, P2** — eval suite + MVP doc (shipped on `cycle-1-eval-mvp`)
- **P3** — thin Go tracer (shipped on `cycle-2-tracer-shaping`)
- **P4** — FastAPI pack (shipped on `cycle-2-tracer-shaping`)
- **H2-dual-store** — dual store completion (shaped on `cycle-3-dual-store`; pitch external id `H2-dual-store`, horizon H1; shaping done)
- **P5** — dual store build (shipped on `cycle-4-dual-store-build`; scopes 37–45 complete)
- **P6** — dual-store product proof (shipped on `cycle-5-product-proof`; scopes 59–60 complete)
- **P7** — Go R3 path-fidelity closeout (shipped on `cycle-6-r3-path-fidelity`; scopes 75–77 complete)
- **H3** — long-term vision pitches

Source of truth is the database, not markdown roadmaps.

## Testing vs planning database

Shape Up integration tests use a **transactional rollback fixture** (`shapeup_session` in `tests/conftest.py`) so pytest never commits scope/bet mutations to the planning database. Do not point pytest at a Postgres instance you rely on for live `next` / closeout unless that isolation is in place.

## Agent conventions

| Step | Rule / doc |
|------|------------|
| What's next | [`.cursor/rules/shapeup-whats-next.mdc`](../.cursor/rules/shapeup-whats-next.mdc) |
| Plan review before closeout | [`.cursor/rules/shapeup-plan-review.mdc`](../.cursor/rules/shapeup-plan-review.mdc) |
| Scope closeout + verify `next` (via `Closes-Scope` trailer or manual `scope close`) | [`.cursor/rules/shapeup-scope-closeout.mdc`](../.cursor/rules/shapeup-scope-closeout.mdc) |
| Reconcile plan desync | `repomagic-shapeup audit` (full) or `doctor` (errors only) |
| Agent notes | [AGENT_NOTES.md](./AGENT_NOTES.md) |

Endgame order: **tests green → plan review → git commit with `Closes-Scope: N` → hook closes + verify `next` → push**. Install hooks: `uv run repomagic-shapeup hooks install`.
