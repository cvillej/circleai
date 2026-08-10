# CircleAI Infrastructure and Tech Stack

Tech stack choices for implementing the full CircleAI MCP server and its companions. Derived from [circleai-sdlc.md](../circleai-sdlc.md), [ddd.md](./ddd.md), and [c4-design.md](./c4-design.md). Aligns with the existing Python + Docker + Postgres tooling already in this repo where that does not conflict with the CircleAI contract.

**Hard constraint from the SDLC:** RepoPlan **source of record is git** under plaintext `.circleai/`. An external database MUST NOT become CircleAI SOR. Postgres is the preferred RDBMS for supporting and operational data, not for authoritative plan state.

---

## 1. Goals

| Goal | Choice implication |
|------|-------------------|
| Implement the MCP work dispatcher | Python MCP server process |
| HITL host pairing | Thin Python CLI + git hook/CI companion |
| Durable plan transitions | Git commits via GitSorAdapter |
| Preferred relational DB | Postgres 16 in Docker — non-SOR roles only |
| Local developer ergonomics | `uv`, Compose, stdio MCP for Cursor/host |
| Testability | Pytest against temp git repos + optional Postgres |

---

## 2. Persistence split (normative)

```mermaid
flowchart LR
  Mcp[CircleAiMcpServer]
  Git["GitWorkingTree .circleai"]
  Pg[Postgres]

  Mcp -->|"authoritative SOR read verify bundle return"| Git
  Mcp -->|"issues working store ops migration"| Pg
  Agent[AgentRuntime] -->|"apply file_bundle SOR commit"| Git
  Mcp -.-> Agent
```

| Store | Holds | Authority |
|-------|-------|-----------|
| **Git** (`.circleai/` + product tree) | RepoPlan machines, pitches, approvals, ADRs, decision log, revision/manifest, product evidence commits | **Authoritative** for CircleAI lifecycle |
| **Postgres** | Issues (schema `circleai`); MCP **non-authoritative working store** (session/cache); Shape Up predecessor data; migration staging; optional read models / ops indexes | **Non-authoritative** for RepoPlan; never required to answer `orient` in v1; git wins on conflict. Session/UoW and test DB exclusivity: [resource-management.md](./resource-management.md) |

If a value can be reconstructed from the last SOR commit on HEAD, it belongs in git (or is a disposable projection). If it is predecessor Shape Up data or operational bookkeeping outside the control-plane contract, it may live in Postgres.

**v1 MCP happy path does not require Postgres to be up** in order to `orient`, arm, claim, or complete a slice. Compose still ships Postgres for migration work and supporting services.

---

## 3. Language and runtime

| Choice | Selection | Rationale |
|--------|-----------|-----------|
| Language | **Python 3.12+** | Team/repo standard; MCP Python SDK; existing pydantic/SQLAlchemy stack |
| Packaging | **uv** + hatchling (`pyproject.toml`) | Already used in-repo; fast lockfile installs |
| Settings | **pydantic-settings** | Typed env config (`.env` contract) |
| Domain/API models | **Pydantic v2** | WorkOrder, tool args, structured rejection envelopes; JSON Schema later |
| Human CLI | **Typer** (+ Rich where useful) | Thin wrappers: `arm_dispatch`, `resolve_gate` with `actor=human` |
| Lint/format | **Ruff** | Existing repo tooling |
| Tests | **Pytest** | Unit + temp-repo integration tests |

---

## 4. MCP server stack

| Concern | Choice |
|---------|--------|
| Protocol SDK | Official **MCP Python SDK** (`mcp`) — stdio server |
| Transport (v1) | **stdio**, one server per git working tree (C4) |
| Identity | Host-injected `actor` and `session_id` (trust-the-host); server validates, does not invent |
| Tool surface | Named transitions from SDLC catalog; rich WorkOrder returns (not CRUD getters) |
| Concurrency token | `expected_revision` / monotonic revision in `manifest.json` |
| Logging | Structured logging (**structlog** or stdlib `logging` JSON) — no secrets in logs |
| SOR git ops | **subprocess `git`** against the working tree (load/verify on happy path; agent applies bundles and commits SOR); wrap in `GitSorAdapter` |
| Time / leases | stdlib `datetime` (UTC); SessionClaim default TTL **4h** per SDLC |

