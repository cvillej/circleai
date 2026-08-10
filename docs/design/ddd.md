# CircleAI Domain-Driven Design Analysis

Strategic DDD for the CircleAI control plane. This document derives subdomains and bounded contexts from the normative contract in [circleai-sdlc.md](../circleai-sdlc.md). It does not invent process rules; state machines and transition tables remain the source of truth.

**Normative source:** [docs/circleai-sdlc.md](../circleai-sdlc.md)  
**Scope:** domains, ubiquitous language, bounded contexts, aggregate stance, domain events, context map, story traceability  
**Out of scope:** JSON schemas, MCP packaging, git-hook packaging, Shape Up Postgres migration

---

## 1. Purpose and method

CircleAI is a bet-driven, HITL SDLC for coding agents. The end state is a per-repo MCP server that dispatches work over a **RepoPlan**: agents ask what is allowed, receive a **WorkOrder**, implement or wait on a human gate, then close with evidence.

### Method

Walk the SDLC in order and cluster by cohesion and change reason:

1. Principles + Explicitly out — problem space vs predecessor noise
2. Actors and authority — who may cause change
3. Entity model — candidates, derived facts, projections
4. Each state machine — candidate subdomain per machine, then merge/split by invariant coupling
5. RepoPlan control + WorkOrder — orchestration vs domain core
6. Git SOR + Host enforcement — persistence and partner systems
7. User stories — validate primary context ownership

### Aggregate stance (up front)

CircleAI has **one consistency root**: `RepoPlan` with a monotonic `revision`. Cross-machine invariants (at most one active pitch, at most one claimed slice, blocking Approvals) require a single SOR commit boundary. Bounded contexts below are **modular domains inside that root**. They own language and transitions; they do not own independent databases or independent revision counters.

---

## 2. Problem space from the SDLC walkthrough

### 2.1 Principles and Explicitly out

**In the problem space**

| Principle theme | Domain signal |
|-----------------|---------------|
| Shape before commit; bet-driven focus | Betting |
| One session, one slice; WorkOrder over chatter | Execution + Orientation |
| HITL at consent, dispatch arming, publish | Consent + Dispatch + Host |
| Decision log is memory | ProcessMemory |
| Repo is SOR; durability at transitions | PlanIntegrity + Git SOR |
| ADRs inform shaping, not impl closeout | Knowledge |
| Machines over vibes; order is first-class | All core BCs |

**Left behind (not CircleAI domains)**

Horizons, appetite/spend, velocity/points, capacity dial, hill charts, PR-as-center, cool-down phase, external DB SOR, CRUD MCP, shelved pitch state, parallel multi-agent claims, auto-claim, folding SOR into product commits, standalone pass/reshape gate kinds, bet `reject`, ungated ADR create, ADR checks on `complete_slice`, formal slice dependency graph.

These are predecessor or rejected concepts. Do not model them as CircleAI subdomains.

### 2.2 Actors and authority

| Actor | Role in the model |
|-------|-------------------|
| **human** | Consent, dispatch arming, publish, escape-hatch recovery |
| **agent** | Drafting, proposing gates, claiming armed slices, implementing, fail-fast |
| **mcp** | Validates guards, applies effects, SOR commits, returns WorkOrders |
| **host** | Injects `actor` / `session_id`; git hook / CI enforcement |

Authority classes (Consent, Dispatch, Publish, Session work, Draft, Mediation, Enforcement) cut across machines. They are **capability lanes**, not bounded contexts. Contexts enforce actor rules on their transitions.

### 2.3 Entity model (candidates)

| Entity / concept | Kind | Notes |
|------------------|------|-------|
| **RepoPlan** | Aggregate root | Versioned; `revision` is optimistic-concurrency token |
| **Pitch queue** | Ordered collection | Head eligible shaped pitch = default bet target |
| **Pitch** | Entity | Lifecycle SOR: intent \| shaped \| active \| shipped \| cut |
| **Bet** | Derived | Build permission + ship/cut metadata on active/shipped/cut pitch |
| **Dispatch** | Substate | Pacing on the active pitch |
| **Slice** | Entity | Session-sized work unit |
| **Slice backlog** | Ordered collection | Planned and/or gap-filled |
| **SessionClaim** | Entity / lease | `holder`, `expires_at`, `claimed_at` |
| **Approval** | Entity | Pending or resolved gate |
| **ADR** | Entity | Accepted \| deprecated \| superseded |
| **DecisionLog** | Append-only stream | Process events — not ADRs |
| **Dirty** / **dirty_reason** | Sync class | Working-tree SOR health |
| **WorkOrder** | Projection | Next action, args, pack, revision, dirty, warnings |

