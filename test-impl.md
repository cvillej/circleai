# CircleAI Test Implementation Plan

Executable work board for durable test investment: SOR end-state audit, consumer-path MCP client, protocol smoke, and long journey tests. Check off one chunk at a time. Each chunk is sized for a single AI agent session / focused PR.

**Prerequisites:** CircleAI v1 product chunks **C00–C15** (including C00b / C11b) are complete. C14 contract tests are the existing proof bar.

**Normative authority (do not invent process rules):**

- [docs/circleai-sdlc.md](docs/circleai-sdlc.md) — state machines, transition tables, WorkOrder priority, SOR layout
- [src/circleai/git_sor/LAYOUT.md](src/circleai/git_sor/LAYOUT.md) — on-disk `.circleai/` layout
- [docs/install-configure-use.md](docs/install-configure-use.md) — MCP testing research and mental model

When an invariant or audit rule is unclear, **cite the SDLC table**. Narrative in this file is guidance only.

---

## How to use

1. Work chunks in order (`T00` → `T09`). Do not start a chunk until its prerequisites are checked off.
2. One chunk active at a time. Mark `- [ ]` → `- [x]` only when **Acceptance** passes.
3. Tests MAY simulate `actor=human` for HITL edges (same as C14).
4. **RepoPlan audit target is git SOR** (`.circleai/`), not Postgres. Postgres audit applies only to **issues** (`circleai` schema).
5. Do **not** replace C14 handler tests; extend them with end-state audit and consumer-path journeys.

**Explicitly out of scope for all chunks:**

- Gherkin / pytest-bdd wrapper
- Mock LLM / tool-selection evals
- Postgres as RepoPlan SOR
- Combinatorial graph walker for full execution graph
- stdio-heavy CI matrix (one smoke test in T05 is enough)

---

## Architecture snapshot

```mermaid
flowchart TB
  subgraph journeys [JourneyTests_T06_T08]
    J1[GoldenPath]
    J2[PivotPath]
    J3[MultiPitch]
  end
  subgraph client [T04_T05]
    ScriptedMCP[ScriptedMcpClient]
    ProtocolSmoke[ProtocolSmoke]
  end
  subgraph audit [T01_T03_T09]
    PlanAuditor[PlanAuditor]
    EvidenceAuditor[EvidenceAuditor]
    IssuesAuditor[IssuesAuditor]
  end
  C14[C14_contract_tests_T02]
  GitSor[".circleai/ + git"]
  Postgres[(circleai.issue)]

  J1 --> ScriptedMCP
  J2 --> ScriptedMCP
  J3 --> ScriptedMCP
  ScriptedMCP --> GitSor
  J1 --> PlanAuditor
  J2 --> PlanAuditor
  J3 --> PlanAuditor
  PlanAuditor --> EvidenceAuditor
  C14 --> PlanAuditor
  J3 --> IssuesAuditor
  IssuesAuditor --> Postgres
  ProtocolSmoke --> ScriptedMCP
```

**Key idea:** Journey tests drive tools like a consumer (MCP client with `actor` / `session_id`). Assertions come from **end-state auditors** over git SOR (+ optional Postgres issues), not from re-testing every transition in isolation.

---

## Target package layout (after all chunks)

```text
src/circleai/
  plan_audit/
    __init__.py
    errors.py           # AuditViolation, AuditReport
    auditor.py          # PlanAuditor — SOR invariants
    evidence.py         # EvidenceAuditor — git trailers, Policy A
    issues.py           # IssuesAuditor — Postgres 3NF (T09)

tests/circleai/
  journey_helpers/
    __init__.py
    scripted_mcp_client.py
    audit_fixture.py    # optional; may live in conftest.py
  test_plan_auditor.py
  test_evidence_auditor.py
  test_mcp_protocol.py
  test_journey_golden_path.py
  test_journey_pivot.py
  test_journey_multi_pitch.py
  contract_helpers.py   # existing — reuse for git commit helpers
  test_contracts.py   # existing — wired to PlanAuditor in T02
```

---

## Dependency order

```mermaid
flowchart LR
  T00[T00_Scaffold] --> T01[T01_PlanAuditor]
  T01 --> T02[T02_C14Integration]
  T01 --> T03[T03_EvidenceAuditor]
  T01 --> T04[T04_ScriptedMcpClient]
  T04 --> T05[T05_ProtocolSmoke]
  T03 --> T06[T06_JourneyGolden]
  T05 --> T06
  T01 --> T07[T07_JourneyPivot]
  T05 --> T07
  T01 --> T08[T08_JourneyMultiPitch]
  T05 --> T08
  T01 --> T09[T09_IssuesAuditor]
  T08 --> T09
```

