# Shape Up SDLC

Shape Up is a fixed-time, appetite-based product development cycle: shape pitches into bounded bets, decide at a betting table, build scopes tracked on a hill chart, cool down, then ship or cut. In this repo the planning database and `repomagic-shapeup next` are the source of truth for what work comes next.

For setup, CLI commands, and agent conventions see [SHAPEUP.md](./SHAPEUP.md).

## Key terms

| Term | Meaning |
|------|---------|
| **Horizon H1** | Committed now — work eligible for the current cycle |
| **Horizon H2** | Shaped / next betting table — ready to bet when promoted |
| **Horizon H3** | Strategic intent — not a backlog |
| **Cycle** | Timeboxed work window with dates and a phase |
| **Cycle phase** | `shaping` → `building` → `cooldown` → `closed` |
| **Pitch** | Shaped bet candidate: problem, appetite, solution, rabbit holes, no-gos, done-when |
| **Appetite** | Timebox intent: `small_batch` or `big_batch` (stored, not date-enforced) |
| **Rabbit holes** | Risks and unknowns documented on the pitch |
| **No-gos** | Explicit out-of-scope boundaries |
| **Pitch dependency** | Pitch B waits until pitch A is `done` before `next` recommends betting or activating B |
| **Betting table** | Decision moment to place, pass, or reshape a pitch onto a cycle |
| **Bet decision** | `bet`, `pass`, or `reshape` |
| **Circuit breaker** | Bet runtime state: `stopped`, `in_progress`, `shipped`, or `cut_scope` |
| **Scope** | A slice of work within an active bet |
| **Hill / hill update** | Progress record (`uphill` or `downhill`) that drives scope status |
| **Conveyor** | Ordered backlog of `stopped` bets unlocked one at a time via `cycle activate` |
| **Gate** | Process step suggested by `next` (`cycle activate` or `bet place`) — not the user-facing answer |
| **Focus cycle** | Cycle preferred by actionable H1 work (not merely current calendar dates) |
| **Cool-down** | Post-build phase (~2 weeks) for hygiene and shaping the next cycle |
| **Default rhythm** | ~6 weeks building + ~2 weeks cool-down per cycle |

## Entity hierarchy

```mermaid
flowchart TB
  subgraph planning [PlanningModel]
    Horizon --> Pitch
    Pitch --> PitchDependency
    Pitch --> Bet
    Bet --> Scope
    Scope --> HillUpdate
    Cycle --> Bet
    DecisionLog
  end
```

- **Horizon** groups pitches by commitment level (H1 / H2 / H3).
- **Pitch** holds the shaped problem and solution; may depend on other pitches.
- **Bet** links a pitch to a cycle with a decision and circuit breaker.
- **Scope** is executable work inside an in-progress bet.
- **HillUpdate** records uphill/downhill progress on a scope.
- **DecisionLog** is an append-only audit trail (betting plans, closeout notes, etc.).

## Cycle rhythm

```mermaid
flowchart LR
  shaping[Shaping] --> betTable[BettingTable]
  betTable -->|bet| building[Building]
  betTable -->|pass| shelve[ShelvePitch]
  betTable -->|reshape| shaping
  building --> cooldown[CoolDown]
  cooldown --> shaping
  building -->|ship| pitchDone[PitchDone]
  building -->|cut| scopeCut[CutScope]
  cooldown --> closed[Closed]
  closed --> shaping
```

During **shaping**, new pitches are defined and refined. At the **betting table**, leadership bets on shaped H1 pitches (or passes / sends back to reshape). **Building** is scope work on in-progress bets. **Cool-down** is hygiene and preparation for the next cycle. **Closed** marks a finished cycle.

## Pitch status flow

```mermaid
stateDiagram-v2
  [*] --> shaped: create_pitch
  shaped --> bet: place_bet / activate
  bet --> done: ship_bet
  shaped --> shelved: pass_pitch
  bet --> shaped: unbet_pitch / reshape
  shaped --> killed: kill_pitch
  bet --> killed: kill_pitch
```

## Bet circuit breaker flow

```mermaid
stateDiagram-v2
  [*] --> stopped: seed / pre_place
  stopped --> in_progress: place_bet / cycle_activate
  in_progress --> shipped: ship_bet
  in_progress --> stopped: unbet_pitch
  stopped --> stopped: pass_pitch
```

A bet placed via `bet place` goes directly to `in_progress`. Pre-seeded backlog bets start `stopped` and unlock one at a time when `cycle activate` runs.

## Scope and hill flow

```mermaid
stateDiagram-v2
  [*] --> unstarted: add_scope
  unstarted --> uphill: hill_update / record_progress
  uphill --> downhill: hill_update
  downhill --> done: mark_done / close_scope / Closes-Scope
  unstarted --> cut: cut_scope
  uphill --> cut: cut_scope
  downhill --> cut: cut_scope
  unstarted --> done: mark_done
```

Scopes move **uphill** while figuring out the work, **downhill** while finishing it, then **done**. Any open scope can be **cut** if the bet is reduced or the pitch is killed.

## What's next (`next`) flow

`repomagic-shapeup next` picks the next actionable work by priority:

```mermaid
flowchart TD
  start([next]) --> checkScopes{Open scopes on IN_PROGRESS H1 bets?}
  checkScopes -->|yes| buildingScopes[Mode: building_scopes]
  checkScopes -->|no| checkStopped{STOPPED bets with deps met?}
  checkStopped -->|yes| activateStopped[Mode: activate_stopped]
  checkStopped -->|no| checkShaped{SHAPED H1 pitches with deps met and no open bet?}
  checkShaped -->|yes| placeBet[Mode: place_bet]
  checkShaped -->|no| fallback{Cycle phase / hygiene}
  fallback --> shaping[Mode: shaping]
  fallback --> cooldownHygiene[Mode: cooldown_hygiene]
  fallback --> idle[Mode: idle]

  buildingScopes --> answerScope[Answer: build this scope]
  activateStopped --> gateActivate[Gate: cycle activate]
  placeBet --> gateBet[Gate: bet place — do not auto-run]
```

- **Answer** is the product work in plain language.
- **Gate** is an optional process step; auto-run only `cycle activate`, never `bet place`.

## Closeout loop

When a scope is finished:

```mermaid
flowchart LR
  tests[TestsGreen] --> review[PlanReview]
  review --> commit[Commit with Closes-Scope trailer]
  commit --> hook[Git hook closes scope]
  hook --> verify[Verify next]
  verify --> push[Push]
```

Endgame order: **tests green → plan review → commit with `Closes-Scope: N` → hook closes + verify `next` → push**.

Install hooks: `uv run repomagic-shapeup hooks install`.