### In-process module map (from C4)

Implement as Python packages/modules, not microservices:

```text
TransitionApi  → MCP tool handlers
Orientation    → orient / WorkOrder priority
Betting, Consent, Dispatch, Execution
Knowledge, ProcessMemory, PlanIntegrity
WorkspaceStore → PG working store hydrate/rehydrate
GitSorAdapter  → .circleai/ load + verify (legacy write/commit: `fix_tree` recovery only)
PostgresAdapter (optional) → issues / migration / projections / ops
```

**Consistency root (agent-apply):** in-memory RepoPlan apply → return `file_bundle` → agent or CLI write + SOR commit → verify → bump revision (PlanIntegrity). Legacy MCP direct-write was removed in S11b; `write_working_tree` / `sor_commit` remain only on human `fix_tree`.

---

## 5. Postgres role

**Engine:** PostgreSQL **16** (Alpine image in Compose — already `docker/compose.yml`).

**Access stack:** SQLAlchemy 2.x + **psycopg3** + **Alembic** (existing).

**Resource management:** Process-scoped engine, request-scoped Unit of Work, fail-fast lock timeouts, and test DB lease — see [resource-management.md](./resource-management.md). Domain concurrency stays optimistic (`expected_revision`); this doc covers session ownership and contention only.

| Use | v1? | Notes |
|-----|-----|-------|
| Shape Up schema / CLI predecessor | Yes (existing) | Not CircleAI SOR; migration source |
| Shape Up → `.circleai/` migration tooling | Yes | One-way export/transform into git SOR |
| Optional projection of plan for SQL queries | Later | Must rebuild from git; never win over SOR |
| MCP working store (session/cache) | Yes (sync pivot) | Non-authoritative; rehydrate from git on conflict; see [sync-impl.md](../../sync-impl.md) |
| Issues (schema `circleai`) | Yes | Orthogonal to RepoPlan; see issues module |
| MCP auth / multi-tenant | No | Out of v1 |
| Authoritative pitch/slice/approval state | **No** | Violates SDLC “Explicitly out: External DB as CircleAI SOR” |

Connection via `DATABASE_URL` in `.env` (see [`.env.example`](../../.env.example)).

---

## 6. Docker and process topology

```mermaid
flowchart TB
  subgraph hostOs [HostOS]
    CursorOrCli[CursorOrCli]
    McpProc[McpServerProcess]
    AgentProc[AgentRuntime]
    Hook[GitHookOrCi]
  end
  subgraph compose [DockerCompose]
    PgCont[Postgres16]
  end
  GitTree[GitWorkingTree]

  CursorOrCli -->|stdio| McpProc
  AgentProc --> CursorOrCli
  McpProc --> GitTree
  AgentProc --> GitTree
  Hook --> GitTree
  McpProc -.->|optional supporting| PgCont
  CursorOrCli -->|human CLI| McpProc
```

| Unit | How it runs | Why |
|------|-------------|-----|
| **MCP server** | **Host process** by default (stdio to Cursor/IDE) | Stdio pairing is simplest and matches SDLC v1 trust-the-host |
| **Human CLI** | Host process (`uv run …`) | Same tools, `actor=human` |
| **Postgres** | **Docker Compose** service | Preferred DB; isolated, matches current repo |
| **Git hook** | Host `.git/hooks` or CI job | Companion enforcement; not inside MCP container |
| **MCP in Docker** | Optional for CI/integration | Mount working tree; use only when stdio/host wiring is solved for that environment |

### Compose services (target)

Keep and extend [`docker/compose.yml`](../../docker/compose.yml):

| Service | Image / build | Purpose |
|---------|---------------|---------|
| `postgres` | `postgres:16-alpine` | Supporting DB |
| `mcp` (optional later) | Build from repo Dockerfile | CI or headless runs with repo volume mount |

v1 developer loop:

```bash
docker compose --env-file .env -f docker/compose.yml up -d   # Postgres
uv sync --extra dev
# configure host MCP to: uv run circleai-mcp  (name TBD) with cwd = repo root
```

---

## 7. Host enforcement companion

MCP rejection is necessary but not sufficient (SDLC).

