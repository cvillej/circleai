# CircleAI agent and host rules

**Start here:** [agent-intro.md](agent-intro.md) — onboarding for Cursor and other MCP agents.

Operational rules for coding agents and host pairing. Normative authority: [circleai-sdlc.md](circleai-sdlc.md).

## Before product work

1. **MUST** call `orient` before starting product implementation.
2. Follow the returned **WorkOrder** action exactly — one WorkOrder per `orient`.
3. Include `actor=agent` on every mutating MCP call; include `session_id` on session tools (`start_slice`, `complete_slice`, `fail_fast`).

## Human-only edges (agents MUST NOT)

Agents MUST NOT call these MCP tools (or human CLI equivalents):

- `arm_dispatch` — human arms dispatch pacing
- `resolve_gate` — human consent on Approvals (bet, ship, cut, ADR)
- `issue_accept` — human accepts a requested issue
- `issue_complete` — human completes an accepted issue

The host MUST NOT allow agent tooling to spoof `actor=human`.

## Session work

- **MUST NOT** call `start_slice` unless the WorkOrder action is `start_slice` (Dispatch is armed).
- After `start_slice`, implement the claimed slice; close with `complete_slice` (product commit + `CircleAI-Slice` trailer) or `fail_fast` per SDLC.
- At most one claimed slice repo-wide in v1.

## Issues (supporting store)

Issues live in Postgres schema `circleai` (3NF). They are **orthogonal** to RepoPlan bet/slice dispatch.

Agents MAY:

- `issue_create` — report a bug or request a change/feature
- `issue_list` / `issue_get` — read issue status

Agents MUST NOT:

- `issue_accept` / `issue_complete`

Issue lifecycle does not write to `.circleai/`. If Postgres is unavailable, issue tools fail with a structured error; RepoPlan tools (`orient`, slice work) still work.

## RepoPlan SOR

Authoritative plan state is **git only** under `.circleai/`:

- Pitches, slices, approvals, dispatch, ADRs, decision log, revision/manifest
- Never treat Postgres as **authoritative** plan state (MCP may use a non-authoritative working cache; see [sync-impl.md](../sync-impl.md))

### Apply protocol (sync pivot — see sync-impl.md S00/S12)

When mutating tools return a `file_bundle`:

1. Write each returned path under `.circleai/` **exactly** (match `sha256` in the bundle).
2. If `commit_reminder` is present (durable transitions), run the suggested SOR commit after saving files.
3. Do not hand-edit `.circleai/` outside the returned bundle in normal flow.

**`commit_reminder` templates (locked):**

| `apply_mode` | Reminder |
|--------------|----------|
| `soft_draft` | Save the returned `.circleai/` files to the repo working tree. No SOR commit required yet. |
| `durable_transition` | Save the returned `.circleai/` files, then commit them: `git add .circleai && git commit -m "<suggested_commit_message>"` |

Postgres holds a **non-authoritative working store** (MCP-internal cache for fast transitions and crash recovery). Authoritative RepoPlan state remains in git only.

Agents MAY use draft/shaping tools (`pitch_upsert`, `backlog_upsert`, `propose_gate`, etc.) per SDLC actor rules. Agents MUST NOT self-authorize bets, ship/cut, or ADR status.

## Host enforcement

Pair MCP with git hook and/or CI checks. Install locally:

```bash
uv run circleai hooks install
```

The commit-msg hook enforces:

- **Wrong trailer:** product commits with `CircleAI-Slice` must match the claimed slice id.
- **No active bet:** non-hygiene product edits are rejected (default hygiene: `docs/**`, root `*.md`; pure `.circleai/` SOR commits always allowed).
- Intermediate product commits may omit the trailer; MCP `complete_slice` still validates evidence.

Hook and CI share the same Python validation library (`circleai.host_enforcement`).

## Human CLI (reference)

Humans use `circleai` with `actor=human` injected:

```bash
uv run circleai orient
uv run circleai arm-dispatch --expected-revision <n>
uv run circleai resolve-gate --expected-revision <n> --approval-id <id> --resolution approve
uv run circleai issue accept <uuid>
uv run circleai issue complete <uuid>
```

## MCP setup

See [install-configure-use.md](install-configure-use.md) for install, Cursor MCP wiring, the human path, first-use walkthrough, and automated testing research.

Quick reference: stdio server, one instance per git working tree; `cwd` is the **target repo under control**, not CircleAI source code.

```bash
uv run circleai-mcp
```

Example Cursor config: [examples/mcp.cursor.json](examples/mcp.cursor.json).

## Further reading

- [agent-intro.md](agent-intro.md) — first-contact agent guide (Cursor pack, WorkOrder loop, apply protocol)
- [install-configure-use.md](install-configure-use.md) — install, configure, first use, MCP testing
- [circleai-sdlc.md](circleai-sdlc.md) — transition tables and WorkOrder priority
- [design/infra.md](design/infra.md) — stack and developer loop
- [../README.md](../README.md) — quick start