### 2.4 State machines → candidate clusters

| Machine | Initial candidate | Final BC |
|---------|-------------------|----------|
| Pitch | Pitch / Betting | **Betting** |
| Approval | Gates / Consent | **Consent** |
| Dispatch control | Pacing | **Dispatch** |
| Slice | Session work | **Execution** |
| SessionClaim | Lease (tightly coupled to Slice) | **Execution** (merged) |
| ADR | Architecture knowledge | **Knowledge** |
| Dirty | Sync / durability | **PlanIntegrity** |
| RepoPlan control (composite) | WorkOrder projection | **Orientation** |

**Merge decisions**

- **SessionClaim → Execution** — lease exists only while a slice is claimed; reclaim/abandon are slice recovery paths.
- **Bet stays in Betting** — derived from Pitch state + Approval outcomes; not a separate consistency boundary.
- **Consent stays separate from Betting and Knowledge** — shared gate mechanism (`propose_gate` / `resolve_gate`) with kind-specific resolutions; blocking rules are Consent language.
- **Orientation is not a mutating domain** — pure read + priority projection over all machines.

### 2.5 Git SOR and Host

| Concern | Classification |
|---------|----------------|
| `.circleai/` layout, SOR commits, agent-apply bundles | **Git SOR** (infrastructure) consumed by PlanIntegrity |
| Actor/session injection, trailer/hygiene hooks | **Host partner** (external) |
| Shape Up Postgres | Obsolete partner; migration deferred; not a CircleAI domain |

---

## 3. Ubiquitous language (by domain)

### Betting

| Term | Meaning |
|------|---------|
| Pitch | Lifecycle unit of shaped work candidate / active bet |
| Pitch queue | Ordered list; head eligible shaped pitch is default bet target |
| Intent / Shaped / Active | Pitch states before / ready for / under build permission |
| Shipped / Cut | Terminal pitch outcomes via Approval |
| Bet | Derived build-permission record; ends in ship or cut |
| Done-when | What “shipped” means for the pitch |
| No-gos / Rabbit holes / Approach / Problem | Shaped pitch fields |
| Replan bet | Patch envelope; supersede unfinished slices; rebuild backlog; stay active |
| Head eligible | Earliest shaped pitch with deps met and no other active bet |

### Consent

| Term | Meaning |
|------|---------|
| Approval | Gate: pending \| approved \| rejected |
| propose_gate / resolve_gate | Agent propose; human resolve |
| Kind | Closed: bet \| ship \| cut \| adr_create \| adr_deprecate \| adr_supersede |
| Bet resolutions | approve \| pass \| reshape only (no bet reject) |
| Blocking Approval | Pending bet / ship / cut — blocks arm and start |
| Non-blocking ADR gate | Does not block active session or arm_dispatch |

### Dispatch

| Term | Meaning |
|------|---------|
| Dispatch control | Pacing substate on the active pitch |
| idle_no_bet | No active pitch; hygiene/shaping/gates only |
| await_dispatch | Active; next candidate known; not armed |
| dispatch_armed | Human one-shot armed a `slice_id` |
| session_active | Slice claimed; session in progress |
| empty_backlog_* | fill_gap \| ready_to_ship \| needs_replan |
| arm_dispatch | Human-only pacing edge |

### Execution

| Term | Meaning |
|------|---------|
| Slice | Session-sized atomic work unit |
| Slice backlog | Ordered open slices |
| open / claimed / done / cut / blocked / abandoned / superseded | Slice states |
| SessionClaim | Lease: holder = host session_id; default TTL 4h |
| CircleAI-Slice trailer | Product-commit evidence for complete_slice |
| complete_slice | Verify evidence + separate SOR transition |
| fail_fast | abandon_claim \| split_slice \| blocked \| replan_bet \| reshape_active |
| unblock | blocked → open (free-text reason; no dep graph) |
| fill_gap | Empty-backlog path: enqueue in-envelope slices |

