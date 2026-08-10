# CircleAI Postgres resource management

Recommendation for treating **session lifetime, lock boundaries, and test DB exclusivity** as first-class infrastructure — without replacing domain concurrency or inventing a heavy choreography framework.

**Related:** [infra.md](./infra.md) (stack and Postgres role), [ddd.md](./ddd.md) / [c4-design.md](./c4-design.md) (RepoPlan consistency root), [sync-impl.md](../../sync-impl.md) (working store + agent-apply; S11 leftovers are orthogonal to this doc).

**Status:** Design recommendation. Implementation is a later chunk (see [Phased checklist](#7-phased-implementation-checklist)).

---

## 1. Problem statement

During the S11 agent-apply cutover, agents repeatedly hung on pytest with symptoms that looked like product bugs: blocked queries, TRUNCATE waits, and “deadlocks” while finishing handler / sync acceptance tests. S11a/S11b landed; S11c–S11f and S12 remained open partly because resource contention made the suite unverifiable.

Root causes were **resource choreography**, not missing domain concurrency:

1. **Nested sessions in tests** — the pytest `db_session` fixture holds an open transaction with uncommitted seed writes; handlers open a *second* session via `workspace_integrity_scope` / `session_scope()`. The second session blocks on row locks held by the first.
2. **Shared DB + overlapping pytest** — session-scoped migrate + per-test `TRUNCATE CASCADE` on the same tables while other processes still hold connections.
3. **Tactical commits** — `db_session.commit()` before `handle_*`, and `WorkspaceStore.commit()` inside `finish_envelope`, paper over missing ownership rules instead of defining them.

Code today:

| Area | Behavior |
|------|----------|
| [`src/circleai/issues/db.py`](../../src/circleai/issues/db.py) | Every `session_scope()` calls `create_engine` — no process-wide pool |
| [`src/circleai/transition_api/context.py`](../../src/circleai/transition_api/context.py) | Integrity / orient scopes each open their own `session_scope` |
| [`src/circleai/transition_api/handlers.py`](../../src/circleai/transition_api/handlers.py) | Mutator scope **closes**, then `_finalize_envelope` opens an orient scope — sequential in production, not nested |
| [`tests/conftest.py`](../../tests/conftest.py) | Shared `DATABASE_URL`, TRUNCATE-per-test, no exclusive lease |
| Domain | Optimistic `expected_revision`, Dirty / `pending_apply`, serial slice claim — **keep** |

Domain ordering already lives in PlanIntegrity and WorkOrder. What is missing is a thin **DB Unit of Work (UoW) / session gateway**: who owns the connection, when it commits, how tests bind the same session, and how contention fails fast.

---

## 2. Diagnosis: test vs production

| Layer | Today | Risk |
|-------|--------|------|
| Domain | Optimistic revision + Dirty + unique `pending_apply` | Correct for RepoPlan; keep |
| PG access | Engine created per `session_scope()` | Connection churn; unclear ownership |
| MCP request | Integrity then orient — sequential scopes | Single-process happy path mostly OK |
| Tests | Long-lived fixture session + handler scopes that ignore it | Deadlocks; manual commit choreography |
| Multi-process | One `DATABASE_URL`; no test lease; no `lock_timeout` | Overlapping pytest / dual writers hang |

**Production is not immune.** Agent-apply made Postgres part of the mutator happy path. Two MCP processes on the same repo, or a long test holding locks while a handler opens another engine, hit the same tables. Fail-fast timeouts and a request-scoped UoW prevent silent thrash; they do not replace `expected_revision`.

```mermaid
flowchart TB
  subgraph today [Today]
    H1[handle_mutator] --> S1[new engine plus session]
    S1 --> C1[commit close]
    H1 --> F1[_finalize_envelope]
    F1 --> S2[another engine plus session]
    Fix[db_session fixture] -.->|uncommitted locks| S1
  end

  subgraph target [Target]
    Req[MCP tool request] --> UoW[UnitOfWork one session]
    UoW --> Mut[PlanIntegrity mutator]
    UoW --> Ori[orient finalize]
    UoW --> Commit[single commit boundary]
    Test[Test harness] -->|bind same UoW| Req
  end
```

---

## 3. Non-goals

- No two-phase commit, saga framework, or message bus for DB ordering.
- Do **not** replace optimistic `expected_revision` / Dirty / `pending_apply` with distributed locks for RepoPlan authority.
- No pytest-xdist / parallel DB workers in v1.
- No schema-per-test or template-DB isolation in the first phases (document later as optional P3).
- No business rules inside the UoW gateway (no WorkOrder priority, no Dirty transitions).
- Do not treat Postgres as RepoPlan SOR — git still wins; working store remains a cache.

---

## 4. Target architecture

### 4.1 Process-scoped engine

- One SQLAlchemy engine (pooled) per process in `circleai.issues.db`, shared by issues and workspace store.
- `get_engine()` / `create_session_factory()` reuse that engine; stop calling `create_engine` on every scope.
- Alembic continues to use `NullPool` in [`alembic/env.py`](../../alembic/env.py).

### 4.2 Request-scoped Unit of Work

- One SQLAlchemy `Session` per MCP tool invocation.
- Mutator work and orient finalize **share** that session.
- Commit once at request end (or at an explicit, documented boundary). Rollback on exception; always close the session.
- Public API shape (illustrative):

```text
with uow_scope() as uow:          # one Session
    integrity = PlanIntegrity(..., workspace_store=WorkspaceStore(uow.session))
    result = mutate(...)
    orient_env = orient(..., workspace_store=...)
    # commit on successful exit
```

- Replace ad-hoc `session_scope()` in `workspace_integrity_scope`, `workspace_orient_scope`, and issue handlers with UoW entry points that either open a new request UoW or join the ambient one.

### 4.3 Injection for tests

- Tests bind the fixture session into the ambient UoW so `handle_*` does not open a second connection.
- Seed helpers write through the same session; no requirement to `commit()` before calling a handler solely to release locks.
- `finish_envelope` may still commit when the harness needs a durable boundary for verify — that is a test-protocol choice, not a workaround for dual sessions.

### 4.4 Fail-fast timeouts

On checkout (via `connect_args`, event listener, or `SET` after connect):

- `lock_timeout` — blocked lock waits become errors instead of indefinite hangs.
- `statement_timeout` — runaway statements fail fast.

Choose values suitable for local MCP + pytest (seconds, not minutes). Contended tests should fail with a clear Postgres error, not agent retry loops.

### 4.5 Workspace writer rule (short pessimistic lock)

Domain conflicts stay optimistic (`expected_revision`). For mutators that touch working-store rows for a given `repo_root`:

- At UoW start (or first workspace touch), `SELECT … FOR UPDATE` the `repo_workspace` row for that repo.
- Holds a short row lock for the duration of the request UoW only.
- Serializes cache writers for one repo without inventing a global lock service.
- Harden `get_or_create_workspace` against concurrent first-touch (unique constraint + retry / `ON CONFLICT`), under the same UoW.

### 4.6 Test resource lease

- Before migrate / first TRUNCATE, acquire an exclusive lease for this `DATABASE_URL` (Postgres advisory lock preferred; file lock acceptable fallback).
- Session-scoped for the pytest process.
- A second pytest against the same DB fails immediately with a message such as: “another pytest holds the CircleAI test DB lease.”
- Isolation remains **TRUNCATE-per-test** on the shared schema. Policy: **one pytest process per `DATABASE_URL`**.

---

## 5. Layering

| Layer | Owns | Must not own |
|-------|------|----------------|
| **UoW / DB gateway** | Engine, session lifetime, timeouts, optional `FOR UPDATE` on `repo_workspace`, test lease helpers | WorkOrder priority, Dirty, revision bump rules |
| **PlanIntegrity** | Soft/durable mutators, revision, pending_apply, verify-before-mutate | Creating engines or nesting sessions |
| **TransitionApi handlers** | Open one request UoW; run mutator + finalize inside it | Ad-hoc second `session_scope` for the same request |
| **Test harness** | Bind fixture session to UoW; TRUNCATE; advisory lease | Production commit semantics beyond what handlers need |

```mermaid
flowchart LR
  Handler[TransitionApi] --> UoW[DbUnitOfWork]
  UoW --> Store[WorkspaceStore]
  UoW --> Issues[IssuesService]
  Handler --> PI[PlanIntegrity]
  PI --> Store
  PI --> Domain[RepoPlan revision Dirty]
```

---

## 6. What stays unchanged

- Git under `.circleai/` remains RepoPlan SOR; Postgres working store loses to verified tree bytes.
- Optimistic concurrency token: `expected_revision` / monotonic revision.
- Dirty machine and `pending_apply` (at most one pending apply per workspace).
- Repo-wide serial slice claim / SessionClaim lease (plan JSON, not PG locks).
- Issues remain orthogonal supporting data in schema `circleai`.

---

## 7. Phased implementation checklist

Implement in a later sync/impl chunk; this document only defines the target.

### P0 — Stabilizers

- [ ] Process-scoped shared engine + session factory in `circleai.issues.db`
- [ ] `lock_timeout` + `statement_timeout` on connections
- [ ] Pytest session-scoped advisory (or file) lease before migrate/TRUNCATE
- [ ] Clear error when a second process contends for the test lease

### P1 — Request UoW

- [ ] `uow_scope()` (or equivalent) used by integrity / orient / issues paths
- [ ] One session per MCP tool request: mutator + `_finalize_envelope` share it
- [ ] Test binding: fixture session = ambient UoW; dual-session handler tests eliminated
- [ ] Remove reliance on “commit before `handle_*`” as the lock-release pattern

### P2 — Workspace writer hardening

- [ ] `SELECT … FOR UPDATE` on `repo_workspace` for mutators touching the working store
- [ ] Race-safe `get_or_create_workspace` (constraint + retry / upsert)
- [ ] Document that domain conflicts still return `REVISION_MISMATCH` / Dirty — not lock errors

### P3 — Optional later

- [ ] Template DB or schema-per-worker isolation if parallel tests become a goal
- [ ] Explicit pytest-xdist policy only after P3 isolation exists

---

## 8. Acceptance signals

| Signal | Pass criteria |
|--------|----------------|
| Handler tests | No manual `db_session.commit()` / `store.commit()` *required solely* to avoid deadlock before `handle_*` |
| Overlapping pytest | Second process fails fast with lease message; no multi-minute hang |
| Engine ownership | No new `create_engine` per tool call in the request path |
| Contention | Intentional lock wait surfaces within `lock_timeout` (error), not indefinite block |
| Domain | Stale revision / Dirty paths unchanged in contract tests |
| Scope | Mutator + orient finalize for one tool call use one Session |

---

## 9. Pointers

| Path | Why |
|------|-----|
| [`src/circleai/issues/db.py`](../../src/circleai/issues/db.py) | Engine / `session_scope` today; natural home for shared engine + UoW |
| [`src/circleai/transition_api/context.py`](../../src/circleai/transition_api/context.py) | Integrity / orient scopes to fold into request UoW |
| [`src/circleai/transition_api/handlers.py`](../../src/circleai/transition_api/handlers.py) | Request boundary; `_finalize_envelope` must join ambient UoW |
| [`src/circleai/workspace/store.py`](../../src/circleai/workspace/store.py) | Working-store CRUD; `FOR UPDATE` / get-or-create |
| [`tests/conftest.py`](../../tests/conftest.py) | TRUNCATE fixture; lease belongs here |
| [`tests/circleai/sync_test_helpers.py`](../../tests/circleai/sync_test_helpers.py) | Apply harness; stop using commit as dual-session workaround |
| [`sync-impl.md`](../../sync-impl.md) | Agent-apply board; finish S11c–S12 separately from UoW work |
| [`docs/design/infra.md`](./infra.md) | Postgres role and stack |

---

## 10. Summary

Keep PlanIntegrity’s optimistic model. Add a thin **Unit of Work**: one process engine, one session per MCP request, fail-fast timeouts, short `FOR UPDATE` on the workspace cache row, and an exclusive test DB lease. That is the architectural piece tests and production were missing — session ownership and lock boundaries — not a second concurrency product.
