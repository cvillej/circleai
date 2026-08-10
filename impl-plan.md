# CircleAI Implementation Plan

Executable work board for CircleAI v1. Check off one chunk at a time. Each chunk is sized for a single AI agent session / focused PR.

**Normative authority (do not invent process rules):**

- [docs/circleai-sdlc.md](docs/circleai-sdlc.md) — state machines, transition tables, WorkOrder priority, SOR layout
- [docs/design/ddd.md](docs/design/ddd.md) — bounded contexts and ownership
- [docs/design/c4-design.md](docs/design/c4-design.md) — containers and in-process components
- [docs/design/infra.md](docs/design/infra.md) — Python / MCP / git SOR stack

**Follow-on pivot (after v1 foundation):** [sync-impl.md](sync-impl.md) — Postgres working store + agent-apply protocol (chunks S00–S12). RepoPlan **authoritative** state stays in git; PG holds a non-authoritative working cache.

When a transition, guard, or invariant is unclear, **cite the SDLC table**. Narrative in this file is guidance only.

---

## How to use

1. Work chunks in order (`C00` → `C16`, plus `C00b` / `C11b`). Do not start a chunk until its prerequisites are checked off.
2. One chunk active at a time. Mark `- [ ]` → `- [x]` only when **Acceptance** passes.
3. Agents MUST NOT fire human-only edges as `actor=agent` in production paths; tests may simulate `actor=human`.
4. Keep existing Shape Up Postgres code (`src/repomagic/shapeup/`) intact until **C16**. CircleAI **RepoPlan SOR is `.circleai/` only** — authoritative pitch/slice/approval state never lives in Postgres (a non-authoritative MCP working store is allowed; see [sync-impl.md](sync-impl.md)).
5. Out of v1 (do not build): sealed vault, ADR auto-resolve allowlists, capacity dial, remote multi-tenant MCP auth, harder publish gate (Policy B: unpushed warns, does not block arm).

---

## Architecture snapshot

```mermaid
flowchart TB
  TransitionApi[TransitionApi]
  Orientation[Orientation]
  Betting[Betting]
  Consent[Consent]
  Dispatch[Dispatch]
  Execution[Execution]
  Knowledge[Knowledge]
  ProcessMemory[ProcessMemory]
  PlanIntegrity[PlanIntegrity]
  GitSorAdapter[GitSorAdapter]
  Issues[Issues]
  Postgres[(Postgres)]

  TransitionApi --> Orientation
  TransitionApi --> Betting
  TransitionApi --> Consent
  TransitionApi --> Dispatch
  TransitionApi --> Execution
  TransitionApi --> Knowledge
  TransitionApi --> PlanIntegrity
  TransitionApi --> Issues

  Orientation --> Betting
  Orientation --> Consent
  Orientation --> Dispatch
  Orientation --> Execution
  Orientation --> Knowledge
  Orientation --> PlanIntegrity

  PlanIntegrity --> GitSorAdapter
  Orientation --> GitSorAdapter
  Issues --> Postgres
```

**Consistency root (RepoPlan):** one `RepoPlan` + monotonic `revision`. Modules are in-process BCs, not microservices. Durable success = mutator returns `file_bundle` → agent or CLI applies bytes under `.circleai/` → one SOR git commit → verify → revision bump. See [sync-impl.md](sync-impl.md) for the agent-apply protocol.

**Supporting store (Issues):** Postgres schema for agent/human-reported issues (bug / change / feature). **Not** RepoPlan SOR. MCP exposes create/list/lifecycle tools; lifecycle dates drive status.

**Stack (locked):** Python 3.12+, `uv`, official `mcp` SDK (stdio), Pydantic v2, Typer CLI, subprocess `git` via `GitSorAdapter`. Postgres 16 via Docker Compose for **issues**, Shape Up predecessor / migration, and the **non-authoritative MCP working store** ([sync-impl.md](sync-impl.md)). SQLAlchemy 2 + **Alembic** for all Postgres schema changes.

---

## Postgres modeling standards

Applies to every CircleAI Postgres schema (issues now; any future non-SOR tables):

1. **Prefer 3NF** — no redundant derived columns as authority; lookup tables for closed classifications; one fact per place. Denormalize only with an explicit, documented exception.
2. **Alembic is mandatory** — all DDL lands as Alembic revisions under `alembic/versions/`; no hand-applied schema drift. Reuse the existing Alembic setup; new objects live in a **separate PostgreSQL schema** from `shapeup`.
3. **RepoPlan stays in git** — pitches, slices, approvals, dispatch, ADRs, decision log, revision/manifest MUST NOT be **authoritative** in Postgres. A non-authoritative MCP working store (session/cache, pending apply, crash recovery) is defined in [sync-impl.md](sync-impl.md); git wins on conflict.