### Knowledge

| Term | Meaning |
|------|---------|
| ADR | Architecture Decision Record; planning consult only |
| accepted / deprecated / superseded | ADR statuses |
| adr_create | Approval kind; draft on Approval until human approve writes file |
| Planning consult | Packs / adr_list / adr_get; never complete_slice gate |

### ProcessMemory

| Term | Meaning |
|------|---------|
| Decision log | Append-only process/control-plane events |
| Not an ADR | Distinct from architecture decisions |

### PlanIntegrity

| Term | Meaning |
|------|---------|
| Revision | Monotonic int; advances only on SOR transition commits |
| Dirty | clean \| draft_local \| transition_pending \| conflict |
| dirty_reason | stale_revision \| merge_conflict \| transition_failed |
| Soft draft | May leave draft_local without blocking further drafts |
| SOR transition commit | Durability barrier for lifecycle transitions |
| Escape hatch | Human-only disaster repair of `.circleai/` |
| Policy A | Separate product evidence commit and SOR commit |
| Policy B | Unpushed does not hard-block next arm |

### Orientation

| Term | Meaning |
|------|---------|
| orient | Pure read; returns exactly one WorkOrder |
| WorkOrder | Projection: action, args, rationale, revision, dirty, pack, warnings |
| Priority | Closed ordered rules for which action wins |
| Pack | Optional planning context in the WorkOrder |

### Cross-cutting (not a BC)

| Term | Meaning |
|------|---------|
| Actor | human \| agent \| mcp \| host |
| session_id / holder | Host-injected stable session identity |
| HITL | Consent + arm_dispatch + publish |
| Publish | Human git push of product + SOR commits |

---

## 4. Subdomain discovery summary

| SDLC section | Candidate cluster | Final BC | Core / supporting / external |
|--------------|-------------------|----------|------------------------------|
| Pitch machine + pitch queue + bet | Pitch planning | Betting | Core |
| Approval machine | Gates | Consent | Core |
| Dispatch control | Pacing | Dispatch | Core |
| Slice + SessionClaim + fail_fast | Session work | Execution | Core |
| ADR machine | Architecture | Knowledge | Supporting |
| Decision log | Process memory | ProcessMemory | Supporting |
| Dirty + revision + SOR sync | Durability | PlanIntegrity | Supporting |
| RepoPlan control + WorkOrder | Facade | Orientation | Application facade BC |
| Host enforcement | Identity + hooks | Host partner | External |
| Git-native RepoPlan layout | Persistence | Git SOR | Infrastructure |
| Explicitly out / Shape Up mapping | — | (none) | Obsolete |

---

## 5. Bounded contexts

```mermaid
flowchart TB
  subgraph core [Core domain]
    Betting[Betting]
    Consent[Consent]
    Dispatch[Dispatch]
    Execution[Execution]
  end
  subgraph supporting [Supporting]
    Knowledge[Knowledge]
    Audit[ProcessMemory]
    Integrity[PlanIntegrity]
  end
  Orientation[Orientation]
  Host[HostPartner]
  GitSOR[GitSOR]

  Orientation -->|projects| Betting
  Orientation -->|projects| Consent
  Orientation -->|projects| Dispatch
  Orientation -->|projects| Execution
  Betting -->|uses gates| Consent
  Knowledge -->|uses gates| Consent
  Execution -->|paced by| Dispatch
  Dispatch -->|requires| Betting
  Integrity -->|guards all mutators| core
  Audit -->|appends on transitions| core
  Orientation --> Knowledge
  Host -->|actor session hooks| Orientation
  Integrity --> GitSOR
```

### 5.1 Betting (core)

**Purpose:** Shape work candidates, maintain pitch order, hold the active bet envelope until ship or cut.

