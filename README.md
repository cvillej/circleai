# CircleAI

Bet-driven, HITL SDLC control plane for coding agents. Agents call a per-repo MCP server, receive a **WorkOrder**, implement or wait on human gates, and close with evidence. **RepoPlan source of record is git** under `.circleai/` — never Postgres.

Normative contract: [docs/circleai-sdlc.md](docs/circleai-sdlc.md). Agent onboarding: [docs/agent-intro.md](docs/agent-intro.md). Agent rules: [docs/agent-circleai.md](docs/agent-circleai.md).

## Quick start

```bash
cp .env.example .env
docker compose --env-file .env -f docker/compose.yml up -d
uv sync --extra dev
uv run alembic upgrade head
uv run circleai hooks install
```

Postgres (`DATABASE_URL`) is **required** for MCP mutators and the working store. Bring up Compose and migrate before running `circleai-mcp`:

```bash
docker volume create docker_circleai_pgdata   # first time only
docker compose --env-file .env -f docker/compose.yml up -d
uv run alembic upgrade head
```

`orient` alone can run without Postgres for a read-only smoke check, but agents need `DATABASE_URL` for shaping, claims, and apply.

## Human CLI

The `circleai` CLI injects `actor=human` for HITL edges:

```bash
uv run circleai orient
uv run circleai arm-dispatch --expected-revision 0
uv run circleai resolve-gate --expected-revision 1 --approval-id <id> --resolution approve
uv run circleai fix-tree
uv run circleai issue list
uv run circleai issue accept <uuid>
uv run circleai issue complete <uuid>
```

## MCP server (agents)

Run stdio MCP from the **git repo root**:

```bash
uv run circleai-mcp
```

Full setup walkthrough: [docs/install-configure-use.md](docs/install-configure-use.md). Example Cursor config: [docs/examples/mcp.cursor.json](docs/examples/mcp.cursor.json).

Agents MUST follow [docs/agent-intro.md](docs/agent-intro.md) and [docs/agent-circleai.md](docs/agent-circleai.md): `orient` before product work; never call human-only edges (`arm_dispatch`, `resolve_gate`, `fix_tree`, `issue_accept`, `issue_complete`).

## Git hooks

Install the commit-msg hook (trailer and hygiene policy):

```bash
uv run circleai hooks install
```

This sets `core.hooksPath=.githooks`. The hook calls `circleai-hook` and shares validation logic with CI:

- Rejects a **wrong** `CircleAI-Slice` trailer when present (must match the claimed slice).
- When **no active bet**, rejects non-hygiene product paths (default: `docs/**`, root `*.md`; `.circleai/**` SOR commits always allowed).
- Intermediate product commits may omit the trailer; MCP `complete_slice` still requires evidence per SDLC.

## Persistence

| Store | Holds | Authority |
|-------|-------|-----------|
| **Git** (`.circleai/`) | RepoPlan: pitches, slices, approvals, dispatch, ADRs, decision log, revision | **Authoritative** |
| **Postgres** (`circleai` schema) | Issues: bug / change / feature with requested / accepted / completed dates (3NF) | **Supporting only** |

Issues are orthogonal to bet/slice dispatch. Agents file issues via MCP; humans accept and complete via CLI or MCP with `actor=human`.

## Docs

- [docs/agent-intro.md](docs/agent-intro.md) — agent onboarding (Cursor pack, WorkOrder, apply protocol)
- [docs/install-configure-use.md](docs/install-configure-use.md) — install, Cursor MCP, first-use walkthrough, testing research
- [install-impl.md](install-impl.md) — Cursor plugin distribution work board
- [docs/circleai-sdlc.md](docs/circleai-sdlc.md) — state machines, WorkOrder priority, transition catalog
- [docs/agent-circleai.md](docs/agent-circleai.md) — agent and host rules
- [docs/design/infra.md](docs/design/infra.md) — stack and developer loop
- [docs/design/ddd.md](docs/design/ddd.md) — bounded contexts
- [docs/design/c4-design.md](docs/design/c4-design.md) — containers and components
- [impl-plan.md](impl-plan.md) — implementation work board

## Shape Up predecessor

This repo also ships the extracted Shape Up Postgres CLI (`repomagic-shapeup`) from [repomagic](https://github.com/cvillej/repomagic). It is a **separate** predecessor; CircleAI RepoPlan SOR is `.circleai/` only.

```bash
uv run repomagic-shapeup seed
uv run repomagic-shapeup next
```

Optional one-way migration from Shape Up Postgres to `.circleai/` is tracked as C16 in [impl-plan.md](impl-plan.md).

```bash
uv run circleai migrate-shapeup backup/circleai_20260809_191146.sql --repo /path/to/repomagic --commit
```

See [docs/shapeup-to-circleai.md](docs/shapeup-to-circleai.md).

## Import Shape Up data

After migrating an empty database, restore shapeup data exported from repomagic:

```bash
psql "$DATABASE_URL" -f dumps/shapeup_data_YYYYMMDD_HHMMSS.sql
```

Export from repomagic (non-destructive):

```bash
./scripts/dump_shapeup_data.sh
```