### Issues domain (supporting)

Agents ask the MCP server to **report a bug**, **request a change**, or **request a new feature**. Rows are **issues** with:

| Field | Rule |
|-------|------|
| **type** | Closed enum / lookup: `bug` \| `change` \| `feature` |
| **requested_at** | Set on create (NOT NULL) |
| **accepted_at** | Set when human accepts; NULL until then |
| **completed_at** | Set when done; NULL until then |

**Lifecycle status (derived, do not store a redundant status column unless justified):**

| Status | Derivation |
|--------|------------|
| `requested` | `accepted_at IS NULL` AND `completed_at IS NULL` |
| `accepted` | `accepted_at IS NOT NULL` AND `completed_at IS NULL` |
| `completed` | `completed_at IS NOT NULL` |

**Date invariants:** `requested_at` ≤ `accepted_at` ≤ `completed_at` when the later timestamps are set. Completing without accept is rejected (must accept first).

**Indicative 3NF layout** (refine in **C00b**; names may adjust):

```text
PostgreSQL schema: circleai   (separate from shapeup)

circleai.issue_type
  code  PK  text   -- 'bug' | 'change' | 'feature'
  label text NOT NULL

circleai.issue
  id            PK uuid
  type_code     FK → issue_type.code
  title         text NOT NULL
  description   text NOT NULL DEFAULT ''
  requested_at  timestamptz NOT NULL
  accepted_at   timestamptz NULL
  completed_at  timestamptz NULL
  reporter_actor      text NULL      -- 'agent' | 'human'
  reporter_session_id text NULL      -- host session_id when agent-filed
  CHECK (accepted_at IS NULL OR accepted_at >= requested_at)
  CHECK (completed_at IS NULL OR (accepted_at IS NOT NULL AND completed_at >= accepted_at))
```

Seed `issue_type` rows for the three codes in the same Alembic migration.

---

## Target package layout

```text
src/circleai/
  __init__.py
  config.py                 # pydantic-settings (CIRCLEAI_*, DATABASE_URL)
  models/                   # shared envelopes, enums, WorkOrder
  git_sor/                  # GitSorAdapter + path helpers
  plan_integrity/           # Dirty, revision, mutator transaction
  process_memory/           # decision log append
  betting/                  # pitch queue + pitch machine
  consent/                  # Approval propose/resolve
  dispatch/                 # pacing + arm_dispatch
  execution/                # slices, claims, complete/fail_fast
  knowledge/                # ADR registry + reads
  orientation/              # orient + WorkOrder priority
  issues/                   # Postgres issues service (non-SOR)
  transition_api/           # MCP tool handlers + stdio server
  cli/                      # human Typer (actor=human)
  host_enforcement/         # shared validation lib + hook entry
alembic/versions/           # Shape Up + circleai.* migrations (Alembic)
tests/
  conftest.py               # temp git repo (+ optional DB) fixtures
  circleai/
    ...                     # per-chunk unit + contract tests
```

Console scripts (names locked for v1 unless packaging doc supersedes):

- `circleai-mcp` → stdio MCP server
- `circleai` → human CLI (`arm_dispatch`, `resolve_gate`, issue accept/complete, …)

Keep `repomagic-shapeup` as-is.

---

## Dependency order

```mermaid
flowchart LR
  C00[C00_Scaffold] --> C00b[C00b_IssuesSchema]
  C00 --> C01[C01_SOR_Schemas]
  C01 --> C02[C02_GitSorAdapter]
  C02 --> C03[C03_PlanIntegrity]
  C03 --> C04[C04_ProcessMemory]
  C04 --> C05[C05_Betting]
  C05 --> C06[C06_Consent]
  C06 --> C07[C07_Dispatch]
  C07 --> C08[C08_Execution]
  C08 --> C09[C09_Knowledge]
  C09 --> C10[C10_Orientation]
  C10 --> C11[C11_TransitionApi_MCP]
  C00b --> C11b[C11b_IssuesMCP]
  C11 --> C11b
  C11 --> C12[C12_HumanCLI]
  C11b --> C12
  C11 --> C13[C13_HostEnforcement]
  C12 --> C14[C14_ContractTests]
  C13 --> C14
  C11b --> C14
  C14 --> C15[C15_AgentHostDocs]
  C14 --> C16[C16_ShapeUpMigration_Optional]
```

