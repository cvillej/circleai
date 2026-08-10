# CircleAI SDLC

CircleAI is a bet-driven software development lifecycle for coding agents. It keeps Shape Up’s discipline—shape before commit, fixed focus, variable scope, circuit breaker—while dropping human-team ceremony that fights an agent control plane.

The end state of this process is a **per-repo MCP server** agents use as a **work dispatcher** over a **RepoPlan**: ask what is allowed, receive a **WorkOrder**, implement or wait on a human gate, then close with evidence. This document is the contract that MCP will enforce.

Related reading: [SHAPEUP_SDLC.md](./SHAPEUP_SDLC.md) (prior Shape Up adaptation in this repo). CircleAI is a successor process, not a thin rename. The Shape Up Postgres substrate in this repo is a predecessor implementation, not the CircleAI source of record.

---

## Design principles

1. **Shape before commit** — do not build until the pitch is shaped and bet.
2. **Bet-driven, not calendar-driven** — focus is the active bet, not a 6-week cycle.
3. **One session, one game** — implementation work is atomic: done means committed with verified evidence.
4. **Capacity is a dial, not velocity** — a single global session capacity grows as models improve; there is no story-point velocity.
5. **Decision log is memory** — durable why-records for process events outlive any chat session.
6. **Agents execute only on bets** — intent and shaped pitches are not build permission.
7. **Repo is SOR** — durable state is what is committed in git under human-readable `.circleai/`; chat is ephemeral; MCP is the mediated writer.
8. **Fail fast, replan cheap** — discovery MUST be able to invalidate work without burning the bet by default.
9. **WorkOrder over chatter** — MCP returns one decision-ready WorkOrder (action, args, pack, revision), not drip-fed fields across many getters.
10. **ADRs constrain shaping** — accepted ADRs are inputs to pitch and game planning.
11. **Durability at transitions** — SOR git commits attach to lifecycle transitions, not every draft field edit.
12. **Host pairs with MCP** — MCP alone cannot stop file edits; git hook / CI enforcement is a required companion.

---

## Explicitly out

| Left behind | Why |
|-------------|-----|
| Horizons H1 / H2 / H3 | Replaced by lifecycle names that state meaning |
| Appetite / spend budgets | Bet is yes/no; end by ship or cut |
| Velocity / story points | Replaced by global capacity dial + fit check |
| Hill chart (uphill / downhill) | No partial progress states on work units |
| PR as the process center | Agent **session** completes a **game**; git may still commit, but the SDLC does not orbit PR review |
| Timeboxed cycles as the core rhythm | Optional human overlay later; not required |
| Cool-down as a named phase | Replaced by **no active bet** — hygiene, shaping, and betting gate only |
| External DB as CircleAI SOR | RepoPlan lives in the host git repo under `.circleai/` |
| Encrypted object store as v1 SOR default | Planning artifacts are plaintext and reviewable in git |
| CRUD-shaped MCP (many getters/setters) | WorkOrder dispatcher; ≤3 tool calls around implementation |
| Shelved pitch state | Pass keeps the pitch **shaped** with a decision-log entry |
| Parallel multi-agent claims | v1 is repo-wide serial: at most one claimed game |

---

## Lifecycle

```text
intent → shaped → active → games… → shipped | cut
```

| Pitch state | Meaning | Agents may |
|-------------|---------|------------|
| **intent** | Direction or problem smell; not shaped | Help shape. Must not implement. |
| **shaped** | Pitch ready to decide on: problem, approach, rabbit holes, no-gos, done-when | Must not implement. Waiting on bet gate. |
| **active** | Explicit bet resolved; build permission on | Run **games** until ship or cut. |
| **shipped** | Done-when met (or accepted shipped outcome) | Bet closed. |
| **cut** | Stop spending; keep completed games’ outcomes, drop the rest | Bet closed. Record why. |

**Commitment line:** a pitch is committed only when it becomes **active** via a resolved bet gate. There is no separate “horizon” bucket. A **Bet** record is derived metadata (who approved, when, ship/cut outcome)—not a second parallel lifecycle.

