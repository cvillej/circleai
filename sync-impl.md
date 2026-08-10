# CircleAI Sync Pivot — Postgres Working Store + Agent-Apply

Executable work board for pivoting MCP from **direct `.circleai/` writes** to **Postgres working store + propose → agent-apply → verify**, while the **git repo remains RepoPlan SOR**.

**Prerequisite:** CircleAI v1 foundation from [impl-plan.md](impl-plan.md) (`C00`–`C14` at minimum) should be complete before starting **S00**. This pivot builds on existing domain modules; it does not replace the SDLC state machines.

**Normative authority (do not invent process rules):**

- [docs/circleai-sdlc.md](docs/circleai-sdlc.md) — state machines, transition tables, WorkOrder priority, SOR layout (**amended by S00 / S12** for apply protocol)
- [docs/design/ddd.md](docs/design/ddd.md) — bounded contexts and ownership
- [docs/design/c4-design.md](docs/design/c4-design.md) — containers and in-process components
- [docs/design/infra.md](docs/design/infra.md) — Python / MCP / git SOR stack (**amended by S00 / S12** for working store)
- [docs/agent-circleai.md](docs/agent-circleai.md) — agent/host rules (**amended by S00 / S12** for file apply + commit reminder)
- [src/circleai/git_sor/LAYOUT.md](src/circleai/git_sor/LAYOUT.md) — on-disk `.circleai/` layout (unchanged as SOR format)

When a transition, guard, or invariant is unclear, **cite the SDLC table**. Narrative in this file is guidance for the sync pivot only.

---

## How to use

