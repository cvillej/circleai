# CircleAI C4 Design

Architectural views for the v1 CircleAI control plane. Levels included: **System Context**, **Container**, and **Component**. Code-level diagrams are deferred until package layout exists.

**Normative process:** [circleai-sdlc.md](../circleai-sdlc.md)  
**Domain map:** [ddd.md](./ddd.md)

This document does not invent process rules. State machines and transition tables in the SDLC remain authoritative. Component boundaries follow DDD bounded contexts as in-process modules inside one `RepoPlan` consistency root.

---

## 1. Purpose and scope

CircleAI is a bet-driven, HITL software development lifecycle for coding agents. The software system is a **per-repo MCP server** that mediates a **RepoPlan** in git: agents receive a **WorkOrder**, implement or wait on a human gate, and close with evidence. Humans consent (Approvals), arm dispatch, and publish via push. The host pairs MCP with actor/session injection and git hook / CI enforcement.

| In scope | Out of scope |
|----------|--------------|
| Context, Container, Component views for v1 | C4 Code diagrams |
| Mapping people, MCP, host, git SOR | Exact packaging names / install paths |
| Traceability to DDD BCs and SDLC concerns | JSON Schema files |
| Single working-tree writer assumption | Multi-tenant remote auth |
| Shape Up Postgres as obsolete note only | Live Shape Up DB as a container |

---

## 2. Level 1 — System Context

Who uses CircleAI, and which external systems it depends on.

```mermaid
flowchart TB
  Human[Human]
  AgentRuntime[AgentRuntime]
  CircleAI[CircleAI]
  GitRepo[GitRepo]
  Host[Host]

  Human -->|"consent arm_dispatch publish"| CircleAI
  Human -->|"push product and SOR"| GitRepo
  AgentRuntime -->|"orient WorkOrder transitions"| CircleAI
  AgentRuntime -->|"product commits with trailer"| GitRepo
  CircleAI -->|"SOR transition commits under .circleai"| GitRepo
  Host -->|"inject actor session_id"| CircleAI
  Host -->|"hook CI trailer hygiene"| GitRepo
  Human -->|"thin CLI as human actor"| Host
  AgentRuntime -->|"MCP client via host pairing"| Host
```

### People and systems

| Element | Type | Responsibility |
|---------|------|----------------|
| **Human** | Person | Resolve Approvals (`resolve_gate`); `arm_dispatch`; review and **push** (publish); escape-hatch repair of `.circleai/` when needed |
| **Agent runtime** | Person / software user | Shape pitches, propose gates, claim armed slices, implement product work, `complete_slice` / `fail_fast`; never fire human-only edges |
| **CircleAI** | Software system | Validate role-gated transitions; project one WorkOrder; mediate RepoPlan SOR writes |
| **Git repo** | External system | Source of record for product tree and plaintext `.circleai/` plan; durability barrier is git commit |
| **Host** | External system | IDE/CLI/runtime pairing: inject `actor` and `session_id`; git hook / CI companion that MCP alone cannot replace |

### Relationships (edge language)

| From → To | Interaction |
|-----------|-------------|
| Human → CircleAI | Consent and dispatch via MCP tools with `actor=human` (usually through Host CLI) |
| Agent → CircleAI | `orient` and agent-legal mutators with `actor=agent` + `session_id` |
| CircleAI → Git | Read working tree / HEAD; write `.circleai/` and commit SOR transitions |
| Agent → Git | Product commits; at least one post-claim commit carries `CircleAI-Slice: <id>` |
| Human → Git | Publish by push; may repair tree under escape hatch |
| Host → CircleAI | Trust-the-host identity injection for local stdio (v1) |
| Host → Git | Reject wrong trailers / non-hygiene product commits per policy |

**Obsolete partner (not on the runtime diagram):** Shape Up Postgres is a predecessor substrate. Migration is deferred; it is not a live System Context dependency for CircleAI v1.

---

## 3. Level 2 — Container

Runtime and storage units for **one git working tree**. v1: one MCP server per working tree (root = git toplevel); stdio transport; single working-tree writer for transitions.

```mermaid
flowchart TB
  subgraph people [People]
    Human[Human]
  end

  subgraph runtime [Runtime]
    AgentRuntime[AgentRuntime]
    HostPairing[HostPairing]
    McpServer[CircleAiMcpServer]
  end

  subgraph store [Store]
    GitTree[GitWorkingTree]
  end

  Human --> HostPairing
  AgentRuntime -->|"MCP client"| HostPairing
  HostPairing -->|"stdio actor session_id"| McpServer
  McpServer -->|"read write SOR commit"| GitTree
  AgentRuntime -->|"product commits"| GitTree
  HostPairing -->|"git hook CI"| GitTree
  Human -->|"git push publish"| GitTree
```

### Containers