| Phase | Chunks | Theme |
|-------|--------|-------|
| Foundation | C00, C00b, C01–C04 | Package, **issues Postgres schema**, SOR format, git adapter, integrity, decision log |
| Core domain | C05–C09 | Betting → Consent → Dispatch → Execution → Knowledge |
| Facade + surface | C10–C13, C11b | Orientation, MCP, **issues MCP**, human CLI, host hooks |
| Proof + ops | C14–C16 | Contract tests, docs, optional Shape Up → git migration |

---

## Work chunks

### C00 — Scaffold

- [x] **C00 — Scaffold**

**Goal:** Create the `src/circleai/` package runway, dependencies, entrypoint stubs, and a temp-git test fixture.

**Prerequisites:** none

**Reads:** [docs/design/infra.md](docs/design/infra.md), [pyproject.toml](pyproject.toml)

**Deliverables:**

- `src/circleai/` package tree (empty modules OK) wired in hatchling
- Add `mcp` dependency; keep existing Postgres/Shape Up deps
- Console script stubs: `circleai-mcp`, `circleai` (may print “not implemented” / exit 0)
- `CIRCLEAI_*` settings stub in `config.py` per infra.md; keep `DATABASE_URL` for Postgres (issues + Shape Up)
- Empty `src/circleai/issues/` package placeholder
- Pytest fixture: init temp git repo, configure user.name/email, return path
- Smoke test: fixture creates a commitable repo

**Acceptance:**

- `uv sync --extra dev` succeeds
- `uv run pytest` runs at least the fixture smoke test
- `uv run circleai-mcp --help` or module import does not crash the package import path
- Shape Up CLI still importable (`repomagic-shapeup`)
- Existing Alembic config remains usable for follow-on `circleai` schema migrations

**Out of scope:** domain logic, `.circleai/` format, real MCP tools, issues DDL (C00b)

---

### C00b — Issues Postgres schema (Alembic / 3NF)

- [x] **C00b — Issues Postgres schema (Alembic / 3NF)**

**Goal:** Add a **separate PostgreSQL schema** for tracked issues (bug / change / feature) with requested / accepted / completed dates. Prefer **3NF**. Ship via **Alembic** only.

**Prerequisites:** C00

