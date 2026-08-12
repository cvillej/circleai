# Install, configure, and use CircleAI

Operator playbook for running CircleAI with Cursor (or another MCP host). Agent onboarding: [agent-intro.md](agent-intro.md). For agent rules, see [agent-circleai.md](agent-circleai.md). For normative transitions, see [circleai-sdlc.md](circleai-sdlc.md).

---

## Mental model

CircleAI is a **per-repo control plane**. The MCP server reads RepoPlan from `.circleai/`, returns `file_bundle` bytes on mutators, and verifies agent apply. The agent or host writes `.circleai/` and runs SOR git commits. Agents do **not** need to know how CircleAI is implemented — they call MCP **tools** and follow the returned **WorkOrder**.

Cursor does not connect to a server you start manually. For stdio MCP it **spawns** the server process and talks to it over stdin/stdout:

```text
Cursor agent  --MCP tools-->  circleai-mcp process  --read/verify-->  .circleai/ in target repo
     |                              ^
     +---- writes .circleai/ + product files --+  (same working tree; agent applies file_bundle)
```

### What `cwd` means (not "point the agent at CircleAI code")

The `cwd` in your MCP config is for the **server process**, not for teaching the agent the CircleAI source tree. It answers: *which git repo is this control plane for?*

| You are doing | MCP `cwd` should be |
|---------------|---------------------|
| Using CircleAI on some app repo | That app's git root |
| Dogfooding CircleAI on this repo | This repo's git root |

You can override with `CIRCLEAI_REPO_ROOT` if the process cwd is not the target repo.

```mermaid
flowchart LR
  Agent[Cursor_agent] -->|"MCP tools"| Server[circleai_mcp]
  Server -->|"git SOR"| Plan[".circleai/"]
  Agent -->|"edits product files"| Repo[target_repo]
  Server --> Repo
  Human[Human_CLI] -->|"actor=human"| Server
```

**One server instance per git working tree.** Each repo under control gets its own MCP entry (or its own `CIRCLEAI_REPO_ROOT`).

---

## Install

### Prerequisites

