# CircleAI SDLC

CircleAI is a bet-driven software development lifecycle for coding agents. It keeps Shape Up’s discipline—shape before commit, fixed focus, variable scope, circuit breaker—while dropping human-team ceremony that fights an agent control plane.

The end state of this process is a **per-repo MCP server** agents use to **plan, scope, and execute** a **RepoPlan**. This document is the contract that MCP will enforce.

Related reading: [SHAPEUP_SDLC.md](./SHAPEUP_SDLC.md) (prior Shape Up adaptation in this repo). CircleAI is a successor process, not a thin rename. The Shape Up Postgres substrate in this repo is a predecessor implementation, not the CircleAI source of record.

---

## Design principles

1. **Shape before commit** — do not build until the pitch is shaped and bet.
2. **Bet-driven, not calendar-driven** — focus is the active bet, not a 6-week cycle.
3. **One session, one game** — implementation work is atomic: done means committed.
4. **Capacity is a dial, not velocity** — a single global session capacity grows as models improve; there is no story-point velocity.
5. **Decision log is memory** — durable why-records for process events outlive any chat session.
6. **Agents execute only on bets** — intent and shaped pitches are not build permission.
7. **Repo is SOR** — durable state is what is committed in git under `.circleai/`; chat is ephemeral.
8. **Fail fast, replan cheap** — discovery MUST be able to invalidate work without burning the bet by default.
9. **Context over chatter** — MCP returns decision-ready packs, not drip-fed fields across many calls.
10. **ADRs constrain shaping** — accepted ADRs are inputs to pitch and game planning.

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
| External DB as CircleAI SOR | RepoPlan lives in the host git repo, encrypted and commit-synced |

---

## Lifecycle

```text
intent → shaped → bet → games… → shipped | cut
```

| State | Meaning | Agents may |
|-------|---------|------------|
| **intent** | Direction or problem smell; not shaped | Help shape. Must not implement. |
| **shaped** | Pitch ready to decide on: problem, approach, rabbit holes, no-gos, done-when | Must not implement. Waiting on bet gate. |
| **bet** | Explicit commit to build this pitch | Run **games** until ship or cut. |
| **shipped** | Done-when met (or accepted shipped outcome) | Bet closed. |
| **cut** | Stop spending; keep completed games’ outcomes, drop the rest | Bet closed. Record why. |

**Commitment line:** a pitch is committed only when it **has a bet**. There is no separate “horizon” bucket.

