# CircleAI SDLC

CircleAI is a bet-driven software development lifecycle for coding agents. It keeps Shape Up’s discipline—shape before commit, fixed focus, variable scope, circuit breaker—while dropping human-team ceremony that fights an agent control plane.

The end state of this process is a **per-repo MCP server** agents use as a **work dispatcher** over a **RepoPlan**: ask what is allowed, receive a **WorkOrder**, implement or wait on a human gate, then close with evidence. This document is the contract that MCP will enforce.

CircleAI is a **HITL** control plane: humans consent to the plan, dispatch each slice, and publish via push; agents maximize deterministic work inside that envelope.

Related reading: [SHAPEUP_SDLC.md](./SHAPEUP_SDLC.md) (prior Shape Up adaptation in this repo). CircleAI is a successor process, not a thin rename. The Shape Up Postgres substrate in this repo is a predecessor implementation, not the CircleAI source of record.

---

## Design principles

1. **Shape before commit** — do not build until the pitch is shaped and bet.
2. **Bet-driven, not calendar-driven** — focus is the active bet, not a 6-week cycle.
3. **One session, one slice** — implementation work is atomic: done means product commit evidence verified and a separate SOR transition committed.
4. **HITL at boundaries** — consent, dispatch, and publish are human; agents do deterministic work inside the envelope.
5. **Decision log is memory** — durable why-records for process events outlive any chat session.
6. **Agents execute only on bets** — intent and shaped pitches are not build permission.
7. **Repo is SOR** — durable state is what is committed in git under human-readable `.circleai/`; chat is ephemeral; MCP is the mediated writer.
8. **Fail fast, replan cheap** — discovery MUST be able to invalidate work without burning the bet by default.
9. **WorkOrder over chatter** — MCP returns one decision-ready WorkOrder (action, args, pack, revision), not drip-fed fields across many getters.
10. **ADRs constrain shaping** — accepted ADRs are inputs to pitch and slice planning.
11. **Durability at transitions** — SOR git commits attach to lifecycle transitions, not every draft field edit.
12. **Host pairs with MCP** — MCP alone cannot stop file edits; git hook / CI enforcement is a required companion.
13. **Slice = one session** — no capacity dial or weights in v1; too-big work is split, not rescored.
14. **Plan ahead when you can** — prefer a shaped slice backlog; fill gaps when empty; ship when done-when is met.

---

## Explicitly out

| Left behind | Why |
|-------------|-----|
| Horizons H1 / H2 / H3 | Replaced by lifecycle names that state meaning |
| Appetite / spend budgets | Bet is yes/no; end by ship or cut |
| Velocity / story points | No velocity; slice = one session closeout |
| Global capacity dial (`C`) / slice weights (`w`) | v1 sizes by session fit; split when wrong |
| Hill chart (uphill / downhill) | No partial progress states on work units |
| PR as the process center | Human **dispatch** + **push** pace work; git may still use PRs, but the SDLC does not orbit PR review |
| Timeboxed cycles as the core rhythm | Optional human overlay later; not required |
| Cool-down as a named phase | Replaced by **no active bet** — hygiene, shaping, and betting gate only |
| External DB as CircleAI SOR | RepoPlan lives in the host git repo under `.circleai/` |
| Encrypted object store as v1 SOR default | Planning artifacts are plaintext and reviewable in git |
| CRUD-shaped MCP (many getters/setters) | WorkOrder dispatcher; ≤3 tool calls around implementation |
| Shelved pitch state | Pass keeps the pitch **shaped** with a decision-log entry |
| Parallel multi-agent claims | v1 is repo-wide serial: at most one claimed slice |
| Auto-claim next slice after complete | Dispatch is HITL — human asks for the next slice |
| Folding SOR into product commits | Product evidence and MCP SOR transition are always separate commits |

---

## HITL model

Humans pace the system. Agents maximize work that does not cross a boundary.

| Tier | Human answers | When |
|------|---------------|------|
| **Consent** | “Is this the plan envelope we’re allowed to build?” | Bet; material done-when / approach change; widen no-gos; cut; ADR accept / deprecate / supersede; ship |
| **Dispatch** | “What’s the next unit of work to run now?” | Human asks for the next slice (`start_slice` only after that ask) |
| **Publish** | “Is this outcome shared?” | Human **pushes** (product + SOR commits). Agent MAY local-commit. |
| **Interrupt** | “Did the envelope break?” | Gap that can’t stay in-envelope; pivot; expand-scope feature; reshape / cut |

**Not HITL** (deterministic / agent-ok inside the envelope): draft pitch fields and rabbit holes; draft ADRs as `proposed`; propose backlog order and gap-fill slices; split / abandon / blocked; assemble `orient` packs; detect empty-backlog outcomes.

### Canonical human/agent loop

```text
[Human] plan + bet consent
  → [Human] “next slice” (dispatch)
  → [Agent] implement
  → [Agent] local product commit(s) + CircleAI-Slice trailer
  → [MCP] complete_slice → separate local SOR commit
  → [Human] may dispatch again in the same tree (unpushed = warning, not a hard block)
  → [Human] push when ready (publish)
```

After local `complete_slice`, `orient` MAY offer the next dispatch candidate. Unpushed commits SHOULD appear as WorkOrder warnings (e.g. `unpushed_commits`); they MUST NOT block the next dispatch in v1 (**publish policy B**).

---

## Lifecycle

```text
intent → shaped → active → slices… → shipped | cut
```