**Reads:** this plan’s [Postgres modeling standards](#postgres-modeling-standards); existing [alembic/](alembic/); [docs/design/infra.md](docs/design/infra.md) (Postgres is non-SOR)

**Deliverables:**

- New PostgreSQL schema (e.g. `circleai`) **separate from** `shapeup`
- Alembic revision creating:
  - `issue_type` lookup seeded with `bug`, `change`, `feature`
  - `issue` table with `type_code` FK, `title`, `description`, `requested_at`, `accepted_at`, `completed_at`, optional reporter fields
  - CHECK constraints enforcing date order and “complete requires accept”
- SQLAlchemy models + thin repository/service in `src/circleai/issues/` (create as requested; accept; complete; list/get; derived status helper)
- Tests against Docker Postgres (or test DB): migrate up; create issue → status `requested`; accept → `accepted`; complete → `completed`; reject illegal date transitions

**Acceptance:**

- `uv run alembic upgrade head` applies cleanly on empty and existing Shape Up DBs
- Schema is 3NF-oriented: type is a lookup/FK (not free text); status is derived from dates (no duplicate authoritative status column)
- Issues never written into `.circleai/` SOR
- RepoPlan tables are **not** created in Postgres

**Out of scope:** MCP tools (C11b), CLI (C12), WorkOrder priority changes

---

### C01 — SOR schemas and models

- [x] **C01 — SOR schemas and models**

**Goal:** Define plaintext `.circleai/` serialization and Pydantic models for RepoPlan artifacts.

**Prerequisites:** C00

**Reads:** SDLC [Git-native RepoPlan](docs/circleai-sdlc.md#git-native-repoplan-source-of-record), entity model, Approval kinds, Dirty taxonomy

**Deliverables:**

- Documented on-disk layout (module docstring or `src/circleai/git_sor/LAYOUT.md`):

  ```text
  .circleai/
    manifest.json
    plan.json
    pitches/<id>.md
    adrs/<id>.md
    decisions/<utc>-<id>.md
    approvals/<id>.json
  ```

- Pydantic models for: `Manifest`, `Plan` (pitch queue, pitches, dispatch, slices/claims, backlog order, dirty), `Approval`, pitch frontmatter/body conventions, ADR fields, decision log entry
- Closed enums: actors, dirty, dirty_reason, pitch/slice/dispatch states, Approval kinds, WorkOrder actions (even if Orientation comes later)
- Round-trip unit tests: model ↔ JSON/markdown for each artifact type
- Empty-plan factory (revision 0 / initial clean state)

**Acceptance:**

- Round-trip tests pass for every artifact type
- Enums match SDLC closed sets (WorkOrder actions, Approval kinds, bet resolutions)
- No Postgres tables for RepoPlan

**Out of scope:** git commits, domain transitions, MCP

---

### C02 — GitSorAdapter

- [x] **C02 — GitSorAdapter**

**Goal:** Load/store `.circleai/` from a working tree and perform SOR commits via real `git`.

**Prerequisites:** C01

**Reads:** SDLC sync rules, Policy A/B; C4 GitSorAdapter; infra git section

**Deliverables:**

- `GitSorAdapter` with: detect git toplevel / `CIRCLEAI_REPO_ROOT`, load plan, write dual-write set (manifest + plan + related files), `sor_commit(message)` using configured committer identity
- Detect `.circleai/` merge conflict markers → reportable condition
- Unpushed commits advisory helper (for later WorkOrder warnings; Policy B)
- Tests on temp repos: write → commit → reload equals in-memory; failed commit surfaces error; conflict detection

**Acceptance:**

- SOR commit message shape usable as `circleai: <action> [<revision>]`
- Dual-write lands in one commit (single SHA advances history once)
- Adapter does not `git fetch` or push
- Product tree files are never rewritten by the adapter

**Out of scope:** Dirty state machine, domain effects, trailer verification

---

### C03 — PlanIntegrity

- [x] **C03 — PlanIntegrity**

**Goal:** Implement Dirty machine, revision advance, soft draft vs durable mutator, structured rejection/success envelopes, escape-hatch entrypoint.

**Prerequisites:** C02

**Reads:** SDLC Dirty machine; Implementation contract (rejection/success); Policy A

**Deliverables:**

- Transaction helper: begin durable mutator → apply callback → SOR commit → revision++ → `clean`; on failure → `transition_pending` + `dirty_reason=transition_failed` + recovery steps
- Soft draft path → `draft_local` without blocking transitions
- `expected_revision` mismatch → `conflict` + `dirty_reason=stale_revision` (no silent overwrite)
- Merge conflict from adapter → `conflict` + `merge_conflict`
- Structured rejection / success envelope models (`ok`, `code`, `revision`, `dirty`, `dirty_reason`, `work_order`)
- Human-only `fix_tree` / escape-hatch repair stub (recompute hashes, dirty → clean, optional SOR commit, decision-log hook later)
- Unit tests for dirty transitions and revision rules

**Acceptance:**

- Never report mutator success if SOR was required and not durable
- `draft_local` does not block transitions; `transition_pending` and `conflict` do
- Revision advances only on successful SOR commit
- Illegal actor / guard failures use structured rejection codes

**Out of scope:** full domain machines, Orientation WorkOrder priority (stub `work_order=null` OK except where tests need envelopes)

---

### C04 — ProcessMemory

- [x] **C04 — ProcessMemory**

**Goal:** Append-only decision log API for SDLC-required process events.

**Prerequisites:** C03

**Reads:** SDLC Decision log section; DDD ProcessMemory

**Deliverables:**

- Append API writing `decisions/<utc>-<id>.md` (or equivalent) with event type + payload
- Catalog of required append points (gate propose/resolve, arm_dispatch, fail-fast/replan, gap-fill backlog change, pitch reorder that changes next-bet target, no-go clarifications, reclaim, escape hatch)
- Integration with PlanIntegrity dual-write (decision files in same SOR commit as the transition)
- Tests: append is durable after SOR commit; log is append-only (no rewrite of prior entries)

**Acceptance:**

- Required event types are named and callable
- Decision log is not the ADR registry
- Appends participate in the same SOR commit as the triggering transition when used from a mutator

**Out of scope:** ADR content, product commit messages, WorkOrder projection

---

### C05 — Betting

- [x] **C05 — Betting**

**Goal:** Pitch queue + Pitch machine (intent → shaped → active/shipped/cut) with field patch / replan rules.

**Prerequisites:** C04

**Reads:** SDLC Pitch machine + pitch queue + patch rules; DDD Betting

**Deliverables:**

- `pitch_upsert` (create with explicit queue position; soft draft allowed)
- `pitch_reorder` (SOR when next-bet target changes)
- `pitch_mark_shaped` (required fields; SOR; no auto-bet; Dispatch stays idle_no_bet)
- `patch_pitch` / active envelope rules; `replan_bet` effects on pitch fields (slice supersede may be stubbed until C08, but pitch side must be correct)
- Head-eligible shaped pitch helper (deps shipped if any; at most one active)
- Invariants: at most one active; shaped ≠ build permission
- Tests for shaping, reorder, mark_shaped, illegal silent abandon paths

**Acceptance:**

- Becoming shaped does not create a bet or arm dispatch
- Closing active is not implemented as a silent abandon (ship/cut come via Consent in C06)
- Queue order is part of RepoPlan SOR
- Soft drafts may omit SOR; mark_shaped / authorized-order changes SOR-commit

**Out of scope:** `propose_gate` / `resolve_gate`, slice backlog completion logic, MCP wiring

---

### C06 — Consent

- [x] **C06 — Consent**

**Goal:** Approval machine — propose/resolve, blocking rules, bet resolutions, kind-specific effects into Betting.

**Prerequisites:** C05

**Reads:** SDLC Approval machine; blocking Approvals; bet resolutions

**Deliverables:**

- `propose_gate` / `resolve_gate` with kinds: `bet` | `ship` | `cut` | `adr_create` | `adr_deprecate` | `adr_supersede`
- Bet resolutions only: `approve` | `pass` | `reshape` (no bet `reject`)
- Ship/cut/ADR: `approve` | `reject`
- Effects: bet approve → Pitch active + Dispatch await_dispatch; pass → stay shaped; reshape → intent; ship/cut → terminal + idle_no_bet (slice leftover rules may call Execution stubs until C08)
- Blocking pending bet/ship/cut rejects arm/start (guard helpers for Dispatch/Execution)
- ADR drafts live on Approval until approve (Knowledge write in C09)
- Decision-log on propose/resolve
- Actor guard: resolve is human-only

**Acceptance:**

- Agents cannot self-authorize bet/ship/cut/ADR status
- Blocking Approvals block `arm_dispatch` / `start_slice` helpers
- Pending ADR gates are not blocking for arm/session
- Reject on `adr_create` leaves no ADR file

**Out of scope:** ADR file registry (C09), MCP tools, Orientation priority ordering

---

### C07 — Dispatch

- [x] **C07 — Dispatch**

**Goal:** Dispatch control machine — human arming, empty-backlog outcomes, never auto-arm after complete.

**Prerequisites:** C06

**Reads:** SDLC Dispatch control machine; DDD Dispatch

**Deliverables:**

- States: `idle_no_bet` | `await_dispatch` | `dispatch_armed` | `session_active` | `empty_backlog_fill_gap` | `empty_backlog_ready_to_ship` | `empty_backlog_needs_replan`
- `arm_dispatch` / disarm (human-only; default head open slice; optional non-head)
- Guards: active pitch; no blocking Approval; no claimed slice; Dirty allows transitions
- Projection helpers for empty backlog typed outcomes (judgment inputs may be passed in)
- Rule helpers: `start_slice` without arm → reject; after complete → await/empty_*, never armed
- Decision-log on arm
- Tests for arm, illegal agent arm, blocking rejection, cancel arm

**Acceptance:**

- `start_slice` without arm is rejected (via guard used by Execution)
- Empty backlog on active pitch never silently maps to `idle_no_bet`
- complete_slice path (stub or real) never auto-arms or auto-claims

**Out of scope:** trailer verification, SessionClaim lease details (C08), MCP surface

---

### C08 — Execution

- [x] **C08 — Execution**

**Goal:** Slice backlog, SessionClaim, start/complete/fail_fast/unblock with Policy A evidence rules.

**Prerequisites:** C07

**Reads:** SDLC Slice + SessionClaim machines; commit handshake; fail_fast subtypes

**Deliverables:**

- `backlog_upsert` with explicit order; gap-fill accept path
- `start_slice`: requires dispatch_armed match; creates SessionClaim (`holder`=session_id, TTL default 4h / `CIRCLEAI_LEASE_TTL_SECONDS`); consumes arm; suggested trailer
- `complete_slice`: verify claim holder/expiry rules; product commit with `CircleAI-Slice: <id>` after `claimed_at`; not `.circleai/`-only; then separate SOR commit; Dispatch → await/empty_*; never auto-arm
- `fail_fast`: `abandon_claim` (open|abandoned), `split_slice`, `blocked`, `replan_bet`, `reshape_active` (must end in pending Approval toward cut / return-to-shaping)
- `unblock`: blocked → open
- Ship/cut leftover rules: unfinished → superseded or cut; completed immutable
- Lease expiry + reclaim without re-arm; only holder may complete/fail_fast unless expired
- Idempotency notes/helpers for complete_slice retry
- Tests covering happy complete, wrong trailer, missing trailer, pure SOR evidence rejection, abandon/split/blocked, reclaim

**Acceptance:**

- At most one claimed slice repo-wide
- done ⇒ product trailer evidence + separate SOR transition commit
- `reshape_active` never silently leaves Pitch active without Approval path
- Reclaim after expiry does not require re-arm

**Out of scope:** MCP tool registration, host git hook (C13), ADR checks on complete (forbidden)

---

### C09 — Knowledge

- [x] **C09 — Knowledge**

**Goal:** ADR registry after human-approved create; planning-consult reads only.

**Prerequisites:** C08 (or C06 minimum if Execution not required—prefer C08 done so ship/cut paths are stable)

**Reads:** SDLC ADR machine; DDD Knowledge

**Deliverables:**

- On `resolve_gate(adr_create, approve)`: write `.circleai/adrs/<id>.md` + registry entry as accepted
- Deprecate / supersede via Approval approve
- `adr_list` / `adr_get` reads
- Invariant: no ADR file before create approve; no auto-create from shaping/gap-fill/slice
- Pack helper: list accepted ADRs for Orientation
- Tests: reject leaves no file; supersede links; complete_slice path does not call ADR validation

**Acceptance:**

- Agents never create ADRs as a side effect of other tools
- `complete_slice` has no ADR gate
- Reads are non-mutating

**Out of scope:** ADR auto-resolve allowlists, rich `applies_to` beyond default

---

### C10 — Orientation

- [x] **C10 — Orientation**

**Goal:** Pure-read `orient` returning exactly one WorkOrder per closed priority order.

**Prerequisites:** C09

**Reads:** SDLC RepoPlan control + WorkOrder shape/action enum + priority list

**Deliverables:**

- `orient(repo)` → success envelope with one WorkOrder
- Priority (closed):

  1. Dirty pending/conflict → `retry_transition` | `fix_tree` | `orient_reload`
  2. Expired SessionClaim → `reclaim_or_abandon`
  3. session_active / claimed → continue / `complete_slice` / `fail_fast`
  4. dispatch_armed → `start_slice`
  5. Blocking Approval → `wait_for_approval`
  6. await_dispatch → `await_dispatch` (candidate prefilled; human next is arm)
  7. empty_backlog_* → `fill_gap` | `ready_to_ship` | `needs_replan`
  8. No active bet, head eligible shaped → `propose_gate` (bet)
  9. Pending ADR gate → `wait_for_approval` when no higher work
  10. Else shaping / ADR propose / hygiene / `idle`

- Pack/warnings/recovery fields (`unpushed_commits` advisory)
- No implicit `git fetch`
- Tests: priority ordering table-driven scenarios

**Acceptance:**

- Exactly one WorkOrder per orient
- Bet/arm/claim never side effects of orient
- Blocking Approvals outrank await/gap-fill build recommendations
- Action enum matches SDLC closed set

**Out of scope:** MCP transport, CLI

---

### C11 — TransitionApi + stdio MCP

- [x] **C11 — TransitionApi + stdio MCP**

**Goal:** Publish the SDLC tool catalog over local stdio MCP; validate host-injected actor/session.

**Prerequisites:** C10

**Reads:** SDLC Transition catalog; C4 TransitionApi; infra MCP section

**Deliverables:**

- Stdio MCP server entrypoint `circleai-mcp`
- Tools: `orient`, `arm_dispatch`, `start_slice`, `complete_slice`, `fail_fast`, `propose_gate`, `resolve_gate`, `pitch_upsert`, `pitch_mark_shaped`, `pitch_reorder`, `patch_pitch`, `backlog_upsert`, `adr_list`, `adr_get`, `unblock` (+ any recovery tools exposed: `retry_transition` / `fix_tree` as needed)
- Mutators require `actor`; session tools require `session_id`; human-only edges reject `actor=agent`
- Every response echoes `revision`; mutators return next WorkOrder
- Trust-the-host: server validates presence/role, does not invent identity
- Basic MCP/tool unit tests (handler level) for illegal actor and happy orient

**Acceptance:**

- Happy path after human arm: agent can `orient` → `start_slice` → `complete_slice` via tools
- `arm_dispatch` / `resolve_gate` rejected for `actor=agent`
- One server per working tree (root = git toplevel / config override)
- No CRUD getter sprawl beyond the catalog

**Out of scope:** Cursor docs (C15), git hook binary (C13), polished CLI UX (C12), issues tools (C11b)

---

### C11b — Issues MCP surface

- [x] **C11b — Issues MCP surface**

**Goal:** Let agents (and humans) file and track issues through the MCP server against the Postgres issues schema.

**Prerequisites:** C00b, C11

**Reads:** [Postgres modeling standards](#postgres-modeling-standards); C00b service API

**Deliverables:**

- MCP tools (names may match closely):
  - `issue_create` — agent/human; args: `type` (`bug` \| `change` \| `feature`), `title`, `description`; sets `requested_at`; records reporter actor/session when present
  - `issue_list` / `issue_get` — filter by type and derived status
  - `issue_accept` — **human-only**; sets `accepted_at`
  - `issue_complete` — **human-only**; sets `completed_at` (requires prior accept)
- Structured responses include id, type, derived status, and the three dates
- Issues tools MUST NOT require an active bet or slice claim (orthogonal to RepoPlan dispatch)
- If `DATABASE_URL` / Postgres is down: clear structured error (RepoPlan `orient`/slice tools still work — issues are best-effort supporting)
- Tests: agent create → list shows `requested`; agent cannot accept/complete; human accept/complete; type enum validation

**Acceptance:**

- Agent can report a bug and request a change/feature via MCP without inventing RepoPlan state
- Type is closed: only `bug` \| `change` \| `feature`
- Accept/complete are human-only; dates and derived status match C00b rules
- No writes to `.circleai/` for issue lifecycle

**Out of scope:** turning issues into pitches/slices automatically; GitHub Issues sync

---

### C12 — Human CLI

- [x] **C12 — Human CLI**

**Goal:** Thin Typer CLI for human edges with `actor=human`.

**Prerequisites:** C11, C11b

**Reads:** infra CLI; SDLC HITL edges

**Deliverables:**

- `circleai` CLI commands wrapping the same transitions: at least `orient`, `arm_dispatch`, `resolve_gate`, and escape/fix helpers as needed
- Issue human edges: `issue list|get|accept|complete` (and optional create)
- Always inject `actor=human`; never expose a flag that agents would use to spoof human from the agent path
- Usable local UX (Rich optional): show WorkOrder action/rationale/revision; show issue type/status/dates
- Tests: CLI invokes human-only arm successfully against temp repo; issue accept via CLI

**Acceptance:**

- Human can approve a bet and arm the next slice without raw MCP client
- Human can accept/complete issues without raw MCP client
- CLI does not implement a second domain engine — it calls shared TransitionApi / domain services

**Out of scope:** IDE UI, remote auth

---

### C13 — Host enforcement

- [x] **C13 — Host enforcement**

**Goal:** Shared validation library + git hook/CI companion for trailer and hygiene policy.

**Prerequisites:** C11 (can parallelize with C12 after C11; does not require C11b)

**Reads:** SDLC Host enforcement; C4 Host pairing; infra host section

**Deliverables:**

- Shared Python validation: wrong `CircleAI-Slice` id vs claimed slice → reject; no active bet → reject non-hygiene product paths (default suggestion: `docs/**`, root `*.md`; `.circleai/**` SOR allowed); pure `.circleai/` control commits allowed
- Installable hook script (commit-msg and/or pre-commit style) + CI-callable entry
- Tests: fixture repos with good/bad trailers and hygiene violations

**Acceptance:**

- Hook and CI share the same library (no duplicated rule forks)
- Intermediate product commits may omit trailer; wrong id still rejected when trailer present
- Does not replace MCP `complete_slice` evidence checks

**Out of scope:** preventing all file edits outside git (impossible); multi-tenant auth

---

### C14 — Contract tests

- [x] **C14 — Contract tests**

**Goal:** End-to-end contract suite covering SDLC user stories against temp git repos, plus issues Postgres flows.

**Prerequisites:** C12, C13, C11b

**Reads:** SDLC User stories; WorkOrder priority; commit handshake; issues rules in this plan

**Deliverables:** Pytest scenarios (minimum):

- Operator confirms bet (approve/pass/reshape)
- Human arms; agent start without arm rejected; complete returns await (never armed)
- Shape intent → shaped → propose bet (no auto-bet)
- ADR propose → human approve writes file; reject leaves none; complete_slice does not ADR-check
- One slice: arm → start → product commit+trailer → complete → separate SOR commit; revision++
- Empty backlog fill_gap / ready_to_ship / needs_replan
- fail_fast abandon/split/blocked; unblock
- replan_bet supersedes unfinished; completed immutable
- idle_no_bet rejects arm/start; hook rejects non-hygiene when no bet
- stale_revision → orient_reload; merge_conflict → fix_tree
- Blocking approval wait; ship/cut close bet
- Expired lease reclaim_or_abandon; reclaim without re-arm
- Ship leftovers superseded; cut unfinished cut/abandoned
- Issues: agent creates `bug` / `change` / `feature` → `requested`; human accept → `accepted`; human complete → `completed`; agent accept/complete rejected; invalid type rejected; RepoPlan path works if issues DB calls are isolated

**Acceptance:**

- Suite is the v1 proof bar; failures block “v1 done”
- Tests use real git in temp dirs (no fake revision counter that skips SOR)
- Issues tests use Alembic-migrated Postgres (Compose or CI service)

**Out of scope:** load/perf testing, multi-clone merge automation

---

### C15 — Agent / host docs

- [x] **C15 — Agent / host docs**

**Goal:** Operability docs so humans and agents use the control plane correctly.

**Prerequisites:** C14 (or C11+C12 minimum; prefer after contract suite green)

**Reads:** SDLC Host enforcement agent rules; infra developer loop

**Deliverables:**

- Update root [README.md](README.md): CircleAI v1 quick start alongside Shape Up predecessor note; Postgres/Alembic for issues; `alembic upgrade head`
- Example Cursor / IDE MCP config (`uv run circleai-mcp`, cwd = repo root)
- Agent rules doc (e.g. `.cursor/rules` or `docs/agent-circleai.md`): must `orient` before product work; MUST NOT call `arm_dispatch` / `resolve_gate`; MUST NOT `start_slice` unless WorkOrder action is `start_slice`; MAY `issue_create` / `issue_list` / `issue_get` to report bugs or request change/feature; MUST NOT `issue_accept` / `issue_complete`
- Hook install instructions
- Short note: issues live in Postgres schema `circleai` (3NF); RepoPlan SOR remains `.circleai/`

**Acceptance:**

- A new contributor can configure MCP, run human CLI, migrate DB, and understand HITL + issues boundaries from docs alone
- Docs do not contradict SDLC

**Out of scope:** rewriting SHAPEUP_SDLC as normative; marketing site

---

### C16 — Shape Up → `.circleai/` migration (optional)

- [ ] **C16 — Shape Up → `.circleai/` migration (optional)**

**Goal:** One-way export/transform from Shape Up Postgres into git SOR. Not required for MCP happy path.

**Prerequisites:** C14

**Reads:** SDLC predecessor note; infra Postgres role; existing `src/repomagic/shapeup/`

**Deliverables:**

- Migration CLI or script: read Shape Up DB → write `.circleai/` artifacts → initial SOR commit
- Mapping document for fields that approximate vs drop (appetite/horizons/etc. left behind)
- Tests on fixture dump or seeded DB

**Acceptance:**

- Migrated plan loads via `orient`
- Postgres remains non-authoritative after migration
- Documented gaps vs CircleAI model (no silent invention of bet/arm state)

**Out of scope:** dual-running Postgres as CircleAI SOR; continuous sync

---

## Definition of done (v1)

v1 is done when **C00, C00b, C01–C15, and C11b** are checked off and:

1. **Happy path:** human bet approve → arm → agent start → product trailer commit → `complete_slice` → separate SOR commit → `await_dispatch` (never auto-arm).
2. **Gate path:** `propose_gate` → human `resolve_gate` → WorkOrder updates; blocking gates stop arm/start.
3. **Fail-fast / replan:** abandon/split/blocked/unblock/replan/reshape_active behave per SDLC; no false done.
4. **Dirty recovery:** stale revision and failed SOR commit produce recoverable WorkOrders; escape hatch is human-only.
5. **Host companion:** shared trailer/hygiene enforcement installed or installable.
6. **Human CLI:** arm + resolve (and issue accept/complete) without spoofable agent human actor on the agent MCP path.
7. **Issues:** Alembic-managed 3NF schema; agents file `bug` / `change` / `feature` via MCP; requested/accepted/completed dates; human accept/complete.
8. **Contract suite (C14)** green on CI or local `uv run pytest`.

**C16** remains optional and does not block v1.

---

## Chunk checklist (board)

- [x] C00 — Scaffold
- [x] C00b — Issues Postgres schema (Alembic / 3NF)
- [x] C01 — SOR schemas and models
- [x] C02 — GitSorAdapter
- [x] C03 — PlanIntegrity
- [x] C04 — ProcessMemory
- [x] C05 — Betting
- [x] C06 — Consent
- [x] C07 — Dispatch
- [x] C08 — Execution
- [x] C09 — Knowledge
- [x] C10 — Orientation
- [x] C11 — TransitionApi + stdio MCP
- [x] C11b — Issues MCP surface
- [x] C12 — Human CLI
- [x] C13 — Host enforcement
- [x] C14 — Contract tests
- [x] C15 — Agent / host docs
- [ ] C16 — Shape Up migration (optional)
