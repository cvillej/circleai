# CircleAI SDLC

CircleAI is a bet-driven software development lifecycle for coding agents. It keeps Shape Up’s discipline—shape before commit, fixed focus, variable scope, circuit breaker—while dropping human-team ceremony that fights an agent control plane.

The end state of this process is an **MCP server** agents use to **plan, scope, and execute** a whole-repo project plan. This document is the contract that MCP will enforce.

Related reading: [SHAPEUP_SDLC.md](./SHAPEUP_SDLC.md) (prior Shape Up adaptation in this repo). CircleAI is a successor process, not a thin rename.

---

## Design principles

1. **Shape before commit** — do not build until the pitch is shaped and bet.
2. **Bet-driven, not calendar-driven** — focus is the active bet, not a 6-week cycle.
3. **One session, one game** — implementation work is atomic: done means committed.
4. **Capacity is a dial, not velocity** — a single global session capacity grows as models improve; there is no story-point velocity.
5. **Decision log is memory** — durable why-records outlive any chat session.
6. **Agents execute only on bets** — intent and shaped pitches are not build permission.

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

After **ship** or **cut**, there is **no active bet**. Allowed work is hygiene, shaping (intent → shaped), and the betting gate — not implementation. See [Business rules](#business-rules).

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
  session -->|cannot_finish| recover[split_or_blocked_or_cut]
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
- **done ⇒ committed**: a game MUST NOT be marked done without the corresponding commit.
- Partial or unfinished session work MUST NOT be marked done; recovery is split, blocked (with decision log), or cut.
- Completed games are **immutable** history.
- Games MUST respect pitch **no-gos**; work that violates no-gos MUST NOT be completed as success.
- The next game is shaped **just-in-time**; full upfront decomposition is not required.

### Capacity

- `C` is a **single global** dial for the repo.
- Raising or lowering `C` MUST NOT rewrite completed games.
- Finer cuts use `w < C`, not a second dial.

### Decision log

- Bet, pass, and reshape MUST be decision-logged.
- Ship and cut MUST be decision-logged.
- Intentional capacity changes MUST be decision-logged.
- The decision log is **append-only**.

### What’s next

- With an active bet: prioritize claim or complete the current game; otherwise shape the next game.
- With **no active bet**: only hygiene, shaping (intent → shaped), and betting-gate work — NEVER implementation.
- `whats_next` MUST describe the work in plain language; bet placement is a gate, never a side effect of shaping.

### Ship and cut

- **Ship** only when done-when is met (or an explicitly accepted shipped outcome is recorded).
- **Cut** keeps outcomes from completed games and drops the rest; rationale MUST be recorded in the decision log.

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

There is no appetite clock. After each game, the system remains on the same bet until ship or cut.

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
2. Shape **only the next game** to fit current capacity `C`  
3. Session claims it, finishes it, commits, marks done  
4. Optionally append a decision log entry  
5. Repeat until ship or cut  

When capacity rises, future games can be larger. Unfinished work can be re-cut coarser. See [Games and sessions](#games-and-sessions).

### Session failure

If a session cannot finish the claimed game: split the remainder into a new game, cut the bet (or game), or mark **blocked** and decision-log why — then stop. Invariant: **done ⇒ committed complete work.**

---

## Global capacity dial

Models improve; maximum useful chunk size grows with no known upper bound. CircleAI models capacity as an **open scale**, not a closed enum.

```text
session_capacity C ∈ positive number   # single global dial, no maximum
game.weight      w ∈ positive number   # set when the game is shaped
start allowed  ⟺  w ≤ C
```

Capacity is not velocity, not a promise that every game has weight exactly `C`, and not a bet-level budget. v1 weight assignment is judgment at shape time: “will this finish in one session at capacity `C`?” See [Capacity](#capacity).

---

## Decision log

Append-only record of decisions that future agents and humans must not rediscover from chat: bet / pass / reshape, ship / cut, meaningful in-game tradeoffs, no-go clarifications, and intentional capacity changes. See [Decision log](#decision-log) under Business rules.

---

## What’s next (control-plane priority)

Conceptual priority for `whats_next` (MCP later). Full rules: [What’s next](#whats-next) under Business rules.

1. **Open claimed or next game** on the active bet → run or complete that game  
2. **Active bet, no next game** → shape the next game (fit to `C`)  
3. **No active bet, shaped pitch ready** → betting gate (propose or confirm bet — do not auto-bet)  
4. **Otherwise** → shaping, intent work, or idle with an explicit reason  

---

## Entity model (for MCP)

```text
Pitch (intent | shaped | …)
  └── Bet (active | shipped | cut)     # at most one active
        └── Game (open | claimed | done | cut | blocked)
              └── Session (runtime claim)
DecisionLog (append-only)
Capacity (single global C)
```

Pitch dependencies may order *what can be bet*. They do not replace the bet gate.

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
| Decision log | Decision log (kept) |
| PR / trailer closeout | Session completes game + commit |

---

## MCP end state (intent)

Agents will use an MCP server to run this SDLC against the repo plan. Illustrative responsibilities (names not final):

| Concern | Responsibility |
|---------|----------------|
| Plan | pitches, deps, lifecycle, what’s next |
| Scope | capacity-aware next-game shaping |
| Execute | claim game → session work → complete + commit handshake |
| Memory | decision log |
| Focus | one active bet; one claimed game |
| Dial | get/set global `C` |
| Breaker | ship / cut bet |

Canonical agent loop:

```text
whats_next → (shape_next_game?) → claim_game → implement → complete_game → …
```

---

## Open implementation notes

These are deferred to tooling design; the process does not depend on them being settled here:

- Storage (DB vs files) for pitches, bets, games, decisions, `C`
- Exact MCP tool names and auth/gating for `bet`
- How commits are verified as part of `complete_game`
- Optional later: soft human labels for capacity (explicitly not part of v1 CircleAI)

---

## Glossary

| Term | Meaning |
|------|---------|
| **Intent** | Unshaped direction; not buildable |
| **Shaped** | Pitch ready for bet / pass / reshape |
| **Bet** | Permission to build; ends in ship or cut |
| **Game** | One session-sized atomic unit of work; done ⇒ committed |
| **Session** | Runtime that claims and completes one game |
| **Capacity (`C`)** | Global maximum game weight; open-ended dial |
| **Weight (`w`)** | Size of a game; must satisfy `w ≤ C` to start |
| **Ship** | Bet success against done-when |
| **Cut** | Bet stop; keep completed games’ outcomes |
| **Decision log** | Append-only rationale trail |
| **Betting gate** | Explicit bet / pass / reshape decision |
| **No active bet** | After ship or cut; hygiene, shaping, and betting gate only — no implementation |