| Phase | Chunks | Theme |
|-------|--------|-------|
| Foundation | T00–T03 | Scaffold, SOR auditor, C14 hook-in, git evidence checks |
| Consumer path | T04–T05 | Scripted MCP client, protocol smoke |
| Journeys | T06–T08 | Long consumer-path scenarios + end audit |
| Supporting | T09 | Postgres issues auditor |

---

## Work chunks

### T00 — Scaffold

- [x] **T00 — Scaffold**

**Goal:** Package stubs for auditors and journey helpers; confirm work board is in place.

**Prerequisites:** none (C14 already green)

**Reads:** [test-impl.md](test-impl.md) (this file), [impl-plan.md](impl-plan.md) (format reference)

**Deliverables:**

- This file at repo root with full chunk board and checklist
- Package stub: `src/circleai/plan_audit/` with `__init__.py`, `errors.py` (`AuditViolation` dataclass, `AuditReport`)
- Test support stub: `tests/circleai/journey_helpers/` with `__init__.py`
- Link from [docs/install-configure-use.md](docs/install-configure-use.md) § Automated MCP testing

**Acceptance:**

- `test-impl.md` readable standalone; chunk checklist at bottom
- Stubs importable: `from circleai.plan_audit.errors import AuditViolation`
- `uv run pytest` still green (no behavior change)

**Out of scope:** auditor logic, MCP client, journey tests

---

### T01 — PlanAuditor (SOR invariants)

- [x] **T01 — PlanAuditor (SOR invariants)**

**Goal:** Load `.circleai/` via existing `GitSorAdapter` and assert global RepoPlan invariants from SDLC.

**Prerequisites:** T00

**Reads:** [docs/circleai-sdlc.md](docs/circleai-sdlc.md) state machines; [src/circleai/git_sor/LAYOUT.md](src/circleai/git_sor/LAYOUT.md)

**Deliverables — `src/circleai/plan_audit/auditor.py`:**

- `PlanAuditor(repo_root: Path)` → `audit() -> AuditReport` (list of violations; `assert_clean()` raises on any)
- Checks (cite SDLC in docstrings):

| Check | Rule |
|-------|------|
| `at_most_one_active_pitch` | ≤1 pitch in `active` |
| `at_most_one_claim` | ≤1 `session_claim` |
| `dispatch_consistent` | dispatch state matches armed slice / claim / active pitch |
| `backlog_order_valid` | `backlog_order` ids exist in `slices`; referenced slices valid |
| `slice_states_valid` | closed enum values; terminal slices not open |
| `approval_files_match_index` | `approvals_index` ↔ files under `approvals/` |
| `pitch_queue_consistent` | queue ids exist in `pitches`; no duplicates |
| `dirty_recovery_state` | if `transition_pending` / `conflict`, `dirty_reason` set appropriately |
| `revision_non_negative` | manifest `revision` ≥ 0 |
| `no_orphan_pending_blocking` | pending bet/ship/cut consistent with dispatch / blocking guards |

- Unit tests: `tests/circleai/test_plan_auditor.py` on synthetic bad bundles (hand-edited `plan.json` in temp repos or constructed invalid `Plan`)

**Acceptance:**

- Auditor passes on empty plan and on repo after `seed_active_pitch` + backlog from [contract_helpers.py](tests/circleai/contract_helpers.py)
- At least 5 negative cases (one invariant each) fail with clear violation messages
- No MCP transport dependency

**Out of scope:** git log / trailer checks (T03), MCP client (T04)

---

### T02 — Wire auditor into C14

- [x] **T02 — Wire auditor into C14**

**Goal:** Every existing contract test gets a free end-state sanity check.

**Prerequisites:** T01

**Reads:** [tests/circleai/test_contracts.py](tests/circleai/test_contracts.py)

**Deliverables:**

- Pytest fixture `assert_plan_consistent(temp_git_repo)` in [tests/conftest.py](tests/conftest.py) or `tests/circleai/journey_helpers/audit_fixture.py`
- Explicit call at end of each test in `test_contracts.py` (or autouse fixture scoped to that module)
- One negative test proving fixture catches a broken post-condition

**Acceptance:**

- Full `uv run pytest tests/circleai/test_contracts.py` green
- Deliberately broken post-condition in one test fails `PlanAuditor`

**Out of scope:** changing C14 scenario coverage

---

### T03 — EvidenceAuditor (git + Policy A)

- [x] **T03 — EvidenceAuditor (git + Policy A)**

**Goal:** Audit product evidence chain separate from `plan.json` machine state.