| Pitch state | Meaning | Agents may |
|-------------|---------|------------|
| **intent** | Direction or problem smell; not shaped | Help shape. Must not implement. |
| **shaped** | Pitch ready to decide on: problem, approach, rabbit holes, no-gos, done-when | Must not implement. Waiting on bet gate. |
| **active** | Explicit bet resolved; build permission on | Run **slices** when human dispatches, until ship or cut. |
| **shipped** | Done-when met (or accepted shipped outcome) | Bet closed. |
| **cut** | Stop spending; keep completed slices’ outcomes, drop the rest | Bet closed. Record why. |

**Commitment line:** a pitch is committed only when it becomes **active** via a resolved bet gate. There is no separate “horizon” bucket. A **Bet** record is derived metadata (who approved, when, ship/cut outcome)—not a second parallel lifecycle.

After **ship** or **cut**, there is **no active bet**. Allowed work is hygiene, shaping (intent → shaped), ADR drafts, and approval-gate work — not implementation. See [Business rules](#business-rules).

### Pitch fields (shaped)

A shaped pitch should make betting possible without inventing the project mid-flight:

- **Problem** — who hurts and why it matters now
- **Approach** — the shaped solution at the right altitude (not a task list)
- **Rabbit holes** — risks and unknowns
- **No-gos** — explicit out-of-scope boundaries
- **Done-when** — what “shipped” means

Planning SHOULD also produce an initial **slice backlog** when practical. A thin backlog is allowed; empty backlog uses [gap fill](#slice-backlog).

---

## Business rules

Normative invariants the MCP MUST enforce. Narrative sections below explain context; these rules are the contract.

```mermaid
flowchart TD
  intent[intent] --> shaped[shaped]
  shaped --> proposeGate[propose_gate]
  proposeGate --> pending[PendingApproval]
  pending -->|resolve_bet| activePitch[pitch_active]
  pending -->|resolve_pass| shaped
  pending -->|resolve_reshape| intent
  activePitch --> awaitDispatch[await_dispatch]
  awaitDispatch -->|human_asks| startSlice[start_slice]
  startSlice --> session[agent_session]
  session -->|product_trailer_commit| complete[complete_slice]
  complete --> sorCommit[sor_transition_commit]
  sorCommit --> awaitDispatch
  session -->|cannot_finish| failFast[fail_fast]
  failFast -->|abandon_split_blocked| awaitDispatch
  failFast -->|replan_bet| replanBet[replan_bet]
  replanBet --> awaitDispatch
  failFast -->|reshape_or_cut| gateAgain[propose_gate]
  awaitDispatch --> emptyCheck{backlog_empty}
  emptyCheck -->|fill_gap| awaitDispatch
  emptyCheck -->|done_when_met| gateAgain
  emptyCheck -->|needs_replan| gateAgain
  gateAgain -->|ship| shipped[shipped]
  gateAgain -->|cut| cut[cut]
  shipped --> noBet[no_active_bet]
  cut --> noBet
  noBet --> intent
  noBet --> shaped
```

### Build permission

- Agents MUST NOT implement product work without an **active** pitch (active bet).
- **intent** and **shaped** MUST NOT be treated as build permission.
- Becoming **shaped** MUST NOT auto-create a bet.
- Agents MAY `propose_gate` for a bet; they MUST NOT self-authorize via `resolve_gate` unless operator policy explicitly allows it.
- Agents MUST NOT claim or start a slice until the human **dispatches** (asks for the next slice). Completing a slice MUST NOT auto-claim the next one.

### Approvals / gates

- Human-sensitive decisions use a **PendingApproval** queue under `.circleai/approvals/`.
- Gate kinds: `bet` | `pass` | `reshape` | `ship` | `cut` | `adr_accept` | `adr_deprecate` | `adr_supersede`.
- `propose_gate` writes a pending approval, decision-logs the proposal, and returns a WorkOrder (`wait_for_approval` or non-implementation work).
- `resolve_gate` is the human (or policy-allowed) resolution path — approve, reject, or amend rationale.
- **Bet**, **ship**, and **cut** default to human resolve. ADR status kinds MAY be auto-resolved only under explicit operator policy.
- Until a blocking approval resolves, `orient` MUST NOT recommend implementation WorkOrders.
- Material changes to **done-when** or **approach**, or widening **no-gos**, require consent (gate or `replan_bet` rules below)—not silent agent expansion.

### Betting gate

- Only a **shaped** pitch MAY be bet (not intent).
- Betting choices are only **bet**, **pass**, or **reshape**.
- At most **one active** pitch/bet in the repo plan.
- A new bet MUST NOT be placed while another pitch is **active**.
- If pitch dependencies exist, a pitch MUST NOT be bet until dependencies are satisfied (shipped).
- **Pass** MUST NOT create slices; pitch stays **shaped**; decision log records “not now.”
- **Reshape** MUST return the pitch to **intent** (or non-bettable shaping work).
- Closing an active pitch MUST be **ship** or **cut** via gate — no silent abandon that leaves an active bet.

### Slices and sessions

- Slices MUST belong to the active pitch; agents MUST NOT start or complete slices without an active bet **and** human dispatch for that claim.
- At most **one claimed slice** at a time (repo-wide serial; parallel agents are out of v1).
- `start_slice` claims the next backlog slice (or the human-accepted gap-fill slice) with a SessionClaim lease. It MUST NOT invent build permission.
- A slice is **one session closeout**: completable as one dispatched session. There is no weight or global capacity dial in v1.
- If a slice cannot fit one session, use `split_slice` (or `fail_fast` split path)—not numeric rescoring.
- **done ⇒ committed**: a slice MUST NOT be marked done without (1) a verified **product** commit carrying `CircleAI-Slice: <slice_id>` after claim time, and (2) a separate MCP **SOR transition** commit for `complete_slice`.
- Partial or unfinished session work MUST NOT be marked done; recovery uses [Fail-fast and replan](#fail-fast-and-replan), not silent done.
- Completed and **superseded** slices are **immutable** history.
- Slices MUST respect pitch **no-gos**; work that violates no-gos MUST NOT be completed as success.
- Every **SessionClaim** MUST carry a lease (`holder`, `expires_at`); expired or abandoned claims MUST be recoverable without marking the slice done.
- Path hints on a slice are **advisory** in the planning pack; they are not hard path locks in v1.
- Each slice SHOULD carry its own **done-when** slice criteria in the planning pack.

### Slice backlog

- An active pitch has an ordered **slice backlog**.
- **Prefer planned backlog** when items exist: human-centric planning shapes slices up front; bet consent covers the envelope (and typically the initial backlog).
- **JIT is normal when thin**: a full upfront backlog is optional, not required.
- When the backlog is **empty**, `orient` / next-dispatch MUST return exactly one typed outcome (hybrid policy **C**):
  1. **`fill_gap`** — pitch done-when unmet; propose one or more in-envelope slices (no-gos / done-when respected). Human dispatches to run; consent only if the proposal stretches the envelope.
  2. **`ready_to_ship`** — pitch done-when met → `propose_gate(kind=ship)`.
  3. **`needs_replan`** — cannot honestly add a slice without changing approach, done-when, or no-gos → consent / replan / reshape / cut.
  4. **`idle`** — no active bet → shaping or stop.
- Empty backlog MUST NOT silently idle while a pitch is **active** and done-when is unmet.

### Mid-flight additions and pivots

- **New feature mid-slice (default):** finish or split the current slice; if it fits the bet, enqueue/reorder backlog slices and continue; if it expands the bet (new done-when, widen no-gos), capture as intent or gated expansion — consent before scheduling as authorized work.
- **Pivot:** `replan_bet` patches allowed fields, supersedes open/claimed slices, rebuilds backlog; keep pitch **active** when still the same bet. If no longer bettable: `propose_gate` toward reshape or cut.
- **Capture cheap, schedule explicitly, interrupt only when the current slice is wrong.**

### Decision log

- Bet, pass, and reshape MUST be decision-logged (proposal and resolution).
- Ship and cut MUST be decision-logged.
- Fail-fast and replan actions (`abandon_claim`, `split_slice`, `replan_bet`, `reshape_active`, gap-fill proposals that change schedule) MUST be decision-logged.
- The decision log is **append-only**.
- The decision log records **process events**; it MUST NOT substitute for [ADRs](#adrs-in-planning).

### ADRs in planning

- Shaping a pitch or next slice MUST consult **accepted ADRs** in scope via the WorkOrder planning pack.
- Work that violates an accepted ADR MUST NOT proceed without supersede/deprecation via gate, or an explicit logged exception.
- Agents MAY draft ADRs (`proposed`) via `adr_write`.
- **accept**, **deprecate**, and **supersede** MUST go through `propose_gate` / `resolve_gate` unless a narrow operator policy allowlists auto-resolve.
- ADR status changes MUST be decision-logged when they affect an active bet.

### RepoPlan and sync

- The **RepoPlan** source of record is the host git repo under plaintext `.circleai/`.
- **Durable transitions** MUST commit SOR changes to git as part of the mutating tool: `start_slice`, `complete_slice`, state-changing `fail_fast`, `resolve_gate`, and ADR status changes that affect an active bet.
- **Soft drafts** (pitch drafting, rabbit-hole notes, proposed ADR text, backlog draft edits) MAY remain `draft_local` without blocking `orient` or further drafting.
- Dirty classes: `clean` | `draft_local` | `transition_pending` | `conflict`. Only `transition_pending` and `conflict` block further **transitions**; reads and drafting still work.
- Agents MUST NOT hand-edit `.circleai/` except via a documented escape hatch; normal mutations go through MCP.
- Mutations MUST use **expected_revision** optimistic concurrency; mismatch MUST return a conflict reload pack (fresh revision + WorkOrder), not a bare error.
- `orient` on a fresh clone or new session MUST restore the full plan from git HEAD.
- Local `complete_slice` success does **not** require push. Publish is human push. `orient` SHOULD warn when the branch is ahead of its upstream (`unpushed_commits`) but MUST NOT hard-block the next dispatch under v1 policy B.

### WorkOrder priority (`orient`)

`orient` returns exactly one WorkOrder. Priority:

1. **`transition_pending` or `conflict`** → recovery WorkOrder (`retry_transition`, `fix_tree`, or `orient_reload`)
2. **Expired claim** → `reclaim_or_abandon` with both actions prefilled
3. **Open claimed slice** on the active pitch → continue session or `complete_slice`
4. **Active pitch, no claimed slice, backlog non-empty** → `await_dispatch` (prefilled next slice; do not claim until human asks)
5. **Active pitch, backlog empty** → `fill_gap` | `ready_to_ship` | `needs_replan` per [Slice backlog](#slice-backlog)
6. **Pending approval blocking progress** → `wait_for_approval` (or non-implementation work that does not bypass the gate)
7. **No active bet, shaped pitch ready** → `propose_gate` (bet / pass / reshape — never auto-bet)
8. **Otherwise** → shaping (`pitch_upsert` / `pitch_mark_shaped`), ADR draft, hygiene, or `idle` with an explicit reason

Bet placement is a gate, never a side effect of shaping. Slice claim is dispatch-gated, never a side effect of `complete_slice`.

### Ship and cut

- **Ship** only when done-when is met (or an explicitly accepted shipped outcome is recorded), via `propose_gate` / `resolve_gate`.
- **Cut** keeps outcomes from completed slices, marks unfinished remainder appropriately, and drops the rest; rationale MUST be recorded in the decision log.

### Fail-fast and replan

- Agents MUST NOT leave a slice **claimed** indefinitely; unresolved claims MUST use `abandon_claim`, `split_slice`, `blocked`, `replan_bet`, `reshape_active`, or **cut** (via gate).
- `split_slice` MUST move the too-large open/claimed slice to **`superseded`**, enqueue smaller open slices, and decision-log why.
- `replan_bet` MUST keep the pitch **active**, MAY patch allowed pitch fields, MUST move open/claimed slices to **`superseded`**, and MUST NOT rewrite completed slices.
- `reshape_active` MUST decision-log rationale, MUST go through `propose_gate` when returning to shaping or cutting, and MUST NOT silently abandon an active bet.
- **Cut** remains available when discovery shows the bet should stop; replan paths exist so cut is not the only escape hatch.

### Host enforcement

MCP rejection of `start_slice` / `complete_slice` is necessary but not sufficient. Hosts MUST pair MCP with:

- A **git hook and/or CI check** that:
  - When an active pitch and claimed slice exist: product commits (non-`.circleai/`-only) SHOULD carry `CircleAI-Slice: <claimed_slice_id>`, or be rejected per policy.
  - When **no** active bet: product commits that are not on an allowlisted hygiene path (docs-only / chore policy, configurable) SHOULD be rejected.
- Pure `.circleai/` control commits from MCP transitions are always allowed.
- Agent rules SHOULD treat MCP `orient` as mandatory before product work, and MUST NOT start a slice without human dispatch.

---

## Bet

A **bet** is permission to build a shaped pitch through slices, with an obligation to **ship** or **cut**. It is not an estimate or appetite budget — it is the ignition switch on the control plane. In SOR terms, resolving a bet gate moves the Pitch to **active** and creates a derived Bet record.

| Before bet | After bet |
|------------|-----------|
| Pitch is a candidate (**shaped**) | Pitch is **active** (authorized work) |
| Agents must not implement | Humans may dispatch slices; agents run them |
| Failure mode is “bad pitch” | End states are ship or cut |

### Betting-gate choices

| Choice | Meaning | Impact |
|--------|---------|--------|
| **Bet** | Commit to build | Slices allowed; this bet takes focus |
| **Pass** | Not now | Stays **shaped**; no slices; can bet later |
| **Reshape** | Not bettable yet | Back to **intent** / shaping; no slices |

### Who places bets

Default: a human resolves `propose_gate(kind=bet)` via `resolve_gate`. Agents may propose and draft rationale. See [Approvals / gates](#approvals--gates) and [Build permission](#build-permission). Planning is human-centric; bet resolution is **consent**.

### How a bet ends

| End | Meaning |
|-----|---------|
| **Ship** | Done-when is met (or an accepted shipped outcome is declared done) |
| **Cut** | Stop; retain what completed slices already committed; drop the remainder; log why |

There is no appetite clock. After each slice, the system remains on the same active pitch until ship or cut — unless [replan](#fail-fast-and-replan) changes scope while the bet stays active. The next slice still waits on human **dispatch**.

---

## Slice

A **slice** is the atomic unit of implementation work: one human-dispatched agent session, no hill phases, **done means** verified product trailer evidence **plus** a separate MCP SOR transition commit.

```text
Active pitch
  └── Slice backlog (planned and/or gap-filled, ordered)
        └── human dispatch → start_slice → session → product commit(s) + CircleAI-Slice trailer
              → complete_slice → separate SOR commit → await next dispatch
```

### Session-sized by definition

- No global capacity dial and no slice weights in v1.
- A slice MUST be shaped to finish in one dispatched session (one closeout).
- Prefer one logical product commit set, not an open-ended branch; multiple product commits are allowed.
- When judgment was wrong, use `split_slice` or `blocked` — do not mark done.

### Just-in-time and planned shaping

1. Resolve bet gate → pitch **active** (optional initial backlog already shaped)
2. `orient` returns `await_dispatch` with the next backlog slice (or empty-backlog outcome)
3. Human asks for the next slice → `start_slice` claims it (lease + suggested trailer)
4. Session implements; agent local-commits product work with `CircleAI-Slice: <slice_id>`
5. `complete_slice` verifies product trailer evidence, marks done, creates a **separate** SOR transition commit, returns next WorkOrder (`await_dispatch`, `fill_gap`, `ready_to_ship`, etc.)
6. Human may dispatch again and/or push

### Session failure

If a session cannot finish the claimed slice, use [Fail-fast and replan](#fail-fast-and-replan) — do not mark done. Invariant: **done ⇒ product trailer evidence + separate SOR complete commit.**

---

## Fail-fast and replan

Discovery during a session is normal. CircleAI treats replanning as a first-class control plane, not an exceptional failure mode.

| Action | When | Effect |
|--------|------|--------|
| `abandon_claim` | Session cannot or will not finish | Release claim; slice returns to `open` (or `abandoned` if discarded without superseding definition); no done |
| `split_slice` | Slice too large for one session / scope wrong | Prior open/claimed slice → **`superseded`**; enqueue smaller open slices; log why |
| `blocked` | External dependency or unknown | Slice marked blocked; decision-log why; no done |
| `replan_bet` | Mid-bet discovery changes approach or done-when | Pitch stays **active**; patch allowed fields; open/claimed → **`superseded`**; completed stay immutable |
| `patch_pitch` | Clarifications while shaped or active | Update allowed fields per pitch state rules |
| `reshape_active` | Pitch no longer bettable as-is | `propose_gate` toward reshape (→ intent) or **cut**; MUST decision-log; no silent abandon |
| ADR supersede | Architecture changed | Draft new ADR; `propose_gate(kind=adr_supersede)`; packs prefer current accepted set |

```mermaid
stateDiagram-v2
  [*] --> open: backlog_or_gap_fill
  open --> claimed: start_slice_on_dispatch
  claimed --> done: complete_slice
  claimed --> open: abandon_claim
  claimed --> superseded: split_slice
  open --> superseded: split_slice
  claimed --> blocked: blocked
  open --> superseded: replan_bet
  claimed --> superseded: replan_bet
  open --> cut: cut_bet
  claimed --> cut: cut_bet
  blocked --> open: split_slice
  blocked --> cut: cut_bet
  blocked --> superseded: replan_bet
  done --> [*]
  superseded --> [*]
```

**Pitch patch rules while bet is active:**

| Field | While shaped | While active |
|-------|--------------|--------------|
| Problem | MAY patch | MAY patch (clarify only) |
| Approach | MAY patch | MAY patch via `replan_bet` |
| Rabbit holes | MAY patch | MUST patch when discovered |
| No-gos | MAY patch | MAY tighten; MUST NOT silently widen |
| Done-when | MAY patch | MAY patch via `replan_bet` with decision log |

Completed slices remain immutable. Open and claimed slices become **`superseded`** under `replan_bet` or `split_slice` — never silently deleted.

Use **`abandoned`** when a slice definition is discarded without a superseding split/replan replacement; use return-to-**`open`** when the same slice may be retried later.

---

## Decision log

Append-only record of **process and control-plane events** that future agents and humans must not rediscover from chat: gate proposals and resolutions (bet / pass / reshape / ship / cut / ADR status), fail-fast and replan actions, gap-fill scheduling, no-go clarifications, and dispatch-relevant schedule changes.

The decision log is **not** an ADR registry. Durable architecture choices live in [ADRs](#adrs-in-planning).

---

## ADRs in planning

**ADRs** (Architecture Decision Records) capture cross-cutting technical choices, irreversible tradeoffs, and deviations from prior decisions. They constrain shaping; they are not a substitute for the decision log.

### ADR lifecycle

```text
proposed → accepted → deprecated | superseded
```

| Status | Meaning |
|--------|---------|
| **proposed** | Draft for review; MUST NOT constrain implementation |
| **accepted** | In force; MUST appear in planning packs when in scope |
| **deprecated** | No longer recommended; retained for history |
| **superseded** | Replaced by a newer ADR; link via `supersedes` |

### ADR fields

- **Title** — short name
- **Status** — lifecycle state
- **Context** — forces and constraints
- **Decision** — what was chosen
- **Consequences** — tradeoffs and follow-ons
- **Supersedes** — optional link to prior ADR id

### When ADRs are required

- Cross-cutting technology or integration choices
- Irreversible structural tradeoffs
- Work that deviates from a prior accepted ADR

### Planning rules

- WorkOrder planning packs MUST include accepted ADRs relevant to the active pitch or next slice.
- `start_slice` MUST NOT ignore accepted ADRs in scope.
- Violating an accepted ADR requires gate-resolved supersede/deprecation plus decision log — not silent override.
- ADRs are stored as plaintext markdown in `.circleai/adrs/`, not only in chat.

---

## Entity model (for MCP)

```text
RepoPlan (revision / git commit SHA)
  Pitch (intent | shaped | active | shipped | cut)
    └── Bet (derived: permission + ship/cut metadata)   # at most one active pitch
          └── Slice backlog (ordered)
                └── Slice (open | claimed | done | cut | blocked | abandoned | superseded)
                      └── SessionClaim (lease: holder, expires_at)
  Approval (pending | approved | rejected)              # gate queue
  ADR (proposed | accepted | deprecated | superseded)
  DecisionLog (append-only process events)
```

| Entity | Role |
|--------|------|
| **RepoPlan** | Versioned aggregate of all SDLC state; `revision` + git commit SHA are the durability barrier for transitions |
| **Pitch** | Lifecycle SOR (`intent` → `shaped` → `active` → `shipped` \| `cut`) |
| **Bet** | Derived build-permission record on an active/shipped/cut pitch; at most one active |
| **Slice** | Session-sized atomic work unit under an active pitch; human-dispatched |
| **SessionClaim** | Lease binding one runtime session (`holder`) to one claimed slice |
| **Approval** | Pending or resolved gate (`bet`, `pass`, `reshape`, `ship`, `cut`, ADR status) |
| **ADR** | Statused architecture decision used when planning |
| **DecisionLog** | Append-only process events — not ADRs |
| **WorkOrder** | MCP response: next action, args, optional pack, revision, dirty class, warnings |

Pitch dependencies may order *what can be bet*. They do not replace the bet gate.

### WorkOrder shape

Every primary MCP response includes:

| Field | Meaning |
|-------|---------|
| `revision` | Current RepoPlan revision |
| `dirty` | `clean` \| `draft_local` \| `transition_pending` \| `conflict` |
| `action` | Enum of next step (`await_dispatch`, `start_slice`, `complete_slice`, `fill_gap`, `propose_gate`, `wait_for_approval`, `pitch_upsert`, `reclaim_or_abandon`, `retry_transition`, `ready_to_ship`, `needs_replan`, `idle`, …) |
| `args` | Prefilled arguments for that action |
| `rationale` | Plain-language why |
| `pack` | Optional planning pack (pitch fields, deps, accepted ADRs, recent decisions, backlog, no-gos, done-when, advisory path hints) |
| `warnings` | Optional advisories (e.g. `unpushed_commits`); must not be required to proceed under policy B |
| `recovery` | Optional fix steps when dirty is `transition_pending` or `conflict` |

---

## Git-native RepoPlan (source of record)

The host **git repo is the source of record** for CircleAI. Each per-repo MCP server loads and stores RepoPlan state from that repo so work is durable, shareable, reviewable, and never lost when a chat session ends.

### Layout

State lives under `.circleai/` in the target repo:

```text
.circleai/
  manifest.json           # revision, indexes, content hashes
  plan.json               # machine state: pitches, bets/slices, claims, backlog order
  pitches/<id>.md         # human-readable pitch
  adrs/<id>.md            # human-readable ADRs
  decisions/<utc>-<id>.md # append-only decision log entries
  approvals/<id>.json     # pending / resolved gates
```

- **Plaintext by default** — humans and agents can review pitches, ADRs, and decisions in GitHub without a decrypt tool.
- **MCP-mediated writes** — agents MUST NOT hand-edit these files in normal flow; escape hatch is documented for disaster recovery only.
- Optional later: sealed vault for secrets — not v1 planning data.

### Sync rules (transition durability)

| Rule | Requirement |
|------|-------------|
| Durability | A git commit is the durability barrier for **transitions** |
| Commit-on-transition | Durable mutators persist SOR as part of success (`start_slice`, `complete_slice`, state-changing `fail_fast`, `resolve_gate`, ADR status affecting active bet) |
| Soft drafts | Drafting MAY leave `draft_local` without blocking `orient` or further drafts |
| Orient on start | `orient` loads from working tree / HEAD and returns a WorkOrder |
| Dirty classes | `transition_pending` / `conflict` block further transitions; `draft_local` does not |
| Concurrency | Mutations MUST send `expected_revision`; mismatch → conflict reload pack (revision + WorkOrder) |
| Failure | Failed transition commit MUST leave recoverable `transition_pending` with `recovery` steps; MUST NOT report transition success if SOR is not durable |
| Publish | Human push shares local commits; not required for local `complete_slice` success |

### Product commits vs SOR commits

- **Slice completion** requires verified **product** commit evidence (`CircleAI-Slice: <slice_id>` trailer) **and** a **separate** MCP SOR transition commit. v1 MUST NOT fold `.circleai/` into the product commit (policy **A**).
- **SOR transition commit** records plan state (slice done, decision log, approvals, etc.).
- Order: product commit(s) with trailer first; then SOR commit from `complete_slice`. MCP MUST verify product evidence before marking a slice done and committing SOR.
- No amend of product commits to attach SOR. No squash-required closeout.
- Suggested SOR commit message: `circleai: <action> [<revision>]`.
- Humans SHOULD push product and SOR commits together when publishing.

### Product commit trailer

```text
CircleAI-Slice: <slice_id>
```

At least one **product** commit after claim time MUST include this trailer for `complete_slice` to succeed. The SOR commit MUST NOT be the sole carrier of slice evidence.

---

## MCP interaction contract

Agents interact with a **small WorkOrder surface**. Prefer rich returns over many getters. Mutating tools accept `expected_revision` and a stable **session id** (`holder`). Every response echoes `revision`.

### Primary tools

| Tool | Purpose |
|------|---------|
| `orient` | Load plan; return one WorkOrder (embeds pack when needed; may include `unpushed_commits` warning) |
| `start_slice` | Claim next/agreed slice on **human dispatch**; returns slice id, lease, suggested trailer, revision, next WorkOrder |
| `complete_slice` | Verify product trailer evidence; mark done; **separate** SOR transition commit; return next WorkOrder (never auto-claims next slice) |
| `fail_fast` | `abandon_claim` \| `split_slice` \| `blocked` \| `replan_bet` \| `reshape_active` → next WorkOrder |
| `propose_gate` | Create PendingApproval (`bet` \| `pass` \| `reshape` \| `ship` \| `cut` \| ADR status kinds) |
| `resolve_gate` | Human/policy resolution of a pending approval |

### Secondary tools (when WorkOrder asks)

| Tool | Purpose |
|------|---------|
| `pitch_upsert` | Create/update intent or shaped fields (state machine enforced) |
| `pitch_mark_shaped` | intent → shaped only when required fields present |
| `patch_pitch` | Allowed-field patches per shaped vs active rules |
| `backlog_upsert` | Create/reorder/update open slices on the active (or shaped) pitch |
| `adr_write` | Create/update ADR drafts (`proposed`); status transitions via gate |

Happy path does **not** require standalone `sync_pull`, `plan_status`, `whats_next`, `planning_pack`, or `sync_push`. Those concerns are folded into `orient` and transition mutators.

### Canonical agent loop

```text
orient → (await human dispatch) → start_slice → implement → git product commit(s) (+ CircleAI-Slice trailer) → complete_slice → …
```

Gate path:

```text
orient → propose_gate → (human resolve_gate) → orient → …
```

Failure path:

```text
fail_fast(abandon|split|blocked|replan|reshape) → WorkOrder in response
```

Target: **≤3 tool calls** around implementation (`orient`, `start_slice`, `complete_slice`), after the human has dispatched.

### Commit handshake (`complete_slice`)

1. `start_slice` returns `slice_id`, lease, suggested trailer `CircleAI-Slice: <slice_id>`, and this slice’s done-when criteria.
2. Agent may make multiple **product** commits; **at least one** commit after claim includes the trailer.
3. `complete_slice({ slice_id, head_sha?, expected_revision, session_id })` verifies:
   - claim held by `session_id` or reclaimable (expired lease rules)
   - product commit reachable from HEAD (or provided SHA) with matching trailer
   - commit is after claim time
   - commit is not a pure `.circleai/`-only SOR commit
4. Slice marked `done`; verified SHA stored; decision log appended if needed; **separate** SOR transition committed by MCP.
5. Next WorkOrder returned — typically `await_dispatch`, `fill_gap`, or `ready_to_ship` / `propose_gate` for ship. NEVER an auto-claimed next slice.

Path hints are advisory only in v1. A slice MUST NOT be marked done if trailer verification fails or the SOR commit fails. Amend is not required; squash/rebase of unpushed local history before publish is a human concern. After push, treat evidence history as shared.

### Claim lease

- Every `start_slice` claim creates a **SessionClaim** with `holder` = client **session id** (stable for the chat/runtime; hosts SHOULD pass a stable key) and `expires_at`.
- Default lease TTL: **4 hours** (overridable in config).
- Only the lease holder MAY `complete_slice` or `fail_fast` on that slice unless the lease expired.
- Expired leases: `orient` returns WorkOrder `reclaim_or_abandon` with both actions prefilled — never a silent stall.
- Expired leases MUST be recoverable via `abandon_claim` without marking done.

### Concurrency

- All transitions send `expected_revision`.
- On mismatch, MCP returns `{ dirty: conflict, revision, work_order, recovery }` equivalent to a fresh `orient` — agents retry from that pack rather than guessing.

---

## User stories

### Operator confirms a bet

**As an** operator, **I want** to resolve a bet approval on a shaped pitch **so that** agents may implement only after consent.

**Flow:** Agent helps shape plan/backlog → `propose_gate(kind=bet)` → PendingApproval → operator `resolve_gate(approve)` → pitch **active** → `orient` returns `await_dispatch`.

**Success:** Active pitch exists; agent cannot resolve bet without policy; decision log has proposal + resolution; no slice claimed yet.

### Human dispatches the next slice

**As a** human, **I want** to ask for the next slice **so that** implementation only starts when I pace it.

**Flow:** `orient` shows `await_dispatch` with candidate → human asks → `start_slice` → agent implements.

**Success:** At most one claimed slice; completing a slice returns `await_dispatch` (or empty-backlog outcome), never an auto-claim.

### Agent shapes an intent into a pitch

**As an** agent, **I want** `pitch_upsert` and `pitch_mark_shaped` **so that** I can move work from intent to shaped without inventing side channels.

**Flow:** `orient` → `pitch_upsert` → fill required fields → optional `backlog_upsert` → `pitch_mark_shaped` → `orient` recommends `propose_gate`.

**Success:** Pitch is shaped with problem, approach, rabbit holes, no-gos, done-when; no slices claimed; no auto-bet.

### Agent runs one slice and closes with separate SOR commit

**As an** agent, **I want** a WorkOrder after dispatch **so that** I complete one slice with product evidence and MCP records SOR separately.

**Flow:** dispatch → `start_slice` → implement → product commit(s) with `CircleAI-Slice: <id>` → `complete_slice` → MCP SOR commit.

**Success:** Slice done with verified product trailer; separate `circleai:` commit; revision advanced; next WorkOrder is `await_dispatch` or empty-backlog outcome; `unpushed_commits` may warn.

### Human publishes by pushing

**As a** human, **I want** push to be the publish gate **so that** local agent commits are not shared until I review.

**Flow:** After one or more local completes → review → push product + SOR commits.

**Success:** Remote matches local plan; CI/host hooks can enforce trailers; next dispatch was already allowed locally with warning if unpushed.

### Empty backlog fills a gap before ship

**As an** agent, **I want** `fill_gap` when the backlog is empty but done-when is unmet **so that** we do not stall or false-ship.

**Flow:** `orient` → `fill_gap` proposes in-envelope slices → `backlog_upsert` → `await_dispatch`.

**Success:** No silent idle on active pitch; ship only when done-when met; envelope stretch requires consent.

### Agent fails mid-slice without false done

**As an** agent, **I want** `fail_fast` **so that** I can abandon or split without marking incomplete work done.

**Flow:** Mid-session discovery → `fail_fast(split_slice | abandon_claim | blocked)` → next WorkOrder in response.

**Success:** No done without product trailer + SOR commit; prior slice `superseded` or claim released; decision log explains recovery; pitch still active unless cut chosen.

### Mid-bet discovery triggers replan

**As an** agent, **I want** `replan_bet` and ADR supersede gates **so that** I adjust approach without cutting the whole bet.

**Flow:** Discovery → `fail_fast(replan_bet)` and/or `adr_write` + `propose_gate(adr_supersede)` → open slices **superseded** → backlog rebuilt → `await_dispatch`.

**Success:** Completed slices unchanged; open work superseded; accepted ADRs reflect gate-resolved architecture; decision log captures rationale.

### No active bet — shaping only

**As an** agent, **I want** a clear WorkOrder when no bet is active **so that** I do not implement product work.

**Flow:** Ship or cut closed prior bet → `orient` returns shaping, ADR draft, or `propose_gate` only.

**Success:** MCP rejects `start_slice` / `complete_slice` without active pitch; host hook rejects non-hygiene product commits per policy.

### New session restores plan from git

**As an** agent on a fresh clone, **I want** `orient` **so that** I resume the same RepoPlan the prior session left in git.

**Flow:** Clone repo → configure MCP → `orient` with session id.

**Success:** Active pitch, slices, ADRs, approvals, and revision match last committed SOR state; WorkOrder is actionable. Unpushed-only local state from another machine is not assumed.

### Concurrent mutation conflict

**As an** agent, **I want** revision mismatch to return a reload WorkOrder **so that** I do not overwrite another writer’s SOR state.

**Flow:** Mutate with stale `expected_revision` → MCP returns `dirty: conflict` + fresh WorkOrder → retry.

**Success:** No lost updates; git history shows sequential SOR transition commits.

### Approval wait does not invent build permission

**As an** agent, **I want** `wait_for_approval` **so that** I do not invent a bet while a human decides.

**Flow:** `propose_gate(bet)` → `orient` keeps returning wait (or non-implementation work) until `resolve_gate`.

**Success:** No `start_slice` until approve; reject/pass/reshape paths leave pitch non-active.

### Ship closes bet and blocks implementation

**As an** operator, **I want** ship to close the bet **so that** the next work is non-implementation until a new bet.

**Flow:** Done-when met → `propose_gate(ship)` → `resolve_gate` → decision log → `orient`.

**Success:** No active pitch; next WorkOrder is shaping, ADR, or betting gate — not `await_dispatch` / `start_slice`.

### Expired lease recovery

**As an** agent, **I want** `orient` to surface `reclaim_or_abandon` **so that** an expired claim never stalls the repo.

**Flow:** Lease TTL elapses → `orient` → reclaim or abandon → continue.

**Success:** No indefinite claimed slice; no false done.

---

## Mapping from Shape Up

| Shape Up | CircleAI |
|----------|----------|
| H3 / H2 / H1 | intent / shaped / active |
| Pitch | Pitch (lifecycle SOR) |
| Appetite | **Removed** — ship or cut |
| Betting table | Approvals queue (`propose_gate` / `resolve_gate`) — **consent** |
| Cycle (6+2) | Bet-driven flow |
| Scope + hill | **Slice** (atomic, no hill; human-dispatched) |
| Conveyor | One active pitch + ordered slice backlog |
| Post-cycle hygiene | **No active bet** — hygiene, shaping, betting gate (no implementation) |
| Decision log | Decision log (process events only) |
| PR / trailer closeout | `CircleAI-Slice:` product trailer + separate SOR `complete_slice` commit; human **push** publishes |
| Postgres planning DB | **RepoPlan** in plaintext `.circleai/` on git |
| — | **ADR** (constrains planning; accept via gate) |
| — | **Fail-fast / replan** (first-class; superseded slices) |
| — | **WorkOrder** dispatcher MCP |
| — | **HITL** consent / dispatch / publish |
| — | **Host enforcement** (hook/CI pairing) |

---

## Open implementation notes

Deferred to MCP and format implementation; the process contract above is not blocked on these details:

- Exact JSON/markdown serialization schemas for `plan.json`, pitch/ADR/slice templates, and approval files
- Packaging name and install path for the companion git hook / CI check
- Exact CLI UX polish for `resolve_gate` and human “next slice” dispatch (thin wrappers over the same MCP actions)
- Optional later: sealed vault for secrets (not v1 planning SOR)
- Optional later: policy allowlists for auto-resolving non-bet gates
- Optional later: capacity dial if session-sizing needs a numeric scale again
- Optional later: harder publish gate (block next dispatch until push) — not v1 policy B

Normative in this contract (not deferred): plaintext SOR layout, WorkOrder spine, PendingApproval for bet/ship/cut/ADR status, HITL consent/dispatch/publish, `CircleAI-Slice:` product trailer + separate SOR commit, default lease TTL (4h), dirty taxonomy, Pitch lifecycle with derived Bet, slice `superseded` state, hybrid backlog policy (planned prefer + `fill_gap`), no v1 capacity dial.

---

## Glossary

| Term | Meaning |
|------|---------|
| **RepoPlan** | Versioned aggregate of SDLC state; SOR under plaintext `.circleai/` in the host repo |
| **Revision** | Optimistic-concurrency token for RepoPlan mutations; tied to manifest and transition commits |
| **WorkOrder** | Single MCP recommendation: action, args, rationale, revision, dirty class, optional pack/warnings |
| **orient** | Primary read/dispatch tool; loads plan and returns one WorkOrder |
| **HITL** | Human-in-the-loop tiers: consent, dispatch, publish, interrupt |
| **Consent** | Human authorization of the plan envelope (bet, ship, cut, ADR status, envelope changes) |
| **Dispatch** | Human ask that allows `start_slice` for the next slice |
| **Publish** | Human push of local product + SOR commits |
| **Intent** | Unshaped direction; not buildable |
| **Shaped** | Pitch ready for bet / pass / reshape |
| **Active** | Pitch with build permission (bet resolved) |
| **Bet** | Derived permission record; ends in ship or cut |
| **Slice** | One session-sized atomic unit of work; done ⇒ product trailer + separate SOR commit |
| **Slice backlog** | Ordered open slices under a pitch; planned and/or gap-filled |
| **fill_gap** | Empty-backlog outcome: propose in-envelope slices before ship |
| **Session** | Runtime that claims and completes one slice via stable session id |
| **SessionClaim** | Lease binding a session (`holder`) to a claimed slice; default TTL 4h |
| **Approval** | Pending or resolved gate in `.circleai/approvals/` |
| **Ship** | Bet success against done-when |
| **Cut** | Bet stop; keep completed slices’ outcomes |
| **Superseded** | Immutable slice history after split/replan invalidation |
| **Decision log** | Append-only process and control-plane event trail |
| **ADR** | Architecture Decision Record with status lifecycle; constrains planning |
| **Betting gate** | Explicit bet / pass / reshape via approvals queue |
| **No active bet** | After ship or cut; hygiene, shaping, ADR, and gates only — no implementation |
| **Fail fast** | First-class recovery via `fail_fast` without marking incomplete work done |
| **Replan** | Mid-bet scope adjustment via `replan_bet`, `split_slice`, or pitch patch |
| **CircleAI-Slice trailer** | Product-commit evidence for `complete_slice` |
| **SOR transition commit** | Separate MCP commit under `.circleai/` for lifecycle transitions |
| **Dirty class** | `clean` \| `draft_local` \| `transition_pending` \| `conflict` |
| **Transition durability** | SOR git commit required on lifecycle transitions, not every draft edit |
| **Host enforcement** | Required git hook / CI pairing so MCP rules bind product commits |
| **unpushed_commits** | Advisory warning on WorkOrders; does not block next dispatch in v1 |
