# CircleAI SDLC

CircleAI is a bet-driven software development lifecycle for coding agents. It keeps Shape Up’s discipline—shape before commit, fixed focus, variable scope, circuit breaker—while dropping human-team ceremony that fights an agent control plane.

The end state of this process is a **per-repo MCP server** agents use as a **work dispatcher** over a **RepoPlan**: ask what is allowed, receive a **WorkOrder**, implement or wait on a human gate, then close with evidence. This document is the contract that MCP will enforce.

**Normative source of truth:** the [state machines](#state-machines-normative) and their transition tables. Narrative sections explain intent; they MUST NOT invent rules the tables do not state. MCP tools are named transitions (or pure reads). A WorkOrder is a projection of legal next transitions.

CircleAI is a **HITL** control plane: humans consent to the plan (**Approval** edges), arm each slice (**Dispatch**), and publish via push; agents fire only agent-legal transitions inside that envelope.

Related reading: [SHAPEUP_SDLC.md](./SHAPEUP_SDLC.md) (prior Shape Up adaptation in this repo). CircleAI is a successor process, not a thin rename. The Shape Up Postgres substrate in this repo is a predecessor implementation, not the CircleAI source of record. Migration from that substrate is an implementation concern; this contract does not define coexistence.

---

## Design principles

1. **Shape before commit** — do not build until the pitch is shaped and bet.
2. **Bet-driven, not calendar-driven** — focus is the active bet, not a 6-week cycle.
3. **One session, one slice** — implementation work is atomic: done means product commit evidence verified and a separate SOR transition committed.
4. **HITL at boundaries** — consent, dispatch arming, and publish are human; agents do deterministic work inside the envelope.
5. **Decision log is memory** — durable why-records for process events outlive any chat session.
6. **Agents execute only on bets** — intent and shaped pitches are not build permission.
7. **Repo is SOR** — durable state is what is committed in git under human-readable `.circleai/`; chat is ephemeral; MCP is the mediated **planner**; agents apply returned `file_bundle` bytes and commit SOR on durable transitions.
8. **Fail fast, replan cheap** — discovery MUST be able to invalidate work without burning the bet by default.
9. **WorkOrder over chatter** — MCP returns one decision-ready WorkOrder (action, args, pack, revision), not drip-fed fields across many getters.
10. **ADRs inform shaping** — accepted ADRs are planning inputs consulted during pitch and slice planning; they are not an implementation closeout gate.
11. **Durability at transitions** — SOR git commits attach to lifecycle transitions, not every draft field edit.
12. **Host pairs with MCP** — MCP alone cannot stop file edits; git hook / CI enforcement is a required companion. Host also injects `actor` and `session_id`.
13. **Slice = one session** — no capacity dial or weights in v1; too-big work is split, not rescored.
14. **Plan ahead when you can** — prefer ordered pitch queue and shaped slice backlog; fill gaps when empty; ship when done-when is met.
15. **Machines over vibes** — build permission, pacing, and recovery are role-gated transitions, not chat interpretation.
16. **Order is first-class** — pitch queue and slice backlog positions are deliberate; reorder on planning, pivot, and mid-bet capture — never accidental append-only.

---

## Explicitly out

| Left behind | Why |
|-------------|-----|
| Horizons H1 / H2 / H3 | Replaced by Pitch machine states + ordered pitch queue |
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
| Folding SOR into product commits | Product evidence and agent SOR transition are always separate commits |
| Standalone `pass` / `reshape` gate kinds | Resolutions of `kind=bet`, not separate Approval kinds |
| Bet Approval `reject` | Bet uses `approve` \| `pass` \| `reshape` only; `reject` is for ship/cut/ADR gates |
| Ungated agent ADR create | Agent proposes ADR create/status; human yes/no; never auto-create |
| ADR checks on `complete_slice` | ADRs are planning consult only |
| Formal slice dependency graph | v1 `blocked` is free-text reason + manual `unblock` |

---

## Actors and authority

Every transition names an **actor**. Illegal actor → structured rejection (not a silent no-op).

| Actor | Role |
|-------|------|
| **human** | Consent (Approval resolve), dispatch arming, publish (git push), conflict/escape-hatch recovery |
| **agent** | Drafting, proposing gates, claiming an *armed* slice, implementing, fail-fast / replan paths that do not self-authorize consent |
| **mcp** | Validates guards, applies effects, returns file bundles and WorkOrders, verifies agent apply |
| **host** | Git hook / CI companion; injects `actor` and `session_id`; accept or reject product commits per claim / hygiene policy |

### Host-injected identity (normative)

- Every **mutating** MCP call MUST include `actor` supplied by the host or thin CLI wrapper (`human` \| `agent`). Reads (`orient`, `adr_list`, `adr_get`) MAY omit actor; when present it is advisory only.
- Agent runtimes MUST send `actor=agent`.
- Human CLI / human-facing wrappers MUST send `actor=human`.
- Human-only edges — `arm_dispatch`, `resolve_gate`, `fix_tree` / escape hatch — MUST be rejected unless `actor=human`.
- Agent calls that claim or close slices MUST include a host-provided stable **`session_id`** used as SessionClaim `holder`.
- v1 is **trust-the-host** for local stdio MCP pairing, not remote multi-tenant authentication. The host is responsible for not letting agent tooling spoof `actor=human`.

### Authority classes

| Class | Who | Examples |
|-------|-----|----------|
| **Consent** | human (resolve Approval) | bet approve/pass/reshape; ship; cut; ADR create/deprecate/supersede |
| **Dispatch** | human (`arm_dispatch`) | one-shot arm of the next slice id |
| **Publish** | human (git push) | share local product + SOR commits |
| **Session work** | agent (after arm) | `start_slice`, product commits, `complete_slice`, `fail_fast` subtypes |
| **Draft** | agent | `pitch_upsert`, `pitch_reorder`, `backlog_upsert`, soft drafts |
| **Mediation** | mcp | guard checks, revision bump, file bundle return, verify-on-load, WorkOrder projection |
| **Enforcement** | host | trailer / hygiene commit policy; actor and session injection |

Agents MUST NOT fire human-only edges. Humans MAY use thin CLI wrappers that call the same MCP transitions with `actor=human`.

---

## Canonical loop

```text
[Human] resolve_gate(bet, approve)     → Pitch active, Dispatch await_dispatch
  → [Human] arm_dispatch               → Dispatch dispatch_armed
    → [Agent] start_slice                → Slice claimed, session_active
  → [Agent] product commit(s) + CircleAI-Slice trailer
  → [Agent] complete_slice + SOR commit  → Slice done; agent applies bundle + SOR commit; Dispatch await_dispatch
  → [Human] arm_dispatch again and/or push (publish)
```

After `complete_slice`, `orient` MAY show the next candidate under `await_dispatch`. It MUST NOT leave Dispatch **armed**. Unpushed commits SHOULD appear as WorkOrder warnings (`unpushed_commits`); they MUST NOT block the next arm under v1 (**publish policy B**).

---

## Entity model

```text
RepoPlan (revision: monotonic int + last SOR git SHA)
  Pitch queue (ordered)                 # bet candidates + history; at most one active
  Pitch (intent | shaped | active | shipped | cut)
    └── Bet (derived: permission + ship/cut metadata)
    └── Dispatch control (idle_no_bet | await_dispatch | dispatch_armed | session_active | empty_backlog_*)
          └── Slice backlog (ordered)
                └── Slice (open | claimed | done | cut | blocked | abandoned | superseded)
                      └── SessionClaim (lease: holder, expires_at, claimed_at)
  Approval (pending | approved | rejected)              # gate queue
  ADR (accepted | deprecated | superseded)              # created only via human-approved gate
  DecisionLog (append-only process events)
  Dirty (clean | draft_local | transition_pending | conflict)
    └── dirty_reason (when not clean)
```

| Entity | Role |
|--------|------|
| **RepoPlan** | Versioned aggregate; revision integer is the optimistic-concurrency token |
| **Pitch queue** | Ordered list of pitches; head eligible shaped pitch is the default bet target |
| **Pitch** | Lifecycle SOR |
| **Bet** | Derived build-permission record on an active/shipped/cut pitch; at most one active |
| **Dispatch** | Pacing substate on the active pitch; human arms, agent claims |
| **Slice** | Session-sized atomic work unit; human-armed then agent-claimed |
| **SessionClaim** | Lease binding one runtime session (`holder`) to one claimed slice |
| **Approval** | Pending or resolved gate |
| **ADR** | Architecture decision used when planning; human-gated create/status |
| **DecisionLog** | Append-only process events — not ADRs |
| **Dirty** | Sync/recovery class for the working tree SOR |
| **dirty_reason** | Distinguishes stale revision vs merge conflict vs failed transition vs apply verify failure |
| **WorkOrder** | Projection: next action, args, pack, revision, dirty, dirty_reason, warnings |

Optional **pitch dependencies** may further restrict eligibility (deps shipped). They do not replace the bet Approval or the pitch queue order.

### Pitch queue (ordered)

- Planning MUST maintain an ordered **pitch queue**.
- `orient` / `propose_gate(kind=bet)` targets the **head eligible** shaped pitch: earliest in queue among pitches that are `shaped`, have no blocking unmet deps, and are not superseded by an active bet elsewhere (at most one active).
- `pitch_reorder` (or `pitch_upsert` with explicit order) changes queue positions. Reorder that changes the authorized next bet target MUST sor-commit and decision-log.
- Mid-flight capture of a new pitch MUST place it into the queue **explicitly** (position chosen), not silent append-only accident.
- After ship/cut, the next head eligible shaped pitch (if any) becomes the bet candidate under WorkOrder priority.

### Pitch fields (shaped)

A shaped pitch should make betting possible without inventing the project mid-flight:

- **Problem** — who hurts and why it matters now
- **Approach** — the shaped solution at the right altitude (not a task list)
- **Rabbit holes** — risks and unknowns
- **No-gos** — explicit out-of-scope boundaries
- **Done-when** — what “shipped” means
- **queue_position** — order in the pitch queue

Planning SHOULD also produce an initial **slice backlog** when practical. A thin backlog is allowed; empty backlog uses empty-backlog Dispatch outcomes.

### Slice fields (minimum)

- `id`, `title` / summary, ordered backlog position
- slice-level **done-when** criteria
- advisory path hints (not hard locks in v1)
- when `blocked`: free-text `blocked_reason` (no formal slice-dep graph in v1)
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

Unless noted, mutating transitions require `expected_revision` matching the current RepoPlan revision. Mismatch → Dirty `conflict` with `dirty_reason=stale_revision`, reload pack (fresh revision + WorkOrder), not a bare error.

Illegal actor, failed guard, failed apply verify, or failed SOR commit → structured rejection; MUST NOT report transition success if SOR was required and not durable.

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
  transition_pending --> clean: apply_verified_and_sor_commit
  transition_pending --> transition_pending: retry_transition
  clean --> conflict: revision_mismatch_or_merge_conflict
  draft_local --> conflict: revision_mismatch_or_merge_conflict
  transition_pending --> conflict: tree_unrecoverable
  conflict --> clean: human_fix_tree
```

| from | event / tool | actor | guards | to | sor | effects |
|------|--------------|-------|--------|-----|-----|---------|
| clean, draft_local | soft draft writes (`pitch_upsert` draft, notes, backlog draft) | agent | — | draft_local | no | MCP returns `file_bundle` (`apply_mode=soft_draft`); agent may apply without SOR commit; transitions not blocked when verified |
| * | begin durable mutator | mcp | not conflict; not blocking transition_pending unless retry | transition_pending | — | Return `file_bundle`; set `pending_apply`; enter until verify + agent SOR commit when durable |
| transition_pending | apply verified + SOR commit | agent/mcp | tree matches bundle; commit ok when durable | clean | yes (completed) | Advance revision; clear pending and dirty_reason |
| transition_pending | apply verify failed | mcp | tree bytes ≠ pending bundle | conflict | no | `dirty_reason=apply_failed`; WorkOrder apply guidance |
| transition_pending | `retry_transition` | agent/human | recovery pack present | transition_pending → clean on success | yes | Follow `recovery` steps |
| * | revision mismatch | mcp | — | conflict | no | `dirty_reason=stale_revision`; WorkOrder `orient_reload`; block further transitions |
| * | `.circleai/` merge conflict | mcp/host | — | conflict | no | `dirty_reason=merge_conflict`; WorkOrder `fix_tree`; block further transitions |
| conflict | `fix_tree` / escape hatch | human | tree repaired; hashes consistent | clean | as needed | Human restores coherent SOR; see [Escape hatch](#escape-hatch) |

**`dirty_reason` (required when `dirty` ≠ `clean` for conflict/pending recovery):**

| Reason | Typical WorkOrder action |
|--------|--------------------------|
| `stale_revision` | `orient_reload` — client had wrong `expected_revision` |
| `merge_conflict` | `fix_tree` — `.circleai/` tree needs human repair |
| `transition_failed` | `retry_transition` — SOR commit did not land; recovery steps present |
| `apply_failed` | apply guidance — tree bytes ≠ pending `file_bundle`; re-apply or `fix_tree` |

**Rules:** Only `transition_pending` and `conflict` block further **transitions**. `draft_local` does not. `transition_pending` covers pending agent apply/verify as well as failed SOR commit. Failed apply verify MUST set `conflict` with `dirty_reason=apply_failed`. Failed transition commit MUST leave recoverable `transition_pending` with `recovery` steps and `dirty_reason=transition_failed`. Soft vs durable apply classes: see [sync-impl.md](../sync-impl.md) § Soft draft vs durable transition.

---

### Pitch machine

```mermaid
stateDiagram-v2
  [*] --> intent
  intent --> shaped: pitch_mark_shaped
  shaped --> active: resolve_gate_approve_bet
  shaped --> shaped: resolve_gate_pass_bet
  shaped --> intent: resolve_gate_reshape_bet
  active --> shipped: resolve_gate_approve_ship
  active --> cut: resolve_gate_approve_cut
  shipped --> [*]
  cut --> [*]
```

| from | event / tool | actor | guards | to | sor | effects |
|------|--------------|-------|--------|-----|-----|---------|
| — | `pitch_upsert` (create) | agent | explicit queue position | intent | no* | Create/update intent fields; place in pitch queue; soft draft unless policy commits |
| intent, shaped | `pitch_upsert` / `patch_pitch` | agent | field rules below | same | no* | Update allowed fields |
| * | `pitch_reorder` | agent | positions valid | (unchanged states) | yes if next-bet target changes; else no* | Rewrite pitch queue order; decision-log when authorized next bet changes |
| intent | `pitch_mark_shaped` | agent | required fields present | shaped | yes | Decision-log optional; no auto-bet; Dispatch stays idle_no_bet |
| shaped | `propose_gate(kind=bet)` | agent | no other active pitch; pitch is head eligible (or explicit id with guard); deps shipped if any | Approval pending | yes | Decision-log proposal; WorkOrder wait_for_approval |
| shaped + Approval bet pending | `resolve_gate` **approve** | human | — | **active** | yes | Derived Bet created; Dispatch → await_dispatch; decision-log |
| shaped + Approval bet pending | `resolve_gate` **pass** | human | — | **shaped** | yes | Decision-log “not now”; pitch stays shaped; queue position unchanged unless human reorders |
| shaped + Approval bet pending | `resolve_gate` **reshape** | human | — | **intent** | yes | Back to shaping; decision-log |
| active | `propose_gate(kind=ship)` | agent | recommend only when done-when met; if unsure use needs_replan | Approval pending | yes | Decision-log proposal |
| active + ship pending | `resolve_gate` approve | human | — | **shipped** | yes | Dispatch → idle_no_bet; Bet closed; open/blocked leftovers → **superseded** (or cut); completed stay done; decision-log |
| active | `propose_gate(kind=cut)` | agent/human | — | Approval pending | yes | Decision-log proposal |
| active + cut pending | `resolve_gate` approve | human | — | **cut** | yes | Completed kept; unfinished → cut/abandoned per cut rules; Dispatch idle_no_bet |
| active | `fail_fast(replan_bet)` / `replan_bet` | agent | — | **active** | yes | Patch allowed fields; open/claimed/blocked → superseded; **rebuild slice backlog with explicit order**; Dispatch → await_dispatch (disarm); decision-log |
| active | `fail_fast(reshape_active)` | agent | — | via Approval | yes | MUST end in `propose_gate` toward **cut** or return-to-shaping path; no silent abandon of active bet; decision-log |

\* Soft drafts MAY omit SOR; state-changing mark_shaped / gate resolve / authorized-order changes MUST sor-commit.

**Bet resolutions (closed):** for `kind=bet`, human may only `approve` \| `pass` \| `reshape`. There is **no** bet `reject` (that duplicated pass).

**Invariants:**

- At most **one** Pitch in **active**.
- **intent** and **shaped** are not build permission.
- Becoming **shaped** MUST NOT auto-create a bet or arm dispatch.
- Closing active MUST be **ship** or **cut** via Approval — no silent abandon.
- After ship/cut: no active bet; allowed work is hygiene, shaping, ADR proposals, and Approval gates — not implementation.
- Pitch queue order is part of RepoPlan SOR.

**Pitch patch rules**

| Field | While shaped | While active |
|-------|--------------|--------------|
| Problem | MAY patch | MAY patch (clarify only) |
| Approach | MAY patch | MAY patch via `replan_bet` |
| Rabbit holes | MAY patch | MUST patch when discovered |
| No-gos | MAY patch | MAY tighten; MUST NOT silently widen (widen → consent / replan) |
| Done-when | MAY patch | MAY patch via `replan_bet` with decision log |
| Queue position | MAY reorder via `pitch_reorder` | MAY reorder other pitches; active remains the bet |

**Material envelope changes** (done-when / approach / widen no-gos) while active require `replan_bet` or Approval — not silent agent expansion.

---

### Approval machine

Human-sensitive decisions use PendingApproval under `.circleai/approvals/`.

**Kinds (closed):** `bet` | `ship` | `cut` | `adr_create` | `adr_deprecate` | `adr_supersede`

- Betting choices **pass** and **reshape** are **resolutions** of `kind=bet`, not separate kinds.
- **`adr_create`:** agent proposes creating an ADR with draft payload; human approve → ADR enters registry as **accepted** (create+accept in one gate); human reject → no ADR created.
- **`adr_supersede`:** draft of the replacement ADR lives on the Approval; approve writes the new accepted ADR and marks the prior one superseded.
- Agents MUST NOT create ADRs as a side effect of shaping or implementation. They recognize need and `propose_gate` only.

```mermaid
stateDiagram-v2
  [*] --> pending: propose_gate
  pending --> approved: resolve_gate_approve
  pending --> rejected: resolve_gate_reject
  pending --> approved: resolve_gate_pass_bet
  pending --> approved: resolve_gate_reshape_bet
```

| from | event / tool | actor | guards | to | sor | effects |
|------|--------------|-------|--------|-----|-----|---------|
| — | `propose_gate` | agent | kind in closed set; target/payload valid | pending | yes | Decision-log proposal; return wait_for_approval (or non-implementation work). ADR kinds carry draft payload on the Approval |
| pending (bet) | `resolve_gate` approve | human | kind=bet | approved (outcome=approve) | yes | Pitch → active; see Pitch machine |
| pending (bet) | `resolve_gate` pass | human | kind=bet | approved (outcome=pass) | yes | Pitch stays shaped; decision-log “not now” |
| pending (bet) | `resolve_gate` reshape | human | kind=bet | approved (outcome=reshape) | yes | Pitch → intent |
| pending (ship/cut/ADR) | `resolve_gate` approve | human | kind ≠ bet | approved | yes | Apply kind outcome (Pitch/ADR); decision-log |
| pending (ship/cut/ADR) | `resolve_gate` reject | human | kind ≠ bet | rejected | yes | No Pitch/ADR status grant; no ADR created; decision-log |

**Bet has no `reject`.** Declining a bet is **pass** (“not now”) or **reshape** (back to intent).

Agents MUST NOT self-authorize bet/ship/cut/ADR status. ADR auto-resolve allowlists are optional later and out of v1 default.

**Blocking Approvals (normative):** pending `bet`, `ship`, or `cut` are **blocking**. While any blocking Approval is pending:

- RepoPlan control MUST NOT recommend implementation WorkOrders that bypass the gate.
- `arm_dispatch` and `start_slice` MUST be rejected.
- An already-`session_active` claim MAY continue (priority 3 outranks wait) unless the pending gate is `ship` or `cut` and policy chooses to freeze — v1 default: **session may finish or fail_fast**; new arm is blocked.

Pending **ADR** gates (`adr_create` / `adr_deprecate` / `adr_supersede`) are **not blocking** for an already-active session or for `arm_dispatch` on the active bet. They surface as `wait_for_approval` only when no higher-priority work exists (or as pack warnings). See [RepoPlan control](#repoplan-control-composite).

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
  empty_backlog_fill_gap --> idle_no_bet: cut_or_ship_approved
  empty_backlog_needs_replan --> idle_no_bet: cut_or_ship_approved
  empty_backlog_needs_replan --> await_dispatch: replan_or_backlog
```

| from | event / tool | actor | guards | to | sor | effects |
|------|--------------|-------|--------|-----|-----|---------|
| idle_no_bet | bet Approval approve | human | — | await_dispatch | yes | Pitch active; next candidate = slice backlog **head** or empty-* |
| await_dispatch | `arm_dispatch` | **human** | active pitch; no blocking Approval; target slice open (default: backlog head) or accepted gap-fill id; no claimed slice; Dirty allows transitions | dispatch_armed | yes | Record armed `slice_id`; one-shot; decision-log dispatch |
| dispatch_armed | `arm_dispatch` cancel / disarm | human | — | await_dispatch | yes | Clear arm |
| dispatch_armed | `start_slice` | **agent** | armed `slice_id` matches; no blocking Approval; lease creatable; Dirty ok | session_active | yes | Claim slice; create SessionClaim; consume arm (not armed after) |
| await_dispatch | `start_slice` | agent | — | **reject** | no | Not armed → structured rejection (fake dispatch impossible) |
| * | `arm_dispatch` / `start_slice` | human/agent | blocking Approval pending | **reject** | no | Structured rejection; WorkOrder wait_for_approval |
| session_active | `complete_slice` | agent/mcp | claim + trailer evidence ok | await_dispatch or empty_backlog_* | yes | Slice done; never auto-arm; never auto-claim |
| session_active | `fail_fast` abandon/split/blocked/replan/reshape_active | agent | claim rules | await_dispatch or empty_* (or wait_for_approval if reshape proposes gate) | yes | See Slice / Pitch machines; disarm implied |
| await_dispatch | (projection) backlog empty | mcp | — | empty_backlog_* | no | Exactly one typed empty outcome |
| empty_backlog_fill_gap | `backlog_upsert` (accepted gap fill) | agent | in-envelope; stretch → consent; **explicit order** for new slices | await_dispatch | yes* | Enqueue open slices at chosen positions |
| empty_backlog_* | ship/cut approve | human | — | idle_no_bet | yes | Bet closed |

**Judgment (empty backlog):** Agent/MCP may recommend `fill_gap` | `ready_to_ship` | `needs_replan`. Ship/cut still require human Approval. If unsure whether done-when is met → `needs_replan`, not silent ship. Empty backlog MUST NOT silently idle while a pitch is **active** and done-when is unmet (`idle` only when `idle_no_bet`).

**Hybrid backlog policy:** Prefer planned backlog when items exist. JIT gap-fill is normal when thin. Gap-fill that stretches the envelope requires consent before scheduling as authorized work. New or reordered slices MUST state order explicitly.

**`arm_dispatch` default:** when `slice_id` omitted, arm the **head** open slice in backlog order. Human MAY name a non-head open slice.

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
  blocked --> superseded: split_or_replan_or_ship
  blocked --> cut: cut_bet
  open --> cut: cut_bet
  claimed --> cut: cut_bet
  open --> superseded: ship_leftover
  done --> [*]
  superseded --> [*]
  abandoned --> [*]
  cut --> [*]
```

| from | event / tool | actor | guards | to | sor | effects |
|------|--------------|-------|--------|-----|-----|---------|
| — | `backlog_upsert` | agent | pitch shaped or active; no-gos respected; **explicit order** | open | no*/yes | Create/reorder open slices |
| open | `start_slice` | agent | Dispatch **dispatch_armed** for this id; active pitch; no other claim; no blocking Approval | claimed | yes | SessionClaim lease; suggested trailer |
| claimed | `complete_slice` | agent | holder or expired reclaim rules; product trailer evidence; not `.circleai/`-only | done | yes | Verify evidence SHA; immutable done; separate SOR commit |
| claimed | `fail_fast(abandon_claim)` retryable | agent | holder/expired rules | open | yes | Release claim; clear SessionClaim; no done |
| claimed | `fail_fast(abandon_claim)` discard | agent | — | abandoned | yes | Definition discarded; decision-log |
| open, claimed | `fail_fast(split_slice)` | agent | explicit order for children | superseded (+ new open children) | yes | Prior → superseded; enqueue smaller open at chosen positions; decision-log |
| claimed | `fail_fast(blocked)` | agent | free-text reason | blocked | yes | Store `blocked_reason`; decision-log why; no done |
| blocked | `unblock` | agent | human/agent judges reason cleared (no formal dep graph) | open | yes | Clear blocked_reason; decision-log; eligible for later arm |
| blocked | split / replan / cut / ship leftover | agent/human | — | superseded or cut | yes | Per those transitions |
| open, claimed, blocked | `replan_bet` | agent | — | superseded | yes | Completed stay immutable; backlog rebuilt with explicit order |
| open, claimed, blocked | cut Approval approve | human | — | cut | yes | Unfinished remainder marked cut (or abandoned if discarded); completed kept |
| open, blocked | ship Approval approve | human | — | superseded (or cut) | yes | Leftover unfinished → superseded by default; completed stay done |

**Invariants:**

- At most **one claimed** slice repo-wide (v1 serial).
- **done ⇒** verified product commit with `CircleAI-Slice: <slice_id>` after `claimed_at` **and** separate agent SOR transition commit (apply bundle + commit).
- Completed and **superseded** slices are immutable history.
- Path hints are advisory only in v1.
- No weight / capacity dial; too large → `split_slice`.
- v1 has **no formal slice dependency graph**; `blocked` is free-text + manual `unblock`.

**abandon_claim outcome:** use **open** when the same slice may be retried; use **abandoned** when the definition is discarded without a superseding split/replan replacement.

---

### SessionClaim machine

Tied to Slice **claimed**.

| from | event / tool | actor | guards | to | sor | effects |
|------|--------------|-------|--------|-----|-----|---------|
| — | `start_slice` | agent | Dispatch armed | active lease | yes | `holder` = host `session_id`; `claimed_at`; `expires_at` = now + TTL (default **4h**, overridable) |
| active lease | `complete_slice` / `fail_fast` | agent | `holder` matches session id | cleared | yes | Per Slice transition |
| active lease | lease expiry | mcp | now > expires_at | expired | no | `orient` → WorkOrder `reclaim_or_abandon` |
| expired | reclaim (`start_slice` / reclaim action) | agent | v1: reclaim allowed for any session after expiry with decision-log; does **not** require re-arm (slice already claimed) | active lease | yes | New holder/expiry; same slice remains claimed |
| expired | `abandon_claim` | agent | — | cleared | yes | Slice → open or abandoned |

Only the lease holder MAY `complete_slice` or `fail_fast` unless the lease expired. Expired leases MUST be recoverable without marking done. Hosts MUST pass a stable session id as `holder` on agent session calls.

---

### ADR machine

ADRs are **planning-time** knowledge. Agents never create them automatically. Flow: recognize need → `propose_gate` with draft → human yes/no.

```mermaid
stateDiagram-v2
  [*] --> accepted: resolve_gate_adr_create_approve
  accepted --> deprecated: resolve_gate_adr_deprecate_approve
  accepted --> superseded: resolve_gate_adr_supersede_approve
```

| from | event / tool | actor | guards | to | sor | effects |
|------|--------------|-------|--------|-----|-----|---------|
| — | `propose_gate(kind=adr_create)` | agent | draft payload (title, context, decision, consequences) | Approval pending | yes | **No ADR file yet**; draft lives on Approval; decision-log proposal |
| pending adr_create | `resolve_gate` approve | human | — | **accepted** | yes | Write `.circleai/adrs/<id>.md`; registry entry; decision-log |
| pending adr_create | `resolve_gate` reject | human | — | (no ADR) | yes | Approval rejected; no ADR created; decision-log |
| accepted | `propose_gate(adr_deprecate)` → resolve approve | human | — | deprecated | yes | History retained |
| accepted | `propose_gate(adr_deprecate)` → resolve reject | human | — | accepted | yes | No status change |
| accepted | `propose_gate(adr_supersede)` → resolve approve | human | new ADR draft/link on gate | superseded (+ new accepted) | yes | `supersedes` link; packs prefer current accepted set |
| — | `adr_list` / `adr_get` | agent/human | — | (read) | no | Planning consult; not a mutator |

**ADR fields:** title, status, context, decision, consequences, optional supersedes / `applies_to`.

**Planning consult (not impl gate):**

- Packs MAY include accepted ADRs. Shaping SHOULD consult them via pack or `adr_list` / `adr_get`.
- Humans/agents MAY ask “do we have an ADR for X?” / “does this conflict?” during planning; answers are advisory.
- **`complete_slice` MUST NOT ADR-check.** Implementation closeout is trailer + SOR only.
- Agents MUST NOT create an ADR as a side effect of shaping, gap-fill, or slice work.

---

### RepoPlan control (composite)

`orient` is a **pure read**: load working tree / HEAD, project machines, return exactly one WorkOrder. No implicit `git fetch`. v1 assumes a **single working-tree writer**; multi-clone divergence under Policy B is warned (`unpushed_commits` / stale revision), not merged automatically.

#### WorkOrder priority (closed)

`orient` returns exactly one WorkOrder. Priority:

1. **Dirty `transition_pending` or `conflict`** → `retry_transition` | `fix_tree` | `orient_reload` (driven by `dirty_reason`)
2. **Expired SessionClaim** → `reclaim_or_abandon` (both actions prefilled)
3. **Dispatch `session_active` / open claimed slice** → continue session or `complete_slice` / `fail_fast`
4. **Dispatch `dispatch_armed`** → `start_slice` (args prefilled; agent-legal)
5. **Blocking Approval pending** (`bet` / `ship` / `cut`) → `wait_for_approval` (or non-implementation work that does not bypass the gate)
6. **Dispatch `await_dispatch`** → `await_dispatch` (candidate = backlog head prefilled; next human edge is `arm_dispatch`)
7. **Dispatch `empty_backlog_*`** → `fill_gap` | `ready_to_ship` | `needs_replan`
8. **No active bet, head eligible shaped pitch** → `propose_gate` (kind=bet) — never auto-bet
9. **Pending ADR gate** (non-blocking) → `wait_for_approval` when no higher work
10. **Otherwise** → shaping (`pitch_upsert` / `pitch_mark_shaped` / `pitch_reorder`), ADR propose, hygiene, or `idle` with explicit reason

Blocking Approvals (**priority 5**) outrank await/gap-fill build recommendations. Bet placement is never a side effect of shaping. Slice claim is never a side effect of `complete_slice`. Arm is never a side effect of `complete_slice`. ADR create is never a side effect of shaping.

#### WorkOrder shape

| Field | Meaning |
|-------|---------|
| `revision` | Current RepoPlan revision (monotonic int) |
| `dirty` | `clean` \| `draft_local` \| `transition_pending` \| `conflict` |
| `dirty_reason` | Present when recovery matters: `stale_revision` \| `merge_conflict` \| `transition_failed` |
| `action` | Closed enum — see below |
| `args` | Prefilled arguments for that action |
| `rationale` | Plain-language why |
| `pack` | Optional planning pack |
| `warnings` | Optional advisories (e.g. `unpushed_commits`); must not be required to proceed under policy B |
| `recovery` | Optional fix steps when dirty is `transition_pending` or `conflict` |

#### WorkOrder `action` enum (closed)

`orient_reload` | `retry_transition` | `fix_tree` | `reclaim_or_abandon` | `complete_slice` | `fail_fast` | `start_slice` | `arm_dispatch` | `await_dispatch` | `wait_for_approval` | `fill_gap` | `ready_to_ship` | `needs_replan` | `propose_gate` | `pitch_upsert` | `pitch_mark_shaped` | `pitch_reorder` | `patch_pitch` | `backlog_upsert` | `adr_list` | `adr_get` | `unblock` | `idle`

---

## Transition catalog (MCP tools)

Agents interact with a small surface. Prefer rich returns over many getters. Mutating tools accept `actor`, `expected_revision`, and (for session work) stable **session id** (`holder`). Every response echoes `revision`.

### Primary tools

| Tool | Machine transition | Actor |
|------|-------------------|-------|
| `orient` | RepoPlan control projection (read) | agent/human |
| `arm_dispatch` | Dispatch → `dispatch_armed` | **human** |
| `start_slice` | Dispatch armed → session; Slice → claimed | agent |
| `complete_slice` | Slice → done; Dispatch → await/empty_* | agent |
| `fail_fast` | Slice/Dispatch recovery (`abandon_claim` \| `split_slice` \| `blocked` \| `replan_bet` \| `reshape_active`) | agent |
| `propose_gate` | Approval → pending (incl. ADR create/status with draft payload) | agent |
| `resolve_gate` | Approval → approved/rejected (+ Pitch/ADR effects) | **human** |

### Secondary tools

| Tool | Machine transition | Actor |
|------|-------------------|-------|
| `pitch_upsert` | Pitch draft / intent fields; create with queue position | agent |
| `pitch_mark_shaped` | Pitch intent → shaped | agent |
| `pitch_reorder` | Pitch queue order | agent |
| `patch_pitch` | Allowed field patches | agent |
| `backlog_upsert` | Slice create/reorder; gap-fill accept | agent |
| `adr_list` | List ADRs (read) | agent/human |
| `adr_get` | Get one ADR (read) | agent/human |
| `unblock` | Slice blocked → open | agent |

There is **no** ungated `adr_write`. ADR content is created only when a human approves `adr_create` (draft on the Approval).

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
fail_fast(abandon|split|blocked|replan|reshape_active) → WorkOrder in response
```

Target: **≤3 agent tool calls** around implementation (`orient`, `start_slice`, `complete_slice`) after the human has armed dispatch. `arm_dispatch` is a human edge (CLI or MCP as human).

### `fail_fast(reshape_active)` (single path)

1. Agent fires `fail_fast({ subtype: reshape_active, ... })` while session claimed (or from active bet context when no claim).
2. Effects: release claim if any; Dispatch → await_dispatch (disarmed) or wait path; **MUST** result in a pending Approval via `propose_gate` toward **cut** or a return-to-shaping path (e.g. cut then reshape, or a documented reshape-active gate sequence). Implementations MAY combine propose into the same mutator response as long as the Approval is durable.
3. Pitch MUST NOT silently leave **active** without ship/cut Approval.

### Commit handshake (`complete_slice`)

1. `arm_dispatch` records `slice_id` (default backlog head); `start_slice` returns lease, suggested trailer `CircleAI-Slice: <slice_id>`, slice done-when.
2. Agent may make multiple **product** commits; intermediate commits **MAY omit** the trailer. **At least one** commit after `claimed_at` MUST include the trailer (the evidence SHA).
3. `complete_slice({ slice_id, head_sha?, expected_revision, session_id, actor })` verifies:
   - claim held by `session_id` or expired reclaim rules
   - product commit reachable from HEAD (or provided SHA) with matching trailer
   - commit is after `claimed_at` (use committer timestamp / ancestry vs claim; rewrite of unpushed history before publish is a human concern)
   - commit is not a pure `.circleai/`-only SOR commit
4. Slice marked `done`; verified SHA stored; **separate** SOR transition committed by MCP; revision++.
5. Next WorkOrder — typically `await_dispatch`, `fill_gap`, or `ready_to_ship`. NEVER auto-arm. NEVER auto-claim.
6. No ADR validation on this path.

### Idempotency

If `complete_slice` (or another sor mutator) committed SOR but the client lost the response, retry with the same `expected_revision` MUST return conflict reload **or** an idempotent success when evidence shows the transition already applied. Recognition key: transition id if present, else `(action, entity_id, from_revision)`. MUST NOT double-advance revision.

### Concurrency

All transitions send `expected_revision`. On mismatch, MCP returns Dirty `conflict` with `dirty_reason=stale_revision` and a WorkOrder equivalent to a fresh `orient` (`orient_reload`).

---

## Mid-flight additions and pivots

- **New feature mid-slice (default):** finish or split the current slice; if it fits the bet, enqueue/reorder **slice backlog with explicit positions** and continue (human arms next); if it expands the bet, capture as a new pitch with **explicit pitch-queue position** or gated expansion — consent before scheduling as authorized work.
- **Pivot:** `replan_bet` patches allowed fields, supersedes open/claimed/blocked slices, **rebuilds backlog with explicit order**; pitch stays **active**; Dispatch returns to `await_dispatch` (disarmed). If new pitches enter the queue, reorder is part of the transition effects / decision-log. If no longer bettable: `fail_fast(reshape_active)` → `propose_gate` toward cut or return-to-shaping.
- **Capture cheap, schedule explicitly (including order), interrupt only when the current slice is wrong.**

---

## Decision log

Append-only record of **process and control-plane events**. The decision log is **not** an ADR registry.

**MUST append on:** Approval propose/resolve (bet/ship/cut/ADR); `arm_dispatch`; fail-fast and replan (`abandon_claim`, `split_slice`, `blocked`, `unblock`, `replan_bet`, `reshape_active`); gap-fill scheduling that changes the backlog; pitch reorder that changes next-bet target; no-go clarifications; reclaim after expiry.

---

## Planning packs

WorkOrder `pack` MAY include: pitch queue (ordered), focused/head-eligible pitch fields, deps, accepted ADRs, recent decisions, slice backlog (ordered), no-gos, done-when, advisory path hints, armed `slice_id` if any, lease summary, pending Approvals.

Shaping a pitch or next slice SHOULD consult accepted ADRs via the pack or `adr_list` / `adr_get`. ADRs are stored as plaintext markdown in `.circleai/adrs/` only after human-approved create.

---

## Git-native RepoPlan (source of record)

The host **git repo is the source of record**. Each per-repo MCP server loads and stores RepoPlan state from that repo.

### Layout

```text
.circleai/
  manifest.json           # revision (monotonic int), last SOR git SHA, indexes, content hashes
  plan.json               # machine state: pitch queue, pitches, dispatch, bets/slices, claims, backlog order
  pitches/<id>.md         # human-readable pitch
  adrs/<id>.md            # human-readable ADRs (after human-approved create)
  decisions/<utc>-<id>.md # append-only decision log entries
  approvals/<id>.json     # pending / resolved gates (ADR drafts live here until approved)
```

- **Plaintext by default** — reviewable in GitHub without a decrypt tool.
- **Agent-apply bundles** — MCP returns `file_bundle`; agents apply bytes exactly; agents MUST NOT hand-edit these files outside returned bundles in normal flow.
- Optional later: sealed vault for secrets — not v1 planning data.

### Revision

- **Revision** is a **monotonic integer** in `manifest.json`.
- Advanced **only** on successful SOR transition commits.
- Manifest also records the git SHA of that SOR commit.
- Optimistic concurrency uses the integer (`expected_revision`).

### Git topology (v1)

- `orient` reads the **current working tree / HEAD** — no implicit fetch.
- v1 assumes a **single working-tree writer** for transitions.
- Merge conflicts under `.circleai/` → Dirty `conflict` + `dirty_reason=merge_conflict` + human `fix_tree`.
- Multi-clone / unpushed divergence: warn (`unpushed_commits`); do not hard-block arm under Policy B.
- Publish is human **push** of product + SOR commits.

### Sync rules (transition durability)

| Rule | Requirement |
|------|-------------|
| Durability | A git commit is the durability barrier for **transitions** (agent-committed after MCP returns bundle) |
| Agent-apply | Durable mutators return `file_bundle` + `commit_reminder`; agent writes tree and commits SOR |
| Soft drafts | Return `file_bundle` with `apply_mode=soft_draft`; no SOR commit required |
| Bundle atomicity | All bundle paths must match sha256 on verify before mutators unblock |
| Failure | Failed apply verify → `conflict` + `apply_failed`; failed SOR commit → `transition_pending` + `transition_failed` + recovery; no success if not durable |
| Publish | Human push; not required for local `complete_slice` success |

Full envelope field definitions: [sync-impl.md](../sync-impl.md) § Envelope extensions.

### Product commits vs SOR commits

- **Slice completion** requires verified **product** trailer evidence **and** a **separate** agent SOR transition commit (MCP returns `file_bundle` + `commit_reminder`; agent commits `.circleai/`). v1 MUST NOT fold `.circleai/` into the product commit (**policy A**).
- Order: product commit(s) with trailer evidence first; then agent SOR commit after applying bundle from `complete_slice`.
- No amend of product commits to attach SOR. No squash-required closeout.
- Suggested SOR commit message: `circleai: <action> [<revision>]`.
- Humans SHOULD push product and SOR commits together when publishing.
- After push, treat evidence history as shared. Squash/rebase of **unpushed** local history before publish is a human concern; if it drops trailer commits, `complete_slice` must be re-satisfied.

### Product commit trailer

```text
CircleAI-Slice: <slice_id>
```

At least one **product** commit after `claimed_at` MUST include this trailer for `complete_slice` to succeed. Intermediate product commits MAY omit it. The SOR commit MUST NOT be the sole carrier of slice evidence.

### Escape hatch

Disaster recovery only: a human may hand-edit `.circleai/` to restore coherence, then run a documented repair that recomputes content hashes, sets Dirty from `conflict` → `clean`, and may force a SOR commit that advances revision. Agents MUST NOT use the escape hatch in normal flow. Repair SHOULD decision-log `escape_hatch_repair`. Requires `actor=human`.

---

## Host enforcement

MCP rejection of `start_slice` / `complete_slice` is necessary but not sufficient. Hosts MUST pair MCP with a **git hook and/or CI check**:

**v1 recommended hook policy:**

- Enforce the trailer at **`complete_slice`** (MCP). Intermediate product commits MAY omit `CircleAI-Slice`.
- Hook **rejects** product commits that carry a **wrong** `CircleAI-Slice` id (not the claimed slice).
- When **no** active bet: product commits that are not on an allowlisted hygiene path (docs-only / chore policy, configurable; default suggestion: `docs/**`, `*.md` at repo root; `.circleai/**` allowed as SOR) SHOULD be rejected.
- Pure `.circleai/` control commits from agent SOR transitions are always allowed.
- Host injects `actor` and `session_id` on MCP calls; MUST NOT allow agent tooling to set `actor=human`.
- Agent rules (MDC) SHOULD treat MCP `orient` as mandatory before product work, MUST NOT call `arm_dispatch` / `resolve_gate`, and MUST NOT call `start_slice` unless WorkOrder action is `start_slice` (Dispatch armed).

---

## Implementation contract

Normative enough to implement MCP against. Exact JSON Schema files land with the MCP implementation.

### Structured rejection

Failed actor/guard/SOR attempts return:

```json
{
  "ok": false,
  "code": "illegal_actor | guard_failed | revision_mismatch | sor_commit_failed | …",
  "message": "human-readable",
  "actor": "agent | human | null",
  "revision": 0,
  "dirty": "clean | draft_local | transition_pending | conflict | null",
  "dirty_reason": "stale_revision | merge_conflict | transition_failed | apply_failed | null",
  "work_order": null
}
```

`work_order` SHOULD be populated on revision mismatch / recoverable dirty (equivalent to `orient`).

### Success envelope

Mutators and `orient` return at least: `ok`, `revision`, `dirty`, `dirty_reason` (nullable), `work_order` (orient always; mutators return next WorkOrder after transition).

Mutators that change plan material MAY also return sync fields (see [sync-impl.md](../sync-impl.md) § Envelope extensions):

| Field | Meaning |
|-------|---------|
| `file_bundle` | Files agent must write under `.circleai/` (path, content, sha256 per entry) |
| `bundle_hash` | All-or-nothing apply token over sorted path/sha256 pairs |
| `apply_mode` | `soft_draft` \| `durable_transition` |
| `pending_apply` | `true` until next load verifies tree matches `bundle_hash` |
| `commit_reminder` | Instruction to save files; durable mode includes SOR commit command |
| `suggested_commit_message` | e.g. `circleai: propose_gate [42]` for durable transitions |

Read-only tools omit `file_bundle` unless returning recovery apply instructions for pending state.

### MCP binding (v1)

- **One MCP server per repo working tree** (root = git toplevel).
- **Transport:** stdio (local host pairing).
- On the agent-apply happy path, MCP returns `file_bundle` and `commit_reminder`; the agent (or human CLI with `--apply-bundle`) writes `.circleai/` and runs the SOR git commit. Product commits remain the agent/human git author.
- Legacy MCP direct-write path may remain until sync pivot S11; see [sync-impl.md](../sync-impl.md).
- Host passes `actor` and `session_id` on each relevant call.

### Session `holder`

`holder` = host-provided stable session id for the agent runtime. Required on `start_slice`, `complete_slice`, and `fail_fast` while claimed.

### Predecessor Shape Up Postgres

Remains in-repo as historical substrate. CircleAI SOR is `.circleai/` only. Migration/coexistence is deferred to implementation and is not specified here.

### Deferred to implementation packaging

- Exact JSON/markdown serialization schemas for `plan.json`, pitch/ADR/slice templates, and approval files
- Packaging name and install path for the companion git hook / CI check
- Exact CLI UX polish for `resolve_gate` and human `arm_dispatch`
- Optional later: sealed vault; ADR auto-resolve allowlists; capacity dial; harder publish gate (not policy B); richer `applies_to` for ADRs

**Normative in this contract (not deferred):** plaintext SOR layout; state machines and role-gated transitions; host-injected `actor` / `session_id`; `arm_dispatch` human-only pacing; Approval kinds and bet resolutions (`approve`\|`pass`\|`reshape`); human-gated ADR create; WorkOrder closed action enum and priority; `dirty_reason`; pitch queue + slice backlog order; PendingApproval for bet/ship/cut/ADR; `CircleAI-Slice:` product trailer + separate SOR commit; default lease TTL (4h); Dirty taxonomy; monotonic revision integer; Pitch lifecycle with derived Bet; slice `superseded` / `unblock`; hybrid backlog + empty_backlog_*; ship leftover → superseded; no v1 capacity dial; single working-tree writer assumption for v1; structured rejection shape.

---

## User stories

### Operator confirms a bet

**As an** operator, **I want** to `resolve_gate` on a `kind=bet` Approval **so that** agents may implement only after consent.

**Flow:** Agent shapes head eligible pitch → `propose_gate(kind=bet)` → human `resolve_gate(approve|pass|reshape)` → on approve, Pitch **active**, Dispatch **await_dispatch**.

**Success:** Active pitch; no arm yet; no claim; decision log has proposal + resolution. No bet `reject`.

### Human arms the next slice

**As a** human, **I want** `arm_dispatch` **so that** implementation cannot start from agent initiative alone.

**Flow:** `orient` shows `await_dispatch` (backlog head) → human `arm_dispatch` (optional `slice_id`) → `orient` shows `start_slice` → agent `start_slice`.

**Success:** `start_slice` without arm is rejected; completing a slice returns `await_dispatch` (or empty_backlog_*), never armed and never auto-claimed. Blocking Approvals reject arm.

### Agent shapes an intent into a pitch

**As an** agent, **I want** `pitch_upsert`, `pitch_reorder`, and `pitch_mark_shaped` **so that** I move intent → shaped with explicit queue order.

**Flow:** `orient` → `pitch_upsert` (with queue position) → optional `backlog_upsert` → `pitch_mark_shaped` → `orient` recommends `propose_gate(kind=bet)` for head eligible shaped pitch.

**Success:** Required fields present; queue ordered; no claim; no auto-bet; no arm; no auto ADR.

### Agent proposes an ADR; human decides

**As an** agent, **I want** to `propose_gate(kind=adr_create)` **so that** I never invent architecture unilaterally.

**Flow:** During planning, recognize need → `propose_gate(adr_create)` with draft → human `resolve_gate(approve|reject)` → on approve, ADR **accepted** on disk.

**Success:** No ADR file before approve; reject leaves no ADR; packs/`adr_list` consult afterward; `complete_slice` does not ADR-check.

### Agent runs one slice and closes with separate SOR commit

**As an** agent, **I want** a WorkOrder after arm **so that** I complete one slice with product evidence and MCP records SOR separately.

**Flow:** human `arm_dispatch` → `start_slice` → implement → product commit(s) (trailer on evidence commit) → `complete_slice` → agent applies bundle + SOR commit.

**Success:** Slice done; separate `circleai:` commit; revision++; next WorkOrder is `await_dispatch` or empty_backlog_*; `unpushed_commits` may warn.

### Human publishes by pushing

**As a** human, **I want** push to be the publish gate **so that** local agent commits are not shared until I review.

**Flow:** After one or more local completes → review → push product + SOR commits.

**Success:** Remote matches local plan; host hooks can reject wrong trailers / non-hygiene without bet; next `arm_dispatch` was already allowed locally with warning if unpushed.

### Empty backlog fills a gap before ship

**As an** agent, **I want** `fill_gap` when backlog is empty but done-when is unmet **so that** we do not stall or false-ship.

**Flow:** `orient` → `fill_gap` → `backlog_upsert` with explicit order → Dispatch **await_dispatch** → human `arm_dispatch`.

**Success:** No silent idle on active pitch; ship only via Approval when done-when met; envelope stretch requires consent.

### Agent fails mid-slice without false done

**As an** agent, **I want** `fail_fast` **so that** I abandon, split, or block without marking incomplete work done.

**Flow:** Discovery → `fail_fast(...)` → Dispatch **await_dispatch** (disarmed).

**Success:** No done without trailer + SOR; decision log explains recovery.

### Blocked slice unblocks when reason clears

**As an** agent, **I want** `unblock` **so that** a blocked slice returns to **open** without split.

**Flow:** `fail_fast(blocked)` with free-text reason → … → `unblock` → open → later human `arm_dispatch`.

**Success:** Explicit edge; decision-logged; no formal slice-dep graph required.

### Mid-bet discovery triggers replan

**As an** agent, **I want** `replan_bet` and human-gated ADR supersede **so that** I adjust approach without cutting the whole bet.

**Flow:** `fail_fast(replan_bet)` and/or `propose_gate(adr_supersede)` → open/claimed/blocked **superseded** → backlog rebuilt with explicit order → Dispatch **await_dispatch**.

**Success:** Completed slices unchanged; Dispatch disarmed; decision log captures rationale.

### No active bet — shaping only

**As an** agent, **I want** Dispatch **idle_no_bet** WorkOrders **so that** I do not implement product work.

**Flow:** Ship or cut → `orient` returns shaping / ADR propose / `propose_gate` only.

**Success:** MCP rejects `arm_dispatch` / `start_slice` without active pitch; host hook rejects non-hygiene product commits per policy.

### New session restores plan from git

**As an** agent on a fresh clone, **I want** `orient` **so that** I resume the RepoPlan last committed in this working tree.

**Flow:** Clone → configure MCP → `orient` with session id.

**Success:** State matches last SOR commit on HEAD; unpushed-only state from another machine is not assumed.

### Concurrent mutation conflict

**As an** agent, **I want** revision mismatch to return a reload WorkOrder **so that** I do not overwrite another writer.

**Flow:** Stale `expected_revision` → Dirty **conflict** + `dirty_reason=stale_revision` + fresh WorkOrder → retry.

**Success:** No lost updates; sequential SOR commits; distinct from `merge_conflict` → `fix_tree`.

### Approval wait does not invent build permission

**As an** agent, **I want** `wait_for_approval` **so that** I do not invent a bet while a human decides.

**Flow:** `propose_gate(bet)` → `orient` keeps wait (priority over await/gap-fill) until `resolve_gate`; `arm_dispatch` / `start_slice` rejected meanwhile.

**Success:** No `arm_dispatch` / `start_slice` until bet approve; pass/reshape leave pitch non-active.

### Ship closes bet and blocks implementation

**As an** operator, **I want** ship Approval **so that** the next work is non-implementation until a new bet.

**Flow:** `ready_to_ship` → `propose_gate(ship)` → `resolve_gate` approve → Dispatch **idle_no_bet**.

**Success:** No active pitch; WorkOrder is shaping/ADR/bet gate for next head eligible pitch — not `await_dispatch` / `start_slice`.

### Expired lease recovery

**As an** agent, **I want** `reclaim_or_abandon` **so that** an expired claim never stalls the repo.

**Flow:** TTL elapses → `orient` → reclaim or abandon → continue.

**Success:** No indefinite claimed slice; no false done; reclaim does not require re-arm.

### Cut with unfinished slices

**As an** operator, **I want** cut **so that** unfinished open/claimed/blocked slices become **cut** (or abandoned if discarded) while completed slices remain.

**Flow:** `propose_gate(cut)` → `resolve_gate` approve → Dispatch **idle_no_bet**.

**Success:** Decision log records rationale; completed outcomes retained.

### Ship with leftover open slices

**As an** operator, **I want** ship when done-when is met **so that** leftover open slices are superseded (or cut), not silently kept as authorized work.

**Flow:** Ship approve → open/blocked leftovers → **superseded** (or cut); completed stay done; Dispatch idle_no_bet.

**Success:** No post-ship `await_dispatch` on leftovers. Normative in Pitch/Slice tables.

---

## Mapping from Shape Up

| Shape Up | CircleAI |
|----------|----------|
| H3 / H2 / H1 | Pitch intent / shaped / active + **ordered pitch queue** |
| Pitch | Pitch machine |
| Appetite | **Removed** — ship or cut |
| Betting table | Approval machine (`propose_gate` / `resolve_gate`) — **consent**; bet = approve\|pass\|reshape |
| Cycle (6+2) | Bet-driven flow |
| Scope + hill | **Slice** machine (atomic, no hill) + **Dispatch** arming |
| Conveyor | Ordered pitch queue + one active pitch + ordered slice backlog + human `arm_dispatch` |
| Post-cycle hygiene | **idle_no_bet** — hygiene, shaping, betting gate |
| Decision log | Decision log (process events only) |
| PR / trailer closeout | `CircleAI-Slice:` product trailer + separate SOR commit; human **push** |
| Postgres planning DB | **RepoPlan** in plaintext `.circleai/` on git (Postgres predecessor migration deferred to impl) |
| — | **ADR** propose-to-human (planning consult) |
| — | **Fail-fast / replan** + **superseded** |
| — | **WorkOrder** = projection of machines |
| — | **HITL** consent / arm_dispatch / publish |
| — | **Host** enforcement + actor/session injection |
| — | **Dirty** + `dirty_reason` + monotonic **revision** |

---

## Open implementation notes

Deferred to MCP and format implementation; see also [Implementation contract](#implementation-contract):

- Exact JSON/markdown serialization schemas for `plan.json`, pitch/ADR/slice templates, and approval files
- Packaging name and install path for the companion git hook / CI check
- Exact CLI UX polish for `resolve_gate` and human `arm_dispatch` (thin wrappers over the same MCP actions with `actor=human`)
- Optional later: sealed vault for secrets (not v1 planning SOR)
- Optional later: policy allowlists for auto-resolving ADR gates
- Optional later: capacity dial if session-sizing needs a numeric scale again
- Optional later: harder publish gate (block next arm until push) — not v1 policy B
- Optional later: `applies_to` scoping richness for ADRs beyond default-all
- Shape Up Postgres → CircleAI `.circleai/` data migration

---

## Glossary

| Term | Meaning |
|------|---------|
| **RepoPlan** | Versioned aggregate of SDLC state; SOR under plaintext `.circleai/` |
| **Revision** | Monotonic integer optimistic-concurrency token; advanced only on SOR transition commits |
| **State machine** | Normative states + role-gated transitions; source of truth for the control plane |
| **Actor** | `human` \| `agent` \| `mcp` \| `host` — who may fire a transition |
| **Host-injected actor** | `actor` field from host/CLI; v1 trust-the-host for local stdio |
| **session_id / holder** | Host-provided stable session id for SessionClaim |
| **WorkOrder** | Projection of legal next work: action, args, rationale, revision, dirty, dirty_reason, optional pack/warnings |
| **orient** | Pure read; loads plan and returns one WorkOrder |
| **HITL** | Human tiers: consent (Approval), dispatch (`arm_dispatch`), publish (push) |
| **Consent** | Human Approval resolution of the plan envelope |
| **Dispatch control** | Pacing substate: idle_no_bet / await_dispatch / dispatch_armed / session_active / empty_backlog_* |
| **arm_dispatch** | Human-only transition that one-shot arms a `slice_id` for `start_slice` |
| **Publish** | Human push of local product + SOR commits |
| **Pitch queue** | Ordered list of pitches; head eligible shaped pitch is default bet target |
| **pitch_reorder** | Explicit reorder of the pitch queue |
| **Intent / Shaped / Active** | Pitch machine states |
| **Bet** | Derived permission record; ends in ship or cut |
| **Bet resolutions** | `approve` \| `pass` \| `reshape` only |
| **Slice** | Session-sized work unit; done ⇒ product trailer + separate SOR commit |
| **Slice backlog** | Ordered open slices; planned and/or gap-filled |
| **fill_gap** | Empty-backlog outcome: propose in-envelope slices before ship |
| **SessionClaim** | Lease binding session `holder` to a claimed slice; default TTL 4h |
| **Approval** | Gate in `.circleai/approvals/`; kinds bet/ship/cut/ADR create|deprecate|supersede |
| **Blocking Approval** | Pending `bet` / `ship` / `cut` — blocks arm/start |
| **pass / reshape** | Resolutions of a bet Approval — not separate kinds |
| **Ship / Cut** | Bet end states via Approval |
| **Superseded** | Immutable slice history after split/replan/ship leftover invalidation |
| **blocked_reason** | Free-text why a slice is blocked (v1; no slice-dep graph) |
| **unblock** | Slice blocked → open when reason cleared |
| **Decision log** | Append-only process event trail |
| **ADR** | Architecture Decision Record; human-gated create/status; planning consult only |
| **adr_create** | Approval kind: propose ADR draft; approve writes accepted ADR |
| **idle_no_bet** | After ship/cut; hygiene, shaping, ADR propose, gates only |
| **Fail fast** | Recovery transitions without false done |
| **reshape_active** | `fail_fast` subtype → MUST propose_gate toward cut or return-to-shaping |
| **CircleAI-Slice trailer** | Product-commit evidence for `complete_slice` |
| **SOR transition commit** | Separate agent-committed `.circleai/` git commit for lifecycle transitions (MCP returns bundle + `commit_reminder`; does not commit on agent-apply happy path) |
| **Dirty class** | `clean` \| `draft_local` \| `transition_pending` \| `conflict` |
| **dirty_reason** | `stale_revision` \| `merge_conflict` \| `transition_failed` \| `apply_failed` |
| **Host enforcement** | Required git hook / CI pairing + actor/session injection |
| **unpushed_commits** | Advisory warning; does not block next arm in v1 |
| **Escape hatch** | Human-only disaster recovery edit + repair of `.circleai/` |
| **Policy A** | Separate product evidence commit and SOR commit |
| **Policy B** | Unpushed does not hard-block next dispatch arm |
| **Structured rejection** | `{ ok: false, code, message, … }` on illegal actor/guard/SOR failure |
