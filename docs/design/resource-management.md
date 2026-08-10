# CircleAI Postgres resource management

**Resource contention is a first-class architectural concern** for the MCP working store and issues DB — in production and in tests. This document states the required model, how client agents call MCP, what mature systems already do, and what CircleAI must implement.

**Related:** [infra.md](./infra.md), [ddd.md](./ddd.md), [c4-design.md](./c4-design.md), [sync-impl.md](../../sync-impl.md).

**Status:** Normative design. Implementation tracks via [sync-impl.md](../../sync-impl.md) chunks **RM01–RM04** (required before S11c). See [Phased checklist](#9-phased-implementation-checklist).

---

## 1. Verdict: do we need a different architecture?

**No novel architecture.** We need the **standard** one that SQLAlchemy, Postgres, and every mature request-driven server already assume — and that CircleAI currently violates.

| Question | Answer |
|----------|--------|
| Invent a choreography bus / 2PC / lock service? | **No.** |
| Replace optimistic `expected_revision` for RepoPlan? | **No.** Domain concurrency stays optimistic. |
| Is “two sequential `session_scope`s per mutator” good enough for production? | **No.** That is incomplete resource management, not a sound design. |
| What is required? | **Process-scoped `Engine` + one Session/transaction per MCP tool call (Unit of Work) + isolation keyed by `repo_workspace` + fail-fast timeouts + test exclusivity.** |

SQLAlchemy’s own docs define the Session as the Unit of Work and require a **long-lived Engine** (connection pool) created once per process. Creating an Engine per call is an antipattern that exhausts connections under concurrent clients. FastAPI/Django/Spring all bind **one DB session/transaction to one request**. CircleAI’s MCP tool call is that request.

**Production today is not “mostly OK.”** It happens to avoid nested-session deadlocks when a single MCP process runs one tool at a time with sequential scopes, but it still:

1. Creates a **new Engine (and pool) on every `session_scope()`** — see [`src/circleai/issues/db.py`](../../src/circleai/issues/db.py).
2. Uses **two transactions per mutator** (integrity scope commit/close, then orient scope) — see [`handlers._finalize_envelope`](../../src/circleai/transition_api/handlers.py).
3. Sets **no `lock_timeout` / `statement_timeout`** — contention becomes indefinite hang (exactly what agents mistook for product bugs).
4. Has **no workspace-row writer protocol** — multi-process writers on the same `repo_root` race on check-then-insert and overlapping updates.
5. Leaves tests to invent commit workarounds instead of sharing the request Session.

Treat that as **debt to close**, not as an acceptable steady state.

---

## 2. How agents call MCP (topology we must design for)

From [infra.md](./infra.md): transport is **stdio**, **one MCP server process per git working tree**. Agents talk to that process; Postgres (`DATABASE_URL`) is a **shared** supporting store across processes.

```mermaid
flowchart TB
  subgraph agentA [Agent A]
    A[Cursor agent] -->|stdio| McpA[MCP process repo A]
  end
  subgraph agentB [Agent B]
    B[Cursor agent] -->|stdio| McpB[MCP process repo B]
  end
  McpA --> GitA["Working tree A"]
  McpB --> GitB["Working tree B"]
  McpA --> PG[(Shared Postgres)]
  McpB --> PG
```

### Concurrency matrix (requirements)

| Scenario | Policy today | DB requirement |
|----------|--------------|----------------|
| **One agent, one repo** | Supported (SDLC: one claimed slice) | Request UoW; no nested sessions |
| **Two agents, different repos** | **Must work as a first-class case now** | Writers isolate on different `repo_workspace` rows; no table-level locks in the request path; shared Engine pools must not thrash; waits fail fast |
| **Two agents, same repo** | SDLC serializes *claims*; not yet a product goal for parallel mutators | Design must **not paint us into a corner**: workspace-keyed `FOR UPDATE` + `expected_revision` + unique `pending_apply` are the growth path |
| **Overlapping pytest vs MCP / pytest** | Not a product feature | Exclusive test lease; never TRUNCATE under live writers from another process |

**Isolation key:** `repo_workspace` identified by normalized `repo_root` (unique). All working-store rows hang off `workspace_id`. Correct multi-repo concurrency means **row-level** contention only on the workspace being written — Agent A on repo A must not block Agent B on repo B under normal mutator load.

**Future multi-agent same repo:** keep domain authority on `expected_revision` / Dirty / SessionClaim. Working-store writes for that workspace serialize briefly via `SELECT … FOR UPDATE` on the workspace row (standard pessimistic lock for a cache aggregate). Losers get lock timeout or revision mismatch — never silent corruption. No Redis, no global mutex service required for v1 or for that growth step.

---

## 3. Problem statement (what broke during S11)

During S11 agent-apply cutover, agents hung on pytest with blocked queries and TRUNCATE waits. S11a/S11b landed; S11c–S12 stayed open partly because contention made the suite unverifiable.

Symptoms were **missing session ownership**, not missing domain rules:

1. **Nested sessions in tests** — fixture `db_session` holds uncommitted seeds; `handle_*` opens a second Session via `workspace_integrity_scope` → row-lock waits.
2. **Shared DB + overlapping pytest** — `TRUNCATE CASCADE` of all CircleAI tables while other processes hold connections.
3. **Tactical commits** — `db_session.commit()` before handlers, `WorkspaceStore.commit()` in `finish_envelope` — workarounds, not architecture.

Domain ordering (PlanIntegrity, WorkOrder, SessionClaim) is already the right place for **business** serialization. DB resource management is a separate layer and must be explicit.

---

## 4. Mature patterns (not inventing anything)

These are decades-old, library-supported patterns. CircleAI should adopt them by name.

| Pattern | What it means here | Provided by |
|---------|-------------------|-------------|
| **Engine = process singleton** | One `create_engine` per process; pool shared across tool calls | [SQLAlchemy Engine](https://docs.sqlalchemy.org/en/20/core/engines.html) — “create once, hold globally” |
| **Session = Unit of Work** | One `Session` / transaction per MCP tool invocation; commit or rollback at the boundary | [SQLAlchemy Session](https://docs.sqlalchemy.org/en/20/orm/session_basics.html) (Session *is* the UoW) |
| **Session-per-request** | MCP tool call ≡ HTTP request in FastAPI/Django/Spring | SQLAlchemy `sessionmaker` + context manager; DI at the handler edge |
| **Optimistic concurrency** | RepoPlan `expected_revision` | Already in PlanIntegrity / SDLC |
| **Pessimistic row lock (short)** | `SELECT … FOR UPDATE` on `repo_workspace` for writers of that cache | Postgres row locks |
| **Fail-fast waits** | `lock_timeout`, `statement_timeout` | Postgres GUC; set on connect |
| **Upsert / unique + retry** | Race-safe `get_or_create_workspace` | Postgres `UNIQUE (repo_root)` + `ON CONFLICT` / IntegrityError retry |
| **Test DB exclusivity** | One pytest process per `DATABASE_URL` | `pg_advisory_lock` or file lock |
| **Transactional tests (optional later)** | Outer transaction + SAVEPOINT rollback | SQLAlchemy join-transaction pattern |

**Out of scope / not needed for this problem:** message buses, distributed sagas, Redis locks, connection-per-thread globals shared across requests, pytest-xdist before schema isolation exists.

### What we already have that is correct

- Optimistic revision and Dirty / `pending_apply` for plan consistency.
- Unique `repo_root` and unique pending apply per workspace.
- SDLC: at most one claimed slice (business serial execution per repo).
- Stdio MCP per working tree (natural process boundary per repo).

### What we are missing (the actual gap)

- A real **DB gateway**: shared Engine, request UoW, ambient Session for the tool call.
- **Workspace-keyed writer protocol** so multi-repo MCP processes coexist on one Postgres.
- **Timeouts** so contention is an error budget, not an infinite wait.
- **Test harness** that binds the same Session (or fails fast on lease), instead of dual-session hacks.

---

## 5. Target architecture

### 5.1 Process-scoped Engine

- Module-level (or lazy singleton) `Engine` in `circleai.issues.db`, shared by workspace + issues.
- `sessionmaker(bind=engine, autoflush=False, autocommit=False)`.
- Dispose on process shutdown if the MCP entrypoint owns a lifespan hook.
- Alembic keeps `NullPool` (migration process is separate).

### 5.2 Request-scoped Unit of Work (one tool call)

- Exactly **one** `Session` for the duration of a TransitionApi / issues tool handler.
- Mutator **and** orient finalize share that Session and **one** commit at the end (or rollback on error).
- Handlers open `uow_scope()` once at the edge; inner helpers **join** ambient UoW — they never call `create_engine` or open a sibling `session_scope()`.

```text
with uow_scope() as uow:   # one Session, one transaction
    store = WorkspaceStore(uow.session)
    # optional: lock workspace row for mutators
    result = mutate(PlanIntegrity(..., workspace_store=store), ...)
    orient_env = orient(..., workspace_store=store)
    # commit on success
```

Today’s split (`workspace_integrity_scope` then `_finalize_envelope` → `workspace_orient_scope`) must collapse into this boundary.

### 5.3 Workspace isolation (multi-repo first-class)

For any mutator that reads/writes the working store:

1. Resolve `repo_root` → `repo_workspace`.
2. `SELECT … FROM circleai.repo_workspace WHERE repo_root = :r FOR UPDATE` (after get-or-create).
3. Perform hydrate / mutate / pending_apply / orient reads for that workspace on the **same** Session.
4. Commit once.

**Consequence:** two MCP processes on different repos take different row locks and proceed in parallel. Same-repo future writers queue on that one row for the duration of the short request — predictable and standard.

Harden `get_or_create_workspace`: unique constraint is already there; add `ON CONFLICT` or catch unique violation and re-select so concurrent first-touch on the same repo cannot crash or double-insert.

### 5.4 Fail-fast timeouts

On every pooled connection (connect event or `connect_args`):

- `lock_timeout` — blocked `FOR UPDATE` / row waits become errors.
- `statement_timeout` — runaway SQL fails fast.

Tune for local MCP + pytest (seconds). Agents must see structured failures, not multi-minute silence.

### 5.5 Test harness (same architecture, different binding)

- Session-scoped **advisory lease** on `DATABASE_URL` before migrate/TRUNCATE; second pytest exits with a clear message.
- Bind fixture Session into ambient UoW so `handle_*` uses the **same** Session as seeds — dual-session deadlocks are architectural bugs, not something to commit around.
- Isolation remains TRUNCATE-per-test for v1; policy: **one pytest process per `DATABASE_URL`**.
- Optional later (P3): joinable transaction / SAVEPOINT or template DB if parallel tests become a goal.

### 5.6 Issues paths

Issue handlers that open bare `session_scope()` must use the same Engine and the same request UoW rules (one Session per tool call). Issues are orthogonal to RepoPlan but share Postgres resources.

---

## 6. Layering

| Layer | Owns | Must not own |
|-------|------|----------------|
| **DB gateway / UoW** | Engine, Session lifetime, timeouts, workspace `FOR UPDATE`, test lease helpers | WorkOrder priority, Dirty, revision rules |
| **PlanIntegrity** | Soft/durable mutators, revision, pending_apply, verify | Creating engines or nested sessions |
| **TransitionApi** | Open one UoW per tool; run mutator + finalize inside it | Second `session_scope` for the same call |
| **Test harness** | Lease + bind Session + TRUNCATE | Production-only commit hacks to paper over dual sessions |

```mermaid
flowchart LR
  Agent[Client agent] -->|stdio tool call| Handler[TransitionApi]
  Handler --> UoW[DbUnitOfWork]
  UoW --> Store[WorkspaceStore]
  UoW --> Issues[IssuesService]
  Handler --> PI[PlanIntegrity]
  PI --> Store
  PI --> Domain[RepoPlan revision Dirty]
  Store -->|"FOR UPDATE by repo_root"| PG[(Postgres)]
```

---

## 7. What stays unchanged

- Git under `.circleai/` remains RepoPlan SOR; working store loses to verified tree.
- Optimistic `expected_revision` / Dirty / `pending_apply`.
- Repo-wide serial **slice claim** (SessionClaim) as business policy.
- Issues orthogonal in schema `circleai`.
- No requirement for Redis, Kafka, or a custom lock microservice.

---

## 8. Growth path: multiple agents on one repo

When product policy allows more than one concurrent MCP mutator against the same working tree:

| Concern | Mechanism |
|---------|-----------|
| Working-store cache integrity | Already: `FOR UPDATE` on `repo_workspace` for the request |
| Plan correctness | Already: `expected_revision`; loser retries after orient |
| Implementation exclusivity | Already: SessionClaim / one claimed slice (relax only with an explicit SDLC change) |
| Pending apply | Already: unique pending row per workspace |
| UX under contention | Lock timeout + revision mismatch envelopes (no silent overwrite) |

Do **not** wait for that product change to implement workspace-keyed locking and request UoW — those are what make **today’s** multi-repo case correct and keep the door open.

---

## 9. Phased implementation checklist

Executable board: [sync-impl.md](../../sync-impl.md) (**RM01–RM04**). Do not start S11c until those chunks pass acceptance. Checkboxes below mirror the board; mark done on the board when acceptance passes.

| Design phase | Board chunk | Scope |
|--------------|-------------|--------|
| **P0** Stabilizers | **RM01** | Shared Engine, timeouts, test DB lease |
| **P1** Request UoW | **RM02** + **RM03** | TransitionApi one Session/tool call; issues on same UoW; request-path cleanup |
| **P2** Workspace writers | **RM04** | `FOR UPDATE` on `repo_workspace`; race-safe get-or-create; multi-repo tests |
| **P3** Optional later | *(not on S11 path)* | Template DB / schema-per-worker; pytest-xdist only after that |

### P0 → RM01 — Stabilizers (unblocks multi-process safety)

- [ ] Process-scoped shared Engine + `sessionmaker` in `circleai.issues.db` (**RM01**)
- [ ] `lock_timeout` + `statement_timeout` on checkout (**RM01**)
- [ ] Pytest session-scoped advisory (or file) lease before migrate/TRUNCATE (**RM01**)
- [ ] Clear error when a second process contends for the test lease (**RM01**)

### P1 → RM02 + RM03 — Request UoW (production correctness)

- [ ] `uow_scope()` at TransitionApi edges; mutator + `_finalize_envelope` / orient share **one** Session (**RM02**)
- [ ] Tests bind fixture Session to ambient UoW; dual-session handler tests eliminated (**RM02**)
- [ ] Remove reliance on “commit before `handle_*`” as a required pattern (**RM02**)
- [ ] Issue tools on same UoW rules (**RM03**)
- [ ] Remove per-call `create_engine` from the request path (**RM03**)

### P2 → RM04 — Workspace-keyed writers (multi-repo first-class)

- [ ] `SELECT … FOR UPDATE` on `repo_workspace` for working-store mutators (**RM04**)
- [ ] Race-safe `get_or_create_workspace` (constraint + retry / upsert) (**RM04**)
- [ ] Acceptance: two MCP processes against two temp repos on one Postgres do not block each other on the happy path (**RM04**)
- [ ] Acceptance: same-repo concurrent mutators contend only on that workspace row and fail within `lock_timeout` or via revision guards (**RM04**)

### P3 — Optional later (not required before S11c)

- [ ] Template DB / schema-per-worker if parallel pytest is required
- [ ] pytest-xdist only after P3 isolation exists

---

## 10. Acceptance signals

| Signal | Pass criteria |
|--------|----------------|
| Architecture | One Engine per process; one Session per MCP tool call |
| Multi-repo | Two agents / two MCP processes / two repos on shared Postgres: no cross-repo row-lock blocking on happy path |
| Same-repo contention | Concurrent writers serialize on workspace row; failure is timeout or domain reject — not hang or corrupt cache |
| Handler tests | Dual-session deadlock pattern gone; no mandatory pre-`handle_*` commit solely for locks |
| Overlapping pytest | Second process fails fast on lease |
| Timeouts | Intentional waits surface within `lock_timeout` |
| Domain | Stale revision / Dirty contract tests unchanged |

---

## 11. Pointers

| Path | Why |
|------|-----|
| [`src/circleai/issues/db.py`](../../src/circleai/issues/db.py) | Today’s Engine-per-scope antipattern; home for shared Engine + UoW |
| [`src/circleai/transition_api/context.py`](../../src/circleai/transition_api/context.py) | Integrity/orient scopes to fold into one UoW |
| [`src/circleai/transition_api/handlers.py`](../../src/circleai/transition_api/handlers.py) | Tool-call boundary; `_finalize_envelope` must join ambient UoW |
| [`src/circleai/workspace/store.py`](../../src/circleai/workspace/store.py) | `get_or_create_workspace`; `FOR UPDATE` |
| [`src/circleai/workspace/models.py`](../../src/circleai/workspace/models.py) | `repo_workspace.repo_root` unique — isolation key |
| [`tests/conftest.py`](../../tests/conftest.py) | TRUNCATE + lease |
| [`docs/design/infra.md`](./infra.md) | Stdio MCP per working tree; shared Postgres |
| [`sync-impl.md`](../../sync-impl.md) | Board chunks **RM01–RM04** before S11c |

---

## 12. Summary

Client agents already imply **multiple MCP processes sharing one Postgres**. Supporting two agents on different repos is a **current** requirement; multiple agents on one repo is a **planned** growth case. Neither needs a new invention: implement the standard **Engine-per-process + Session-per-request UoW + workspace-row locking + Postgres timeouts**, keep domain optimism for RepoPlan, and make tests bind or lease — never dual-session hack. Sequential “two scopes” production code is debt, not a design we stand behind.

Implement via sync-impl **RM01 → RM02 → RM03 → RM04**, then resume **S11c**.