1. Work chunks in order (**S00 → S10**, then **S11a → S11b**, then **RM01 → RM04**, then **S11c → S11f**, then **S12**). Do not start a chunk until its prerequisites are checked off. **Do not start S11c until RM01–RM04 are checked off.**
2. One chunk active at a time. Mark `- [ ]` → `- [x]` only when **Acceptance** passes.
3. After each chunk, run the **Mandatory test scenarios** that chunk owns (see [Test scenarios](#mandatory-test-scenarios)) before marking done.
4. Agents MUST NOT fire human-only edges as `actor=agent` in production paths; tests may simulate `actor=human`.
5. **RepoPlan authoritative state stays in git** under `.circleai/`. Postgres holds a **working store** (session/cache) and **issues** (supporting). Working store MUST lose to verified repo bytes on conflict.
6. Agents MUST apply `file_bundle` bytes exactly and commit SOR when `commit_reminder` is present (durable transitions). Agents MUST NOT hand-edit `.circleai/` outside the returned bundle in normal flow.
7. Do not edit [.cursor/plans/sync_impl_pivot_f29e076e.plan.md](.cursor/plans/sync_impl_pivot_f29e076e.plan.md) — this file is the executable board.

---

## Locked architecture decisions

| Decision | Rule |
|----------|------|
| **Repo SOR** | Authoritative RepoPlan/ADR bytes live in `<target-repo>/.circleai/` (git). Humans publish via push. |
| **Postgres working store** | MCP mutates 3NF rows keyed by repo identity; used for fast transitions, pending apply, and crash recovery. **Not** plan authority. |
| **Postgres issues** | Unchanged: schema `circleai`, orthogonal to RepoPlan ([src/circleai/issues/](src/circleai/issues/)). |
| **Agent applies files** | MCP returns `file_bundle` (paths + content + per-file sha256). Calling agent writes into the working tree. |
| **Agent commits SOR** | MCP does **not** run `git commit` on the happy path. MCP returns a short **`commit_reminder`** with suggested message `circleai: <action> [<revision>]`. |
| **Verify before trust** | Next MCP call reloads tree, verifies hashes vs pending bundle, then marks apply clean. No silent merge. |
| **Git wins** | If PG working rows disagree with verified repo tree, rehydrate working store from repo. |
| **Postgres resource management** | Process-scoped Engine, one Session/UoW per MCP tool call, workspace-keyed `FOR UPDATE`, fail-fast timeouts, exclusive test DB lease. Normative: [docs/design/resource-management.md](docs/design/resource-management.md). Implement as **RM01–RM04** before S11c. |

### What this pivot amends (not replaces)

| SDLC principle today | After pivot |
|---------------------|-------------|
| “MCP is the mediated writer” | “MCP is the mediated **planner**; agent is the SOR **applier**” |
| “Commit-on-transition” (MCP `sor_commit`) | Durable transition = returned files + agent SOR commit + verify |
| “RepoPlan never in Postgres” ([impl-plan.md](impl-plan.md)) | **Authoritative** RepoPlan never in PG; **working store** in PG allowed and must lose to git |

Document amendments land in **S00** (contract freeze) and **S12** (final doc sync).

---

## Architecture snapshot (target)

```mermaid
flowchart TB
  Agent[AgentRuntime]
  MCP[CircleAIMcpServer]
  TransitionApi[TransitionApi]
  PlanIntegrity[PlanIntegrity]
  WorkspaceStore[WorkspaceStore]
  BundleRenderer[BundleRenderer]
  TreeVerifier[TreeVerifier]
  GitSorLoad[GitSorLoadVerify]
  Issues[IssuesService]
  PG[(Postgres)]
  Repo[".circleai/ in repo"]

  Agent -->|"MCP tools"| MCP
  MCP --> TransitionApi
  TransitionApi --> PlanIntegrity
  TransitionApi --> Issues
  PlanIntegrity --> WorkspaceStore
  PlanIntegrity --> BundleRenderer
  PlanIntegrity --> TreeVerifier
  WorkspaceStore --> PG
  WorkspaceStore --> GitSorLoad
  GitSorLoad --> Repo
  BundleRenderer -->|"file_bundle in envelope"| Agent
  Agent -->|"write exact bytes"| Repo
  Agent -->|"git commit SOR"| Repo
  Issues --> PG
```

**Consistency root (unchanged logically):** one `RepoPlan` + monotonic `revision`. Durable success = all bundle files applied to tree + agent SOR commit + verify marks clean + revision in tree matches PG.

**Ephemeral MCP process:** no authoritative state in RAM across calls; reload from repo + PG each request.

---

## Interaction protocol (normative for implementation)

### Sequence

```mermaid
sequenceDiagram
  participant Agent
  participant MCP
  participant PG as PostgresWorkingStore
  participant Repo as RepoDotCircleAI

  Agent->>MCP: orient or mutator
  MCP->>Repo: load tree bytes and hashes
  MCP->>PG: hydrate or reconcile working rows
  MCP->>Repo: verify pending_apply if any
  alt mutator changes plan material
    MCP->>PG: apply transition in working store
    MCP-->>Agent: SuccessEnvelope plus file_bundle plus commit_reminder
    Agent->>Repo: write exact file_bundle paths
    Note over Agent,Repo: Agent git commit when commit_reminder present
  else read only
    MCP-->>Agent: WorkOrder only
  end
  Agent->>MCP: next orient or mutator
  MCP->>Repo: verify all bundle paths match sha256
  alt mismatch
    MCP-->>Agent: Dirty conflict orient_reload
  else match
    MCP->>PG: mark applied clean sync working revision
    MCP-->>Agent: WorkOrder
  end
```

### Envelope extensions

Extend [`SuccessEnvelope`](src/circleai/models/envelopes.py) (and MCP JSON serialization in [`transition_api/serialize.py`](src/circleai/transition_api/serialize.py)):

| Field | Type | Meaning |
|-------|------|---------|
| `file_bundle` | `list[FileBundleEntry]` | Files agent must write. Each entry: `path` (repo-relative, under `.circleai/`), `content` (utf-8 text), `sha256` (hex, lowercase) |
| `bundle_hash` | string | Aggregate sha256 over canonical sorted `{path, sha256}` pairs — all-or-nothing apply token |
| `apply_mode` | enum | `soft_draft` \| `durable_transition` |
| `pending_apply` | bool | `true` until next load verifies tree matches `bundle_hash` |
| `commit_reminder` | string \| null | Short human/agent instruction; see below |
| `suggested_commit_message` | string \| null | e.g. `circleai: propose_gate [42]` for durable transitions |

**`FileBundleEntry` model** (new in `src/circleai/models/sync.py` or similar):

```python
class FileBundleEntry(BaseModel):
    path: str          # e.g. ".circleai/plan.json"
    content: str       # full file body
    sha256: str        # sha256(content.encode("utf-8")).hexdigest()
```

**`bundle_hash` algorithm (locked):**

1. Sort `file_bundle` by `path` ascending.
2. For each entry, append `f"{path}\n{sha256}\n"` to a buffer (UTF-8).
3. `bundle_hash = sha256(buffer).hexdigest()`.

**`commit_reminder` text (locked templates):**

| `apply_mode` | `commit_reminder` |
|--------------|-------------------|
| `soft_draft` | `"Save the returned .circleai/ files to the repo working tree. No SOR commit required yet."` |
| `durable_transition` | `"Save the returned .circleai/ files, then commit them: git add .circleai && git commit -m \"<suggested_commit_message>\""` |

Read-only tools (`orient`, `adr_list`, `adr_get`, `issue_list`, `issue_get`) omit `file_bundle` unless returning recovery apply instructions for pending state.

### Soft draft vs durable transition

| Class | SDLC examples | PG | Returned files | Agent commit | Revision in returned `manifest.json` |
|-------|---------------|-----|----------------|--------------|-------------------------------------|
| **Soft draft** | `pitch_upsert`, `patch_pitch`, soft `backlog_upsert`, soft `pitch_reorder` | Mutate working rows | Yes | No SOR commit | Unchanged until durable |
| **Durable** | `arm_dispatch`, `start_slice`, `complete_slice`, `fail_fast`, `propose_gate`, `resolve_gate`, `pitch_mark_shaped`, gap-fill `backlog_upsert`, `unblock`, `fix_tree` | Mutate + pending_apply row | Yes | **Required** after apply | Bumped in bundle (post-transition revision) |

**No success-as-committed until verify.** A durable mutator may return `revision=N+1` in the bundle; that revision is authoritative in the tree only after apply + verify. Until verify, `pending_apply=true` and mutators that change plan material are blocked (except `orient`, human `fix_tree`, and explicit retry paths per SDLC recovery).

### Dirty machine updates

| State | When |
|-------|------|
| `draft_local` | Soft draft bundle returned; files may differ from last SOR commit |
| `transition_pending` | Durable bundle returned but not yet verified applied, or apply failed |
| `conflict` | Verify failed (partial apply, wrong bytes, stale revision, merge markers) |
| `clean` | Tree verified; durable apply committed by agent when required; PG synced |

Existing `dirty_reason` values remain: `stale_revision`, `merge_conflict`, `transition_failed`. Add **`apply_failed`** when tree bytes ≠ pending bundle (document in S00).

### Mutator blocking while `pending_apply`

When `pending_apply=true`:

- Block all mutating tools except: `orient`, human `fix_tree`, and SDLC `retry_transition` recovery when `dirty_reason=transition_failed`.
- `orient` WorkOrder MUST surface apply/commit guidance in `pack.warnings` or `recovery`.

---

## Checksum and reconcile rules

| Checksum | Where stored | Purpose |
|----------|--------------|---------|
| Per-file `sha256` | Each `file_bundle` entry; `manifest.content_hashes` in returned bundle | Detect partial/wrong apply |
| `bundle_hash` | Envelope + `circleai.pending_apply` PG row | All-or-nothing apply token |
| Tree verify on load | Compare working tree file bytes to pending bundle or last-clean hashes | Drift / hand-edit detection |
| `manifest.last_sor_sha` | After agent SOR commit | Evidence auditor + orient warnings if durable apply verified but SHA stale |
| Repo identity hash | `circleai.repo_workspace.repo_root` + optional `git rev-parse --show-toplevel` | Key PG rows per controlled repo |

### Verify-on-load algorithm (locked)

On every mutator entry and `orient`:

1. Load repo tree bytes for `.circleai/` (existing [`GitSorAdapter.load`](src/circleai/git_sor/adapter.py) read path).
2. If PG has `pending_apply` for this repo:
   - Compute sha256 for each path in pending bundle from tree.
   - If **any** mismatch → set Dirty `conflict`, `dirty_reason=apply_failed`, return `orient_reload` with recovery listing missing/wrong paths.
   - If **all** match → clear pending_apply, sync PG from tree, set Dirty per plan (`draft_local` or `clean`).
3. If no pending_apply but `manifest.content_hashes` in tree present → optional advisory compare (warn only for soft drift until S11b hardens).
4. If PG working revision ≠ tree `manifest.revision` after verify → **rehydrate PG from tree** (git wins).

### Git wins rehydrate

When verified tree and PG disagree on plan content or revision:

1. Parse tree into `RepoPlanBundle`.
2. Upsert PG working tables from bundle.
3. Delete stale pending_apply rows not matching tree `bundle_hash`.
4. Log structured event `working_store_rehydrated_from_repo`.

### MCP crash recovery (T12)

Pending apply persisted in PG survives MCP restart. On next call:

- Reload pending row.
- Run verify-on-load.
- If tree never received files → remain `pending_apply`; `orient` instructs agent to re-apply or re-run mutator with `expected_revision`.

---

## Pitfall controls (must remain true after pivot)

| Pitfall | Control |
|---------|---------|
| Partial apply | Verify requires **all** bundle paths match; no partial credit |
| Agent rewrite | Any byte change fails sha256 verify |
| Ack gap | `pending_apply` blocks mutators; `orient` returns guidance |
| Dual writer | MCP stops `write_working_tree` + `sor_commit` on happy path (S11b) |
| PG down | `orient` MAY read repo-only (hydrate ephemeral in-memory workspace for read); mutators needing PG fail with structured error (like issues today) |
| Hand-edit `.circleai/` | Verify detects drift; human `fix_tree` escape hatch unchanged |
| Product vs SOR commits | Policy A unchanged: product `CircleAI-Slice` commits separate from `.circleai/` SOR commit ([SDLC Product commits vs SOR commits](docs/circleai-sdlc.md#product-commits-vs-sor-commits)) |
| Host enforcement | Hooks/CI unchanged ([`circleai.host_enforcement`](src/circleai/host_enforcement/)) |

---

## Postgres working store — 3NF sketch

Schema: **`circleai`** (same PostgreSQL schema as issues; separate tables). Alembic revision **after** issues migrations.

### Tables

```text
circleai.repo_workspace
  id              PK uuid
  repo_root       text NOT NULL UNIQUE     -- absolute path, normalized
  git_toplevel    text NULL                -- cached `git rev-parse --show-toplevel`
  created_at      timestamptz NOT NULL
  updated_at      timestamptz NOT NULL

circleai.working_manifest
  workspace_id    PK FK → repo_workspace.id ON DELETE CASCADE
  revision        int NOT NULL DEFAULT 0
  last_sor_sha    text NULL
  content_hashes  jsonb NOT NULL DEFAULT '{}'   -- path → sha256 hex
  indexes         jsonb NOT NULL DEFAULT '{}'   -- pitch_ids, approval_ids, etc.
  synced_at       timestamptz NOT NULL           -- last successful verify/rehydrate

circleai.working_plan
  workspace_id    PK FK → repo_workspace.id ON DELETE CASCADE
  dirty           text NOT NULL                -- clean | draft_local | transition_pending | conflict
  dirty_reason    text NULL
  recovery        jsonb NULL
  plan_document   jsonb NOT NULL               -- full plan.json machine document (3NF exception: nested machines in one JSON doc mirroring SOR)
  synced_at       timestamptz NOT NULL

circleai.working_document
  id              PK uuid
  workspace_id    FK → repo_workspace.id ON DELETE CASCADE
  doc_kind        text NOT NULL                -- pitch | adr | approval | decision
  doc_id          text NOT NULL                -- pitch id, adr id, approval id, decision entry id
  relative_path   text NOT NULL                -- e.g. pitches/p1.md under .circleai/
  body            text NOT NULL                -- full file content
  content_sha256  text NOT NULL
  UNIQUE (workspace_id, relative_path)

circleai.pending_apply
  id              PK uuid
  workspace_id    FK → repo_workspace.id ON DELETE CASCADE
  bundle_hash     text NOT NULL
  apply_mode      text NOT NULL                -- soft_draft | durable_transition
  action          text NOT NULL                -- transition name e.g. start_slice
  expected_revision_after int NOT NULL
  suggested_commit_message text NULL
  files           jsonb NOT NULL               -- [{path, content, sha256}, ...]
  created_at      timestamptz NOT NULL
  UNIQUE (workspace_id)                      -- at most one pending apply per repo
```

**3NF notes:**

- `working_plan.plan_document` mirrors [`plan.json`](src/circleai/git_sor/LAYOUT.md) as one JSON document (same exception as git SOR — machine state is a single artifact).
- Narrative docs (pitches, ADRs, decisions, approvals) normalize into `working_document` keyed by path.
- `pending_apply.files` duplicates bundle for crash recovery (not authority — tree wins after verify).
- Do **not** store WorkOrder projections or derived pack fields in PG.

### Pydantic / SQLAlchemy

- SQLAlchemy models: `src/circleai/workspace/models.py`
- Service: `src/circleai/workspace/store.py` (`WorkspaceStore`)
- Reuse existing artifact serde: [`src/circleai/models/serde.py`](src/circleai/models/serde.py), [`src/circleai/git_sor/bundle.py`](src/circleai/git_sor/bundle.py)

---

## Target package additions

```text
src/circleai/
  workspace/              # NEW — PG working store + hydrate/rehydrate
    models.py
    store.py
    bundle.py             # RepoPlanBundle → file_bundle + bundle_hash
    verify.py             # tree bytes → verify pending_apply
  models/
    sync.py               # FileBundleEntry, extended envelope fields
  git_sor/
    adapter.py            # REFACTOR — load + verify only on happy path; write/commit deprecated
  plan_integrity/
    service.py            # REFACTOR — use WorkspaceStore + bundle return
  transition_api/
    serialize.py          # expose new envelope fields to MCP
alembic/versions/
  00N_circleai_workspace_schema.py
tests/circleai/
  test_sync_verify.py
  test_sync_bundle.py
  test_sync_journey_*.py
  test_sync_scenarios_t*.py   # map to T1–T12
```

---

## Dependency order

```mermaid
flowchart LR
  S00[S00_Contract] --> S01[S01_ChecksumsDirty]
  S01 --> S02[S02_PGSchema]
  S02 --> S03[S03_WorkspaceStore]
  S03 --> S04[S04_BundleRenderer]
  S04 --> S05[S05_VerifyPath]
  S05 --> S06[S06_SoftDrafts]
  S06 --> S07[S07_DurableMutators]
  S07 --> S08[S08_OrientPack]
  S08 --> S09[S09_MCPCLIWire]
  S09 --> S10[S10_ScenarioTests]
  S10 --> S11a[S11a_LegacyHarness]
  S11a --> S11b[S11b_HappyPath]
  S11b --> RM01[RM01_EngineTimeoutsLease]
  RM01 --> RM02[RM02_RequestUoW]
  RM02 --> RM03[RM03_IssuesUoW]
  RM03 --> RM04[RM04_WorkspaceForUpdate]
  RM04 --> S11c[S11c_Residual]
  RM04 --> S11d[S11d_Evidence]
  RM04 --> S11e[S11e_SyncJourney]
  S11c --> S11f[S11f_DomainContracts]
  S11d --> S11f
  S11e --> S11f
  S11f --> S12[S12_CutoverDocs]
```

| Phase | Chunks | Theme |
|-------|--------|-------|
| Contract | S00–S01 | Protocol freeze, checksums, Dirty semantics |
| Storage | S02–S05 | PG schema, hydrate, bundle, verify |
| Behavior | S06–S09 | Mutators return files; MCP/CLI wire-up |
| Proof | S10 | Scenario tests under dual-run flag |
| Cutover (happy path) | S11a–S11b | Legacy extract; agent-apply happy path |
| Resource management | RM01–RM04 | Engine, request UoW, issues UoW, workspace locks — **required before S11c** |
| Cutover (remainder) | S11c–S11f | Residual dirty, evidence, test migrate, full suite |
| Docs | S12 | Final doc sync |

---

## Work chunks

### S00 — Contract and doc amendments (protocol freeze)

- [x] **S00 — Contract and doc amendments**

**Goal:** Freeze the agent-apply protocol and envelope fields in normative docs before code changes.

**Prerequisites:** [impl-plan.md](impl-plan.md) C14 complete (contract tests green on current MCP-write path).

**Reads:** This file § Interaction protocol, § Checksum rules; [docs/circleai-sdlc.md](docs/circleai-sdlc.md) Git-native RepoPlan, Sync rules, Host enforcement; [docs/agent-circleai.md](docs/agent-circleai.md)

**Deliverables:**

- Amend [docs/circleai-sdlc.md](docs/circleai-sdlc.md):
  - Design principle 7: repo SOR; MCP mediated **planner**; agent applies returned files; agent commits SOR on durable transitions
  - Replace “MCP-mediated writes” bullet with “MCP returns file bundles; agents apply bytes”
  - Sync rules: durable = files returned + agent commit + verify (not MCP `sor_commit`)
  - Add `dirty_reason=apply_failed`
  - Add envelope field definitions (or pointer to this file § Envelope extensions)
- Amend [docs/agent-circleai.md](docs/agent-circleai.md):
  - New section **Apply protocol**: write `file_bundle` exactly; commit when `commit_reminder` present; never hand-edit `.circleai/` outside bundle
  - Clarify: authoritative RepoPlan in git; PG working store is MCP-internal cache
- Amend [docs/design/infra.md](docs/design/infra.md): persistence split table — PG working store (non-authoritative) + git SOR
- Add `src/circleai/models/sync.py` stub with `FileBundleEntry`, `ApplyMode`, extended envelope types (no behavior yet)
- Update [.cursor/rules/circleai.mdc](.cursor/rules/circleai.mdc) SOR bullet: “Never treat Postgres as **authoritative** plan state”

**Acceptance:**

- Docs consistently describe agent-apply + commit reminder; no doc says MCP runs `git commit` on happy path
- `ApplyMode`, `FileBundleEntry` importable from `circleai.models`
- Existing tests still pass (docs-only + model stubs)

**Out of scope:** WorkspaceStore, mutator refactors

**Unblocks scenarios:** (documentation baseline for all T*)

---

### S01 — Checksum helpers and Dirty semantics

- [x] **S01 — Checksum helpers and Dirty semantics**

**Goal:** Implement locked checksum algorithms and Dirty/`apply_failed` helpers without changing mutator behavior yet.

**Prerequisites:** S00

**Reads:** This file § Checksum and reconcile rules; [`src/circleai/models/enums.py`](src/circleai/models/enums.py); [`src/circleai/plan_integrity/dirty.py`](src/circleai/plan_integrity/dirty.py)

**Deliverables:**

- `src/circleai/workspace/checksums.py`:
  - `sha256_file_content(content: str) -> str`
  - `compute_bundle_hash(entries: list[FileBundleEntry]) -> str` (locked algorithm)
  - `verify_bundle_against_tree(repo_root, entries) -> VerifyResult` with per-path mismatch list
- Add `DirtyReason.APPLY_FAILED` to enums if not present
- Unit tests: bundle_hash deterministic; single-byte change fails verify; partial path set fails

**Acceptance:**

- `uv run pytest tests/circleai/test_sync_checksums.py` passes
- Bundle hash stable across entry order (sort by path)

**Out of scope:** Postgres, PlanIntegrity refactor

**Unblocks scenarios:** T4 (partial), T2 (machinery)

---

### S02 — Alembic 3NF working-store schema

- [x] **S02 — Alembic 3NF working-store schema**

**Goal:** Ship Postgres working-store tables via Alembic; SQLAlchemy models + empty `WorkspaceStore` CRUD skeleton.

**Prerequisites:** S01; C00b issues schema applied

**Reads:** This file § Postgres working store; [alembic/versions/003_circleai_issues_schema.py](alembic/versions/003_circleai_issues_schema.py)

**Deliverables:**

- Alembic revision `00N_circleai_workspace_schema.py` creating tables in § Postgres sketch
- `src/circleai/workspace/models.py` — SQLAlchemy models
- `src/circleai/workspace/store.py` — `get_or_create_workspace(repo_root)`, `upsert_manifest`, `upsert_plan`, `upsert_documents`, `set_pending_apply`, `clear_pending_apply`, `get_pending_apply`
- Tests against Docker Postgres: migrate up; CRUD round-trip

**Acceptance:**

- `uv run alembic upgrade head` clean on empty and existing DBs
- Working store tables in schema `circleai`; no changes to issues tables
- Issues tests still pass

**Out of scope:** Hydrate from git, bundle renderer

**Unblocks scenarios:** T6, T7, T12 (storage)

---

### S03 — WorkspaceStore hydrate and rehydrate from repo

- [x] **S03 — WorkspaceStore hydrate and rehydrate**

**Goal:** Load `.circleai/` from repo into PG working store; rehydrate when git wins.

**Prerequisites:** S02; C02 GitSorAdapter load path

**Reads:** [`src/circleai/git_sor/adapter.py`](src/circleai/git_sor/adapter.py) `load()`; [`src/circleai/git_sor/bundle.py`](src/circleai/git_sor/bundle.py)

**Deliverables:**

- `WorkspaceStore.hydrate_from_repo(repo_root) -> RepoPlanBundle` — uses GitSorAdapter.load, upserts all PG tables
- `WorkspaceStore.rehydrate_from_repo(repo_root)` — git wins; clears conflicting pending_apply
- `WorkspaceStore.load_working_bundle(repo_root) -> RepoPlanBundle` — PG if fresh else hydrate
- Tests: empty PG + populated `.circleai/` → hydrate → PG rows match tree (T6)

**Acceptance:**

- Hydrate populates manifest, plan, all documents
- Rehydrate overwrites stale PG rows when tree revision differs
- `uv run pytest tests/circleai/test_workspace_hydrate.py` passes

**Unblocks scenarios:** **T6**, **T7**

---

### S04 — Bundle renderer (RepoPlanBundle → file_bundle)

- [x] **S04 — Bundle renderer**

**Goal:** Render a `RepoPlanBundle` into `file_bundle` + `bundle_hash` using existing serde (mirror current dual-write output).

**Prerequisites:** S03; C01 serde

**Reads:** [`GitSorAdapter.write_working_tree`](src/circleai/git_sor/adapter.py) (reference output shape); [`src/circleai/models/serde.py`](src/circleai/models/serde.py)

**Deliverables:**

- `src/circleai/workspace/bundle.py`:
  - `render_file_bundle(bundle: RepoPlanBundle, repo_root: Path) -> list[FileBundleEntry]`
  - Recompute `manifest.content_hashes` and indexes in rendered manifest content (same rules as write_working_tree today)
  - `build_apply_envelope_fields(bundle, action, apply_mode) -> dict` returning bundle_hash, commit_reminder, suggested_commit_message
- Golden test: render empty bundle + sample pitch/approval → paths and hashes match prior GitSorAdapter write output

**Acceptance:**

- Rendered files byte-identical to what `write_working_tree` would produce for same bundle
- `uv run pytest tests/circleai/test_sync_bundle.py` passes

**Unblocks scenarios:** **T8** (file set completeness)

---

### S05 — Verify path and pending_apply lifecycle

- [x] **S05 — Verify path and pending_apply lifecycle**

**Goal:** Implement verify-on-load and pending_apply PG lifecycle; wire into a pre-mutator hook (feature-flagged).

**Prerequisites:** S04

**Reads:** This file § Verify-on-load algorithm; [`src/circleai/plan_integrity/service.py`](src/circleai/plan_integrity/service.py)

**Deliverables:**

- `src/circleai/workspace/verify.py` — `verify_pending_apply(repo_root, workspace_store) -> VerifyOutcome`
- `PlanIntegrity` gains optional pre-hook: verify before load (behind `CIRCLEAI_AGENT_APPLY=1` env flag default off until S11b)
- On verify success: clear pending_apply, update PG synced_at
- On verify failure: set Dirty conflict + apply_failed
- Tests: full apply passes; partial fails (T2); byte tamper fails (T4)

**Acceptance:**

- `uv run pytest tests/circleai/test_sync_verify.py` passes
- Flag off → existing behavior unchanged

**Unblocks scenarios:** **T2**, **T4**, **T5** (machinery)

---

### S06 — Soft-draft mutators return bundle (stop MCP write)

- [x] **S06 — Soft-draft mutators return bundle**

**Goal:** Soft drafts mutate PG working store, return `file_bundle`, set pending_apply with `apply_mode=soft_draft`; stop calling `GitSorAdapter.write_working_tree` when flag on.

**Prerequisites:** S05

**Reads:** [`PlanIntegrity.apply_soft_draft`](src/circleai/plan_integrity/service.py); SDLC soft draft table

**Deliverables:**

- Refactor `apply_soft_draft`:
  - Mutate bundle in memory → upsert PG
  - Render file_bundle; persist pending_apply
  - Return SuccessEnvelope with `pending_apply=true`, soft commit_reminder
  - Do not write repo tree when `CIRCLEAI_AGENT_APPLY=1`
- Update MCP serialize to include new fields
- Contract tests for `pitch_upsert` under flag

**Acceptance:**

- With flag on: pitch_upsert returns non-empty file_bundle; repo tree unchanged until agent writes
- With flag off: legacy MCP write path still works
- **T1** test green under flag on

**Unblocks scenarios:** **T1**

---

### S07 — Durable mutators return bundle + commit reminder (stop MCP sor_commit)

- [x] **S07 — Durable mutators return bundle + commit reminder**

**Goal:** Durable mutators mutate PG, return bundle with bumped revision, commit reminder; stop `sor_commit` when flag on.

**Prerequisites:** S06

**Reads:** [`PlanIntegrity.run_durable_mutator`](src/circleai/plan_integrity/service.py); SDLC durable transition list

**Deliverables:**

- Refactor `run_durable_mutator`:
  - On success: render bundle with `revision+1` in manifest content; PG pending_apply durable row; **no** `adapter.sor_commit`
  - `suggested_commit_message = f"circleai: {action} [{revision}]"`
  - Do not set `last_sor_sha` until agent commits (verify + optional orient warning)
- All durable tools routed through PlanIntegrity behave consistently
- Human-only tools (`resolve_gate`, `arm_dispatch`) same envelope contract via CLI

**Acceptance:**

- `propose_gate` under flag returns bundle + commit_reminder; no git commit from MCP
- After agent writes + commits, verify clears pending (T3 partial)
- Legacy path intact when flag off

**Unblocks scenarios:** **T3**, **T8**, **T10**

---

### S08 — Orient pack: pending apply and uncommitted SOR warnings

- [x] **S08 — Orient pack warnings**

**Goal:** `orient` surfaces pending apply, apply_failed recovery, and uncommitted durable apply (tree verified but `last_sor_sha` stale vs HEAD).

**Prerequisites:** S07

**Reads:** [`src/circleai/orientation/service.py`](src/circleai/orientation/service.py)

**Deliverables:**

- Pack warnings:
  - `pending_apply` with action + bundle_hash prefix
  - `uncommitted_sor` when durable verified but no git commit contains `.circleai/` at HEAD
  - Existing `unpushed_commits` unchanged
- WorkOrder priority: apply_failed / pending blocking states per SDLC Dirty table
- Tests: orient with pending apply → guidance WorkOrder

**Acceptance:**

- Orient never silently ignores pending_apply
- `uv run pytest tests/circleai/test_sync_orient_warnings.py` passes

**Unblocks scenarios:** **T3**, **T5**, **T12**

---

### S09 — MCP and CLI wiring + optional CLI auto-write helper

- [x] **S09 — MCP and CLI wiring**

**Goal:** Full MCP JSON schema for new envelope fields; human CLI may auto-apply bundles locally as host helper.

**Prerequisites:** S08

**Reads:** [`src/circleai/transition_api/server.py`](src/circleai/transition_api/server.py); [`src/circleai/cli/main.py`](src/circleai/cli/main.py)

**Deliverables:**

- MCP tool responses include all sync fields
- CLI flag `--apply-bundle` (or default on for human CLI): write returned files to tree after mutator (host helper only; agents still responsible in Cursor)
- Document in [docs/install-configure-use.md](docs/install-configure-use.md) § agent apply protocol
- `CIRCLEAI_AGENT_APPLY` documented in `.env.example`

**Acceptance:**

- Scripted MCP client tests parse new fields
- CLI `resolve_gate --apply-bundle` writes files without breaking human actor rules

**Unblocks scenarios:** **T10**

---

### S10 — Journey and scenario tests (T1–T12)

- [x] **S10 — Scenario tests T1–T12**

**Goal:** Dedicated test module mapping every mandatory scenario to automated tests; all green with `CIRCLEAI_AGENT_APPLY=1`.

**Prerequisites:** S09

**Reads:** [Mandatory test scenarios](#mandatory-test-scenarios) below

**Deliverables:**

- `tests/circleai/test_sync_scenarios.py` — parametrized or named tests T1–T12
- Update journey tests (`test_journey_golden_path.py`, etc.) to agent-apply helper: `apply_file_bundle(repo, envelope)`
- CI runs sync scenarios with Postgres + temp git repos

**Acceptance:**

- All T1–T12 pass with flag on
- Golden path journey passes end-to-end: shape → bet → arm → start → product commit → complete with separate SOR commit

**Unblocks scenarios:** **T1–T12** (full suite)

---

### S11a — Legacy extract and test harness

- [x] **S11a — Legacy extract and test harness**

**Goal:** Move MCP write/commit off `GitSorAdapter` and stabilize shared agent-apply test helpers — without requiring full-suite green.

**Prerequisites:** S10

**Landed (do not redo):** [`src/circleai/git_sor/legacy.py`](src/circleai/git_sor/legacy.py); slim [`adapter.py`](src/circleai/git_sor/adapter.py); [`tests/circleai/sync_test_helpers.py`](tests/circleai/sync_test_helpers.py); `CIRCLEAI_AGENT_APPLY` / `agent_apply_enabled` removed from `src/`.

**Deliverables:**

- `write_working_tree` / `sor_commit` live in `git_sor/legacy.py` (adapter keeps `load`, conflict detect, unpushed SHAs)
- Shared helpers: `finish_envelope`, `seed_sor`, `integrity_with_store`, `write_tree_legacy`
- No `CIRCLEAI_AGENT_APPLY` gating in production code

**Acceptance:**

- `uv run pytest tests/circleai/test_git_sor_adapter.py` passes
- Grep: no `agent_apply_enabled` / `CIRCLEAI_AGENT_APPLY` under `src/`

**Out of scope:** PlanIntegrity cutover, domain/contract migration, full suite

**Unblocks scenarios:** harness for S11b+

---

### S11b — Happy-path cutover only

- [x] **S11b — Happy-path cutover**

**Goal:** Soft-draft and durable success paths always return `file_bundle` via PG; delete MCP write/`sor_commit` on those success paths.

**Prerequisites:** S11a

**WIP in tree:** [`plan_integrity/service.py`](src/circleai/plan_integrity/service.py) already requires `workspace_store` and returns bundles on soft/durable success; [`context.py`](src/circleai/transition_api/context.py) opens store when `DATABASE_URL` set. Finish acceptance tests and remove any remaining flag-era scaffolding in sync soft/durable tests.

**Deliverables:**

- `apply_soft_draft` / `run_durable_mutator` success: PG + pending_apply + envelope only (no tree write, no `sor_commit`)
- Fail closed if `workspace_store` missing
- Orient verify-on-load when store present (no env flag)
- Strip dual-run language from [`.env.example`](.env.example) and install docs row for the flag (full narrative remains S12)

**Acceptance:**

- `uv run pytest tests/circleai/test_sync_soft_draft.py tests/circleai/test_sync_durable.py tests/circleai/test_sync_verify.py` passes
- Grep: PlanIntegrity soft/durable success path does not call `write_working_tree` / `sor_commit`

**Out of scope:** rejection/callback residual writes, evidence SHA, domain/contracts, full suite

**Unblocks scenarios:** T1, T3 machinery under always-on apply

**Gate:** Do not start S11c until **RM01–RM04** are checked off. Resource contention made S11 thrash; implement [resource-management.md](docs/design/resource-management.md) for real first.

---

### RM01 — Engine, timeouts, test lease

- [x] **RM01 — Engine, timeouts, test lease**

**Goal:** Shared process Engine + fail-fast Postgres timeouts + exclusive pytest DB lease. No handler rewrite yet.

**Prerequisites:** S11b; [docs/design/resource-management.md](docs/design/resource-management.md)

**Touch:** [`src/circleai/issues/db.py`](src/circleai/issues/db.py), [`tests/conftest.py`](tests/conftest.py); small unit/integration tests under `tests/circleai/`.

**Deliverables:**

- Lazy process singleton `get_engine()` / shared `sessionmaker`; `session_scope()` uses it (stop `create_engine` per call)
- On connect: `lock_timeout` + `statement_timeout` (seconds-scale defaults; overridable via settings if already patterned)
- Session-scoped pytest advisory lock (or file lock) before migrate/TRUNCATE; second process fails with a clear message
- Document “one pytest process per `DATABASE_URL`”

**Acceptance:**

- Focused: engine singleton identity test; lease contention test (subprocess or documented fixture)
- `uv run pytest tests/circleai/test_sync_soft_draft.py tests/circleai/test_sync_durable.py tests/circleai/test_sync_verify.py` still green
- Grep: request-path `session_scope` no longer constructs a new Engine each call

**Out of scope:** collapsing integrity/orient scopes; `FOR UPDATE`; S11c+

**Unblocks scenarios:** stable multi-process test substrate for RM02+

---

### RM02 — Request UoW for TransitionApi

- [x] **RM02 — Request UoW for TransitionApi**

**Goal:** One Session / one commit per MCP tool call for RepoPlan handlers; tests bind the fixture Session.

**Prerequisites:** RM01

**Touch:** [`src/circleai/issues/db.py`](src/circleai/issues/db.py) (or small `circleai/db/uow.py`), [`src/circleai/transition_api/context.py`](src/circleai/transition_api/context.py), [`src/circleai/transition_api/handlers.py`](src/circleai/transition_api/handlers.py), [`tests/conftest.py`](tests/conftest.py), [`tests/circleai/sync_test_helpers.py`](tests/circleai/sync_test_helpers.py), handler-facing sync tests.

**Deliverables:**

- `uow_scope()` + ambient join (e.g. `contextvars`): open at handler edge; inner code joins, does not open a sibling session
- Mutator path: integrity work + `_finalize_envelope` / orient share **one** UoW (collapse today’s integrity-close-then-orient-open split)
- `workspace_integrity_scope` / `workspace_orient_scope` either become joiners or are replaced by UoW-aware helpers
- Pytest: bind `db_session` into ambient UoW so `handle_*` does not open a second connection
- Remove “must `commit()` before `handle_*` to avoid deadlock” as a required pattern (delete those commits where they were only lock workarounds)

**Acceptance:**

- Soft/durable/verify + a representative handler serialize test pass **without** dual-session pre-commits
- Assert (test or review): one Session used across mutator + finalize for a single `handle_*`
- No nested `session_scope` inside an open UoW on TransitionApi paths

**Out of scope:** issues handlers (RM03); workspace `FOR UPDATE` (RM04); full `tests/circleai/` green

**Unblocks scenarios:** deadlock-free handler tests for S11e/S11f migration

---

### RM03 — Issues on UoW + request-path cleanup

- [x] **RM03 — Issues on UoW + request-path cleanup**

**Goal:** Issue tools use the same Engine/UoW rules; eliminate remaining Engine-per-call / ad-hoc scopes on the MCP request path.

**Prerequisites:** RM02

**Touch:** issue `handle_issue_*` in [`handlers.py`](src/circleai/transition_api/handlers.py); any remaining bare `session_scope()` callers in `src/circleai/`.

**Deliverables:**

- Each issue tool: one `uow_scope()` (or join ambient if already opened at a single facade)
- `session_scope()` is either a thin wrapper over UoW for legacy callers or removed from production request paths
- Grep clean: no `create_engine(` in request handlers; only `get_engine()` / factory

**Acceptance:**

- Issue-related tests that use Postgres still pass (e.g. T9 / issue CLI tests already in tree)
- Grep acceptance as above

**Out of scope:** `FOR UPDATE`; S11 domain migration

**Unblocks scenarios:** T9 under shared Engine/UoW

---

### RM04 — Workspace-keyed writers (multi-repo first-class)

- [x] **RM04 — Workspace-keyed writers**

**Goal:** Row-level isolation by `repo_workspace` so two MCP processes on different repos do not block each other; same-repo writers contend predictably.

**Prerequisites:** RM03

**Touch:** [`src/circleai/workspace/store.py`](src/circleai/workspace/store.py), mutator entry that opens workspace UoW, new concurrency tests.

**Deliverables:**

- After get-or-create: `SELECT … FOR UPDATE` on `repo_workspace` for working-store mutators (same Session as UoW)
- Race-safe `get_or_create_workspace` (unique violation retry / upsert)
- Tests:
  - **Multi-repo:** two repos / two stores (or two threads/processes) mutate in parallel without cross-repo lock wait on happy path
  - **Same-repo:** overlapping writers either serialize briefly or fail within `lock_timeout` / domain reject — no hang, no corrupt cache

**Acceptance:**

- New concurrency tests green with Postgres
- Soft/durable/verify still green
- [resource-management.md](docs/design/resource-management.md) §10 multi-repo / same-repo signals satisfied for automated coverage we can run in-repo

**Out of scope:** relaxing SDLC one-claim; template DB / xdist (P3); starting S11c before this checkbox

**Unblocks scenarios:** multi-repo MCP processes on shared Postgres; S11c+

---

### S11c — Residual dirty paths and fix_tree

- [ ] **S11c — Residual dirty and fix_tree**

**Goal:** Mutator callback failure and dirty rejection paths stop MCP-writing the tree; human `fix_tree` is the only production user of `legacy` write/commit.

**Prerequisites:** S11b, **RM04**

**WIP in tree:** `fix_tree` already uses `legacy`; some reject/callback paths already call `_persist_pending_apply`. Confirm behavior and tests.

**Deliverables:**

- Callback failure / merge-conflict / stale-revision dirty markers: persist via PG + pending apply (or equivalent), not `write_working_tree`
- `fix_tree`: `legacy.write_working_tree` + optional `legacy.sor_commit` only
- Rewrite former `sor_commit` failure tests to agent-apply failure modes (`transition_failed` / pending / apply_failed)

**Acceptance:**

- `uv run pytest tests/circleai/test_plan_integrity.py` passes
- Grep: production `write_working_tree` / `sor_commit` only from `fix_tree` (via legacy)

**Out of scope:** domain suite, contracts, full suite

**Unblocks scenarios:** T2/T4/T5 residual guards

---

### S11d — Evidence and last_sor_sha

- [ ] **S11d — Evidence and last_sor_sha**

**Goal:** Agent-committed SOR SHAs are visible to evidence audit; tree `manifest.last_sor_sha` catches up on subsequent applies.

**Prerequisites:** S11b, **RM04**

**WIP in tree:** [`evidence.py`](src/circleai/plan_audit/evidence.py) allows unset tree `last_sor_sha` when HEAD is already a SOR commit; orient `_maybe_sync_last_sor_sha` updates PG. Finish render/sync so next durable bundle embeds the SHA.

**Deliverables:**

- Soft/durable render pulls PG-synced `last_sor_sha` into rendered `manifest.json` when present
- Evidence Policy A + `last_sor_sha_valid` accept agent `circleai:` / pure-`.circleai/` commits without assuming MCP set the field mid-transition
- Orient tests for sync-after-agent-commit remain green

**Acceptance:**

- `uv run pytest tests/circleai/test_evidence_auditor.py tests/circleai/test_sync_orient_warnings.py` passes

**Out of scope:** domain/contracts, full suite

**Unblocks scenarios:** T3 last_sor_sha closure

---

### S11e — Sync, journey, and CLI test migrate

- [ ] **S11e — Sync journey CLI migrate**

**Goal:** Scenario, journey, CLI, and MCP-wire tests use store + `finish_envelope` (or CLI `--apply-bundle`); remove production-style MCP write seeding.

**Prerequisites:** S11b, **RM04**

**WIP in tree:** Many sync/journey/CLI tests already take `workspace_store`; `_seed_sor_legacy` in scenarios may still use bare `PlanIntegrity` — replace with `write_tree_legacy` or agent-apply `seed_sor`.

**Deliverables:**

- [`test_sync_scenarios.py`](tests/circleai/test_sync_scenarios.py), [`test_journey_golden_path.py`](tests/circleai/test_journey_golden_path.py), [`test_cli.py`](tests/circleai/test_cli.py), [`test_sync_mcp_wire.py`](tests/circleai/test_sync_mcp_wire.py) green under always-on apply
- No `_seed_sor_legacy` that calls production mutators without a store
- Drop remaining `setenv`/`delenv` `CIRCLEAI_AGENT_APPLY` scaffolding if any

**Acceptance:**

- Named files above pass with Postgres available
- Run only this set (do not require full suite)

**Out of scope:** betting/execution/contracts; S11f owns those

**Unblocks scenarios:** T1–T12 under always-on apply

---

### S11f — Domain tests, contracts, full suite

- [ ] **S11f — Domain contracts and suite**

**Goal:** Migrate remaining domain and C14 contract tests to PG + apply helpers; prove the cutover with the full suite.

**Prerequisites:** S11c, S11d, S11e

**Deliverables:**

- Domain suites use `workspace_store` + `finish_envelope` / helpers: betting, execution, dispatch, orientation, consent, knowledge, process_memory, host_enforcement, transition_api as needed
- [`test_contracts.py`](tests/circleai/test_contracts.py) + [`contract_helpers.py`](tests/circleai/contract_helpers.py): every mutator/handler path applies returned bundles before asserting tree/git state
- Host enforcement updates if needed for agent-committed SOR
- One chunk at a time within this file set if a PR gets large; still one board checkbox when full acceptance passes

**Acceptance:**

- `uv run pytest tests/circleai/` passes
- No production happy-path `sor_commit` in PlanIntegrity
- Mark this chunk done (S11 cutover complete for code)

**Out of scope:** S12 documentation narrative / dogfood cutover checklist

**Unblocks scenarios:** regression guard for all T*

---

### S12 — Cutover, impl-plan cross-links, agent rules final sync

- [ ] **S12 — Cutover and doc final sync**

**Goal:** Final documentation cutover; cross-link boards; migration notes for repos mid-flight.

**Prerequisites:** S11f

**Deliverables:**

- Update [impl-plan.md](impl-plan.md) § Postgres modeling: clarify authoritative vs working store; link to this file
- Final pass on [docs/agent-circleai.md](docs/agent-circleai.md), [docs/circleai-sdlc.md](docs/circleai-sdlc.md), [docs/design/infra.md](docs/design/infra.md), [src/circleai/git_sor/LAYOUT.md](src/circleai/git_sor/LAYOUT.md) § dual-write rule
- Add **Cutover** section to this file (below) with checkbox marked complete
- Update [.cursor/rules/circleai.mdc](.cursor/rules/circleai.mdc)

**Acceptance:**

- No doc contradicts agent-apply protocol
- impl-plan and sync-impl cross-link each other

**Unblocks scenarios:** documentation sign-off

---

## Mandatory test scenarios

Each scenario MUST have an automated test in **S10** (and supporting unit tests in earlier chunks as noted). Run with `CIRCLEAI_AGENT_APPLY=1` and Postgres available.

| ID | Scenario | Steps | Expected outcome | Primary chunk |
|----|----------|-------|------------------|---------------|
| **T1** | Soft draft happy path | `pitch_upsert` → apply file_bundle → `orient` | `dirty=draft_local`; tree matches bundle; no SOR commit required; `pending_apply` cleared after verify | S06, S10 |
| **T2** | Partial durable apply | `propose_gate` → apply only `plan.json`, skip approvals → next MCP call | Verify fails; Dirty `conflict`, `dirty_reason=apply_failed`; mutators blocked; orient recovery lists missing paths | S05, S10 |
| **T3** | Durable full apply + commit | `propose_gate` → apply all files → verify → agent `git commit` → `orient` | `pending_apply` false; `commit_reminder` was present on mutator response; after commit `last_sor_sha` matches HEAD; Dirty clean | S07, S08, S10 |
| **T4** | Agent byte tamper | Apply bundle but change one character in a file → next MCP call | Verify fails; apply_failed; no PG revision advance beyond conflict state | S01, S05, S10 |
| **T5** | Stale expected_revision with pending | Durable mutator returns pending → call another durable mutator with old `expected_revision` before verify | Rejection stale_revision or blocked pending guard; orient instructs apply first | S05, S08, S10 |
| **T6** | PG empty, repo populated | Delete PG workspace rows; `.circleai/` on disk → `orient` | Hydrate from repo; orient WorkOrder matches pre-delete state; no data loss | S03, S10 |
| **T7** | PG stale, repo wins | Mutate PG row revision without tree change → `orient` | Rehydrate from repo; PG matches tree; warning logged | S03, S10 |
| **T8** | ADR approve bundle atomicity | Human `resolve_gate` approve `adr_create` | file_bundle includes `adrs/<id>.md`, `approvals/<id>.json`, `plan.json`, `manifest.json` together; partial set fails verify | S04, S07, S10 |
| **T9** | Issues isolation | `issue_create` / `issue_list` | Postgres only; response has no `file_bundle`; RepoPlan tools unaffected | S02, S10 |
| **T10** | Human mutators same protocol | CLI `arm_dispatch` / `resolve_gate` with apply | Same envelope fields as MCP; files land in tree via host helper or manual apply | S07, S09, S10 |
| **T11** | Product vs SOR separation | `complete_slice` flow | Product commit with `CircleAI-Slice` trailer required separately; SOR bundle commit separate; complete fails if only one done | S07, S10 |
| **T12** | MCP crash recovery | Durable mutator returns bundle; simulate restart before apply; apply files; next call | pending_apply from PG or re-propose; no silent revision skip; verify succeeds after apply | S02, S05, S08, S10 |

### Scenario test helper (reference for S10)

```python
def apply_file_bundle(repo_root: Path, envelope: SuccessEnvelope) -> None:
    assert envelope.file_bundle is not None
    for entry in envelope.file_bundle:
        path = repo_root / entry.path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(entry.content, encoding="utf-8")
```

Agents implementing S10 SHOULD use this helper in tests; production agents must equivalent logic.

---

## Cutover notes (complete in S12)

When flipping to agent-apply as the only path (**S11b–S11f**):

1. **In-flight repos** with uncommitted `.circleai/` from legacy MCP writes: run `orient`; if clean, continue. If `draft_local`, commit or discard before finishing S11f.
2. **Mid-pending legacy**: no PG `pending_apply` row — first load hydrates from tree only.
3. **Environment**: dual-run `CIRCLEAI_AGENT_APPLY=1` applied during S06–S10; flag removed in S11a/S11b (agent-apply always on when `DATABASE_URL` is set).
4. **Agent instructions**: point coding agents to [docs/agent-circleai.md](docs/agent-circleai.md) apply section after S12.

- [ ] Cutover checklist executed on dogfood repo (mark in S12)

---

## Related documents

| Document | Relationship |
|----------|--------------|
| [impl-plan.md](impl-plan.md) | v1 foundation (C00–C16); complete before S00 |
| [docs/agent-circleai.md](docs/agent-circleai.md) | Agent rules; amended S00/S12 |
| [docs/circleai-sdlc.md](docs/circleai-sdlc.md) | Normative SDLC; amended S00/S12 |
| [docs/install-configure-use.md](docs/install-configure-use.md) | Operator setup; agent apply section S09/S12 |
| [docs/design/infra.md](docs/design/infra.md) | Stack; persistence split amended S00/S12 |
| [docs/design/resource-management.md](docs/design/resource-management.md) | Postgres Engine/UoW/locks/test lease; implement as RM01–RM04 before S11c |
| [.cursor/rules/circleai.mdc](.cursor/rules/circleai.mdc) | Always-on agent rules; amended S00/S12 |

---

## Agent picker quick reference

**Next chunk:** first `- [ ]` in [Work chunks](#work-chunks) whose prerequisites are all `- [x]`.

**When finishing a chunk:**

1. Run acceptance tests listed in that chunk.
2. Run scenario IDs listed in **Unblocks scenarios** for that chunk.
3. Mark chunk `- [x]`.
4. Do not start the next chunk in the same PR unless small and explicitly scoped.
