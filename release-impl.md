# CircleAI Release — unified versioning and cut

Research and executable work board for **one CircleAI product semver** across the Python runtime, MCP `serverInfo`, Cursor plugin, and Postgres release tracking.

**Normative authority:**

- [install-impl.md](install-impl.md) — Cursor plugin distribution (I01+); release work **complements** install, does not reopen locked install decisions
- [docs/circleai-sdlc.md](docs/circleai-sdlc.md) — RepoPlan transitions; **session release** ≠ **product cut**
- [docs/agent-intro.md](docs/agent-intro.md) — agent onboarding

---

## Glossary

| Term | Meaning |
|------|---------|
| **Product version / cut** | Semver shipped together: Python package, MCP `serverInfo.version`, Cursor plugin manifest, optional MCP Registry metadata |
| **Cut** | Human/CLI action that bumps stamps, syncs plugin pack, tags git, records `circleai.release` |
| **RepoPlan revision** | Monotonic integer on `.circleai/` for optimistic concurrency — **not** product version |
| **Session release** | SDLC dispatch term (`fail_fast_release`, claim release) — **not** product ship |
| **MCP protocol version** | Negotiated in `initialize` — SDK/host concern |
| **Hooks schema version** | `"version": 1` in hooks.json — Cursor hooks config schema, not product semver |

---

## Locked decisions

| Decision | Rule |
|----------|------|
| **Lockstep semver** | One product version across `_version.py`, plugin `plugin.json`, MCP server, marketplace metadata |
| **Version SoT** | [`src/circleai/_version.py`](src/circleai/_version.py); hatch reads it for wheel builds |
| **Cut command** | `circleai release cut` in [`src/circleai/release/`](src/circleai/release/) |
| **Stamp check** | `circleai release check` for CI; fails on drift |
| **Postgres releases** | Schema `circleai.release`; orthogonal to RepoPlan SOR |
| **Issue links** | Optional `target_release` on create; `fixed_in_release` on human complete |
| **Plugin/runtime guard** | `CIRCLEAI_EXPECTED_VERSION` in plugin `mcp.json`; orient warns on mismatch (no hard-fail v1) |
| **No dual versioning** | Plugin and Python do not diverge by design |

---

## Work chunks

### R00 — Freeze release contract (this document)

- [x] **R00 — Freeze release contract**

**Acceptance:** Glossary, locked decisions, chunks R01–R06 defined.

---

### R01 — Version SoT + MCP serverInfo

- [x] **R01 — Version SoT + MCP serverInfo**

**Deliverables:** `_version.py`, hatch dynamic version, `MCPServer(version=...)`, stamp paths module.

**Acceptance:** `circleai release check` passes on clean tree; MCP handshake reports version.

---

### R02 — Release cut module + CLI

- [x] **R02 — Release cut module + CLI**

**Deliverables:** `circleai release {status,check,cut}`; bump/sync/changelog/tag/commit optional flags.

**Acceptance:** Dry-run cut computes next semver; check fails when plugin.json drifts.

---

### R03 — Postgres releases + issue links

- [x] **R03 — Postgres releases + issue links**

**Deliverables:** Alembic `005`, `Release` model/service, issue FKs, MCP/CLI filters.

**Acceptance:** Issue create with target; complete with fixed_in; list filters work.

---

### R04 — Plugin expected version + orient warning

- [x] **R04 — Plugin expected version + orient warning**

**Deliverables:** `mcp.json` env; sync script updates expected version; orient `product_version` + mismatch warning.

**Acceptance:** Mismatch env produces orient warning.

---

### R05 — Operator docs + acceptance

- [x] **R05 — Operator docs + acceptance**

**Deliverables:** Release runbook in install-configure-use; README link; tests for cut/check/releases.

**Acceptance:** Docs describe cut workflow; tests green.

---

## Out of scope

- PyPI publish, public Cursor Marketplace submission, MCP Registry `server.json` publication (checklist only)
- Dual-version compatibility matrix
- Auto-promote issue → pitch/slice

---

## References

| Topic | Path / URL |
|-------|------------|
| Install distribution | [install-impl.md](install-impl.md) |
| MCP Registry versioning | https://modelcontextprotocol.io/registry/versioning |
| Cursor Plugins | https://cursor.com/docs/reference/plugins.md |
| Release module | [src/circleai/release/](src/circleai/release/) |