**Owns:** Pitch queue; Pitch lifecycle; derived Bet; pitch fields (problem, approach, rabbit holes, no-gos, done-when); `pitch_upsert`, `pitch_mark_shaped`, `pitch_reorder`, `patch_pitch`; `replan_bet` / material envelope rules; optional pitch dependencies for eligibility.

**Does not own:** Arming, claims, product trailers, ADR files, Approval persistence format.

**Key invariants**

- At most one Pitch in **active**.
- Intent and shaped are not build permission.
- Becoming shaped MUST NOT auto-create a bet or arm dispatch.
- Closing active MUST be ship or cut via Consent — no silent abandon.
- Pitch queue order is part of RepoPlan SOR.

**Primary tools:** `pitch_upsert`, `pitch_mark_shaped`, `pitch_reorder`, `patch_pitch`; effects from Consent resolve (bet/ship/cut); `fail_fast(replan_bet)` / reshape paths that alter the envelope.

**Relationships:** Uses Consent for bet/ship/cut. Enables Dispatch when bet approved. On replan/ship/cut, drives Execution slice supersede/cut outcomes.

### 5.2 Consent (core)

**Purpose:** Human-sensitive decisions as explicit gates; agents propose, humans resolve.

**Owns:** Approval entity; kinds; pending/approved/rejected; bet resolutions (approve/pass/reshape); reject for ship/cut/ADR; blocking vs non-blocking classification; `propose_gate`, `resolve_gate`.

**Does not own:** Pitch field content, slice evidence, ADR body after accept (Knowledge writes registry on approve).

**Key invariants**

- Agents MUST NOT self-authorize bet/ship/cut/ADR status.
- Bet has no `reject` — decline is pass or reshape.
- Pending bet/ship/cut block `arm_dispatch` and `start_slice`.
- Pending ADR gates are not blocking for arm/session.
- ADR create: no ADR file until approve; reject leaves no ADR.

**Relationships:** Downstream effects into Betting (pitch state), Knowledge (ADR status), Dispatch (idle / await). Surfaces as Orientation `wait_for_approval`.

### 5.3 Dispatch (core)

**Purpose:** Prevent agents from inventing pacing; human arms each slice one-shot.

**Owns:** Dispatch states; `arm_dispatch` / disarm; transition into `session_active` on successful start; empty-backlog projection outcomes; rule that complete_slice never auto-arms or auto-claims.

**Does not own:** Slice done criteria, trailer verification, pitch shaping.

**Key invariants**

- `start_slice` without arm → structured rejection.
- After `complete_slice`, Dispatch returns await/empty_*; never armed.
- Empty backlog on active pitch MUST NOT silently idle as `idle_no_bet`.
- Blocking Approvals reject arm/start.

**Relationships:** Requires Betting active pitch. Hands Execution the armed `slice_id`. Empty outcomes drive Execution gap-fill or Consent ship proposal.

### 5.4 Execution (core)

**Purpose:** Session-sized atomic implementation units with evidence and fail-fast recovery.

**Owns:** Slice backlog; Slice machine; SessionClaim; `backlog_upsert`; `start_slice` claim effects; `complete_slice` evidence rules; `fail_fast` subtypes; `unblock`; hybrid backlog / gap-fill scheduling.

**Does not own:** Bet approve, ADR create, human arm (Dispatch), Dirty taxonomy (PlanIntegrity).

**Key invariants**

- At most one claimed slice repo-wide (v1 serial).
- done ⇒ verified product commit with `CircleAI-Slice` after `claimed_at` **and** separate SOR transition commit.
- Completed and superseded slices are immutable history.
- No formal slice dependency graph; blocked is free-text + manual unblock.
- Only lease holder may complete/fail_fast unless lease expired; reclaim does not require re-arm.

**Relationships:** Paced by Dispatch. Replan/ship/cut from Betting/Consent supersede or cut unfinished slices. Evidence verification cooperates with Host (trailer policy) and PlanIntegrity (SOR commit).

### 5.5 Knowledge (supporting)

**Purpose:** Architecture decisions as planning-time inputs.

**Owns:** ADR registry and statuses; draft payload living on Approval until create approve; `adr_list`, `adr_get`; planning-consult semantics.

**Does not own:** Impl closeout; auto-create on shaping/gap-fill/slice work.