After **ship** or **cut**, there is **no active bet**. Allowed work is hygiene, shaping (intent → shaped), ADR work, and the betting gate — not implementation. See [Business rules](#business-rules).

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
  shaped --> betGate{bet_pass_reshape}
  betGate -->|bet| activeBet[active_bet]
  betGate -->|pass| shaped
  betGate -->|reshape| intent
  activeBet --> shapeGame[shape_next_game]
  shapeGame --> claim[claim_game]
  claim --> session[agent_session]
  session -->|done_plus_commit| gameDone[game_done]
  session -->|cannot_finish| failFast[fail_fast]
  failFast -->|abandon_recut_blocked| shapeGame
  failFast -->|replan_bet| replanBet[replan_bet]
  replanBet --> shapeGame
  failFast -->|reshape_active_or_cut| cutOrReshape[cut_or_reshape]
  gameDone --> more{done_when_met}
  more -->|no| shapeGame
  more -->|ship| shipped[shipped]
  more -->|cut| cut[cut]
  shipped --> noBet[no_active_bet]
  cut --> noBet
  noBet --> shaped
```

### Build permission

- Agents MUST NOT implement product work without an **active bet**.
- **intent** and **shaped** MUST NOT be treated as build permission.
- Becoming **shaped** MUST NOT auto-create a bet.
- Agents MAY propose a bet; they MUST NOT self-authorize a bet unless operator policy explicitly allows it.

### Betting gate

- Only a **shaped** pitch MAY be bet (not intent).
- Betting choices are only **bet**, **pass**, or **reshape**.
- At most **one active bet** in the repo plan.
- A new bet MUST NOT be placed while another bet is active.
- If pitch dependencies exist, a pitch MUST NOT be bet until dependencies are satisfied (shipped).
- **Pass** MUST NOT create games; **reshape** MUST return the pitch to non-bettable shaping or intent work.
- Closing a bet MUST be **ship** or **cut** — no silent abandon that leaves an active bet.

### Games and sessions

- Games MUST belong to the active bet; agents MUST NOT claim or complete games on inactive or closed bets.
- At most **one claimed game** at a time.
- A session MUST claim exactly one game and MUST NOT claim another until that claim is resolved.
- A game MUST NOT start unless `w ≤ C`.
- **done ⇒ committed**: a game MUST NOT be marked done without the corresponding product commit verified by MCP.
- Partial or unfinished session work MUST NOT be marked done; recovery uses [Fail-fast and replan](#fail-fast-and-replan), not silent done.
- Completed games are **immutable** history.
- Games MUST respect pitch **no-gos**; work that violates no-gos MUST NOT be completed as success.
- The next game is shaped **just-in-time**; full upfront decomposition is not required.
- Every **SessionClaim** MUST carry a lease; expired or abandoned claims MUST be recoverable without marking the game done.

### Capacity

- `C` is a **single global** dial for the repo.
- Raising or lowering `C` MUST NOT rewrite completed games.
- Finer cuts use `w < C`, not a second dial.
- When `w` was wrong at shape time, agents MUST use `recut_game` or `blocked` — not pretend the game fits `C`.

### Decision log

- Bet, pass, and reshape MUST be decision-logged.
- Ship and cut MUST be decision-logged.
- Intentional capacity changes MUST be decision-logged.
- Fail-fast and replan actions (`abandon_claim`, `recut_game`, `replan_bet`, `reshape_active`) MUST be decision-logged.
- The decision log is **append-only**.
- The decision log records **process events**; it MUST NOT substitute for [ADRs](#adrs-in-planning).

### ADRs in planning

- Shaping a pitch or next game MUST consult **accepted ADRs** in scope via `planning_pack`.
- Work that violates an accepted ADR MUST NOT proceed without `supersede_adr`, deprecation, or an explicit logged exception.
- ADR status changes MUST be decision-logged when they affect an active bet.

### RepoPlan and sync

- The **RepoPlan** source of record is the host git repo under `.circleai/`, encrypted and commit-synced.
- Successful mutating MCP calls MUST commit SOR changes to git (commit-on-successful-mutation) or leave the plan in a **dirty** state that `whats_next` forces to sync before further mutation.
- Agents MUST NOT hand-edit ciphertext in `.circleai/`.
- Mutations MUST use **expected_revision** optimistic concurrency; revision mismatch MUST fail fast with reload instructions.
- `sync_pull` on a fresh clone or new session MUST restore the full plan from git HEAD.

### What’s next

- With an active bet: prioritize claim or complete the current game; otherwise shape the next game.
- With **no active bet**: only hygiene, shaping (intent → shaped), ADR work, and betting-gate work — NEVER implementation.
- `whats_next` MUST describe the work in plain language; bet placement is a gate, never a side effect of shaping.
- If SOR is dirty, `whats_next` MUST prioritize `sync_push` before other mutations.

### Ship and cut

- **Ship** only when done-when is met (or an explicitly accepted shipped outcome is recorded).
- **Cut** keeps outcomes from completed games and drops the rest; rationale MUST be recorded in the decision log.

### Fail-fast and replan

- Agents MUST NOT leave a game **claimed** indefinitely; unresolved claims MUST use `abandon_claim`, `recut_game`, `blocked`, `replan_bet`, `reshape_active`, or **cut**.
- `replan_bet` MUST keep the bet active, MAY patch allowed pitch fields, MUST invalidate open games, and MUST NOT rewrite completed games.
- `reshape_active` MUST decision-log rationale and MUST NOT silently abandon an active bet.
- **Cut** remains available when discovery shows the bet should stop; replan paths exist so cut is not the only escape hatch.

---

## Bet

A **bet** is permission to build a shaped pitch through games, with an obligation to **ship** or **cut**. It is not an estimate or appetite budget — it is the ignition switch on the control plane.

| Before bet | After bet |
|------------|-----------|
| Pitch is a candidate | Pitch is authorized work |
| Agents must not implement | Agents run games |
| Failure mode is “bad pitch” | End states are ship or cut |

### Betting-gate choices

| Choice | Meaning | Impact |
|--------|---------|--------|
| **Bet** | Commit to build | Games allowed; this bet takes focus |
| **Pass** | Not now | Stays shaped (or shelved); no games; can bet later |
| **Reshape** | Not bettable yet | Back to shaping; no games |

### Who places bets

Default: a human (or explicit operator policy) places or confirms the bet. Agents may propose a bet and draft rationale. The MCP exposes bet placement as an explicit, gated, auditable action. See [Build permission](#build-permission) and [Betting gate](#betting-gate).

### How a bet ends

| End | Meaning |
|-----|---------|
| **Ship** | Done-when is met (or an accepted shipped slice is declared done) |
| **Cut** | Stop; retain what completed games already committed; drop the remainder; log why |

There is no appetite clock. After each game, the system remains on the same bet until ship or cut — unless [replan](#fail-fast-and-replan-1) changes scope while the bet stays active.

---

## Game

A **game** is the atomic unit of implementation work: one agent session, no hill phases, **done means committed**.

```text
Active bet
  └── Games (just-in-time, fit to C)
        └── Agent session completes exactly one game → done + commit
```

### Just-in-time shaping

1. Bet the pitch  
2. Load `planning_pack` (pitch, ADRs, capacity, recent decisions)  
3. Shape **only the next game** to fit current capacity `C`  
4. Session claims it, finishes it, commits, marks done  
5. MCP verifies product commit and syncs SOR to git  
6. Repeat until ship or cut  

When capacity rises, future games can be larger. Unfinished work MUST be re-cut via `recut_game` or `replan_bet`. See [Games and sessions](#games-and-sessions).

### Session failure

If a session cannot finish the claimed game, use [Fail-fast and replan](#fail-fast-and-replan-1) — do not mark done. Invariant: **done ⇒ committed complete work.**

---

## Fail-fast and replan

Discovery during a session is normal. CircleAI treats replanning as a first-class control plane, not an exceptional failure mode.

| Action | When | Effect |
|--------|------|--------|
| `abandon_claim` | Session cannot or will not finish | Release claim; game returns to `open` or `abandoned`; no done |
| `recut_game` | `w` wrong or scope wrong | Replace open/claimed game with a smaller or different open game; log why |
| `blocked` | External dependency or unknown | Game marked blocked; decision-log why; no done |
| `replan_bet` | Mid-bet discovery changes approach or done-when | Bet stays active; patch allowed pitch fields; invalidate open games; completed games stay immutable |
| `patch_pitch` | Clarifications while shaped or active | Update allowed fields per pitch state rules |
| `reshape_active` | Pitch no longer bettable as-is | Controlled return to shaping or **cut**; MUST decision-log; no silent abandon |
| `supersede_adr` | Architecture changed | New ADR supersedes old; planning packs prefer current accepted set |

```mermaid
stateDiagram-v2
  [*] --> open: shape_next_game
  open --> claimed: claim_game
  claimed --> done: complete_game_plus_commit
  claimed --> open: abandon_claim
  claimed --> open: recut_game
  claimed --> blocked: blocked
  open --> cut: cut_bet
  done --> [*]
  blocked --> open: recut_game
  blocked --> cut: cut_bet
```

**Pitch patch rules while bet is active:**

| Field | While shaped | While bet active |
|-------|--------------|------------------|
| Problem | MAY patch | MAY patch (clarify only) |
| Approach | MAY patch | MAY patch via `replan_bet` |
| Rabbit holes | MAY patch | MUST patch when discovered |
| No-gos | MAY patch | MAY tighten; MUST NOT silently widen |
| Done-when | MAY patch | MAY patch via `replan_bet` with decision log |

Completed games remain immutable. Open and claimed games MAY be invalidated by `replan_bet` or `recut_game`.

---

## Global capacity dial

Models improve; maximum useful chunk size grows with no known upper bound. CircleAI models capacity as an **open scale**, not a closed enum.

```text
session_capacity C ∈ positive number   # single global dial, no maximum
game.weight      w ∈ positive number   # set when the game is shaped
start allowed  ⟺  w ≤ C
```

Capacity is not velocity, not a promise that every game has weight exactly `C`, and not a bet-level budget. Weight assignment is judgment at shape time: “will this finish in one session at capacity `C`?” When judgment was wrong, use `recut_game` or `blocked` — do not force completion. See [Capacity](#capacity).

---

## Decision log

Append-only record of **process and control-plane events** that future agents and humans must not rediscover from chat: bet / pass / reshape, ship / cut, fail-fast and replan actions, meaningful in-game tradeoffs, no-go clarifications, capacity changes, and ADR status changes that affect planning.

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
| **accepted** | In force; MUST appear in `planning_pack` when in scope |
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

- `planning_pack` MUST include accepted ADRs relevant to the active pitch or next game.
- `shape_next_game` MUST NOT ignore accepted ADRs in scope.
- Violating an accepted ADR requires `supersede_adr` or deprecation plus decision log — not silent override.
- ADRs are stored as encrypted objects in the RepoPlan SOR, not only in chat.

---

## What’s next (control-plane priority)

Priority for `whats_next`. Full rules: [What’s next](#whats-next) under Business rules.

1. **Dirty SOR** → `sync_push` before other mutations  
2. **Open claimed game** on the active bet → run or complete that game  
3. **Active bet, no next game** → shape the next game (fit to `C`; consult `planning_pack`)  
4. **No active bet, shaped pitch ready** → betting gate (propose or confirm bet — do not auto-bet)  
5. **Otherwise** → shaping, intent work, ADR work, or idle with an explicit reason  

---

## Entity model (for MCP)

```text
RepoPlan (revision / git commit SHA)
  Pitch (intent | shaped | bet | shipped | cut)
    └── Bet (active | shipped | cut)     # at most one active
          └── Game (open | claimed | done | cut | blocked | abandoned)
                └── SessionClaim (lease: holder, expires_at)
  ADR (proposed | accepted | deprecated | superseded)
  DecisionLog (append-only process events)
  Capacity (single global C)
```

| Entity | Role |
|--------|------|
| **RepoPlan** | Versioned aggregate of all SDLC state; `revision` + git commit SHA are the durability barrier |
| **Pitch** | Shaped work candidate; lifecycle through bet, ship, cut |
| **Bet** | Build permission on a pitch; at most one active |
| **Game** | Session-sized atomic work unit under an active bet |
| **SessionClaim** | Lease binding one runtime session to one claimed game |
| **ADR** | Statused architecture decision used when planning |
| **DecisionLog** | Append-only process events — not ADRs |
| **Capacity** | Global session dial `C` |

Pitch dependencies may order *what can be bet*. They do not replace the bet gate.

---

## Encrypted GitHub source of record

The host **git repo is the source of record** for CircleAI. Each per-repo MCP server loads and stores RepoPlan state from that repo so work is durable, shareable, and never lost when a chat session ends.

### Layout

State lives under `.circleai/` in the target repo:

```text
.circleai/
  manifest.json          # revision, object ids, content hashes (plaintext index)
  objects/
    <id>.enc             # encrypted pitch, bet, game, adr, decision, capacity objects
```

- **Manifest + encrypted object tree** — not one opaque mega-blob — so partial updates, revision checks, and conflict detection stay tractable for agents.
- **Encryption** — authenticated encryption per object; ciphertext is safe to commit.
- **Key material** — MUST NOT be committed; MCP is configured with a per-repo key via env or secret manager.
- Agents MUST NOT hand-edit ciphertext; all mutations go through MCP.

### Sync rules

| Rule | Requirement |
|------|-------------|
| Durability | A git commit is the durability barrier for RepoPlan state |
| Commit-on-mutation | Successful mutating MCP calls MUST commit SOR changes to git, or mark the plan dirty and block further mutation until `sync_push` |
| Pull on start | `sync_pull` loads and decrypts from working tree / HEAD |
| Push on change | `sync_push` encrypts changed objects, updates manifest, creates a git commit |
| Concurrency | Mutations MUST send `expected_revision`; mismatch → reload via `sync_pull` → retry |
| Failure | `sync_push` failure MUST leave recoverable dirty state; MUST NOT report mutation success if SOR is not durable |

### Product commits vs SOR commits

- **Game completion** requires a verified **product** commit (the code change) as part of `complete_game`.
- **SOR commit** records plan state (game done, decision log, etc.).
- Allowed: product commit first, then SOR commit in the same MCP flow; or adjacent commits with linked messages. MCP MUST verify the product commit before marking a game done.

Suggested commit message convention: `circleai: <action> [<revision>]` (exact trailer format deferred to implementation).

---

## MCP interaction contract

Agents interact with a **small tool surface**. Prefer rich returns over many getters. All mutating tools accept `expected_revision` for optimistic concurrency.

### Read / orient

| Tool | Returns |
|------|---------|
| `sync_pull` | Latest RepoPlan from git; revision; decrypt all objects |
| `plan_status` | Compact snapshot: active bet, claimed game, `C`, revision, dirty flag, blockers |
| `whats_next` | Single recommended action, rationale, required inputs, revision |
| `planning_pack` | One payload for shaping/replanning: pitch fields, deps, accepted ADRs in scope, recent decisions, open games, capacity, no-gos, done-when |

Typical orient loop: `sync_pull` → `whats_next` → (`planning_pack` when shaping).

### Mutate

| Tool | Purpose |
|------|---------|
| `bet_gate` | Gated bet / pass / reshape on a shaped pitch |
| `shape_next_game` | Create next open game with weight `w ≤ C` |
| `claim_game` | Claim open game; create SessionClaim lease |
| `complete_game` | Verify product commit; mark game done; append decision log if needed |
| `fail_fast` | `abandon_claim` \| `recut_game` \| `blocked` \| `replan_bet` \| `reshape_active` |
| `adr_write` | Create or transition ADR (proposed → accepted → deprecated \| superseded) |
| `capacity_set` | Set global `C`; decision-log |
| `ship_bet` / `cut_bet` | Close active bet |

Mutations MAY be exposed as thin wrappers or as a single `mutate` with an action enum; the contract is the action set and revision semantics, not the wrapper count.

### SOR sync

| Tool | Purpose |
|------|---------|
| `sync_push` | Encrypt dirty objects, update manifest, git commit, return new revision + SHA |

**Commit-on-successful-mutation:** prefer mutating tools to call `sync_push` internally on success so GitHub stays in sync as the agent works. If push fails, return dirty state and force sync before the next mutation.

### Canonical agent loop

```text
sync_pull → whats_next → (planning_pack?) → (shape_next_game?) → claim_game
  → implement → complete_game → sync_push → …
```

On failure:

```text
fail_fast(abandon|recut|blocked|replan|reshape) → sync_push → whats_next
```

### Commit handshake (`complete_game`)

1. Agent produces product commit in the repo.  
2. `complete_game` verifies commit exists and matches game scope (hash, message, or path rules — exact verification deferred to implementation).  
3. Game marked `done`; decision log appended if needed.  
4. SOR committed to git via `sync_push`.  
5. New revision returned.

A game MUST NOT be marked done if product commit verification fails.

### Claim lease

- Every `claim_game` creates a **SessionClaim** with `holder` and `expires_at`.
- Only the lease holder MAY `complete_game` or `fail_fast` on that game unless lease expired.
- Expired leases MUST be recoverable via `abandon_claim` without marking done.
- Default TTL is an implementation note; the contract requires leases exist and expire.

---

## User stories

### Operator confirms a bet

**As an** operator, **I want** to confirm a bet on a shaped pitch **so that** agents may implement without self-authorizing work.

**Flow:** Agent proposes bet via `bet_gate`; operator confirms; MCP decision-logs and syncs SOR.

**Success:** Active bet exists; `whats_next` points to shape or claim; agent cannot bet without policy allowing self-authorization.

### Agent shapes and runs one game

**As an** agent, **I want** `planning_pack` and `whats_next` **so that** I shape only the next game and complete it in one session.

**Flow:** `sync_pull` → `whats_next` → `planning_pack` → `shape_next_game` → `claim_game` → implement → `complete_game` → SOR synced.

**Success:** Game marked done with verified product commit; revision advanced; GitHub has updated `.circleai/`.

### Agent fails mid-game without false done

**As an** agent, **I want** `fail_fast` **so that** I can abandon or re-cut without marking incomplete work done.

**Flow:** Mid-session discovery → `fail_fast(recut_game | abandon_claim | blocked)` → `sync_push` → `whats_next`.

**Success:** No done without commit; decision log explains recovery; bet still active unless cut chosen.

### Mid-bet discovery triggers replan

**As an** agent, **I want** `replan_bet` and ADR supersede **so that** I adjust approach without cutting the whole bet.

**Flow:** Discovery conflicts with approach or ADR → `fail_fast(replan_bet)` or `adr_write(supersede)` → invalidate open games → `planning_pack` → reshape next game.

**Success:** Completed games unchanged; open work invalidated; accepted ADRs reflect new architecture; decision log captures rationale.

### No active bet — shaping only

**As an** agent, **I want** clear `whats_next` when no bet is active **so that** I do not implement product work.

**Flow:** Ship or cut closed prior bet → `whats_next` returns shaping, ADR, or betting-gate work only.

**Success:** MCP rejects `claim_game` and `complete_game` without active bet.

### New session restores plan from GitHub

**As an** agent on a fresh clone, **I want** `sync_pull` **so that** I resume the same RepoPlan the prior session left on GitHub.

**Flow:** Clone repo → configure MCP key → `sync_pull` → `plan_status`.

**Success:** Active bet, games, ADRs, and revision match last committed SOR state.

### Concurrent mutation conflict

**As an** agent, **I want** revision mismatch to fail fast **so that** I do not overwrite another writer’s SOR state.

**Flow:** Mutate with stale `expected_revision` → MCP returns conflict → `sync_pull` → retry with new revision.

**Success:** No lost updates; git history shows sequential SOR commits.

### Ship closes bet and blocks implementation

**As an** operator, **I want** ship to close the bet **so that** the next work is non-implementation until a new bet.

**Flow:** Done-when met → `ship_bet` → decision log → `sync_push` → `whats_next`.

**Success:** No active bet; next recommendation is shaping, ADR, or betting gate — not `claim_game`.

---

## Mapping from Shape Up

| Shape Up | CircleAI |
|----------|----------|
| H3 / H2 / H1 | intent / shaped / bet |
| Pitch | Pitch (same job) |
| Appetite | **Removed** — ship or cut |
| Betting table | Betting gate (explicit; default human-confirm) |
| Cycle (6+2) | Bet-driven flow |
| Scope + hill | **Game** (atomic, no hill) |
| Conveyor | One active bet |
| Post-cycle hygiene | **No active bet** — hygiene, shaping, betting gate (no implementation) |
| Decision log | Decision log (process events only) |
| PR / trailer closeout | Session completes game + product commit |
| Postgres planning DB | **RepoPlan** in encrypted `.circleai/` on GitHub |
| — | **ADR** (new; constrains planning) |
| — | **Fail-fast / replan** (new; first-class control plane) |

---

## Open implementation notes

Deferred to MCP and format implementation; the process contract above is not blocked on these details:

- Exact cipher suite and object serialization format
- Exact product commit verification rules for `complete_game`
- Default SessionClaim lease TTL
- Exact git commit message trailer for SOR commits
- Operator auth mechanism for `bet_gate` when human confirmation is required
- Optional later: human-readable plaintext export of ADRs (not part of v1 SOR)

---

## Glossary

| Term | Meaning |
|------|---------|
| **RepoPlan** | Versioned aggregate of SDLC state; SOR under `.circleai/` in the host repo |
| **Revision** | Optimistic-concurrency token for RepoPlan mutations; tied to manifest and git commit |
| **Intent** | Unshaped direction; not buildable |
| **Shaped** | Pitch ready for bet / pass / reshape |
| **Bet** | Permission to build; ends in ship or cut |
| **Game** | One session-sized atomic unit of work; done ⇒ committed |
| **Session** | Runtime that claims and completes one game |
| **SessionClaim** | Lease binding a session to a claimed game |
| **Capacity (`C`)** | Global maximum game weight; open-ended dial |
| **Weight (`w`)** | Size of a game; must satisfy `w ≤ C` to start |
| **Ship** | Bet success against done-when |
| **Cut** | Bet stop; keep completed games’ outcomes |
| **Decision log** | Append-only process and control-plane event trail |
| **ADR** | Architecture Decision Record with status lifecycle; constrains planning |
| **Betting gate** | Explicit bet / pass / reshape decision |
| **No active bet** | After ship or cut; hygiene, shaping, ADR, and betting gate only — no implementation |
| **Fail fast** | First-class recovery via `fail_fast` without marking incomplete work done |
| **Replan** | Mid-bet scope adjustment via `replan_bet`, `recut_game`, or pitch patch |
| **sync_pull** | Load and decrypt RepoPlan from git |
| **sync_push** | Encrypt, commit, and persist RepoPlan to git |
| **Dirty SOR** | Local RepoPlan changes not yet committed; blocks further mutation until sync |