| Container | Kind | Technology constraints (v1) | Responsibility |
|-----------|------|----------------------------|----------------|
| **CircleAI MCP server** | Process | Local **stdio**; one instance per working tree | Guard checks; apply machine effects; SOR commits as configured committer; return WorkOrders / structured rejections |
| **Host pairing** | Process / plugins | Thin human CLI; agent MCP client; git hook and/or CI | Inject `actor` and `session_id`; prevent agent spoof of `actor=human`; enforce trailer/hygiene policy |
| **Agent runtime** | Process | Host-provided stable `session_id` as claim `holder` | Implement slices; create product commits; call agent-legal MCP tools |
| **Git working tree** | Data store | Plaintext `.circleai/` + product files | Persist RepoPlan SOR and product history; not a running process |

Host pairing is one logical container even if shipped as CLI + hook + IDE integration. It is the SDLC **host** partner, not part of the domain model inside MCP.

### Container responsibilities (detail)

**CircleAI MCP server**

- Pure read: `orient` → exactly one WorkOrder (no implicit `git fetch`)
- Mutators: named transitions (`arm_dispatch`, `start_slice`, `complete_slice`, `fail_fast`, `propose_gate`, `resolve_gate`, pitch/backlog/ADR tools, …)
- Optimistic concurrency via `expected_revision`
- Policy A: product evidence commit and SOR transition commit stay separate
- Policy B: `unpushed_commits` may warn; does not hard-block next arm

**Host pairing**

- Human CLI wrappers call the same MCP tools with `actor=human`
- Agent path always `actor=agent` + session id
- Hook/CI: reject wrong `CircleAI-Slice` id; when no active bet, reject non-hygiene product commits; allow pure `.circleai/` MCP control commits

**Agent runtime**

- Target loop around implementation after human arm: `orient` → `start_slice` → implement → product commit(s) → `complete_slice` (≤3 agent tool calls on the happy path)

**Git working tree**

```text
.circleai/     # RepoPlan SOR (manifest, plan, pitches, adrs, decisions, approvals)
product tree   # application code and other repo content
```

### Key flows (container view)

**Canonical implementation loop**

```text
Human  --resolve_gate(bet,approve)-->  MCP  --SOR-->  Git
Human  --arm_dispatch-------------->  MCP  --SOR-->  Git
Agent  --start_slice--------------->  MCP  --SOR-->  Git
Agent  --product commit + trailer-->  Git
Agent  --complete_slice------------>  MCP  --SOR-->  Git
Human  --push (publish)------------>  Git remote
```

**Gate path**

```text
Agent  --propose_gate-->  MCP  --SOR-->  Git
Human  --resolve_gate-->  MCP  --SOR-->  Git
Agent  --orient-------->  MCP  --WorkOrder-->  Agent
```

---

## 4. Level 3 — Components (MCP server)

In-process modules inside **CircleAI MCP server**. These map to DDD bounded contexts. They are **not** separate deployables and share one `RepoPlan` + monotonic `revision`.

```mermaid
flowchart TB
  TransitionApi[TransitionApi]
  Orientation[Orientation]
  Betting[Betting]
  Consent[Consent]
  Dispatch[Dispatch]
  Execution[Execution]
  Knowledge[Knowledge]
  ProcessMemory[ProcessMemory]
  PlanIntegrity[PlanIntegrity]
  GitSorAdapter[GitSorAdapter]

  TransitionApi --> Orientation
  TransitionApi --> Betting
  TransitionApi --> Consent
  TransitionApi --> Dispatch
  TransitionApi --> Execution
  TransitionApi --> Knowledge
  TransitionApi --> PlanIntegrity

  Orientation --> Betting
  Orientation --> Consent
  Orientation --> Dispatch
  Orientation --> Execution
  Orientation --> Knowledge
  Orientation --> PlanIntegrity

  Betting --> Consent
  Knowledge --> Consent
  Execution --> Dispatch
  Dispatch --> Betting

  Betting --> PlanIntegrity
  Consent --> PlanIntegrity
  Dispatch --> PlanIntegrity
  Execution --> PlanIntegrity
  Knowledge --> PlanIntegrity

  Betting --> ProcessMemory
  Consent --> ProcessMemory
  Dispatch --> ProcessMemory
  Execution --> ProcessMemory
  Knowledge --> ProcessMemory

  PlanIntegrity --> GitSorAdapter
  Orientation --> GitSorAdapter
```

### Component catalog

| Component | DDD BC | Responsibility |
|-----------|--------|----------------|
| **TransitionApi** | Published language (MCP tools) | Decode tool calls; require host-injected `actor` / `session_id` where mandated; return success envelopes or structured rejections |
| **Orientation** | Orientation | Pure read composition; closed WorkOrder priority; pack/warnings/recovery projection |
| **Betting** | Betting | Pitch queue; pitch lifecycle; derived Bet; envelope / replan rules |
| **Consent** | Consent | Approval propose/resolve; blocking vs non-blocking; kind-specific outcomes |
| **Dispatch** | Dispatch | Pacing states; human `arm_dispatch`; never auto-arm/auto-claim after complete |
| **Execution** | Execution | Slice backlog; claim/lease; trailer evidence on `complete_slice`; fail_fast; unblock |
| **Knowledge** | Knowledge | ADR registry after human-approved create; `adr_list` / `adr_get` consult |
| **ProcessMemory** | ProcessMemory | Append-only decision log on required process events |
| **PlanIntegrity** | PlanIntegrity | Dirty / dirty_reason; revision; soft draft vs durable mutator; recovery; escape hatch coordination |
| **GitSorAdapter** | Git SOR (infra) | Load `.circleai/`; verify tree bytes; legacy write/commit only on human `fix_tree` |