**Key invariants**

- Agents never create ADRs as a side effect.
- `complete_slice` MUST NOT ADR-check.
- Packs MAY include accepted ADRs for shaping consult.

**Relationships:** Uses Consent for create/deprecate/supersede. Orientation may surface ADR wait only when no higher-priority work.

### 5.6 ProcessMemory (supporting)

**Purpose:** Durable why-records for process events that outlive chat sessions.

**Owns:** Append-only decision log entries for the SDLC-required events (gate propose/resolve, arm_dispatch, fail-fast/replan, gap-fill that changes backlog, pitch reorder that changes next-bet target, no-go clarifications, reclaim, escape hatch).

**Does not own:** ADR content; product commit messages.

**Relationships:** Appends on transitions owned by other BCs; never blocks WorkOrder priority by itself.

### 5.7 PlanIntegrity (supporting)

**Purpose:** Make RepoPlan transitions durable, concurrent-safe, and recoverable.

**Owns:** Dirty machine; dirty_reason; revision advance rules; soft draft vs durable mutator; transition_pending recovery; conflict (stale_revision / merge_conflict); escape hatch; Policy A/B as durability/publish posture.

**Does not own:** Business meaning of pitch/slice fields.

**Key invariants**

- Only successful SOR transition commits advance revision.
- Illegal actor / failed guard / failed SOR → structured rejection; never report success if SOR was required and not durable.
- `draft_local` does not block transitions; `transition_pending` and `conflict` do.
- Dual-write of plan artifacts in one SOR commit per transition.

**Relationships:** Guards all mutators. Persists via Git SOR. Orientation priority 1 when dirty is pending/conflict.

### 5.8 Orientation (application facade BC)

**Purpose:** Single decision-ready WorkOrder instead of CRUD getters.

**Owns:** `orient` pure read; closed WorkOrder action enum; closed priority order; pack/warnings/recovery projection shape.

**Does not own:** Mutating authority; inventing bets/arms/claims as side effects of reads.

**Key invariants**

- Exactly one WorkOrder per `orient`.
- Priority order is closed (dirty → expired claim → session → armed → blocking approval → await → empty backlog → propose bet → ADR wait → shaping/idle).
- No implicit `git fetch`.

**Relationships:** Projects all core + Knowledge + PlanIntegrity state. Host supplies actor/session for subsequent mutators; Orientation itself may omit actor on reads.

### 5.9 Host partner (external)

**Purpose:** Pair MCP with identity injection and commit policy so agents cannot spoof human edges or ignore trailer/hygiene rules.

**Owns (outside RepoPlan):** Inject `actor` and `session_id`; reject wrong trailers; reject non-hygiene product commits when no active bet; trust-the-host for local stdio.

**Does not own:** RepoPlan SOR writes (MCP/PlanIntegrity).

### 5.10 Git SOR (infrastructure)

**Purpose:** Plaintext, reviewable source of record under `.circleai/`.

**Owns:** Layout (`manifest.json`, `plan.json`, pitches, adrs, decisions, approvals); commit as durability barrier; last SOR git SHA recorded with revision.

**Does not own:** Domain decisions; publish (human push).

---

## 6. Ownership matrix (acceptance check)

| Question | Owner |
|----------|-------|
| Pitch shaping (`intent` → `shaped`)? | **Betting** |
| Human arming next slice? | **Dispatch** |
| Trailer evidence + `complete_slice`? | **Execution** |
| ADR create (propose → human yes → file)? | **Consent** (gate) + **Knowledge** (registry on approve) |
| Revision conflict / stale revision? | **PlanIntegrity** |
| What should I do next? | **Orientation** |
| Why did we pass this bet? | **ProcessMemory** |
| Wrong actor / spoofed human? | **Host partner** (injection) + BC actor guards |

---

## 7. Aggregate and tactical sketch

### Consistency root

```text
RepoPlan (revision)
  ├── Betting: pitch queue, pitches, derived bet
  ├── Consent: approvals
  ├── Dispatch: pacing substate (on active pitch)
  ├── Execution: slice backlog, slices, session claim
  ├── Knowledge: ADR registry
  ├── ProcessMemory: decision log stream
  └── PlanIntegrity: dirty, dirty_reason, content hashes / last SOR SHA
```