| Piece | Stack choice |
|-------|--------------|
| Pre-commit / commit-msg or pre-receive hook | Python script or shell calling shared validation library |
| CI check | Same library in GitHub Actions (or equivalent) |
| Policy | Wrong `CircleAI-Slice` trailer → reject; no active bet → reject non-hygiene product paths; `.circleai/` SOR commits allowed |

Share validation code between hook and CI; do not duplicate rules only inside the MCP process.

---

## 8. Supporting libraries (committed defaults)

| Area | Library | Notes |
|------|---------|-------|
| MCP | `mcp` | Official SDK |
| Validation | `pydantic` | Tools + WorkOrder |
| Config | `pydantic-settings` | Env |
| DB | `sqlalchemy`, `psycopg[binary]`, `alembic` | Postgres only |
| CLI | `typer` | Human edges |
| Git | stdlib `subprocess` + `pathlib` | Prefer real git binary over pure-Python commit edge cases |
| Testing | `pytest`, temp directories / `git init` fixtures | Assert SOR commits and trailers |
| Containers | Docker Compose v2 | Postgres (+ optional MCP) |

**Explicitly not in v1 stack:** Redis, Kafka, encrypted object store / sealed vault (SDLC optional later), remote multi-tenant MCP auth, capacity-dial services.

---

## 9. Environment and configuration

Extend the existing `.env` contract; every runtime variable stays documented in `.env.example`.

| Variable | Used by | Purpose |
|----------|---------|---------|
| `POSTGRES_*` / `DATABASE_URL` | Compose, Alembic, migration/ops | Supporting Postgres |
| `CIRCLEAI_REPO_ROOT` | MCP (optional) | Override git toplevel; default = process cwd / detection |
| `CIRCLEAI_GIT_COMMITTER_NAME` / `EMAIL` | Agent or CLI SOR commits | Configured committer identity for `circleai:` commits |
| `CIRCLEAI_LEASE_TTL_SECONDS` | MCP | Override default 4h if needed |
| Host-provided `actor` / `session_id` | Each MCP call | Not long-lived env secrets; injected per call |

No CircleAI planning secrets in v1 (plaintext SOR).

---

## 10. Quality gates

| Gate | Tool |
|------|------|
| Lint / format | `ruff` |
| Unit + integration tests | `pytest` |
| DB migrations (supporting) | `alembic` |
| MCP contract tests | Pytest scenarios: illegal actor, stale revision, complete_slice evidence, WorkOrder priority |
| Hook policy tests | Fixture repos with good/bad trailers |

---

## 11. Mapping to C4 containers

| C4 container | Infra choice |
|--------------|--------------|
| CircleAI MCP server | Python 3.12 process, MCP SDK stdio, host-run by default |
| Host pairing | Typer CLI + git hook/CI + IDE MCP config |
| Agent runtime | External (Cursor/other); not packaged inside CircleAI except docs/examples |
| Git working tree | Bind-mounted or native host path; authoritative SOR |
| Postgres (supporting) | Docker Compose `postgres:16-alpine` |

---

## 12. Out of scope for this doc

- Exact PyPI / console script names and IDE `mcp.json` snippets (packaging design)
- JSON Schema file layout for tools (API design)
- Full Shape Up → `.circleai/` migration algorithm
- Production multi-tenant hosting
- C4 Code / package directory tree (follow-on)

---

## 13. Summary

| Layer | Choice |
|-------|--------|
| Language | Python 3.12+ via **uv** |
| MCP | Official SDK, **stdio**, one server per working tree |
| SOR | **Git** `.circleai/` (authoritative) |
| DB | **Postgres 16** in Docker — supporting/migration/projections only |
| ORM/migrations | SQLAlchemy 2 + Alembic + psycopg3 |
| Models/config | Pydantic v2 + pydantic-settings |
| Human UX | Typer CLI |
| Enforcement | Shared Python validation in git hook + CI |
| Containers | Compose for Postgres; MCP on host for stdio (Docker MCP optional for CI) |

This stack implements the C4 containers without promoting Postgres to RepoPlan SOR, and reuses the repo’s existing Docker/Postgres/Python foundation for everything that is allowed to live outside git.