### Consistency rule

All mutating components participate in **one** RepoPlan transaction boundary:

- Durable success ⇒ mutator returns `file_bundle`; agent or CLI applies bytes and lands one SOR commit; PlanIntegrity verifies and advances `revision`
- Failed SOR ⇒ `transition_pending` + `dirty_reason=transition_failed` (no false success)
- Revision mismatch / merge conflict ⇒ Dirty `conflict` and Orientation-class reload WorkOrder

Must not be split across independent services or revision counters: active pitch + Dispatch; armed slice + claim + SessionClaim; blocking Approval + arm eligibility; Dirty pending/conflict + any durable mutator.

### Ownership (acceptance)

| Concern | Component |
|---------|-----------|
| WorkOrder projection / `orient` | **Orientation** |
| Human arming (`arm_dispatch`) | **Dispatch** |
| Trailer closeout (`complete_slice`) | **Execution** |
| Pitch shaping | **Betting** |
| Gate propose/resolve | **Consent** |
| ADR file after approve | **Knowledge** (via Consent gate) |
| Stale revision / merge conflict | **PlanIntegrity** |
| `.circleai/` bytes on disk | **GitSorAdapter** |

---

## 5. Cross-cutting deployment notes

| Topic | v1 stance |
|-------|-----------|
| Topology | One MCP server per repo working tree |
| Transport | Local stdio; trust-the-host for actor identity |
| Writers | Single working-tree writer for transitions; multi-clone divergence warned, not auto-merged |
| Publish | Human push of product + SOR commits; not required for local `complete_slice` success |
| Enforcement split | MCP rejects illegal transitions; Host rejects illegal product commits MCP cannot see in time |
| Soft drafts | May leave working tree `draft_local` without SOR commit; durable transitions always commit |
| Escape hatch | Human-only repair path through Host/`actor=human`; agents must not use it in normal flow |

---

## 6. Traceability

### C4 → DDD → SDLC

| C4 element | DDD | SDLC concern |
|------------|-----|--------------|
| System: CircleAI | Product (all BCs) | Per-repo MCP work dispatcher over RepoPlan |
| System: Host | Host partner | Actor/session injection; hook/CI |
| System: Git repo | Git SOR | Plaintext `.circleai/` source of record |
| Container: MCP server | All in-process BCs | Transition catalog + WorkOrder |
| Container: Host pairing | Host partner | Human CLI + agent client + enforcement |
| Container: Agent runtime | Actor `agent` | Session work after arm |
| Container: Git working tree | Git SOR + product evidence | Policy A dual commits; Policy B unpushed warn |
| Component: Orientation | Orientation | RepoPlan control / `orient` |
| Component: Betting | Betting | Pitch machine + queue |
| Component: Consent | Consent | Approval machine |
| Component: Dispatch | Dispatch | Dispatch control machine |
| Component: Execution | Execution | Slice + SessionClaim machines |
| Component: Knowledge | Knowledge | ADR machine |
| Component: ProcessMemory | ProcessMemory | Decision log |
| Component: PlanIntegrity | PlanIntegrity | Dirty machine + revision |
| Component: GitSorAdapter | Git SOR | Layout + SOR commit protocol |
| Component: TransitionApi | MCP published language | Tool surface ≡ named transitions |

### People → authority classes

| Person / runtime | Primary authority classes |
|------------------|---------------------------|
| Human (via Host) | Consent, Dispatch, Publish, escape hatch |
| Agent runtime | Draft, Session work, propose gates |
| MCP server | Mediation (guards, effects, SOR, WorkOrder) |
| Host | Enforcement + identity injection |

---

## 7. Out of scope / next design docs

Deferred:

- C4 Code (classes, modules on disk, language package layout)
- Exact JSON/markdown schemas for `plan.json` and related files
- Packaging name and install path for MCP and companion hook/CI
- CLI UX polish details
- Shape Up Postgres → `.circleai/` migration design
- Optional later: sealed vault, ADR auto-resolve allowlists, capacity dial, harder publish gate

Suggested follow-ons under `docs/design/`:

- SOR format / file layout design
- MCP tool and WorkOrder schema design
- Host enforcement contract
- Per-BC tactical models (entities and transition catalogs)

---

## 8. Summary

| C4 level | CircleAI picture |
|----------|------------------|
| **Context** | Human + Agent use CircleAI; Host injects identity/enforcement; Git holds product + `.circleai/` SOR |
| **Container** | Stdio MCP server + Host pairing + Agent runtime + Git working tree (one tree, one writer) |
| **Component** | TransitionApi and Orientation over Betting, Consent, Dispatch, Execution, Knowledge, ProcessMemory, PlanIntegrity, GitSorAdapter |

Arming lives in **Dispatch**; trailer closeout in **Execution**; “what next?” in **Orientation** — matching [ddd.md](./ddd.md).
