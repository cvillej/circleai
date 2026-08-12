# CircleAI agent introduction

Start here if you are a **coding agent** (especially in **Cursor**) registering or using the CircleAI MCP server on a git repo.

CircleAI is a bet-driven, human-in-the-loop (HITL) **work dispatcher** over a **RepoPlan**. You ask what is allowed, receive one **WorkOrder**, implement or wait on a human gate, then close with evidence. Authoritative plan state lives in git under `.circleai/` — never in Postgres.

Normative contract: [circleai-sdlc.md](circleai-sdlc.md). Operational MUST/MUST NOT: [agent-circleai.md](agent-circleai.md).

---

## Your job

1. Call `orient` before any **product implementation** work.
2. Follow the returned WorkOrder **action** exactly — one WorkOrder per `orient`.
3. Send `actor=agent` on every mutating MCP call; send `session_id` on session tools.
4. When mutators return a `file_bundle`, **write those files exactly** and commit SOR when required.
5. Never call human-only tools or spoof `actor=human`.

You do **not** need to know how CircleAI is implemented. You need the MCP tool catalog, this guide, and the WorkOrder loop.

---

## Mental model (5 minutes)

```text
orient → (human arm_dispatch) → start_slice → product commit(s) + trailer
       → complete_slice → apply SOR bundle if returned → orient again → wait or shape
```

| Concept | Meaning |
|---------|---------|
| **RepoPlan** | Pitches, slices, approvals, dispatch, ADRs, decision log — all under `.circleai/` |
| **WorkOrder** | One legal next action: `action`, `args`, `revision`, `pack`, `warnings`, `recovery` |
| **Bet** | Human-approved pitch you may implement slices for |
| **Slice** | One session-sized unit of product work |
| **SOR** | Source of record — committed git state under `.circleai/` |
| **Approval** | Human consent gate (bet, ship, cut, ADR create/deprecate/supersede) |

```mermaid
flowchart LR
  Agent[Agent] -->|"MCP tools"| MCP[CircleAI MCP]
  MCP --> Sor[".circleai/"]
  Agent --> Product[Product files]
  Human[Human] -->|"arm resolve"| MCP
```

**Shape before commit.** Intent and shaped pitches are not build permission. Agents execute only on **bets**.

**One session, one slice.** v1 is repo-wide serial: at most one claimed slice.

**Product vs SOR commits are always separate (policy A).** Never fold `.circleai/` into a product commit.

**Ops logging vs decision log.** Runtime diagnostics (structured logs under `logs/`, traces in Tempo) are for operators debugging MCP behavior — not the RepoPlan decision log under `.circleai/decisions/`. If you need more detail while diagnosing, operators may set `CIRCLEAI_LOG_LEVEL=DEBUG`; see [install-configure-use.md](install-configure-use.md) § Observability and [design/infra.md](design/infra.md).

---

## How MCP supports the SDLC

### WorkOrder dispatcher (not CRUD)

CircleAI exposes **named transitions** and pure reads — not getters/setters for plan fields. After arm, aim for ≤3 tool calls around implementation: `orient` → work tool → close.

Every `orient` returns a **SuccessEnvelope** with a WorkOrder. Do what it says. Do not invent parallel state queries.

### Envelopes

**Success:** `ok: true`, `revision`, optional `work_order`, optional `file_bundle`, `apply_mode`, `commit_reminder`, `suggested_commit_message`.

**Rejection:** structured error — common codes:

| Code | Meaning |
|------|---------|
| `illegal_actor` | Wrong role (e.g. agent called human-only tool) |
| `guard_failed` | Transition preconditions not met |
| `revision_mismatch` | Stale `expected_revision` — re-`orient` |
| `sor_commit_failed` | SOR git commit failed |

### Identity on every mutating call

| Field | When | Value |
|-------|------|-------|
| `actor` | All mutators | `agent` (host-supplied; never spoof `human`) |
| `expected_revision` | Durable mutators | From latest `orient` |
| `session_id` | `start_slice`, `complete_slice`, `fail_fast` | Copy from WorkOrder args (`orient` mints one for `start_slice`; active session uses claim `holder` for complete/fail_fast) |

Reads (`orient`, `adr_list`, `adr_get`, `issue_list`, `issue_get`) may omit `actor`.

### Host companions

MCP alone cannot stop arbitrary file edits. Pair with:

- **Git commit-msg hook** — `uv run circleai hooks install` (trailer + hygiene)
- **Cursor agent hooks** — deny human-only MCP tools; remind on `file_bundle` (see [Cursor pack](#cursor-pack))

---

## Hard rules

### MUST

- Call `orient` before product implementation.
- Follow WorkOrder action exactly.
- Send `actor=agent` on mutators; pass `session_id` from WorkOrder args on session tools (do not invent your own for `start_slice`).
- Apply `file_bundle` bytes exactly when returned.
- Commit SOR separately when `commit_reminder` is present.
- Use `CircleAI-Slice: <slice_id>` trailer on the product commit that closes a slice.
- Tell the human when WorkOrder says wait (`await_dispatch`, `wait_for_approval`, etc.).

### MUST NOT

- `arm_dispatch`, `resolve_gate`, `fix_tree`, `issue_accept`, `issue_complete` (human-only).
- `start_slice` unless WorkOrder action is `start_slice`.
- Hand-edit `.circleai/` outside an MCP-returned `file_bundle` (normal flow).
- Fold SOR into product commits.
- Treat Postgres as authoritative plan state.
- Self-authorize bets, ship/cut, or ADR status changes.

---

## WorkOrder action cheat sheet

When `orient` returns `action`, do this:

| Action | Agent behavior |
|--------|----------------|
| `start_slice` | Call `start_slice` with args from WorkOrder (`slice_id`, `expected_revision`, `session_id`) |
| `complete_slice` | Finish product work; product commit with trailer; call `complete_slice` |
| `fail_fast` | Call `fail_fast` with subtype/args from WorkOrder or pack |
| `await_dispatch` | **Stop.** Tell human to `arm_dispatch`. Do not call `start_slice`. |
| `arm_dispatch` | **Stop.** Human-only; you cannot arm. |
| `wait_for_approval` | **Stop** on blocking gate; consult ADRs/shape if pack allows non-blocking work |
| `fill_gap` | Use `backlog_upsert` with `gap_fill=true` per pack args |
| `ready_to_ship` | Propose ship gate or tell human; do not implement new slices |
| `needs_replan` | `fail_fast(replan_bet)` or shaping tools per pack |
| `propose_gate` | Call `propose_gate` with kind/target from args |
| `pitch_upsert` / `pitch_mark_shaped` / `pitch_reorder` / `patch_pitch` | Shaping tools as indicated |
| `backlog_upsert` | Create/reorder slices with explicit backlog order |
| `adr_list` / `adr_get` | Read ADRs for planning context |
| `unblock` | Call `unblock` when slice is blocked and human guidance allows |
| `orient_reload` | Re-`orient`; follow `recovery` / apply pending bundle |
| `retry_transition` | Retry per recovery guidance |
| `fix_tree` | **Stop.** Human-only escape hatch |
| `reclaim_or_abandon` | Follow recovery — reclaim stale claim or abandon |
| `idle` | No implementation; shaping/hygiene/docs only |

If `dirty=true`, read `dirty_reason` and `recovery` before mutating.

---

## Tool catalog (21 tools)

Discover schemas via MCP `tools/list`. Grouped by role:

### Always first

| Tool | Role |
|------|------|
| `orient` | Pure-read WorkOrder projection |

### Session work (agent, after human arm)

| Tool | Role |
|------|------|
| `start_slice` | Claim armed slice; requires `session_id` |
| `complete_slice` | Close slice after product trailer evidence |
| `fail_fast` | Abandon, split, block, replan, reshape — subtypes in SDLC |

### Shaping and planning (agent MAY)

| Tool | Role |
|------|------|
| `pitch_upsert` | Create/update pitch (soft draft OK) |
| `pitch_mark_shaped` | Durable: intent → shaped |
| `pitch_reorder` | Reorder pitch queue |
| `patch_pitch` | Soft single-field patch |
| `backlog_upsert` | Create/reorder open slices |
| `propose_gate` | Propose Approval (bet/ship/cut/ADR*) |
| `unblock` | blocked → open |

### Knowledge (agent read)

| Tool | Role |
|------|------|
| `adr_list` | List ADR summaries |
| `adr_get` | Full ADR document by id |

### Issues — supporting store (agent MAY)

| Tool | Role |
|------|------|
| `issue_create` | Report bug or request change/feature |
| `issue_list` / `issue_get` | Read issue status |

Types: `bug` | `change` | `feature`. Status: requested → accepted → completed (human-driven).

### Human-only (agents MUST NOT)

| Tool | Role |
|------|------|
| `arm_dispatch` | Arm next slice for agent claim |
| `resolve_gate` | Approve/reject/pass/reshape Approvals |
| `fix_tree` | Escape hatch for conflict dirty state |
| `issue_accept` / `issue_complete` | Issue lifecycle |

---

## ADRs

**Consult** during shaping and slice planning:

- WorkOrder `pack` may include ADR summaries
- `adr_list` / `adr_get` for full text

**Create or change status** only through gated flow:

1. Agent: `propose_gate(kind=adr_create|adr_deprecate|adr_supersede, ...)`
2. Human: `resolve_gate(..., resolution=approve|reject)`

Never write ADR files directly. ADRs are **not** checked on `complete_slice` — they inform planning, not closeout.

---

## Issues (bugs, changes, features)

Issues live in Postgres (`circleai` schema). They are **orthogonal** to RepoPlan bet/slice dispatch.

| You want to… | Tool |
|--------------|------|
| Report a bug | `issue_create(type=bug, ...)` |
| Request a change | `issue_create(type=change, ...)` |
| Request a feature | `issue_create(type=feature, ...)` |
| Check status | `issue_list` / `issue_get` |

Filing an issue does **not** create pitch/slice state. Humans accept and complete via CLI or MCP with `actor=human`.

Issue tools return **no** `file_bundle`. If Postgres is down, issue tools fail; RepoPlan tools still work.

---

## Saving files the server returns (critical)

When a mutating tool returns `file_bundle`, you **must** apply it.

### Apply protocol

1. Write each entry under `.circleai/` **exactly** — path, content, per-file `sha256`.
2. Check `apply_mode` and `commit_reminder`.

| `apply_mode` | What to do |
|--------------|------------|
| `soft_draft` | Save files to working tree. **No SOR commit** yet. |
| `durable_transition` | Save files, then: `git add .circleai && git commit -m "<suggested_commit_message>"` |

**Locked reminder text:**

- **soft_draft:** Save the returned `.circleai/` files to the repo working tree. No SOR commit required yet.
- **durable_transition:** Save the returned `.circleai/` files, then commit them: `git add .circleai && git commit -m "<suggested_commit_message>"`

3. Do not hand-edit `.circleai/` outside the bundle in normal flow.
4. Re-`orient` after apply; MCP verifies tree matches pending bundle.

### Product commits (separate)

Closing a slice requires **product** evidence:

```text
CircleAI-Slice: <slice_id>
```

in a product commit message. Intermediate product commits may omit the trailer; `complete_slice` validates final evidence.

When mutating tools return a `file_bundle`, apply exactly as in [agent-circleai.md](agent-circleai.md) § Apply protocol. Do not hand-edit `.circleai/` outside returned bundles in normal flow.

---

## Failure and wait etiquette

| Situation | Do this |
|-----------|---------|
| `revision_mismatch` | Re-`orient`; use new `expected_revision` |
| `illegal_actor` | Do not retry with `actor=human` |
| `guard_failed` | Read rejection; re-`orient`; follow WorkOrder |
| `await_dispatch` | Tell human which slice to arm; wait |
| `wait_for_approval` | Tell human which Approval is pending |
| `dirty` + `apply_failed` | Re-apply bundle or wait for human `fix_tree` |
| Unpushed commits warning | Advisory only in v1 — does not block next arm |

Do not busy-loop tools when the WorkOrder says wait.

---

## Cursor pack

CircleAI ships a **Cursor-first agent pack** in this repo (copy into controlled product repos until `circleai cursor install` exists).

| Asset | Path | Purpose |
|-------|------|---------|
| Always-on rules | `.cursor/rules/circleai.mdc` | Tiny MUST/MUST NOT every session |
| SOR glob rule | `.cursor/rules/circleai-sor.mdc` | Loads when `.circleai/**` in context — no hand-edits |
| Agent Skill | `.cursor/skills/circleai/` | Auto-invokes WorkOrder loop + apply protocol; `/circleai` manual |
| Agent hooks | `.cursor/hooks.json` | Deny human-only MCP tools; inject apply reminders |
| Git hook | `.githooks/commit-msg` | Trailer + hygiene (install: `uv run circleai hooks install`) |

### Two hook systems (do not confuse)

| Hook | Layer | Installed by |
|------|-------|--------------|
| **Git commit-msg** | Blocks bad git commits | `uv run circleai hooks install` |
| **Cursor agent hooks** | Blocks/denies agent tool calls | `.cursor/hooks.json` in repo |

Both are required companions.

### Using in Cursor

- `@docs/agent-intro.md` — pull this guide into chat
- `/circleai` — invoke the CircleAI skill explicitly
- MCP config: [examples/mcp.cursor.json](examples/mcp.cursor.json); `cwd` = target repo root

### Cloud Agents caveat

Cursor **Cloud Agents** do **not** run `beforeMCPExecution` / `afterMCPExecution` / `sessionStart` today. Rules, skills, and git hooks still apply. Do not assume MCP hooks protect cloud agents.

### Other MCP hosts (Claude Desktop, Codex, etc.)

Use this doc + MCP server `instructions` + [agent-circleai.md](agent-circleai.md). You will not get Cursor hooks or glob rules — rely on server rejections and git hooks.

---

## Doc map

| Doc | When to open |
|-----|--------------|
| [agent-intro.md](agent-intro.md) | First contact — you are here |
| [agent-circleai.md](agent-circleai.md) | Operational MUST/MUST NOT, apply protocol |
| [circleai-sdlc.md](circleai-sdlc.md) | Normative state machines and transition tables |
| [install-configure-use.md](install-configure-use.md) | Install, Cursor MCP wiring, first-use walkthrough |
| [design/infra.md](design/infra.md) | Stack and developer loop |
| [../src/circleai/git_sor/LAYOUT.md](../src/circleai/git_sor/LAYOUT.md) | On-disk `.circleai/` layout |
