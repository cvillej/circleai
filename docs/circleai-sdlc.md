# CircleAI SDLC

CircleAI is a bet-driven software development lifecycle for coding agents. It keeps Shape Up’s discipline—shape before commit, fixed focus, variable scope, circuit breaker—while dropping human-team ceremony that fights an agent control plane.

The end state of this process is a **per-repo MCP server** agents use as a **work dispatcher** over a **RepoPlan**: ask what is allowed, receive a **WorkOrder**, implement or wait on a human gate, then close with evidence. This document is the contract that MCP will enforce.

**Normative source of truth:** the [state machines](#state-machines-normative) and their transition tables. Narrative sections explain intent; they MUST NOT invent rules the tables do not state. MCP tools are named transitions (or pure reads). A WorkOrder is a projection of legal next transitions.

CircleAI is a **HITL** control plane: humans consent to the plan (**Approval** edges), arm each slice (**Dispatch**), and publish via push; agents fire only agent-legal transitions inside that envelope.

Related reading: [SHAPEUP_SDLC.md](./SHAPEUP_SDLC.md) (prior Shape Up adaptation in this repo). CircleAI is a successor process, not a thin rename. The Shape Up Postgres substrate in this repo is a predecessor implementation, not the CircleAI source of record.

---

## Design principles

1. **Shape before commit** — do not build until the pitch is shaped and bet.
2. **Bet-driven, not calendar-driven** — focus is the active bet, not a 6-week cycle.
3. **One session, one slice** — implementation work is atomic: done means product commit evidence verified and a separate SOR transition committed.
4. **HITL at boundaries** — consent, dispatch arming, and publish are human; agents do deterministic work inside the envelope.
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
15. **Machines over vibes** — build permission, pacing, and recovery are role-gated transitions, not chat interpretation.

---

## Explicitly out

| Left behind | Why |
|-------------|-----|
| Horizons H1 / H2 / H3 | Replaced by Pitch machine states |
| Appetite / spend budgets | Bet is yes/no; end by ship or cut |
| Velocity / story points | No velocity; slice = one session closeout |
| Global capacity dial (`C`) / slice weights (`w`) | v1 sizes by session fit; split when wrong |
| Hill chart (uphill / downhill) | No partial progress states on work units |
| PR as the process center | Human **arm_dispatch** + **push** pace work; git may still use PRs |
| Timeboxed cycles as the core rhythm | Optional human overlay later; not required |
| Cool-down as a named phase | Replaced by **no active bet** — hygiene, shaping, and betting gate only |
| External DB as CircleAI SOR | RepoPlan lives in the host git repo under `.circleai/` |
| Encrypted object store as v1 SOR default | Planning artifacts are plaintext and reviewable in git |
| CRUD-shaped MCP (many getters/setters) | WorkOrder dispatcher; ≤3 tool calls around implementation |
| Shelved pitch state | Pass is a **resolution** of a bet Approval; pitch stays **shaped** |
| Parallel multi-agent claims | v1 is repo-wide serial: at most one claimed slice |
| Auto-claim / soft “human asks” dispatch | Human MUST fire `arm_dispatch`; agents cannot invent pacing |
| Folding SOR into product commits | Product evidence and MCP SOR transition are always separate commits |
| Standalone `pass` / `reshape` gate kinds | Resolutions of `kind=bet`, not separate Approval kinds |

---

## Actors and authority

Every transition names an **actor**. Illegal actor → structured rejection (not a silent no-op).

| Actor | Role |
|-------|------|
| **human** | Consent (Approval resolve), dispatch arming, publish (git push), conflict/escape-hatch recovery |
| **agent** | Drafting, proposing gates, claiming an *armed* slice, implementing, fail-fast / replan paths that do not self-authorize consent |
| **mcp** | Validates guards, applies effects, performs SOR transition commits, returns WorkOrders |
| **host** | Git hook / CI companion: accept or reject product commits per claim / hygiene policy |

### Authority classes

| Class | Who | Examples |
|-------|-----|----------|
| **Consent** | human (resolve Approval) | bet approve/pass/reshape; ship; cut; ADR accept/deprecate/supersede |
| **Dispatch** | human (`arm_dispatch`) | one-shot arm of the next slice id |
| **Publish** | human (git push) | share local product + SOR commits |
| **Session work** | agent (after arm) | `start_slice`, product commits, `complete_slice`, `fail_fast` subtypes |
| **Draft** | agent | `pitch_upsert`, `backlog_upsert`, `adr_write` (proposed), soft drafts |
| **Mediation** | mcp | guard checks, revision bump, SOR commit, WorkOrder projection |
| **Enforcement** | host | trailer / hygiene commit policy |

Agents MUST NOT fire human-only edges. Humans MAY use thin CLI wrappers that call the same MCP transitions.

---

## Canonical loop

```text
[Human] resolve_gate(bet, approve)     → Pitch active, Dispatch await_dispatch
  → [Human] arm_dispatch               → Dispatch dispatch_armed
  → [Agent] start_slice                → Slice claimed, session_active
  → [Agent] product commit(s) + CircleAI-Slice trailer
  → [MCP] complete_slice               → Slice done; separate SOR commit; Dispatch await_dispatch
  → [Human] arm_dispatch again and/or push (publish)
```

After `complete_slice`, `orient` MAY show the next candidate under `await_dispatch`. It MUST NOT leave Dispatch **armed**. Unpushed commits SHOULD appear as WorkOrder warnings (`unpushed_commits`); they MUST NOT block the next arm under v1 (**publish policy B**).

---

## Entity model

```text
RepoPlan (revision: monotonic int + last SOR git SHA)
  Pitch (intent | shaped | active | shipped | cut)
    └── Bet (derived: permission + ship/cut metadata)   # at most one active pitch
    └── Dispatch control (idle_no_bet | await_dispatch | dispatch_armed | session_active | empty_backlog_*)
          └── Slice backlog (ordered)
                └── Slice (open | claimed | done | cut | blocked | abandoned | superseded)
                      └── SessionClaim (lease: holder, expires_at, claimed_at)
  Approval (pending | approved | rejected)              # gate queue
  ADR (proposed | accepted | deprecated | superseded)
  DecisionLog (append-only process events)
  Dirty (clean | draft_local | transition_pending | conflict)
```

| Entity | Role |
|--------|------|
| **RepoPlan** | Versioned aggregate; revision integer is the optimistic-concurrency token |
| **Pitch** | Lifecycle SOR |
| **Bet** | Derived build-permission record on an active/shipped/cut pitch; at most one active |
| **Dispatch** | Pacing substate on the active pitch; human arms, agent claims |
| **Slice** | Session-sized atomic work unit; human-armed then agent-claimed |
| **SessionClaim** | Lease binding one runtime session (`holder`) to one claimed slice |
| **Approval** | Pending or resolved gate |
| **ADR** | Statused architecture decision used when planning |
| **DecisionLog** | Append-only process events — not ADRs |
| **Dirty** | Sync/recovery class for the working tree SOR |
| **WorkOrder** | Projection: next action, args, pack, revision, dirty, warnings |

Pitch dependencies may order *what can be bet*. They do not replace the bet Approval.

### Pitch fields (shaped)

A shaped pitch should make betting possible without inventing the project mid-flight:

- **Problem** — who hurts and why it matters now
- **Approach** — the shaped solution at the right altitude (not a task list)
- **Rabbit holes** — risks and unknowns
- **No-gos** — explicit out-of-scope boundaries
- **Done-when** — what “shipped” means

Planning SHOULD also produce an initial **slice backlog** when practical. A thin backlog is allowed; empty backlog uses empty-backlog Dispatch outcomes.

### Slice fields (minimum)

- `id`, `title` / summary, ordered backlog position
- slice-level **done-when** criteria
- advisory path hints (not hard locks in v1)
- when claimed/done: `claimed_at`, `holder`, verified product evidence SHA

---

## State machines (normative)

Transition table columns:

| Column | Meaning |
|--------|---------|
| **from** | Source state(s) |
| **event / tool** | Named transition (MCP tool or host event) |
| **actor** | Who may fire |
| **guards** | Preconditions |
| **to** | Destination state(s) / effects on sibling machines |
| **sor** | Whether success requires an SOR transition commit |
| **effects** | Required side effects |

Unless noted, mutating transitions require `expected_revision` matching the current RepoPlan revision. Mismatch → Dirty `conflict` reload pack (fresh revision + WorkOrder), not a bare error.

Illegal actor, failed guard, or failed SOR commit → structured rejection; MUST NOT report transition success if SOR was required and not durable.

---

### Dirty machine

Working-tree sync class for `.circleai/` SOR.

```mermaid
stateDiagram-v2
  [*] --> clean
  clean --> draft_local: soft_draft
  draft_local --> clean: discard_or_commit_draft
  clean --> transition_pending: transition_begun
  draft_local --> transition_pending: transition_begun
  transition_pending --> clean: sor_commit_ok
  transition_pending --> transition_pending: retry_transition
  clean --> conflict: revision_mismatch_or_merge_conflict
  draft_local --> conflict: revision_mismatch_or_merge_conflict
  transition_pending --> conflict: tree_unrecoverable
  conflict --> clean: human_fix_tree
```

| from | event / tool | actor | guards | to | sor | effects |
|------|--------------|-------|--------|-----|-----|---------|
| clean, draft_local | soft draft writes (`pitch_upsert` draft, notes, proposed ADR text, backlog draft) | agent | — | draft_local | no | Working tree may diverge from last SOR commit; transitions not blocked |
| * | begin durable mutator | mcp | not conflict; not blocking transition_pending unless retry | transition_pending | — | Enter before SOR commit attempt |
| transition_pending | SOR commit success | mcp | commit ok | clean | yes (completed) | Advance revision; clear pending |
| transition_pending | `retry_transition` | agent/human | recovery pack present | transition_pending → clean on success | yes | Follow `recovery` steps |
| * | revision mismatch / `.circleai/` merge conflict | mcp/host | — | conflict | no | Block further transitions; reads/drafts may still work |
| conflict | `fix_tree` / escape hatch | human | tree repaired; hashes consistent | clean | as needed | Human restores coherent SOR; see [Escape hatch](#escape-hatch) |

**Rules:** Only `transition_pending` and `conflict` block further **transitions**. `draft_local` does not. Failed transition commit MUST leave recoverable `transition_pending` with `recovery` steps.

---

### Pitch machine

```mermaid
stateDiagram-v2
  [*] --> intent
  intent --> shaped: pitch_mark_shaped
  shaped --> active: resolve_gate_bet_approve
  shaped --> shaped: resolve_gate_bet_pass
  shaped --> intent: resolve_gate_bet_reshape
  active --> shipped: resolve_gate_ship_approve
  active --> cut: resolve_gate_cut_approve
  shipped --> [*]
  cut --> [*]
```

| from | event / tool | actor | guards | to | sor | effects |
|------|--------------|-------|--------|-----|-----|---------|
| — | `pitch_upsert` (create) | agent | — | intent | no* | Create/update intent fields; soft draft unless policy commits |
| intent, shaped | `pitch_upsert` / `patch_pitch` | agent | field rules below | same | no* | Update allowed fields |
| intent | `pitch_mark_shaped` | agent | required fields present | shaped | yes | Decision-log optional; no auto-bet; Dispatch stays idle_no_bet |
| shaped | `propose_gate(kind=bet)` | agent | no other active pitch; deps shipped if any | Approval pending | yes | Decision-log proposal; WorkOrder wait_for_approval |
| shaped + Approval bet pending | `resolve_gate` **approve** | human | — | **active** | yes | Derived Bet created; Dispatch → await_dispatch; decision-log |
| shaped + Approval bet pending | `resolve_gate` **pass** | human | — | **shaped** | yes | No slices; decision-log “not now” |
| shaped + Approval bet pending | `resolve_gate` **reshape** | human | — | **intent** | yes | Back to shaping; decision-log |
| shaped + Approval bet pending | `resolve_gate` **reject** | human | — | shaped | yes | Proposal rejected; stays shaped |
| active | `propose_gate(kind=ship)` | agent | recommend only when done-when met; if unsure use needs_replan | Approval pending | yes | Decision-log proposal |
| active + ship pending | `resolve_gate` approve | human | — | **shipped** | yes | Dispatch → idle_no_bet; decision-log; Bet closed |
| active | `propose_gate(kind=cut)` | agent/human | — | Approval pending | yes | Decision-log proposal |
| active + cut pending | `resolve_gate` approve | human | — | **cut** | yes | Keep completed slice outcomes; unfinished → cut/abandoned per cut rules; Dispatch idle_no_bet |
| active | `replan_bet` | agent | — | **active** | yes | Patch allowed fields; open/claimed → superseded; rebuild backlog; Dispatch → await_dispatch (disarm) |
| active | `reshape_active` | agent | — | via Approval | yes | MUST `propose_gate` ship/cut/reshape path; no silent abandon of active bet |

\* Soft drafts MAY omit SOR; state-changing mark_shaped / gate resolve MUST sor-commit.

**Invariants:**

- At most **one** Pitch in **active**.
- **intent** and **shaped** are not build permission.
- Becoming **shaped** MUST NOT auto-create a bet or arm dispatch.
- Closing active MUST be **ship** or **cut** via Approval — no silent abandon.
- After ship/cut: no active bet; allowed work is hygiene, shaping, ADR drafts, and Approval gates — not implementation.

**Pitch patch rules**

| Field | While shaped | While active |
|-------|--------------|--------------|
| Problem | MAY patch | MAY patch (clarify only) |
| Approach | MAY patch | MAY patch via `replan_bet` |
| Rabbit holes | MAY patch | MUST patch when discovered |
| No-gos | MAY patch | MAY tighten; MUST NOT silently widen (widen → consent / replan) |
| Done-when | MAY patch | MAY patch via `replan_bet` with decision log |

**Material envelope changes** (done-when / approach / widen no-gos) while active require `replan_bet` or Approval — not silent agent expansion.

---

### Approval machine

Human-sensitive decisions use PendingApproval under `.circleai/approvals/`.

**Kinds (closed):** `bet` | `ship` | `cut` | `adr_accept` | `adr_deprecate` | `adr_supersede`

Betting choices **pass** and **reshape** are **resolutions** of `kind=bet`, not separate kinds.

```mermaid
stateDiagram-v2
  [*] --> pending: propose_gate
  pending --> approved: resolve_approve
  pending --> rejected: resolve_reject
  pending --> approved: resolve_bet_pass
  pending --> approved: resolve_bet_reshape
```

| from | event / tool | actor | guards | to | sor | effects |
|------|--------------|-------|--------|-----|-----|---------|
| — | `propose_gate` | agent | kind in closed set; target entity valid | pending | yes | Decision-log proposal; return wait_for_approval (or non-implementation work) |
| pending | `resolve_gate` approve | human* | — | approved | yes | Apply kind outcome (Pitch/ADR); decision-log |
| pending (bet) | `resolve_gate` pass | human | kind=bet | approved (outcome=pass) | yes | Pitch stays shaped |
| pending (bet) | `resolve_gate` reshape | human | kind=bet | approved (outcome=reshape) | yes | Pitch → intent |
| pending | `resolve_gate` reject | human* | — | rejected | yes | No Pitch/ADR status grant; decision-log |

\* Bet, ship, and cut default to human resolve. ADR status kinds MAY be auto-resolved only under explicit operator policy allowlist (agent/mcp as policy actor). Agents MUST NOT self-authorize bet/ship/cut.

**Blocking:** Until a blocking Approval resolves, RepoPlan control MUST NOT recommend implementation WorkOrders (`start_slice`, session continue that bypasses the gate). See [RepoPlan control](#repoplan-control-composite).

---

### Dispatch control machine

Pacing substate on the **active** pitch. Prevents agents from inventing “human asked for next slice.”

States:

| State | Meaning |
|-------|---------|
| `idle_no_bet` | No active pitch |
| `await_dispatch` | Active pitch; backlog has a next candidate (or just released session); not armed |
| `dispatch_armed` | Human armed a specific `slice_id` (one-shot) |
| `session_active` | Slice claimed; session in progress |
| `empty_backlog_fill_gap` | Active; backlog empty; done-when unmet → propose in-envelope slices |
| `empty_backlog_ready_to_ship` | Active; backlog empty; done-when met → propose ship |
| `empty_backlog_needs_replan` | Active; backlog empty; cannot add slice without envelope change |

```mermaid
stateDiagram-v2
  [*] --> idle_no_bet
  idle_no_bet --> await_dispatch: bet_approved
  await_dispatch --> dispatch_armed: arm_dispatch
  dispatch_armed --> await_dispatch: disarm_or_cancel
  dispatch_armed --> session_active: start_slice
  session_active --> await_dispatch: complete_slice
  session_active --> await_dispatch: fail_fast_release
  await_dispatch --> empty_backlog_fill_gap: backlog_empty_unmet
  await_dispatch --> empty_backlog_ready_to_ship: backlog_empty_met
  await_dispatch --> empty_backlog_needs_replan: backlog_empty_unsure_or_blocked
  empty_backlog_fill_gap --> await_dispatch: backlog_upsert_gap
  empty_backlog_ready_to_ship --> idle_no_bet: ship_approved
  idle_no_bet --> idle_no_bet: shaping_only
  session_active --> idle_no_bet: cut_or_ship_approved
  await_dispatch --> idle_no_bet: cut_or_ship_approved
```

| from | event / tool | actor | guards | to | sor | effects |
|------|--------------|-------|--------|-----|-----|---------|
| idle_no_bet | bet Approval approve | human | — | await_dispatch | yes | Pitch active; next candidate from backlog or empty-* |
| await_dispatch | `arm_dispatch` | **human** | active pitch; target slice open (or accepted gap-fill id); no claimed slice; Dirty allows transitions | dispatch_armed | yes | Record armed `slice_id`; one-shot; decision-log dispatch |
| dispatch_armed | `arm_dispatch` cancel / disarm | human | — | await_dispatch | yes | Clear arm |
| dispatch_armed | `start_slice` | **agent** | armed `slice_id` matches; lease creatable; Dirty ok | session_active | yes | Claim slice; create SessionClaim; consume arm (not armed after) |
| await_dispatch | `start_slice` | agent | — | **reject** | no | Not armed → structured rejection (fake dispatch impossible) |
| session_active | `complete_slice` | agent/mcp | claim + trailer evidence ok | await_dispatch or empty_backlog_* | yes | Slice done; never auto-arm; never auto-claim |
| session_active | `fail_fast` abandon/split/blocked/replan | agent | claim rules | await_dispatch or empty_* | yes | See Slice machine; disarm implied |
| await_dispatch | (projection) backlog empty | mcp | — | empty_backlog_* | no | Exactly one typed empty outcome |
| empty_backlog_fill_gap | `backlog_upsert` (accepted gap fill) | agent | in-envelope; stretch → consent | await_dispatch | yes* | Enqueue open slices |
| empty_backlog_* | ship/cut approve | human | — | idle_no_bet | yes | Bet closed |

**Judgment (empty backlog):** Agent/MCP may recommend `fill_gap` | `ready_to_ship` | `needs_replan`. Ship/cut still require human Approval. If unsure whether done-when is met → `needs_replan`, not silent ship. Empty backlog MUST NOT silently idle while a pitch is **active** and done-when is unmet (`idle` only when `idle_no_bet`).

**Hybrid backlog policy:** Prefer planned backlog when items exist. JIT gap-fill is normal when thin. Gap-fill that stretches the envelope requires consent before scheduling as authorized work.

---

### Slice machine

```mermaid
stateDiagram-v2
  [*] --> open: backlog_or_gap_fill
  open --> claimed: start_slice
  claimed --> done: complete_slice
  claimed --> open: abandon_claim_retryable
  claimed --> abandoned: abandon_claim_discard
  claimed --> superseded: split_slice
  open --> superseded: split_slice
  claimed --> blocked: blocked
  open --> superseded: replan_bet
  claimed --> superseded: replan_bet
  blocked --> open: unblock
  blocked --> superseded: split_or_replan
  blocked --> cut: cut_bet
  open --> cut: cut_bet
  claimed --> cut: cut_bet
  done --> [*]
  superseded --> [*]
  abandoned --> [*]
  cut --> [*]
```

| from | event / tool | actor | guards | to | sor | effects |
|------|--------------|-------|--------|-----|-----|---------|
| — | `backlog_upsert` | agent | pitch shaped or active; no-gos respected | open | no*/yes | Create/reorder open slices |
| open | `start_slice` | agent | Dispatch **dispatch_armed** for this id; active pitch; no other claim | claimed | yes | SessionClaim lease; suggested trailer |
| claimed | `complete_slice` | agent | holder or expired reclaim rules; product trailer evidence; not `.circleai/`-only | done | yes | Verify evidence SHA; immutable done; separate SOR commit |
| claimed | `fail_fast(abandon_claim)` retryable | agent | holder/expired rules | open | yes | Release claim; clear SessionClaim; no done |
| claimed | `fail_fast(abandon_claim)` discard | agent | — | abandoned | yes | Definition discarded; decision-log |
| open, claimed | `fail_fast(split_slice)` | agent | — | superseded (+ new open children) | yes | Prior → superseded; enqueue smaller open; decision-log |
| claimed | `fail_fast(blocked)` | agent | — | blocked | yes | Decision-log why; no done |
| blocked | `unblock` | agent | dependency cleared | open | yes | Decision-log; eligible for later arm |
| blocked | split / replan / cut | agent/human | — | superseded or cut | yes | Per those transitions |
| open, claimed, blocked | `replan_bet` | agent | — | superseded | yes | Completed stay immutable |
| open, claimed, blocked | cut Approval approve | human | — | cut | yes | Unfinished remainder marked cut (or abandoned if discarded); completed kept |

**Invariants:**

- At most **one claimed** slice repo-wide (v1 serial).
- **done ⇒** verified product commit with `CircleAI-Slice: <slice_id>` after `claimed_at` **and** separate MCP SOR transition commit.
- Completed and **superseded** slices are immutable history.
- Path hints are advisory only in v1.
- No weight / capacity dial; too large → `split_slice`.

**abandon_claim outcome:** use **open** when the same slice may be retried; use **abandoned** when the definition is discarded without a superseding split/replan replacement.

---

### SessionClaim machine

Tied to Slice **claimed**.

| from | event / tool | actor | guards | to | sor | effects |
|------|--------------|-------|--------|-----|-----|---------|
| — | `start_slice` | agent | Dispatch armed | active lease | yes | `holder` = session id; `claimed_at`; `expires_at` = now + TTL (default **4h**, overridable) |
| active lease | `complete_slice` / `fail_fast` | agent | `holder` matches session id | cleared | yes | Per Slice transition |
| active lease | lease expiry | mcp | now > expires_at | expired | no | `orient` → WorkOrder `reclaim_or_abandon` |
| expired | reclaim (`start_slice` / reclaim action) | agent | Dispatch re-armed if required by policy; v1: reclaim allowed for any session after expiry with decision-log | active lease | yes | New holder/expiry; same slice remains claimed |
| expired | `abandon_claim` | agent | — | cleared | yes | Slice → open or abandoned |

Only the lease holder MAY `complete_slice` or `fail_fast` unless the lease expired. Expired leases MUST be recoverable without marking done. Hosts SHOULD pass a stable session id as `holder`.

---

### ADR machine

```mermaid
stateDiagram-v2
  [*] --> proposed: adr_write
  proposed --> accepted: resolve_adr_accept
  accepted --> deprecated: resolve_adr_deprecate
  accepted --> superseded: resolve_adr_supersede
```

| from | event / tool | actor | guards | to | sor | effects |
|------|--------------|-------|--------|-----|-----|---------|
| — | `adr_write` | agent | — | proposed | no* | Draft markdown under `.circleai/adrs/`; MUST NOT constrain implementation |
| proposed | `propose_gate(adr_accept)` → resolve approve | human* | — | accepted | yes | In force; packs include when in scope; decision-log |
| accepted | `propose_gate(adr_deprecate)` → resolve | human* | — | deprecated | yes | History retained |
| accepted | `propose_gate(adr_supersede)` → resolve | human* | new ADR link | superseded | yes | `supersedes` link; packs prefer current accepted set |

\* Unless operator policy allowlists auto-resolve for ADR kinds.

**ADR fields:** title, status, context, decision, consequences, optional supersedes.

**Guards on session work:** `start_slice` / planning packs MUST consult accepted ADRs in scope. Work that violates an accepted ADR MUST NOT complete as success without supersede/deprecation via Approval (or explicit logged exception). **In scope** for v1: all accepted ADRs in the repo plan unless an ADR declares a narrower `applies_to` path/pitch tag (optional field; default = all).

---

### RepoPlan control (composite)

`orient` is a **pure read**: load working tree / HEAD, project machines, return exactly one WorkOrder. No implicit `git fetch`. v1 assumes a **single working-tree writer**; multi-clone divergence under Policy B is warned (`unpushed_commits` / stale revision), not merged automatically.

#### WorkOrder priority (closed)

`orient` returns exactly one WorkOrder. Priority:

1. **Dirty `transition_pending` or `conflict`** → `retry_transition` | `fix_tree` | `orient_reload`
2. **Expired SessionClaim** → `reclaim_or_abandon` (both actions prefilled)
3. **Dispatch `session_active` / open claimed slice** → continue session or `complete_slice` / `fail_fast`
4. **Dispatch `dispatch_armed`** → `start_slice` (args prefilled; agent-legal)
5. **Blocking Approval pending** → `wait_for_approval` (or non-implementation work that does not bypass the gate)
6. **Dispatch `await_dispatch`** → `await_dispatch` (candidate prefilled; next human edge is `arm_dispatch`)
7. **Dispatch `empty_backlog_*`** → `fill_gap` | `ready_to_ship` | `needs_replan`
8. **No active bet, shaped pitch ready** → `propose_gate` (kind=bet) — never auto-bet
9. **Otherwise** → shaping (`pitch_upsert` / `pitch_mark_shaped`), ADR draft, hygiene, or `idle` with explicit reason

Blocking Approvals (**priority 5**) outrank await/gap-fill build recommendations. Bet placement is never a side effect of shaping. Slice claim is never a side effect of `complete_slice`. Arm is never a side effect of `complete_slice`.

#### WorkOrder shape

| Field | Meaning |
|-------|---------|
| `revision` | Current RepoPlan revision (monotonic int) |
| `dirty` | `clean` \| `draft_local` \| `transition_pending` \| `conflict` |
| `action` | Closed enum — see below |
| `args` | Prefilled arguments for that action |
| `rationale` | Plain-language why |
| `pack` | Optional planning pack |
| `warnings` | Optional advisories (e.g. `unpushed_commits`); must not be required to proceed under policy B |
| `recovery` | Optional fix steps when dirty is `transition_pending` or `conflict` |

#### WorkOrder `action` enum (closed)

`orient_reload` | `retry_transition` | `fix_tree` | `reclaim_or_abandon` | `complete_slice` | `fail_fast` | `start_slice` | `arm_dispatch` | `await_dispatch` | `wait_for_approval` | `fill_gap` | `ready_to_ship` | `needs_replan` | `propose_gate` | `pitch_upsert` | `pitch_mark_shaped` | `patch_pitch` | `backlog_upsert` | `adr_write` | `unblock` | `idle`

---

## Transition catalog (MCP tools)

Agents interact with a small surface. Prefer rich returns over many getters. Mutating tools accept `expected_revision` and stable **session id** (`holder`). Every response echoes `revision`.

### Primary tools

| Tool | Machine transition | Actor |
|------|-------------------|-------|
| `orient` | RepoPlan control projection (read) | agent/human |
| `arm_dispatch` | Dispatch → `dispatch_armed` | **human** |
| `start_slice` | Dispatch armed → session; Slice → claimed | agent |
| `complete_slice` | Slice → done; Dispatch → await/empty_* | agent |
| `fail_fast` | Slice/Dispatch recovery (`abandon_claim` \| `split_slice` \| `blocked` \| `replan_bet` \| `reshape_active`) | agent |
| `propose_gate` | Approval → pending | agent |
| `resolve_gate` | Approval → approved/rejected (+ Pitch/ADR effects) | human* |

### Secondary tools

| Tool | Machine transition | Actor |
|------|-------------------|-------|
| `pitch_upsert` | Pitch draft / intent fields | agent |
| `pitch_mark_shaped` | Pitch intent → shaped | agent |
| `patch_pitch` | Allowed field patches | agent |
| `backlog_upsert` | Slice create/reorder; gap-fill accept | agent |
| `adr_write` | ADR → proposed | agent |
| `unblock` | Slice blocked → open | agent |

Happy path does **not** require standalone `sync_pull`, `plan_status`, `whats_next`, `planning_pack`, or `sync_push`. Those concerns are folded into `orient` and transition mutators.

### Canonical agent loop

```text
orient → (human arm_dispatch) → start_slice → implement → product commit(s) + trailer → complete_slice → …
```

Gate path:

```text
orient → propose_gate → (human resolve_gate) → orient → …
```

Failure path:

```text
fail_fast(abandon|split|blocked|replan|reshape) → WorkOrder in response
```

Target: **≤3 agent tool calls** around implementation (`orient`, `start_slice`, `complete_slice`) after the human has armed dispatch. `arm_dispatch` is a human edge (CLI or MCP as human).

### Commit handshake (`complete_slice`)

1. `arm_dispatch` records `slice_id`; `start_slice` returns lease, suggested trailer `CircleAI-Slice: <slice_id>`, slice done-when.
2. Agent may make multiple **product** commits; **at least one** commit after `claimed_at` includes the trailer.
3. `complete_slice({ slice_id, head_sha?, expected_revision, session_id })` verifies:
   - claim held by `session_id` or expired reclaim rules
   - product commit reachable from HEAD (or provided SHA) with matching trailer
   - commit is after `claimed_at` (use committer timestamp / ancestry vs claim; rewrite of unpushed history before publish is a human concern)
   - commit is not a pure `.circleai/`-only SOR commit
4. Slice marked `done`; verified SHA stored; **separate** SOR transition committed by MCP; revision++.
5. Next WorkOrder — typically `await_dispatch`, `fill_gap`, or `ready_to_ship`. NEVER auto-arm. NEVER auto-claim.

### Idempotency

If `complete_slice` (or another sor mutator) committed SOR but the client lost the response, retry with the same `expected_revision` MUST return conflict reload **or** an idempotent success when evidence shows the transition already applied for that `slice_id` / approval id (MCP recognizes completed transition; MUST NOT double-advance revision).

### Concurrency

All transitions send `expected_revision`. On mismatch, MCP returns `{ dirty: conflict, revision, work_order, recovery }` equivalent to a fresh `orient`.

---

## Mid-flight additions and pivots

- **New feature mid-slice (default):** finish or split the current slice; if it fits the bet, enqueue/reorder backlog and continue (human arms next); if it expands the bet, capture as intent or gated expansion — consent before scheduling as authorized work.
- **Pivot:** `replan_bet` patches allowed fields, supersedes open/claimed slices, rebuilds backlog; pitch stays **active**; Dispatch returns to `await_dispatch` (disarmed). If no longer bettable: `reshape_active` → `propose_gate` toward cut or return-to-shaping path.
- **Capture cheap, schedule explicitly, interrupt only when the current slice is wrong.**

---

## Decision log

Append-only record of **process and control-plane events**. The decision log is **not** an ADR registry.

**MUST append on:** Approval propose/resolve (bet/ship/cut/ADR status); `arm_dispatch`; fail-fast and replan (`abandon_claim`, `split_slice`, `blocked`, `unblock`, `replan_bet`, `reshape_active`); gap-fill scheduling that changes the backlog; no-go clarifications; reclaim after expiry.

---

## Planning packs

WorkOrder `pack` MAY include: pitch fields, deps, accepted ADRs in scope, recent decisions, backlog, no-gos, done-when, advisory path hints, armed `slice_id` if any, lease summary.

Shaping a pitch or next slice MUST consult accepted ADRs via the pack. ADRs are stored as plaintext markdown in `.circleai/adrs/`.

---

## Git-native RepoPlan (source of record)

The host **git repo is the source of record**. Each per-repo MCP server loads and stores RepoPlan state from that repo.

### Layout

```text
.circleai/
  manifest.json           # revision (monotonic int), last SOR git SHA, indexes, content hashes
  plan.json               # machine state: pitches, dispatch, bets/slices, claims, backlog order
  pitches/<id>.md         # human-readable pitch
  adrs/<id>.md            # human-readable ADRs
  decisions/<utc>-<id>.md # append-only decision log entries
  approvals/<id>.json     # pending / resolved gates
```

- **Plaintext by default** — reviewable in GitHub without a decrypt tool.
- **MCP-mediated writes** — agents MUST NOT hand-edit these files in normal flow.
- Optional later: sealed vault for secrets — not v1 planning data.

### Revision

- **Revision** is a **monotonic integer** in `manifest.json`.
- Advanced **only** on successful SOR transition commits.
- Manifest also records the git SHA of that SOR commit.
- Optimistic concurrency uses the integer (`expected_revision`).

### Git topology (v1)

- `orient` reads the **current working tree / HEAD** — no implicit fetch.
- v1 assumes a **single working-tree writer** for transitions.
- Merge conflicts under `.circleai/` → Dirty `conflict` + human `fix_tree`.
- Multi-clone / unpushed divergence: warn (`unpushed_commits`); do not hard-block arm under Policy B.
- Publish is human **push** of product + SOR commits.

### Sync rules (transition durability)

| Rule | Requirement |
|------|-------------|
| Durability | A git commit is the durability barrier for **transitions** |
| Commit-on-transition | Durable mutators persist SOR as part of success |
| Soft drafts | MAY leave `draft_local` without blocking `orient` or further drafts |
| Dual-write | `plan.json`, markdown, approvals, manifest hashes commit in **one** SOR commit per transition |
| Failure | Failed SOR commit → `transition_pending` + recovery; no success if not durable |
| Publish | Human push; not required for local `complete_slice` success |

### Product commits vs SOR commits

- **Slice completion** requires verified **product** trailer evidence **and** a **separate** MCP SOR transition commit. v1 MUST NOT fold `.circleai/` into the product commit (**policy A**).
- Order: product commit(s) with trailer first; then SOR commit from `complete_slice`.
- No amend of product commits to attach SOR. No squash-required closeout.
- Suggested SOR commit message: `circleai: <action> [<revision>]`.
- Humans SHOULD push product and SOR commits together when publishing.
- After push, treat evidence history as shared. Squash/rebase of **unpushed** local history before publish is a human concern; if it drops trailer commits, `complete_slice` must be re-satisfied.

### Product commit trailer

```text
CircleAI-Slice: <slice_id>
```

At least one **product** commit after `claimed_at` MUST include this trailer for `complete_slice` to succeed. The SOR commit MUST NOT be the sole carrier of slice evidence.

### Escape hatch

Disaster recovery only: a human may hand-edit `.circleai/` to restore coherence, then run a documented repair that recomputes content hashes, sets Dirty from `conflict` → `clean`, and may force a SOR commit that advances revision. Agents MUST NOT use the escape hatch in normal flow. Repair SHOULD decision-log `escape_hatch_repair`.

---

## Host enforcement

MCP rejection of `start_slice` / `complete_slice` is necessary but not sufficient. Hosts MUST pair MCP with a **git hook and/or CI check**:

- When an active pitch and claimed slice exist: product commits (non-`.circleai/`-only) SHOULD carry `CircleAI-Slice: <claimed_slice_id>`, or be rejected per policy.
- When **no** active bet: product commits that are not on an allowlisted hygiene path (docs-only / chore policy, configurable; default suggestion: `docs/**`, `*.md` at repo root, `.circleai/**` already allowed as SOR) SHOULD be rejected.
- Pure `.circleai/` control commits from MCP transitions are always allowed.
- Agent rules (MDC) SHOULD treat MCP `orient` as mandatory before product work, MUST NOT call `arm_dispatch`, and MUST NOT call `start_slice` unless WorkOrder action is `start_slice` (Dispatch armed).

---

## User stories

### Operator confirms a bet

**As an** operator, **I want** to `resolve_gate` on a `kind=bet` Approval **so that** agents may implement only after consent.

**Flow:** Agent shapes → `propose_gate(kind=bet)` → human `resolve_gate(approve|pass|reshape)` → on approve, Pitch **active**, Dispatch **await_dispatch**.

**Success:** Active pitch; no arm yet; no claim; decision log has proposal + resolution.

### Human arms the next slice

**As a** human, **I want** `arm_dispatch` **so that** implementation cannot start from agent initiative alone.

**Flow:** `orient` shows `await_dispatch` → human `arm_dispatch(slice_id)` → `orient` shows `start_slice` → agent `start_slice`.

**Success:** `start_slice` without arm is rejected; completing a slice returns `await_dispatch` (or empty_backlog_*), never armed and never auto-claimed.

### Agent shapes an intent into a pitch

**As an** agent, **I want** `pitch_upsert` and `pitch_mark_shaped` **so that** I move intent → shaped without inventing side channels.

**Flow:** `orient` → `pitch_upsert` → optional `backlog_upsert` → `pitch_mark_shaped` → `orient` recommends `propose_gate(kind=bet)`.

**Success:** Required fields present; no claim; no auto-bet; no arm.

### Agent runs one slice and closes with separate SOR commit

**As an** agent, **I want** a WorkOrder after arm **so that** I complete one slice with product evidence and MCP records SOR separately.

**Flow:** human `arm_dispatch` → `start_slice` → implement → product commit(s) + trailer → `complete_slice` → MCP SOR commit.

**Success:** Slice done; separate `circleai:` commit; revision++; next WorkOrder is `await_dispatch` or empty_backlog_*; `unpushed_commits` may warn.

### Human publishes by pushing

**As a** human, **I want** push to be the publish gate **so that** local agent commits are not shared until I review.

**Flow:** After one or more local completes → review → push product + SOR commits.

**Success:** Remote matches local plan; host hooks can enforce trailers; next `arm_dispatch` was already allowed locally with warning if unpushed.

### Empty backlog fills a gap before ship

**As an** agent, **I want** `fill_gap` when backlog is empty but done-when is unmet **so that** we do not stall or false-ship.

**Flow:** `orient` → `fill_gap` → `backlog_upsert` → Dispatch **await_dispatch** → human `arm_dispatch`.

**Success:** No silent idle on active pitch; ship only via Approval when done-when met; envelope stretch requires consent.

### Agent fails mid-slice without false done

**As an** agent, **I want** `fail_fast` **so that** I abandon, split, or block without marking incomplete work done.

**Flow:** Discovery → `fail_fast(...)` → Dispatch **await_dispatch** (disarmed).

**Success:** No done without trailer + SOR; decision log explains recovery.

### Blocked slice unblocks when dependency clears

**As an** agent, **I want** `unblock` **so that** a blocked slice returns to **open** without split.

**Flow:** `fail_fast(blocked)` → … → `unblock` → open → later human `arm_dispatch`.

**Success:** Explicit edge; decision-logged.

### Mid-bet discovery triggers replan

**As an** agent, **I want** `replan_bet` and ADR supersede Approvals **so that** I adjust approach without cutting the whole bet.

**Flow:** `fail_fast(replan_bet)` and/or `adr_write` + `propose_gate(adr_supersede)` → open/claimed **superseded** → backlog rebuilt → Dispatch **await_dispatch**.

**Success:** Completed slices unchanged; Dispatch disarmed; decision log captures rationale.

### No active bet — shaping only

**As an** agent, **I want** Dispatch **idle_no_bet** WorkOrders **so that** I do not implement product work.

**Flow:** Ship or cut → `orient` returns shaping / ADR / `propose_gate` only.

**Success:** MCP rejects `arm_dispatch` / `start_slice` without active pitch; host hook rejects non-hygiene product commits per policy.

### New session restores plan from git

**As an** agent on a fresh clone, **I want** `orient` **so that** I resume the RepoPlan last committed in this working tree.

**Flow:** Clone → configure MCP → `orient` with session id.

**Success:** State matches last SOR commit on HEAD; unpushed-only state from another machine is not assumed.

### Concurrent mutation conflict

**As an** agent, **I want** revision mismatch to return a reload WorkOrder **so that** I do not overwrite another writer.

**Flow:** Stale `expected_revision` → Dirty **conflict** + fresh WorkOrder → retry.

**Success:** No lost updates; sequential SOR commits.

### Approval wait does not invent build permission

**As an** agent, **I want** `wait_for_approval` **so that** I do not invent a bet while a human decides.

**Flow:** `propose_gate(bet)` → `orient` keeps wait (priority over await/gap-fill) until `resolve_gate`.

**Success:** No `arm_dispatch` / `start_slice` until bet approve; pass/reshape leave pitch non-active.

### Ship closes bet and blocks implementation

**As an** operator, **I want** ship Approval **so that** the next work is non-implementation until a new bet.

**Flow:** `ready_to_ship` → `propose_gate(ship)` → `resolve_gate` → Dispatch **idle_no_bet**.

**Success:** No active pitch; WorkOrder is shaping/ADR/bet gate — not `await_dispatch` / `start_slice`.

### Expired lease recovery

**As an** agent, **I want** `reclaim_or_abandon` **so that** an expired claim never stalls the repo.

**Flow:** TTL elapses → `orient` → reclaim or abandon → continue.

**Success:** No indefinite claimed slice; no false done.

### Cut with unfinished slices

**As an** operator, **I want** cut **so that** unfinished open/claimed/blocked slices become **cut** (or abandoned if discarded) while completed slices remain.

**Flow:** `propose_gate(cut)` → `resolve_gate` approve → Dispatch **idle_no_bet**.

**Success:** Decision log records rationale; completed outcomes retained.

### Ship with leftover open slices

**As an** operator, **I want** ship when done-when is met **so that** leftover open slices are superseded or cut as unfinished remainder, not silently kept as authorized work.

**Flow:** Ship approve → open/blocked leftovers → **superseded** (or cut); completed stay done; Dispatch idle_no_bet.

**Success:** No post-ship `await_dispatch` on leftovers.

---

## Mapping from Shape Up

| Shape Up | CircleAI |
|----------|----------|
| H3 / H2 / H1 | Pitch intent / shaped / active |
| Pitch | Pitch machine |
| Appetite | **Removed** — ship or cut |
| Betting table | Approval machine (`propose_gate` / `resolve_gate`) — **consent** |
| Cycle (6+2) | Bet-driven flow |
| Scope + hill | **Slice** machine (atomic, no hill) + **Dispatch** arming |
| Conveyor | One active pitch + ordered slice backlog + human `arm_dispatch` |
| Post-cycle hygiene | **idle_no_bet** — hygiene, shaping, betting gate |
| Decision log | Decision log (process events only) |
| PR / trailer closeout | `CircleAI-Slice:` product trailer + separate SOR commit; human **push** |
| Postgres planning DB | **RepoPlan** in plaintext `.circleai/` on git |
| — | **ADR** machine |
| — | **Fail-fast / replan** + **superseded** |
| — | **WorkOrder** = projection of machines |
| — | **HITL** consent / arm_dispatch / publish |
| — | **Host** enforcement companion |
| — | **Dirty** + monotonic **revision** |

---

## Open implementation notes

Deferred to MCP and format implementation; the process contract above is not blocked on these details:

- Exact JSON/markdown serialization schemas for `plan.json`, pitch/ADR/slice templates, and approval files
- Packaging name and install path for the companion git hook / CI check
- Exact CLI UX polish for `resolve_gate` and human `arm_dispatch` (thin wrappers over the same MCP actions)
- Optional later: sealed vault for secrets (not v1 planning SOR)
- Optional later: policy allowlists for auto-resolving ADR gates
- Optional later: capacity dial if session-sizing needs a numeric scale again
- Optional later: harder publish gate (block next arm until push) — not v1 policy B
- Optional later: `applies_to` scoping richness for ADRs beyond default-all

**Normative in this contract (not deferred):** plaintext SOR layout; state machines and role-gated transitions; `arm_dispatch` human-only pacing; Approval kinds and bet resolutions; WorkOrder closed action enum and priority; PendingApproval for bet/ship/cut/ADR status; `CircleAI-Slice:` product trailer + separate SOR commit; default lease TTL (4h); Dirty taxonomy; monotonic revision integer; Pitch lifecycle with derived Bet; slice `superseded` / `unblock`; hybrid backlog + empty_backlog_*; no v1 capacity dial; single working-tree writer assumption for v1.

---

## Glossary

| Term | Meaning |
|------|---------|
| **RepoPlan** | Versioned aggregate of SDLC state; SOR under plaintext `.circleai/` |
| **Revision** | Monotonic integer optimistic-concurrency token; advanced only on SOR transition commits |
| **State machine** | Normative states + role-gated transitions; source of truth for the control plane |
| **Actor** | `human` \| `agent` \| `mcp` \| `host` — who may fire a transition |
| **WorkOrder** | Projection of legal next work: action, args, rationale, revision, dirty, optional pack/warnings |
| **orient** | Pure read; loads plan and returns one WorkOrder |
| **HITL** | Human tiers: consent (Approval), dispatch (`arm_dispatch`), publish (push) |
| **Consent** | Human Approval resolution of the plan envelope |
| **Dispatch control** | Pacing substate: idle_no_bet / await_dispatch / dispatch_armed / session_active / empty_backlog_* |
| **arm_dispatch** | Human-only transition that one-shot arms a `slice_id` for `start_slice` |
| **Publish** | Human push of local product + SOR commits |
| **Intent / Shaped / Active** | Pitch machine states |
| **Bet** | Derived permission record; ends in ship or cut |
| **Slice** | Session-sized work unit; done ⇒ product trailer + separate SOR commit |
| **Slice backlog** | Ordered open slices; planned and/or gap-filled |
| **fill_gap** | Empty-backlog outcome: propose in-envelope slices before ship |
| **SessionClaim** | Lease binding session `holder` to a claimed slice; default TTL 4h |
| **Approval** | Gate in `.circleai/approvals/`; kinds bet/ship/cut/ADR status |
| **pass / reshape** | Resolutions of a bet Approval — not separate kinds |
| **Ship / Cut** | Bet end states via Approval |
| **Superseded** | Immutable slice history after split/replan/ship leftover invalidation |
| **unblock** | Slice blocked → open when dependency clears |
| **Decision log** | Append-only process event trail |
| **ADR** | Architecture Decision Record with status lifecycle |
| **idle_no_bet** | After ship/cut; hygiene, shaping, ADR, gates only |
| **Fail fast** | Recovery transitions without false done |
| **CircleAI-Slice trailer** | Product-commit evidence for `complete_slice` |
| **SOR transition commit** | Separate MCP commit under `.circleai/` for lifecycle transitions |
| **Dirty class** | `clean` \| `draft_local` \| `transition_pending` \| `conflict` |
| **Host enforcement** | Required git hook / CI pairing |
| **unpushed_commits** | Advisory warning; does not block next arm in v1 |
| **Escape hatch** | Human-only disaster recovery edit + repair of `.circleai/` |
| **Policy A** | Separate product evidence commit and SOR commit |
| **Policy B** | Unpushed does not hard-block next dispatch arm |
