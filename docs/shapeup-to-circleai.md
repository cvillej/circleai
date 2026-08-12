# Shape Up → CircleAI migration mapping

One-way export from Postgres schema `shapeup` (predecessor Shape Up SDLC) into git-native `.circleai/` RepoPlan (CircleAI SDLC). Tracked as **C16** in [impl-plan.md](../impl-plan.md).

**Source dump:** [backup/circleai_20260809_191146.sql](../backup/circleai_20260809_191146.sql) (Alembic revision `002`, captured 2026-08-09).

**Target repo:** [repomagic](https://github.com/cvillej/repomagic) — product code lives there; plan SOR lives in **that** repo's `.circleai/`.

---

## Old schema (`shapeup`)

| Table | Role |
|-------|------|
| `horizon` | H1 / H2 / H3 time horizons |
| `cycle` | Calendar cycles (`shaping` / `building` / `cooldown` / `closed`) |
| `pitch` | Work bets with appetite + shaped markdown fields |
| `pitch_dependency` | Conveyor ordering constraints |
| `bet` | Cycle placement + decision + circuit breaker |
| `scope` | Session-sized units on a bet |
| `hill_update` | Partial progress (uphill/downhill %) |
| `decision_log` | Free-form process notes |

CircleAI **does not** carry horizons, cycles, appetite, hill charts, or Postgres-as-SOR forward. See [circleai-sdlc.md](circleai-sdlc.md) § Explicitly out.

---

## Snapshot at backup time (2026-08-09)

| Item | Value |
|------|-------|
| Active cycle | `cycle-9-post-p20-backlog` (`BUILDING`) |
| Active bet | **P21** Neo4j `:IMPORTS` — pitch `BET`, circuit breaker `IN_PROGRESS` |
| P21 scopes | 975–977 `DONE`; **978 `UNSTARTED`** (docs closeout) |
| Next shaped | **P22** Labeler fleet, **P23** NestJS R7 — bets `STOPPED` |
| Strategic | **H3-vision** shaped (not on conveyor) |
| Killed | **H3-barium** |
| Dropped | `PT-activate` test pitch |

Product code for P21 scopes 975–977 was already shipped in repomagic; slice **978** is the remaining docs closeout.

Conveyor after P21 ships: **P22 → P23**.

---

## Field mapping

| Shape Up | CircleAI | Rule |
|----------|----------|------|
| `pitch.external_id` | pitch id | Stable ids (`P21`, `P22`, …) |
| `pitch.status = DONE` | `shipped` | Historical bets |
| `pitch.status = BET` + bet `IN_PROGRESS` | `active` | P21 only |
| `pitch.status = SHAPED` + bet `STOPPED` | `shaped` | P22, P23, H3-vision |
| `pitch.status = KILLED` | `cut` | H3-barium |
| `problem`, `solution_md`, rabbit holes, no-gos, done-when | pitch fields | Direct copy |
| `pitch_dependency` | `deps` | Conveyor edges preserved |
| `scope` on active pitch | `SliceRecord` + `backlog_order` | P21: 975–977 `done`, 978 `open` |
| `scope` on shaped pitches | `SliceRecord` only | P22/P23 slices `open`; not in active backlog |
| Historical scopes (shipped pitches) | omitted from live slices | Avoid ~150 dispatch-irrelevant rows |
| `circuit_breaker`, hill, cycle, horizon, appetite | dropped | Documented here only |
| `decision_log` | not copied | Closed CircleAI event catalog; one bootstrap `escape_hatch_repair` entry |
| ADRs | none | Shape Up had no ADR registry |
| Dispatch | `await_dispatch`, no arm, no claim | Human must `arm_dispatch`; no invented state |

### Pitch queue order

Head = next work after current active bet context:

1. `P21` (active)
2. `P22`, `P23`, `H3-vision` (shaped conveyor + strategic)
3. Shipped `P0`–`P20` + `H2-dual-store` (historical)
4. `H3-barium` (cut)

`P22`/`P23` precede `H3-vision` so H3 is not the default next-bet target.

### Slice id convention

Shape Up scope numeric ids become CircleAI slice ids as strings (`"978"`, `"979"`, …).

---

## Postgres after migration

| Store | Role |
|-------|------|
| **repomagic `.circleai/`** | **Authoritative** RepoPlan |
| **`circleai` schema** | Issues + MCP working store (hydrates from git on `orient`) |
| **`shapeup` schema** | Optional archive for `repomagic-shapeup` diffing — not agent dispatch |

---

## CLI

```bash
uv run circleai migrate-shapeup \
  --dump backup/circleai_20260809_191146.sql \
  --repo /path/to/repomagic \
  --commit
```

Writes `.circleai/` under `--repo`. With `--commit`, creates one SOR git commit (Policy A: `.circleai/` only).

Does **not** replay historical gates through MCP. Bootstrap write + optional SOR commit satisfies C16: no silent invention of arm/claim state.

---

## Agent handoff

After migration and human `arm_dispatch`:

1. `orient` → `await_dispatch`, active pitch **P21**, candidate slice **978**
2. Human `arm-dispatch`
3. Agent `start_slice` → docs closeout (DELIVERY_AND_GAPS, ARCHITECTURE, CHARTER, GRAPH_SCHEMA)
