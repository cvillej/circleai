# Apply protocol — file_bundle

When a CircleAI mutating MCP tool returns `file_bundle`:

## Steps

1. For each entry in `file_bundle`:
   - Write `path` (repo-relative, under `.circleai/`) with exact `content`
   - Verify sha256(content) matches entry `sha256` (lowercase hex)

2. Apply by mode:

| `apply_mode` | Agent action |
|--------------|--------------|
| `soft_draft` | Save to working tree. No SOR git commit. |
| `durable_transition` | Save, then commit SOR separately. |

3. If `commit_reminder` is present, follow it exactly.

**soft_draft reminder:** Save the returned `.circleai/` files to the repo working tree. No SOR commit required yet.

**durable_transition reminder:** Save the returned `.circleai/` files, then commit them: `git add .circleai && git commit -m "<suggested_commit_message>"`

4. Call `orient` again to verify apply.

## MUST NOT

- Hand-edit `.circleai/` outside the returned bundle.
- Fold `.circleai/` into product commits.

## Product vs SOR

- **Product commit:** evidence for slice work; trailer `CircleAI-Slice: <id>` on closeout.
- **SOR commit:** only `.circleai/` after durable transition apply.

These are always separate commits (policy A).

## Issue tools

`issue_create`, `issue_list`, `issue_get` never return `file_bundle`.