After **ship** or **cut**, there is **no active bet**. Allowed work is hygiene, shaping (intent → shaped), ADR drafts, and approval-gate work — not implementation. See [Business rules](#business-rules).

### Pitch fields (shaped)

A shaped pitch should make betting possible without inventing the project mid-flight:

- **Problem** — who hurts and why it matters now
- **Approach** — the shaped solution at the right altitude (not a task list)
- **Rabbit holes** — risks and unknowns
- **No-gos** — explicit out-of-scope boundaries
- **Done-when** — what “shipped” means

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
  activePitch --> startGame[start_game]
  startGame --> session[agent_session]
  session -->|trailer_commit| complete[complete_game]
  session -->|cannot_finish| failFast[fail_fast]
  failFast -->|abandon_recut_blocked| startGame
  failFast -->|replan_bet| replanBet[replan_bet]
  replanBet --> startGame
  failFast -->|reshape_or_cut| gateAgain[propose_gate]
  complete --> more{done_when_met}
  more -->|no| startGame
  more -->|ship_or_cut| gateAgain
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

### Approvals / gates

- Human-sensitive decisions use a **PendingApproval** queue under `.circleai/approvals/`.
- Gate kinds: `bet` | `pass` | `reshape` | `ship` | `cut` | `capacity` | `adr_accept` | `adr_deprecate` | `adr_supersede`.
- `propose_gate` writes a pending approval, decision-logs the proposal, and returns a WorkOrder (`wait_for_approval` or non-implementation work).
- `resolve_gate` is the human (or policy-allowed) resolution path — approve, reject, or amend rationale.
- **Bet** defaults to human resolve. Other kinds MAY be auto-resolved only under explicit operator policy.
- Until a blocking approval resolves, `orient` MUST NOT recommend implementation WorkOrders.
- Ship and cut use the same propose/resolve pattern as bet.

### Betting gate

- Only a **shaped** pitch MAY be bet (not intent).
- Betting choices are only **bet**, **pass**, or **reshape**.
- At most **one active** pitch/bet in the repo plan.
- A new bet MUST NOT be placed while another pitch is **active**.
- If pitch dependencies exist, a pitch MUST NOT be bet until dependencies are satisfied (shipped).
- **Pass** MUST NOT create games; pitch stays **shaped**; decision log records “not now.”
- **Reshape** MUST return the pitch to **intent** (or non-bettable shaping work).
- Closing an active pitch MUST be **ship** or **cut** via gate — no silent abandon that leaves an active bet.

### Games and sessions

- Games MUST belong to the active pitch; agents MUST NOT start or complete games without an active bet.
- At most **one claimed game** at a time (repo-wide serial; parallel agents are out of v1).
- `start_game` atomically shapes the next game (if needed) and claims it with a SessionClaim lease.
- A game MUST NOT start unless `w ≤ C`.
- **done ⇒ committed**: a game MUST NOT be marked done without a verified product commit carrying `CircleAI-Game: <game_id>` after claim time.
- Partial or unfinished session work MUST NOT be marked done; recovery uses [Fail-fast and replan](#fail-fast-and-replan), not silent done.
- Completed and **superseded** games are **immutable** history.
- Games MUST respect pitch **no-gos**; work that violates no-gos MUST NOT be completed as success.
- The next game is shaped **just-in-time**; full upfront decomposition is not required.
- Every **SessionClaim** MUST carry a lease (`holder`, `expires_at`); expired or abandoned claims MUST be recoverable without marking the game done.
- Path hints on a game are **advisory** in the planning pack; they are not hard path locks in v1.

### Capacity

- `C` is a **single global** dial for the repo. Default `C = 1`.
- Raising or lowering `C` MUST NOT rewrite completed games. Meaningful capacity changes go through `propose_gate(kind=capacity)` unless policy allows direct `capacity_set`.
- Recommended weights: `0.25 | 0.5 | 1` (quarter / half / full session at current `C`). Other `w` values REQUIRE a rationale string.
- Finer cuts use `w < C`, not a second dial.
- When `w` was wrong at shape time, agents MUST use `recut_game` or `blocked` — not pretend the game fits `C`.

### Decision log

- Bet, pass, and reshape MUST be decision-logged (proposal and resolution).
- Ship and cut MUST be decision-logged.
- Intentional capacity changes MUST be decision-logged.
- Fail-fast and replan actions (`abandon_claim`, `recut_game`, `replan_bet`, `reshape_active`) MUST be decision-logged.
- The decision log is **append-only**.
- The decision log records **process events**; it MUST NOT substitute for [ADRs](#adrs-in-planning).

### ADRs in planning

- Shaping a pitch or next game MUST consult **accepted ADRs** in scope via the WorkOrder planning pack.
- Work that violates an accepted ADR MUST NOT proceed without supersede/deprecation via gate, or an explicit logged exception.
- Agents MAY draft ADRs (`proposed`) via `adr_write`.
- **accept**, **deprecate**, and **supersede** MUST go through `propose_gate` / `resolve_gate` unless a narrow operator policy allowlists auto-resolve.
- ADR status changes MUST be decision-logged when they affect an active bet.

### RepoPlan and sync

- The **RepoPlan** source of record is the host git repo under plaintext `.circleai/`.
- **Durable transitions** MUST commit SOR changes to git as part of the mutating tool: `start_game`, `complete_game`, state-changing `fail_fast`, `resolve_gate`, and ADR status changes that affect an active bet.
- **Soft drafts** (pitch drafting, rabbit-hole notes, proposed ADR text) MAY remain `draft_local` without blocking `orient` or further drafting.
- Dirty classes: `clean` | `draft_local` | `transition_pending` | `conflict`. Only `transition_pending` and `conflict` block further **transitions**; reads and drafting still work.
- Agents MUST NOT hand-edit `.circleai/` except via a documented escape hatch; normal mutations go through MCP.
- Mutations MUST use **expected_revision** optimistic concurrency; mismatch MUST return a conflict reload pack (fresh revision + WorkOrder), not a bare error.
- `orient` on a fresh clone or new session MUST restore the full plan from git HEAD.

### WorkOrder priority (`orient`)

`orient` returns exactly one WorkOrder. Priority:

1. **`transition_pending` or `conflict`** → recovery WorkOrder (`retry_transition`, `fix_tree`, or `orient_reload`)
2. **Expired claim** → `reclaim_or_abandon` with both actions prefilled
3. **Open claimed game** on the active pitch → run or `complete_game` that game
4. **Active pitch, no claimed game** → `start_game` (fit to `C`; pack embedded)
5. **Pending approval blocking progress** → `wait_for_approval` (or non-implementation work that does not bypass the gate)
6. **No active bet, shaped pitch ready** → `propose_gate` (bet / pass / reshape — never auto-bet)
7. **Otherwise** → shaping (`pitch_upsert` / `pitch_mark_shaped`), ADR draft, hygiene, or idle with an explicit reason

Bet placement is a gate, never a side effect of shaping.

### Ship and cut

- **Ship** only when done-when is met (or an explicitly accepted shipped outcome is recorded), via `propose_gate` / `resolve_gate`.
- **Cut** keeps outcomes from completed games, marks unfinished remainder appropriately, and drops the rest; rationale MUST be recorded in the decision log.

### Fail-fast and replan

- Agents MUST NOT leave a game **claimed** indefinitely; unresolved claims MUST use `abandon_claim`, `recut_game`, `blocked`, `replan_bet`, `reshape_active`, or **cut** (via gate).
- `replan_bet` MUST keep the pitch **active**, MAY patch allowed pitch fields, MUST move open/claimed games to **`superseded`**, and MUST NOT rewrite completed games.
- `reshape_active` MUST decision-log rationale, MUST go through `propose_gate` when returning to shaping or cutting, and MUST NOT silently abandon an active bet.
- **Cut** remains available when discovery shows the bet should stop; replan paths exist so cut is not the only escape hatch.

### Host enforcement

MCP rejection of `start_game` / `complete_game` is necessary but not sufficient. Hosts MUST pair MCP with:

- A **git hook and/or CI check** that:
  - When an active pitch and claimed game exist: product commits (non-`.circleai/`-only) SHOULD carry `CircleAI-Game: <claimed_game_id>`, or be rejected per policy.
  - When **no** active bet: product commits that are not on an allowlisted hygiene path (docs-only / chore policy, configurable) SHOULD be rejected.
- Pure `.circleai/` control commits from MCP transitions are always allowed.
- Agent rules SHOULD treat MCP `orient` as mandatory before product work.

---

## Bet

A **bet** is permission to build a shaped pitch through games, with an obligation to **ship** or **cut**. It is not an estimate or appetite budget — it is the ignition switch on the control plane. In SOR terms, resolving a bet gate moves the Pitch to **active** and creates a derived Bet record.

| Before bet | After bet |
|------------|-----------|
| Pitch is a candidate (**shaped**) | Pitch is **active** (authorized work) |
| Agents must not implement | Agents run games |
| Failure mode is “bad pitch” | End states are ship or cut |

### Betting-gate choices

| Choice | Meaning | Impact |
|--------|---------|--------|
| **Bet** | Commit to build | Games allowed; this bet takes focus |
| **Pass** | Not now | Stays **shaped**; no games; can bet later |
| **Reshape** | Not bettable yet | Back to **intent** / shaping; no games |

### Who places bets

Default: a human resolves `propose_gate(kind=bet)` via `resolve_gate`. Agents may propose and draft rationale. See [Approvals / gates](#approvals--gates) and [Build permission](#build-permission).

### How a bet ends

| End | Meaning |
|-----|---------|
| **Ship** | Done-when is met (or an accepted shipped slice is declared done) |
| **Cut** | Stop; retain what completed games already committed; drop the remainder; log why |

There is no appetite clock. After each game, the system remains on the same active pitch until ship or cut — unless [replan](#fail-fast-and-replan) changes scope while the bet stays active.

---

## Game

A **game** is the atomic unit of implementation work: one agent session, no hill phases, **done means committed** with trailer evidence.

```text
Active pitch
  └── Games (just-in-time, fit to C)
        └── start_game → session → product commit(s) + CircleAI-Game trailer → complete_game
```

### Just-in-time shaping

1. Resolve bet gate → pitch **active**
2. `orient` returns WorkOrder `start_game` with planning pack (pitch, ADRs, capacity rubric, recent decisions)
3. `start_game` shapes **only the next game** to fit `C` (if none open) and claims it
4. Session implements, commits with `CircleAI-Game: <game_id>`, calls `complete_game`
5. MCP verifies trailer evidence, marks done, commits SOR transition, returns next WorkOrder
6. Repeat until ship or cut gate

When capacity rises, future games can be larger. Unfinished work MUST be re-cut via `recut_game` or `replan_bet`. See [Games and sessions](#games-and-sessions).

### Session failure

If a session cannot finish the claimed game, use [Fail-fast and replan](#fail-fast-and-replan) — do not mark done. Invariant: **done ⇒ committed complete work with trailer evidence.**

---

## Fail-fast and replan

Discovery during a session is normal. CircleAI treats replanning as a first-class control plane, not an exceptional failure mode.

| Action | When | Effect |
|--------|------|--------|
| `abandon_claim` | Session cannot or will not finish | Release claim; game returns to `open` (or `abandoned` if discarded without superseding definition); no done |
| `recut_game` | `w` wrong or scope wrong | Prior open/claimed game → **`superseded`**; create a smaller or different open game; log why |
| `blocked` | External dependency or unknown | Game marked blocked; decision-log why; no done |
| `replan_bet` | Mid-bet discovery changes approach or done-when | Pitch stays **active**; patch allowed fields; open/claimed → **`superseded`**; completed stay immutable |
| `patch_pitch` | Clarifications while shaped or active | Update allowed fields per pitch state rules |
| `reshape_active` | Pitch no longer bettable as-is | `propose_gate` toward reshape (→ intent) or **cut**; MUST decision-log; no silent abandon |
| ADR supersede | Architecture changed | Draft new ADR; `propose_gate(kind=adr_supersede)`; packs prefer current accepted set |

```mermaid
stateDiagram-v2
  [*] --> open: start_game_shapes
  open --> claimed: start_game_claims
  claimed --> done: complete_game
  claimed --> open: abandon_claim
  claimed --> superseded: recut_game
  open --> superseded: recut_game
  claimed --> blocked: blocked
  open --> superseded: replan_bet
  claimed --> superseded: replan_bet
  open --> cut: cut_bet
  claimed --> cut: cut_bet
  blocked --> open: recut_game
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

Completed games remain immutable. Open and claimed games become **`superseded`** under `replan_bet` or `recut_game` — never silently deleted.

---

## Global capacity dial

Models improve; maximum useful chunk size grows with no known upper bound. CircleAI models capacity as an **open scale**, not a closed enum.

```text
session_capacity C ∈ positive number   # single global dial; default 1; no maximum
game.weight      w ∈ positive number   # set when the game is shaped
start allowed  ⟺  w ≤ C
```

### Rubric

- `w` is the fraction of **one focused session** at current `C`.
- A game MUST be completable as one closeout (trailer evidence); prefer one logical product commit set, not an open-ended branch.
- Recommended discrete weights: **`0.25`**, **`0.5`**, **`1`**. Other values REQUIRE a rationale on `start_game`.
- Planning packs MUST include this one-line rubric so agents share meaning.

Capacity is not velocity, not a promise that every game has weight exactly `C`, and not a bet-level budget. When judgment was wrong, use `recut_game` or `blocked` — do not force completion. See [Capacity](#capacity).

---

## Decision log

Append-only record of **process and control-plane events** that future agents and humans must not rediscover from chat: gate proposals and resolutions (bet / pass / reshape / ship / cut / capacity / ADR status), fail-fast and replan actions, meaningful in-game tradeoffs, no-go clarifications, and capacity changes.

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

- WorkOrder planning packs MUST include accepted ADRs relevant to the active pitch or next game.
- `start_game` MUST NOT ignore accepted ADRs in scope.
- Violating an accepted ADR requires gate-resolved supersede/deprecation plus decision log — not silent override.
- ADRs are stored as plaintext markdown in `.circleai/adrs/`, not only in chat.

---

## Entity model (for MCP)

```text
RepoPlan (revision / git commit SHA)
  Pitch (intent | shaped | active | shipped | cut)
    └── Bet (derived: permission + ship/cut metadata)   # at most one active pitch
          └── Game (open | claimed | done | cut | blocked | abandoned | superseded)
                └── SessionClaim (lease: holder, expires_at)
  Approval (pending | approved | rejected)              # gate queue
  ADR (proposed | accepted | deprecated | superseded)
  DecisionLog (append-only process events)
  Capacity (single global C; default 1)
```

| Entity | Role |
|--------|------|
| **RepoPlan** | Versioned aggregate of all SDLC state; `revision` + git commit SHA are the durability barrier for transitions |
| **Pitch** | Lifecycle SOR (`intent` → `shaped` → `active` → `shipped` \| `cut`) |
| **Bet** | Derived build-permission record on an active/shipped/cut pitch; at most one active |
| **Game** | Session-sized atomic work unit under an active pitch |
| **SessionClaim** | Lease binding one runtime session (`holder`) to one claimed game |
| **Approval** | Pending or resolved gate (`bet`, `pass`, `reshape`, `ship`, `cut`, `capacity`, ADR status) |
| **ADR** | Statused architecture decision used when planning |
| **DecisionLog** | Append-only process events — not ADRs |
| **Capacity** | Global session dial `C` |
| **WorkOrder** | MCP response: next action, args, optional pack, revision, dirty class |

Pitch dependencies may order *what can be bet*. They do not replace the bet gate.

### WorkOrder shape

Every primary MCP response includes:

| Field | Meaning |
|-------|---------|
| `revision` | Current RepoPlan revision |
| `dirty` | `clean` \| `draft_local` \| `transition_pending` \| `conflict` |
| `action` | Enum of next step (`start_game`, `complete_game`, `propose_gate`, `wait_for_approval`, `pitch_upsert`, `reclaim_or_abandon`, `retry_transition`, `idle`, …) |
| `args` | Prefilled arguments for that action |
| `rationale` | Plain-language why |
| `pack` | Optional planning pack (pitch fields, deps, accepted ADRs, capacity rubric, recent decisions, open games, no-gos, done-when, advisory path hints) |
| `recovery` | Optional fix steps when dirty is `transition_pending` or `conflict` |

---

## Git-native RepoPlan (source of record)

The host **git repo is the source of record** for CircleAI. Each per-repo MCP server loads and stores RepoPlan state from that repo so work is durable, shareable, reviewable, and never lost when a chat session ends.

### Layout

State lives under `.circleai/` in the target repo:

```text
.circleai/
  manifest.json           # revision, indexes, content hashes
  plan.json               # machine state: pitches, bets/games, capacity, claims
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
| Commit-on-transition | Durable mutators persist SOR as part of success (`start_game`, `complete_game`, state-changing `fail_fast`, `resolve_gate`, ADR status affecting active bet) |
| Soft drafts | Drafting MAY leave `draft_local` without blocking `orient` or further drafts |
| Orient on start | `orient` loads from working tree / HEAD and returns a WorkOrder |
| Dirty classes | `transition_pending` / `conflict` block further transitions; `draft_local` does not |
| Concurrency | Mutations MUST send `expected_revision`; mismatch → conflict reload pack (revision + WorkOrder) |
| Failure | Failed transition commit MUST leave recoverable `transition_pending` with `recovery` steps; MUST NOT report transition success if SOR is not durable |

### Product commits vs SOR commits

- **Game completion** requires verified **product** commit evidence (`CircleAI-Game: <game_id>` trailer) as part of `complete_game`.
- **SOR transition commit** records plan state (game done, decision log, approvals, etc.).
- Allowed: product commit(s) first, then SOR commit in the same MCP flow; or adjacent commits. MCP MUST verify product evidence before marking a game done.
- Suggested SOR commit message: `circleai: <action> [<revision>]`.

### Product commit trailer

```text
CircleAI-Game: <game_id>
```

At least one commit after claim time MUST include this trailer for `complete_game` to succeed.

---

## MCP interaction contract

Agents interact with a **small WorkOrder surface**. Prefer rich returns over many getters. Mutating tools accept `expected_revision` and a stable **session id** (`holder`). Every response echoes `revision`.

### Primary tools

| Tool | Purpose |
|------|---------|
| `orient` | Load plan; return one WorkOrder (replaces sync_pull + status + whats_next; embeds pack when needed) |
| `start_game` | Atomic shape-next (if needed) + claim; returns game id, lease, suggested trailer, revision, next WorkOrder |
| `complete_game` | Verify trailer evidence; mark done; SOR transition; return next WorkOrder |
| `fail_fast` | `abandon_claim` \| `recut_game` \| `blocked` \| `replan_bet` \| `reshape_active` → next WorkOrder |
| `propose_gate` | Create PendingApproval (`bet` \| `pass` \| `reshape` \| `ship` \| `cut` \| `capacity` \| ADR status kinds) |
| `resolve_gate` | Human/policy resolution of a pending approval |

### Secondary tools (when WorkOrder asks)

| Tool | Purpose |
|------|---------|
| `pitch_upsert` | Create/update intent or shaped fields (state machine enforced) |
| `pitch_mark_shaped` | intent → shaped only when required fields present |
| `patch_pitch` | Allowed-field patches per shaped vs active rules |
| `adr_write` | Create/update ADR drafts (`proposed`); status transitions via gate |
| `capacity_set` | Set global `C` when policy allows; otherwise use `propose_gate(kind=capacity)` |

Happy path does **not** require standalone `sync_pull`, `plan_status`, `whats_next`, `planning_pack`, or `sync_push`. Those concerns are folded into `orient` and transition mutators.

### Canonical agent loop

```text
orient → start_game → implement → git commit (+ CircleAI-Game trailer) → complete_game → …
```

Gate path:

```text
orient → propose_gate → (human resolve_gate) → orient → …
```

Failure path:

```text
fail_fast(abandon|recut|blocked|replan|reshape) → WorkOrder in response
```

Target: **≤3 tool calls** around implementation (`orient`, `start_game`, `complete_game`).

### Commit handshake (`complete_game`)

1. `start_game` returns `game_id`, lease, suggested trailer `CircleAI-Game: <game_id>`, and this game’s done-when slice.
2. Agent may make multiple commits; **at least one** commit after claim includes the trailer.
3. `complete_game({ game_id, head_sha?, expected_revision, session_id })` verifies:
   - claim held by `session_id` or reclaimable (expired lease rules)
   - commit reachable from HEAD (or provided SHA) with matching trailer
   - commit is after claim time
4. Game marked `done`; verified SHA stored; decision log appended if needed; SOR transition committed.
5. Next WorkOrder returned (often another `start_game` or `propose_gate` for ship).

Path hints are advisory only in v1. A game MUST NOT be marked done if trailer verification fails. Amend is not required; squash/rebase after done is a human concern.

### Claim lease

- Every `start_game` claim creates a **SessionClaim** with `holder` = client **session id** (stable for the chat/runtime; hosts SHOULD pass a stable key) and `expires_at`.
- Default lease TTL: **4 hours** (overridable in config).
- Only the lease holder MAY `complete_game` or `fail_fast` on that game unless the lease expired.
- Expired leases: `orient` returns WorkOrder `reclaim_or_abandon` with both actions prefilled — never a silent stall.
- Expired leases MUST be recoverable via `abandon_claim` without marking done.

### Concurrency

- All transitions send `expected_revision`.
- On mismatch, MCP returns `{ dirty: conflict, revision, work_order, recovery }` equivalent to a fresh `orient` — agents retry from that pack rather than guessing.

---

## User stories

### Operator confirms a bet

**As an** operator, **I want** to resolve a bet approval on a shaped pitch **so that** agents may implement without self-authorizing work.

**Flow:** Agent `propose_gate(kind=bet)` → PendingApproval → operator `resolve_gate(approve)` → pitch **active** → `orient` returns `start_game`.

**Success:** Active pitch exists; agent cannot resolve bet without policy; decision log has proposal + resolution.

### Agent shapes an intent into a pitch

**As an** agent, **I want** `pitch_upsert` and `pitch_mark_shaped` **so that** I can move work from intent to shaped without inventing side channels.

**Flow:** `orient` → `pitch_upsert` → fill required fields → `pitch_mark_shaped` → `orient` recommends `propose_gate`.

**Success:** Pitch is shaped with problem, approach, rabbit holes, no-gos, done-when; no games created; no auto-bet.

### Agent shapes and runs one game

**As an** agent, **I want** a WorkOrder from `orient` **so that** I start and complete one game in one session with few tool calls.

**Flow:** `orient` → `start_game` → implement → commit with `CircleAI-Game: <id>` → `complete_game`.

**Success:** Game marked done with verified trailer; revision advanced; `.circleai/` updated via transition commit; response includes next WorkOrder.

### Agent fails mid-game without false done

**As an** agent, **I want** `fail_fast` **so that** I can abandon or re-cut without marking incomplete work done.

**Flow:** Mid-session discovery → `fail_fast(recut_game | abandon_claim | blocked)` → next WorkOrder in response.

**Success:** No done without trailer evidence; prior game `superseded` or claim released; decision log explains recovery; pitch still active unless cut chosen.

### Mid-bet discovery triggers replan

**As an** agent, **I want** `replan_bet` and ADR supersede gates **so that** I adjust approach without cutting the whole bet.

**Flow:** Discovery → `fail_fast(replan_bet)` and/or `adr_write` + `propose_gate(adr_supersede)` → open games **superseded** → `orient` / response WorkOrder → `start_game`.

**Success:** Completed games unchanged; open work superseded; accepted ADRs reflect gate-resolved architecture; decision log captures rationale.

### No active bet — shaping only

**As an** agent, **I want** a clear WorkOrder when no bet is active **so that** I do not implement product work.

**Flow:** Ship or cut closed prior bet → `orient` returns shaping, ADR draft, or `propose_gate` only.

**Success:** MCP rejects `start_game` / `complete_game` without active pitch; host hook rejects non-hygiene product commits per policy.

### New session restores plan from git

**As an** agent on a fresh clone, **I want** `orient` **so that** I resume the same RepoPlan the prior session left in git.

**Flow:** Clone repo → configure MCP → `orient` with session id.

**Success:** Active pitch, games, ADRs, approvals, and revision match last committed SOR state; WorkOrder is actionable.

### Concurrent mutation conflict

**As an** agent, **I want** revision mismatch to return a reload WorkOrder **so that** I do not overwrite another writer’s SOR state.

**Flow:** Mutate with stale `expected_revision` → MCP returns `dirty: conflict` + fresh WorkOrder → retry.

**Success:** No lost updates; git history shows sequential SOR transition commits.

### Approval wait does not invent build permission

**As an** agent, **I want** `wait_for_approval` **so that** I do not invent a bet while a human decides.

**Flow:** `propose_gate(bet)` → `orient` keeps returning wait (or non-implementation work) until `resolve_gate`.

**Success:** No `start_game` until approve; reject/pass/reshape paths leave pitch non-active.

### Ship closes bet and blocks implementation

**As an** operator, **I want** ship to close the bet **so that** the next work is non-implementation until a new bet.

**Flow:** Done-when met → `propose_gate(ship)` → `resolve_gate` → decision log → `orient`.

**Success:** No active pitch; next WorkOrder is shaping, ADR, or betting gate — not `start_game`.

### Expired lease recovery

**As an** agent, **I want** `orient` to surface `reclaim_or_abandon` **so that** an expired claim never stalls the repo.

**Flow:** Lease TTL elapses → `orient` → reclaim or abandon → continue.

**Success:** No indefinite claimed game; no false done.

---

## Mapping from Shape Up

| Shape Up | CircleAI |
|----------|----------|
| H3 / H2 / H1 | intent / shaped / active |
| Pitch | Pitch (lifecycle SOR) |
| Appetite | **Removed** — ship or cut |
| Betting table | Approvals queue (`propose_gate` / `resolve_gate`) |
| Cycle (6+2) | Bet-driven flow |
| Scope + hill | **Game** (atomic, no hill) |
| Conveyor | One active pitch |
| Post-cycle hygiene | **No active bet** — hygiene, shaping, betting gate (no implementation) |
| Decision log | Decision log (process events only) |
| PR / trailer closeout | `CircleAI-Game:` trailer + `complete_game` |
| Postgres planning DB | **RepoPlan** in plaintext `.circleai/` on git |
| — | **ADR** (constrains planning; accept via gate) |
| — | **Fail-fast / replan** (first-class; superseded games) |
| — | **WorkOrder** dispatcher MCP |
| — | **Host enforcement** (hook/CI pairing) |

---

## Open implementation notes

Deferred to MCP and format implementation; the process contract above is not blocked on these details:

- Exact JSON/markdown serialization schemas for `plan.json`, pitch/ADR templates, and approval files
- Packaging name and install path for the companion git hook / CI check
- Exact CLI UX polish for `resolve_gate` (thin wrapper over the same MCP action)
- Optional later: sealed vault for secrets (not v1 planning SOR)
- Optional later: policy allowlists for auto-resolving non-bet gates

Normative in this contract (not deferred): plaintext SOR layout, WorkOrder spine, PendingApproval for bet/ship/cut/ADR status, `CircleAI-Game:` trailer handshake, default lease TTL (4h), capacity default/rubric, dirty taxonomy, Pitch lifecycle with derived Bet, game `superseded` state.

---

## Glossary

| Term | Meaning |
|------|---------|
| **RepoPlan** | Versioned aggregate of SDLC state; SOR under plaintext `.circleai/` in the host repo |
| **Revision** | Optimistic-concurrency token for RepoPlan mutations; tied to manifest and transition commits |
| **WorkOrder** | Single MCP recommendation: action, args, rationale, revision, dirty class, optional pack |
| **orient** | Primary read/dispatch tool; loads plan and returns one WorkOrder |
| **Intent** | Unshaped direction; not buildable |
| **Shaped** | Pitch ready for bet / pass / reshape |
| **Active** | Pitch with build permission (bet resolved) |
| **Bet** | Derived permission record; ends in ship or cut |
| **Game** | One session-sized atomic unit of work; done ⇒ trailer-verified commit |
| **Session** | Runtime that claims and completes one game via stable session id |
| **SessionClaim** | Lease binding a session (`holder`) to a claimed game; default TTL 4h |
| **Approval** | Pending or resolved gate in `.circleai/approvals/` |
| **Capacity (`C`)** | Global maximum game weight; default 1; open-ended dial |
| **Weight (`w`)** | Size of a game; must satisfy `w ≤ C` to start; recommended 0.25 / 0.5 / 1 |
| **Ship** | Bet success against done-when |
| **Cut** | Bet stop; keep completed games’ outcomes |
| **Superseded** | Immutable game history after recut/replan invalidation |
| **Decision log** | Append-only process and control-plane event trail |
| **ADR** | Architecture Decision Record with status lifecycle; constrains planning |
| **Betting gate** | Explicit bet / pass / reshape via approvals queue |
| **No active bet** | After ship or cut; hygiene, shaping, ADR, and gates only — no implementation |
| **Fail fast** | First-class recovery via `fail_fast` without marking incomplete work done |
| **Replan** | Mid-bet scope adjustment via `replan_bet`, `recut_game`, or pitch patch |
| **CircleAI-Game trailer** | Product-commit evidence for `complete_game` |
| **Dirty class** | `clean` \| `draft_local` \| `transition_pending` \| `conflict` |
| **Transition durability** | SOR git commit required on lifecycle transitions, not every draft edit |
| **Host enforcement** | Required git hook / CI pairing so MCP rules bind product commits |