- Python 3.12+
- [uv](https://docs.astral.sh/uv/) package manager
- Git
- Docker (optional; brings up **Postgres** and the **local observability stack** — Loki, Tempo, Grafana, Alloy)

### Steps

From the CircleAI checkout (or wherever `circleai-mcp` is installed):

```bash
cp .env.example .env
docker volume create docker_circleai_pgdata   # first time only
docker compose --env-file .env -f docker/compose.yml up -d   # Postgres + observability
uv sync --extra dev
uv run alembic upgrade head                                    # working store + issues schema
uv run circleai hooks install                                  # trailer/hygiene hook
```

**Postgres is required for agent work.** `DATABASE_URL` powers the MCP working store and issues schema. Mutators reject without it. `orient` can run read-only without Postgres for a smoke check, but shaping, claims, and apply need Compose up and `uv run alembic upgrade head`.

First-time Docker volume (if `docker compose up` fails on missing volume):

```bash
docker volume create docker_circleai_pgdata
```

### Git hooks

Hooks enforce companion policy that MCP alone cannot:

- Wrong `CircleAI-Slice` trailer → reject
- No active bet → reject non-hygiene product paths (default: `docs/**`, root `*.md`)
- Pure `.circleai/` SOR commits always allowed

Install once per clone:

```bash
uv run circleai hooks install
```

---

## Configure Cursor MCP

### 1. Add the server entry

Copy [examples/mcp.cursor.json](examples/mcp.cursor.json) into your Cursor MCP settings (or merge into your existing config). Set `cwd` to the **absolute path of the repo under control**:

```json
{
  "mcpServers": {
    "circleai": {
      "command": "uv",
      "args": ["run", "circleai-mcp"],
      "cwd": "/absolute/path/to/your/repo",
      "env": {
        "DATABASE_URL": "postgresql+psycopg://circleai:circleai@localhost:15433/circleai"
      }
    }
  }
}
```

If CircleAI is installed in a different checkout than the target repo, point `command`/`args` at that install but keep `cwd` on the **target repo**. Set `DATABASE_URL` in MCP `env` (see example above). CircleAI also loads `<circleai-checkout>/.env` when present via pydantic-settings.

### 2. Environment variables

| Variable | Purpose |
|----------|---------|
| `CIRCLEAI_REPO_ROOT` | Override git toplevel when process cwd is not the target repo |
| `CIRCLEAI_GIT_COMMITTER_NAME` / `CIRCLEAI_GIT_COMMITTER_EMAIL` | Identity for `circleai:` SOR commits (defaults: `CircleAI` / `circleai@local`) |
| `CIRCLEAI_LEASE_TTL_SECONDS` | SessionClaim TTL (default 4h) |
| `DATABASE_URL` | Postgres working store + issues; **required** for MCP mutators (`circleai-mcp` exits if unset) |
| `CIRCLEAI_LOG_LEVEL` | Root/app log level (default `INFO`; set `DEBUG` while diagnosing) |
| `CIRCLEAI_LOG_DIR` | Directory for rotating JSONL log files (default `<repo>/logs`; Alloy scrapes this path) |
| `CIRCLEAI_LOG_TO_STDERR` | Mirror structured logs to stderr (default `true`; never stdout on stdio MCP) |
| `CIRCLEAI_LOG_MCP_PAYLOAD` | When `true` and level is `DEBUG`, log redacted MCP tool arg summaries (default `false`) |
| `CIRCLEAI_OTEL_ENABLED` | Export OpenTelemetry spans to Alloy/Tempo (default `true`) |
| `CIRCLEAI_OTEL_ENDPOINT` | OTLP HTTP endpoint for spans (default `http://localhost:4318`) |

Full comments and defaults: [`.env.example`](../.env.example). Architecture: [design/infra.md](design/infra.md).

`actor` and `session_id` are **not** env vars — the host passes them on each MCP tool call.

### 3. Agent apply protocol

When `DATABASE_URL` is configured, durable and soft-draft mutators always return a **`file_bundle`** in the MCP/CLI response: repo-relative paths under `.circleai/`, exact UTF-8 content, and per-file `sha256`. The calling host or agent must:

1. **Write exact bytes** to the repo working tree (no hand-edits outside the bundle).
2. **Commit SOR** when `commit_reminder` is present (durable transitions): `git add .circleai && git commit -m "<suggested_commit_message>"`.
3. Call **`orient`** on the next MCP turn so verify-on-load clears `pending_apply`.

Authoritative RepoPlan state remains in git under `.circleai/`. Postgres holds a working store only — it is not plan authority. See [agent-circleai.md](agent-circleai.md) for the full agent rules.

**Human CLI host helper:** `resolve-gate` and `arm-dispatch` accept `--apply-bundle` (default **on**) to write returned files locally. Use `--no-apply-bundle` to print the envelope only. The CLI does not run SOR commits; follow `commit_reminder` manually when shown.

### 4. Trust-the-host identity

Mutating MCP tools require `actor` (`human` \| `agent`). Session tools (`start_slice`, `complete_slice`, `fail_fast`) also require `session_id`. The server validates presence and role; it does not invent identity. The host must not let agents spoof `actor=human`.

### 5. Confirm tools appear

After saving MCP config, restart or reload Cursor. You should see CircleAI tools including:

`orient`, `pitch_upsert`, `pitch_mark_shaped`, `backlog_upsert`, `propose_gate`, `start_slice`, `complete_slice`, `fail_fast`, `adr_list`, `adr_get`, `issue_create`, `issue_list`, `issue_get`, and human-only tools (`arm_dispatch`, `resolve_gate`, `fix_tree`, `issue_accept`, `issue_complete`).

Human-only tools are registered for the human CLI path; agents must not call them successfully with `actor=agent`.

---

## Observability

CircleAI emits **OpenTelemetry spans** (primary per-request signal) and **structured JSON logs** (warnings, errors, DEBUG). These are separate from the RepoPlan **decision log** in `.circleai/decisions/` (business/HITL audit in git).

Bring up Postgres and the observability stack from the repo root (same command as Install):

```bash
docker compose --env-file .env -f docker/compose.yml up -d
```

The MCP server runs on the **host** (stdio to Cursor). Compose aggregates logs and traces only — do not run `circleai-mcp` in Docker for observability.

| Service | Host port | Purpose |
|---------|-----------|---------|
| Grafana | `3000` | Explore UI (default login `admin` / `admin`) |
| Loki | `3100` | Log query API |
| Alloy OTLP HTTP | `4318` | `CIRCLEAI_OTEL_ENDPOINT` — MCP span export |
| Alloy OTLP gRPC | `4317` | Alternative OTLP transport |
| Alloy UI | `12345` | Alloy health / config UI |

Structured logs are written to `<repo>/logs/circleai.jsonl` (and rotated siblings). Alloy bind-mounts the repo `logs/` directory — run MCP from the **same checkout** whose `logs/` path Compose mounts, or set `CIRCLEAI_LOG_DIR` to that absolute path.

**When to use which backend:**

| Backend | Use for |
|---------|---------|
| **Tempo** (traces) | Per-tool latency, span hierarchy, outcome attributes (`circleai.ok`, `circleai.code`), child spans (DB/git/mutator) |
| **Loki** (logs) | Domain rejection warnings, error stacks, DEBUG detail; join to Tempo via `trace_id` in Grafana |

Enable verbose diagnostics:

```bash
export CIRCLEAI_LOG_LEVEL=DEBUG
# optional: redacted MCP arg summaries when level is DEBUG
export CIRCLEAI_LOG_MCP_PAYLOAD=true
```

Logs go to stderr and JSONL files only — **never stdout** (stdio MCP safety).

### Recipe A — find a tool span in Tempo

1. Ensure the stack is up and `CIRCLEAI_OTEL_ENABLED=true` (default).
2. Run any MCP tool call — for example:

   ```bash
   uv run circleai orient
   ```

   Or invoke tools via Cursor MCP or [MCP Inspector](#optional-mcp-inspector).
3. Open Grafana at `http://localhost:3000` → **Explore** → **Tempo** data source.
4. Search recent traces (service `circleai-mcp` or search by span name). Open a trace to see the MCP SDK root span and any child spans.

### Recipe B — find a rejection warning in Loki

1. Ensure the stack is up and logs are flowing to `<repo>/logs/`.
2. Trigger a domain rejection — for example, call a human-only tool with `actor=agent` via MCP Inspector:

   ```text
   arm_dispatch(actor=agent, expected_revision=<n>)
   ```

   Expect `ok:false` with code `illegal_actor` and a warning log event `tool_rejected`.
3. Open Grafana → **Explore** → **Loki** data source.
4. Run LogQL:

   ```logql
   {job="circleai"} | json | event="tool_rejected"
   ```

   Or filter warnings:

   ```logql
   {job="circleai"} | json | level="warning"
   ```

5. Click a log line's `trace_id` to jump to the matching Tempo trace when OTel is enabled.

See [design/infra.md](design/infra.md) for topology and env contract.

---

## Cursor agent pack

For **Cursor agents**, copy or keep this layout in the **repo under control** (the target repo's git root, not only the CircleAI source checkout):

| Asset | Path | Purpose |
|-------|------|---------|
| Agent intro | `docs/agent-intro.md` | Canonical onboarding (portable + Cursor section) |
| Always-on rule | `.cursor/rules/circleai.mdc` | Tiny MUST/MUST NOT every session |
| SOR rule | `.cursor/rules/circleai-sor.mdc` | Loads when `.circleai/**` in context |
| Agent skill | `.cursor/skills/circleai/` | WorkOrder loop; invoke with `/circleai` |
| Agent hooks | `.cursor/hooks.json` + `.cursor/hooks/*.py` | Deny human-only MCP tools; apply reminders |
| Git hook | `.githooks/commit-msg` | Trailer + hygiene — `uv run circleai hooks install` |

### Two hook systems

| Hook | Layer | Install |
|------|-------|---------|
| **Git commit-msg** | Blocks bad git commits | `uv run circleai hooks install` |
| **Cursor agent hooks** | Denies agent MCP calls / injects context | Checked into `.cursor/hooks.json` |

Cursor agent hooks use `beforeMCPExecution` (deny human-only tools) and `postToolUse` / `afterMCPExecution` (apply reminders when `file_bundle` is returned). Debug via Cursor **Hooks** output channel.

### Cloud Agents

Cursor Cloud Agents do **not** run `beforeMCPExecution` / `afterMCPExecution` / `sessionStart` today. Project rules, skills, and git hooks still apply.

### Controlled product repos

Until `circleai cursor install` exists, copy `docs/agent-intro.md`, `.cursor/rules/`, `.cursor/skills/circleai/`, and `.cursor/hooks*` into each repo CircleAI controls. Point MCP `cwd` at that repo.

---

## Configure the human path

Agents cannot self-authorize bets or arm dispatch. A human (via CLI or MCP with `actor=human`) must:

1. **Approve the bet** — `resolve_gate` with `resolution=approve` on a pending bet Approval
2. **Arm dispatch** — `arm_dispatch` when WorkOrder action is `await_dispatch`

The human CLI injects `actor=human`:

```bash
uv run circleai orient
uv run circleai resolve-gate --expected-revision <n> --approval-id <id> --resolution approve
uv run circleai resolve-gate --expected-revision <n> --approval-id <id> --resolution approve --no-apply-bundle
uv run circleai arm-dispatch --expected-revision <n>
uv run circleai issue accept <uuid>
uv run circleai issue complete <uuid>
```

WorkOrder priority ensures `start_slice` is only offered after dispatch is armed. See [circleai-sdlc.md](circleai-sdlc.md) for the full priority list.

---

## First-use walkthrough

This sequence does not require an LLM — you can run it with MCP tool calls or the human CLI plus scripted agent calls.

### 1. Empty repo → shaping

Call `orient`. On a fresh repo you should get a WorkOrder like `pitch_upsert` (no pitches yet).

Agent shapes a pitch:

```text
pitch_upsert(actor=agent, pitch_id="p1", queue_position=0, fields={...})
pitch_mark_shaped(actor=agent, expected_revision=<n>, pitch_id="p1")
backlog_upsert(actor=agent, slices=[{id: "s1", ...}], backlog_order=["s1"])
propose_gate(actor=agent, expected_revision=<n>, kind="bet", target_pitch_id="p1")
```

### 2. Human approves and arms

```bash
uv run circleai resolve-gate --expected-revision <n> --approval-id <id> --resolution approve
uv run circleai arm-dispatch --expected-revision <n>
```

### 3. Agent claims and implements

Call `orient` again — action should be `start_slice`.

```text
start_slice(actor=agent, expected_revision=<n>, slice_id="s1", session_id="<from-work-order>")
```

Implement the slice in the product tree. Create a **product commit** with the suggested trailer:

```text
CircleAI-Slice: s1
```

Then complete:

```text
complete_slice(actor=agent, expected_revision=<n>, slice_id="s1", session_id="<from-work-order-or-claim>")
```

### 4. After complete

Call `orient`. Action should be `await_dispatch` (never auto-armed). Human arms again for the next slice.

---

## Verify installation

### CLI smoke

```bash
uv run circleai orient
```

Expect a structured WorkOrder with `action`, `rationale`, and `revision`.

### MCP smoke (manual)

With Cursor MCP connected, call `orient` and confirm a WorkOrder returns.

### Optional: MCP Inspector

For interactive debugging without an agent, use the [MCP Inspector](https://github.com/modelcontextprotocol/inspector) against the stdio server:

```bash
npx @modelcontextprotocol/inspector uv run circleai-mcp
```

Run from the target repo root (or set `CIRCLEAI_REPO_ROOT`).

### Tool catalog reference

Full tool definitions live in [src/circleai/transition_api/server.py](../src/circleai/transition_api/server.py).

---

## Automated MCP testing (research)

**Implementation work board:** [test-impl.md](../test-impl.md) — phased chunks (T00–T09) for SOR auditor, MCP consumer client, and journey tests.

You can test CircleAI scenarios **without a real LLM agent**. Scenario tests use a **scripted MCP client** that plays human and agent roles by passing `actor=human` or `actor=agent` (plus `session_id` where required). No mock LLM is needed for SDLC correctness.

### What this repo tests today

| Layer | Location | What it covers |
|-------|----------|----------------|
| Handler / domain | `tests/circleai/test_transition_api.py`, `test_contracts.py`, `contract_helpers.py` | SDLC user stories via `handle_*` and `TransitionContext` — bet, arm, start, complete, fail_fast, dirty recovery, issues isolation |
| Server smoke | `test_transition_api.py` | Import server, `--help`, tool name registration |
| Wire protocol | — | **Not yet** — no in-memory `ClientSession` or stdio subprocess tests |

The C14 contract suite is the v1 proof bar. It exercises TransitionApi handlers, not the JSON-RPC framing layer.

### Recommended testing pyramid

```text
                    ┌─────────────────────────┐
                    │  LLM tool-selection     │  optional; flaky; tests model routing
                    │  evals (defer)          │  not CircleAI correctness
                    └─────────────────────────┘
               ┌──────────────────────────────────┐
               │  stdio smoke (1–2 CI tests)      │  packaging, stdout contamination
               └──────────────────────────────────┘
          ┌─────────────────────────────────────────────┐
          │  in-process MCP client (official SDK)       │  list_tools, schemas, call_tool
          └─────────────────────────────────────────────┘
     ┌────────────────────────────────────────────────────────┐
     │  handler / domain tests (existing C14 contracts)     │  deterministic SDLC logic
     └────────────────────────────────────────────────────────┘
```

**Layer 1 — Handler tests (have today).** Fast, deterministic. Reuse `contract_helpers.py` patterns.

**Layer 2 — In-process MCP protocol tests (add next).** The official Python MCP SDK supports in-memory transport — no subprocess, no network:

```python
from mcp.client import Client

from circleai.transition_api.server import create_mcp_server

async with Client(create_mcp_server()) as client:
    tools = await client.list_tools()
    result = await client.call_tool("orient", {})
```

Or pass `create_mcp_server()` directly to `Client` when the SDK exposes the server object. This validates tool discovery, argument schemas, serialization, and the capability handshake — the same path a real host uses, minus stdio.

**Layer 3 — stdio smoke (optional).** Spawn `circleai-mcp` once in CI to catch "works in tests, fails when launched" issues (stdout pollution, missing entrypoint, wrong cwd).

**Layer 4 — LLM evals (defer).** Tests whether a model picks the right tool from natural language. Separate concern from SDLC state-machine correctness.

### Gherkin / BDD without a mock agent

[Gherkin](https://cucumber.io/docs/gherkin/) scenarios describe behavior in plain language. For CircleAI, each step maps to a **scripted tool call**, not to an LLM decision:

```gherkin
Scenario: Happy path one slice
  Given a clean temp git repo with CircleAI MCP
  When the agent shapes pitch "p1" and proposes a bet
  And the human approves the bet and arms dispatch
  And the agent starts the armed slice
  And the agent creates a product commit with the claim trailer
  And the agent completes the slice
  Then orient action is await_dispatch
  And revision has advanced
```

**Recommended stack:** [pytest-bdd](https://pytest-bdd.readthedocs.io/) + thin step definitions over either:

1. **Handlers first (preferred)** — step defs call `handle_*` via `TransitionContext`, reusing C14 helpers. Fastest; already trusted.
2. **Protocol layer** — step defs use the official SDK in-memory client against `create_mcp_server()`. Validates wire protocol in addition to domain logic.

**Optional ecosystem plugins** (evaluate later; not required):

- [pytest-mcp-plugin](https://pypi.org/project/pytest-mcp-plugin/) — stdio/HTTP client fixtures, conformance helpers
- [pytest-mcptest](https://github.com/ndcorder/mcptest) — mock client, snapshot testing, conformance suite

Prefer the official `mcp` SDK first since it is already a dependency and matches our `MCPServer` setup.

### Scripted client roles (the "mock agent")

You do not need a mock LLM. You need a small test helper that plays roles:

| Role | How to simulate |
|------|-----------------|
| Agent | `call_tool(..., actor="agent", session_id="test-session-1")` |
| Human | `call_tool(..., actor="human")` or invoke `handle_*` / human CLI |
| Git evidence | Temp repo fixture + real `git commit` with `CircleAI-Slice` trailer |

Example step mapping:

```python
@when('the human approves the bet and arms dispatch')
def human_approve_and_arm(ctx, human_client):
    human_client.resolve_gate(kind="bet", resolution="approve")
    human_client.arm_dispatch()
```

### Recommended follow-on work

Tracked in [test-impl.md](../test-impl.md) (T00–T09):

1. Keep C14 pytest contracts as the v1 proof bar.
2. Add `PlanAuditor` + `EvidenceAuditor` end-state checks (T01–T03).
3. Add scripted MCP client + protocol smoke (T04–T05).
4. Add three consumer-path journey tests (T06–T08).
5. Defer Gherkin and LLM tool-selection evals.

### External references

- [MCP Python SDK — Testing](https://py.sdk.modelcontextprotocol.io/v1/testing/)
- [MCP Inspector](https://github.com/modelcontextprotocol/inspector) — interactive and CLI-mode protocol debugging
- [pytest-bdd](https://pytest-bdd.readthedocs.io/) — Gherkin scenarios with pytest fixtures

---

## Product releases

CircleAI uses **one lockstep product semver** across the Python package, MCP `serverInfo.version`, and the Cursor plugin at `plugins/circleai/`. The canonical version lives in `src/circleai/_version.py`.

**Terminology:** a **product cut/ship** is not the SDLC **session release** (`fail_fast_release`).

### Check stamps

```bash
uv run circleai release status
uv run circleai release check   # CI-friendly; exits non-zero on drift
```

### Cut a release

```bash
# Preview next patch version
uv run circleai release cut --bump patch --dry-run

# Rewrite stamps, sync plugin pack, then commit + tag when ready
uv run circleai release cut --bump minor --commit --tag
```

Cut updates: `_version.py`, `plugins/circleai/.cursor-plugin/plugin.json`, `.cursor-plugin/marketplace.json`, plugin `mcp.json` (`CIRCLEAI_EXPECTED_VERSION`), and `CHANGELOG.md`. When Postgres is available and you pass `--tag`, the cut is recorded in `circleai.release`.

### Issues and releases

Issues can reference planned or shipped releases:

```bash
uv run circleai release plan 0.2.0
uv run circleai issue create --type bug --title "..." --target-release 0.2.0
uv run circleai issue complete <id> --fixed-in-release 0.2.0
uv run circleai issue list --target-release 0.2.0
```

See [install-impl.md](../install-impl.md) for Cursor plugin distribution.

---

## Further reading

- [install-impl.md](../install-impl.md) — Cursor plugin distribution work board
- [agent-circleai.md](agent-circleai.md) — agent MUST/MUST NOT rules
- [circleai-sdlc.md](circleai-sdlc.md) — state machines and WorkOrder priority
- [design/infra.md](design/infra.md) — stack, env vars, developer loop
- [../README.md](../README.md) — quick start