**Must not be split across independent revision boundaries**

- Active pitch + Dispatch state
- Armed slice id + Slice claim + SessionClaim
- Blocking Approval pending + Dispatch arm eligibility
- Dirty conflict/pending + any durable mutator

### Value objects / records (indicative)

| VO / record | Context |
|-------------|---------|
| `queue_position`, pitch field set | Betting |
| Approval kind + outcome | Consent |
| Armed `slice_id` | Dispatch |
| `blocked_reason`, trailer evidence SHA, lease TTL | Execution |
| ADR status + supersedes link | Knowledge |
| Decision log entry id + utc stamp | ProcessMemory |
| `revision`, `dirty`, `dirty_reason`, recovery steps | PlanIntegrity |
| WorkOrder action + args + pack | Orientation |

### Projections vs entities

- **Bet** — derived fact in Betting, not a free-standing aggregate.
- **WorkOrder** — read model / projection in Orientation, not persisted as authority.
- **Dirty** — PlanIntegrity sync class, not a business entity like Pitch/Slice.

---

## 8. Key domain events

Events are named outcomes of normative transitions (for later design/event catalogs). They are not additional process rules.

| Event | Source BC | Typical trigger |
|-------|-----------|-----------------|
| `PitchCreated` / `PitchPatched` | Betting | `pitch_upsert` |
| `PitchMarkedShaped` | Betting | `pitch_mark_shaped` |
| `PitchQueueReordered` | Betting | `pitch_reorder` (especially when next-bet target changes) |
| `GateProposed` | Consent | `propose_gate` |
| `BetApproved` / `BetPassed` / `BetReshapeRequested` | Consent → Betting | `resolve_gate` on kind=bet |
| `ShipApproved` / `CutApproved` | Consent → Betting | `resolve_gate` on ship/cut |
| `GateRejected` | Consent | reject on ship/cut/ADR |
| `DispatchArmed` / `DispatchDisarmed` | Dispatch | `arm_dispatch` |
| `SliceClaimed` | Execution | `start_slice` |
| `SliceCompleted` | Execution | `complete_slice` |
| `SliceAbandoned` / `SliceReturnedToOpen` | Execution | `fail_fast(abandon_claim)` |
| `SliceSplit` / `SliceBlocked` / `SliceUnblocked` | Execution | split / blocked / unblock |
| `BetReplanned` | Betting + Execution | `replan_bet` |
| `ReshapeActiveProposed` | Execution → Consent | `fail_fast(reshape_active)` |
| `AdrAccepted` / `AdrDeprecated` / `AdrSuperseded` | Knowledge | ADR resolve approve |
| `DecisionRecorded` | ProcessMemory | required append points |
| `DraftLocal` / `TransitionPending` / `SorCommitted` | PlanIntegrity | soft draft / begin / success |
| `DirtyConflicted` | PlanIntegrity | stale_revision or merge_conflict |
| `TreeRepaired` | PlanIntegrity | human `fix_tree` / escape hatch |
| `LeaseExpired` / `LeaseReclaimed` | Execution | TTL / reclaim |
| `WorkOrderProjected` | Orientation | `orient` (application event; optional) |

---

## 9. Context map

```mermaid
flowchart LR
  Host[HostPartner]
  MCP[MCP_PublishedLanguage]
  RepoPlan[RepoPlan_Modules]
  Git[.circleai_GitSOR]
  ShapeUp[ShapeUp_Postgres_Obsolete]

  Host -->|upstream identity and enforcement| MCP
  MCP -->|application API WorkOrder tools| RepoPlan
  RepoPlan -->|downstream persistence| Git
  ShapeUp -.->|migration deferred not runtime| RepoPlan
```

