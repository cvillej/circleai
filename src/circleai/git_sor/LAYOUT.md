# `.circleai/` on-disk layout (v1)

Normative authority: [docs/circleai-sdlc.md](../../../docs/circleai-sdlc.md#git-native-repoplan-source-of-record).

CircleAI RepoPlan **source of record** lives in plaintext under `.circleai/` in the git working tree. Postgres and other stores MUST NOT hold authoritative plan state.

## Directory tree

```text
.circleai/
  manifest.json           # revision, last SOR git SHA, content hashes, indexes
  plan.json               # machine state: pitches, dispatch, slices, claims, dirty
  pitches/<id>.md         # human-readable pitch (YAML frontmatter + markdown body)
  adrs/<id>.md            # human-readable ADR (after human-approved create)
  decisions/<utc>-<id>.md # append-only decision log entries
  approvals/<id>.json     # pending / resolved gates (ADR drafts live here until approved)
```

## File roles

### `manifest.json`

Optimistic-concurrency token and integrity metadata.

| Field | Type | Meaning |
|-------|------|---------|
| `revision` | int | Monotonic integer; starts at 0; advances only on successful SOR commits |
| `last_sor_sha` | string \| null | Git SHA of the last SOR transition commit |
| `content_hashes` | object | Path → content hash for escape-hatch / integrity checks |
| `indexes` | object | Optional id lists: `pitch_ids`, `approval_ids`, `adr_ids`, `decision_ids` |

### `plan.json`

Authoritative machine state for all RepoPlan transitions. Narrative pitch/ADR bodies are mirrored in markdown files; `plan.json` holds fields required for guards and projections.

| Field | Type | Meaning |
|-------|------|---------|
| `dirty` | enum | `clean` \| `draft_local` \| `transition_pending` \| `conflict` |
| `dirty_reason` | enum \| null | `stale_revision` \| `merge_conflict` \| `transition_failed` when recovery matters |
| `pitch_queue` | string[] | Ordered pitch ids (head eligible shaped pitch is default bet target) |
| `pitches` | object | Pitch id → pitch record (state, shaped fields, deps, derived bet metadata) |
| `dispatch` | object | Dispatch control state + optional `armed_slice_id` |
| `slices` | object | Slice id → slice record (status, backlog position, claim/evidence fields) |
| `backlog_order` | string[] | Ordered slice ids for the active bet |
| `session_claim` | object \| null | Active SessionClaim lease (holder, claimed_at, expires_at, slice_id) |
| `approvals_index` | string[] | Approval ids (files under `approvals/`) |
| `adrs_index` | string[] | ADR registry ids (files under `adrs/`) |

### `pitches/<id>.md`

YAML frontmatter + markdown body.

**Frontmatter:** `id`, `state`, `queue_position`, optional `deps`.

**Body sections (shaped fields):** `## Problem`, `## Approach`, `## Rabbit holes`, `## No-gos`, `## Done-when`.

### `approvals/<id>.json`

Gate records: `id`, `kind`, `status`, targets, `outcome`, ADR `draft` payload while pending, timestamps, proposer actor.

**Kinds (closed):** `bet` \| `ship` \| `cut` \| `adr_create` \| `adr_deprecate` \| `adr_supersede`.

Bet resolutions: `approve` \| `pass` \| `reshape` (no bet `reject`). Ship/cut/ADR: `approve` \| `reject`.

### `adrs/<id>.md`

Written only after human approves `adr_create`. Frontmatter: `id`, `status`, optional `supersedes`, `applies_to`. Body: title, context, decision, consequences.

### `decisions/<utc>-<id>.md`

Append-only process events (not ADRs). Frontmatter: `id`, `event_type`, `at` (UTC). Body carries human-readable rationale and optional structured payload.

Filename convention: `<utc>-<id>.md` where `<utc>` is ISO-8601 compact UTC (e.g. `20260810T120000Z`).

## Agent-apply and one SOR commit

Durable mutators return a `file_bundle` covering `plan.json`, related markdown/JSON artifacts, and updated `manifest.json` hashes. The agent or human CLI writes those paths under `.circleai/`, then makes **one** SOR git commit per transition. Product commits with `CircleAI-Slice:` trailers are separate (Policy A).

## Out of scope here

Git adapter I/O (C02), domain transitions, MCP tools, authoritative Postgres RepoPlan tables (non-authoritative working store is allowed; see [docs/circleai-sdlc.md](../../../docs/circleai-sdlc.md)).