**Prerequisites:** T01

**Reads:** SDLC commit handshake; [src/circleai/host_enforcement/policy.py](src/circleai/host_enforcement/policy.py); [src/circleai/execution/evidence.py](src/circleai/execution/evidence.py)

**Deliverables — `src/circleai/plan_audit/evidence.py`:**

- `EvidenceAuditor(repo_root, plan, manifest)`:
  - For each `done` slice: product commit exists after claim with matching `CircleAI-Slice: <id>` trailer
  - SOR commits (`circleai:` prefix in message) separate from product commits for complete transitions
  - `manifest.last_sor_sha` matches an actual commit touching `.circleai/`
  - Optional: run `validate_commit_policy` on relevant commit messages
- Tests: `tests/circleai/test_evidence_auditor.py` using [contract_helpers.product_commit](tests/circleai/contract_helpers.py)

**Acceptance:**

- Passes after `test_contract_one_slice_handshake_*` setup
- Fails when trailer wrong or SOR folded into product commit

**Out of scope:** MCP client journeys (T06+)

---

### T04 — ScriptedMcpClient

- [x] **T04 — ScriptedMcpClient**

**Goal:** Test helper that calls tools the way Cursor would — via MCP, with `actor` / `session_id`.

**Prerequisites:** T01

**Reads:** [src/circleai/transition_api/server.py](src/circleai/transition_api/server.py); [MCP Python SDK — Testing](https://py.sdk.modelcontextprotocol.io/v1/testing/)

**Deliverables — `tests/circleai/journey_helpers/scripted_mcp_client.py`:**

- Wrap `Client(create_mcp_server())` (mcp 2.0 in-memory transport via official SDK)
- Accept `repo_root`; call `set_context(TransitionContext.from_repo(repo_root))` before session
- Role helpers:
  - `as_human()` → injects `actor="human"`
  - `as_agent(session_id="test-agent-1")` → injects `actor="agent"` + `session_id`
- Thin methods: `orient()`, `pitch_upsert(...)`, `arm_dispatch(...)`, etc. — return parsed dict responses
- `assert_ok(result)` helper
- Smoke tests in `tests/circleai/test_scripted_mcp_client.py` or folded into T05

**Acceptance:**

- Golden-path subset via client: orient → pitch_upsert → pitch_mark_shaped → propose_gate
- `arm_dispatch(actor="agent")` returns structured rejection (gate enforcement smoke)

**Out of scope:** stdio subprocess (T05), full journeys (T06+)

---

### T05 — MCP protocol smoke suite

- [x] **T05 — MCP protocol smoke suite**

**Goal:** CI guard for tool catalog, schemas, and wire path.

**Prerequisites:** T04

**Reads:** [src/circleai/transition_api/server.py](src/circleai/transition_api/server.py)

**Deliverables — `tests/circleai/test_mcp_protocol.py`:**

- `list_tools` snapshot: all 21 tool names registered (match server.py)
- `orient` returns WorkOrder envelope keys (`ok`, `work_order`, `revision`)
- Illegal actor: agent `arm_dispatch` rejected
- Optional: one stdio subprocess smoke (`uv run circleai-mcp --help` or minimal Inspector) — **one test only**; covered by `test_circleai_mcp_help_exits_zero` in `test_transition_api.py` (Layer 3)

**Acceptance:**

- In-memory suite runs in <5s; full `uv run pytest` green
- Tool name drift fails test

**Out of scope:** long journeys (T06+)

---

### T06 — Journey: golden path (ship)

- [x] **T06 — Journey: golden path (ship)**

**Goal:** Long consumer-path test: one bet, multiple slices, ship.

**Prerequisites:** T03, T05

**Reads:** SDLC ship/cut tables; [contract_helpers.py](tests/circleai/contract_helpers.py)

**Deliverables — `tests/circleai/test_journey_golden_path.py`:**

Scenario (`ScriptedMcpClient` + real git commits):

1. Shape pitch + backlog (3 slices)
2. Human: approve bet, arm; agent start/complete slice 1
3. Repeat slices 2–3 (arm → start → product commit → complete)
4. Human: propose/approve ship
5. `PlanAuditor` + `EvidenceAuditor` full audit
6. Assert: pitch `shipped`, dispatch `idle_no_bet`, all slices `done`, revision advanced appropriately

**Acceptance:**

- Single test (or parametrized sub-steps) green
- Removing one trailer causes `EvidenceAuditor` failure

**Out of scope:** multi-pitch (T08), issues (T09)

---

### T07 — Journey: pivot path

- [ ] **T07 — Journey: pivot path**

**Goal:** `replan_bet` + `fill_gap` mid-bet without breaking invariants.

**Prerequisites:** T03, T05

**Reads:** SDLC fail_fast / replan_bet tables

**Deliverables — `tests/circleai/test_journey_pivot.py`:**

1. Active bet, complete slice 1
2. On slice 2: `fail_fast(replan_bet)` — supersede unfinished, rebuild backlog
3. `fill_gap` / new slice via `backlog_upsert(gap_fill=True)`
4. Complete remaining work
5. End audit: superseded slices immutable; completed slice 1 still `done`; dispatch never auto-armed

**Acceptance:**

- `PlanAuditor` passes at end
- Agent `arm_dispatch` rejected without human

**Out of scope:** multi-pitch ship chain (T08)

---

### T08 — Journey: multi-pitch lifecycle

- [ ] **T08 — Journey: multi-pitch lifecycle**

**Goal:** Ship pitch A → queue advances → shape/bet pitch B.

**Prerequisites:** T03, T05

**Reads:** SDLC pitch queue + bet eligibility

**Deliverables — `tests/circleai/test_journey_multi_pitch.py`:**

1. Queue pitches `p1`, `p2` (p2 intent or shaped)
2. Bet + ship `p1`
3. Bet approve `p2`, implement one slice
4. End audit: final state consistent; `p1` terminal `shipped`; at most one active pitch at end

**Acceptance:**

- `PlanAuditor` passes; `orient` on final state returns legal WorkOrder (shaping or `await_dispatch`)

**Out of scope:** issues Postgres audit (T09)

---

### T09 — IssuesAuditor (Postgres)

- [ ] **T09 — IssuesAuditor (Postgres)**

**Goal:** End-state audit for supporting issues store when journeys file issues.

**Prerequisites:** T01, T08 (or T06)

**Reads:** [docs/install-configure-use.md](docs/install-configure-use.md) issues section; [src/circleai/issues/](src/circleai/issues/)

**Deliverables — `src/circleai/plan_audit/issues.py`:**

- `IssuesAuditor(session)`:
  - Status derived from dates (`requested` / `accepted` / `completed`)
  - Date order: `requested_at` ≤ `accepted_at` ≤ `completed_at`
  - `type_code` FK valid (`bug` \| `change` \| `feature`)
- Dedicated test or extension of T06/T08: agent `issue_create` → human accept → complete → `IssuesAuditor`
- Prove issues never written to `.circleai/`

**Acceptance:**

- Uses existing Postgres test fixture from [tests/conftest.py](tests/conftest.py)
- Skips gracefully if `DATABASE_URL` unavailable (match [test_issues_mcp.py](tests/circleai/test_issues_mcp.py) pattern)

**Out of scope:** issues → pitch automation; GitHub sync

---

## Definition of done (test investment v1)

Test investment v1 is done when **T00–T09** are checked off and:

1. **PlanAuditor** runs after every C14 contract test (T02).
2. **EvidenceAuditor** validates done-slice handshake (T03).
3. **ScriptedMcpClient** drives at least 3 long journeys via in-memory MCP (T06–T08).
4. **Protocol smoke** catches tool catalog drift (T05).
5. **IssuesAuditor** validates Postgres when issues are exercised (T09).
6. Full `uv run pytest` green on CI or local.

**Deferred (no chunk — do not build unless explicitly re-scoped):**

- Gherkin / pytest-bdd readability layer over scripted client
- LLM tool-selection evals
- Combinatorial state-machine graph walker
- Multi-transport CI matrix beyond one stdio smoke

---

## Deferred work (document only)

| Item | Why deferred |
|------|----------------|
| Gherkin / pytest-bdd | Readability for stakeholders; not required for regression. Add as thin layer over T04 client if needed. |
| LLM tool-selection evals | Tests model routing, not CircleAI correctness; flaky. |
| Full execution graph in one scenario | Combinatorial; maintain auditors + focused journeys instead. |
| Postgres RepoPlan audit | Violates SDLC — plan lives in git only. |

---

## Chunk checklist (board)

- [x] T00 — Scaffold
- [x] T01 — PlanAuditor (SOR invariants)
- [x] T02 — Wire auditor into C14
- [x] T03 — EvidenceAuditor (git + Policy A)
- [x] T04 — ScriptedMcpClient
- [x] T05 — MCP protocol smoke suite
- [x] T06 — Journey: golden path (ship)
- [ ] T07 — Journey: pivot path
- [ ] T08 — Journey: multi-pitch lifecycle
- [ ] T09 — IssuesAuditor (Postgres)