| Relationship | Pattern | Notes |
|--------------|---------|-------|
| Host → MCP | Upstream / Conformist (v1) | Trust-the-host for `actor` and `session_id`; MCP rejects illegal actor |
| MCP ↔ domain modules | Published language | Tool names = transitions; WorkOrder = closed projection language |
| PlanIntegrity → Git | Downstream SOR | Git commit is durability barrier; one SOR commit per applied `file_bundle` |
| Knowledge / Betting → Consent | Shared kernel (in-process) | Same Approval model; kind-specific effects |
| Execution → Dispatch | Customer/Supplier (in-process) | Execution cannot claim without Dispatch arm |
| Orientation → all modules | Open host service / facade | Read-only composition of machine state |
| Shape Up Postgres → CircleAI | Anticorruption (future) | Predecessor substrate; not runtime partner in v1 |

MCP tools are the published language of the control plane. Prefer rich WorkOrder returns over many getters (SDLC principle).

---

## 10. Story → domain traceability

| User story (SDLC) | Primary BC | Also touches |
|-------------------|------------|--------------|
| Operator confirms a bet | Consent | Betting, ProcessMemory, Dispatch |
| Human arms the next slice | Dispatch | Orientation, Consent (blocking) |
| Agent shapes intent into a pitch | Betting | Orientation, Execution (optional backlog) |
| Agent proposes ADR; human decides | Consent + Knowledge | ProcessMemory, Orientation |
| Agent runs one slice; separate SOR | Execution | Dispatch, PlanIntegrity, Host |
| Human publishes by pushing | Host partner | Git SOR (publish, not domain mutator) |
| Empty backlog fills a gap | Dispatch + Execution | Betting (envelope), Consent if stretch |
| Agent fails mid-slice | Execution | Dispatch, ProcessMemory |
| Blocked slice unblocks | Execution | ProcessMemory |
| Mid-bet discovery triggers replan | Betting + Execution | Knowledge (optional ADR), Dispatch |
| No active bet — shaping only | Dispatch (`idle_no_bet`) | Betting, Knowledge, Host hygiene |
| New session restores plan from git | Orientation | PlanIntegrity, Git SOR |
| Concurrent mutation conflict | PlanIntegrity | Orientation (`orient_reload`) |
| Approval wait does not invent build | Consent | Orientation, Dispatch |
| Ship closes bet | Consent + Betting | Dispatch, Execution leftovers |
| Expired lease recovery | Execution | Orientation |
| Cut with unfinished slices | Consent + Betting | Execution |
| Ship with leftover open slices | Consent + Betting | Execution (supersede) |

---

## 11. Canonical loop in domain terms

```text
Consent: resolve_gate(bet, approve)     → Betting: Pitch active
                                        → Dispatch: await_dispatch
Dispatch: arm_dispatch (human)          → Dispatch: dispatch_armed
Execution: start_slice (agent)          → Slice claimed; SessionClaim active
Agent: product commit(s) + trailer
Execution: complete_slice               → Slice done
PlanIntegrity: SOR commit               → revision++
Dispatch: await_dispatch (never armed)
Orientation: next WorkOrder
Host: human push (publish) when ready
```

---

## 12. Out of scope / next design docs

Deferred (see SDLC Implementation contract and Open implementation notes):

- Exact JSON/markdown serialization for `plan.json`, pitches, ADRs, approvals
- MCP packaging and install path for companion git hook / CI
- CLI UX for human `resolve_gate` / `arm_dispatch`
- Optional sealed vault, ADR auto-resolve allowlists, capacity dial, harder publish gate
- Shape Up Postgres → `.circleai/` migration

Suggested follow-ons under `docs/design/`:

- Per-BC tactical models (entities, invariants, transition catalogs)
- WorkOrder / MCP API design
- `.circleai/` SOR format design
- Host enforcement contract

---

## 13. Summary

CircleAI’s problem space is a **HITL bet-driven control plane** with one RepoPlan consistency root. The correct domains are:

| Kind | Domains |
|------|---------|
| **Core** | Betting, Consent, Dispatch, Execution |
| **Supporting** | Knowledge, ProcessMemory, PlanIntegrity |
| **Facade** | Orientation |
| **External / infra** | Host partner, Git SOR |

SessionClaim folds into Execution. Bet folds into Betting as a derived fact. Approval is its own Consent context because Betting and Knowledge share the gate mechanism. Orientation is the WorkOrder facade, not a mutating subdomain. Predecessor Shape Up concepts left in “Explicitly out” are not CircleAI domains.
