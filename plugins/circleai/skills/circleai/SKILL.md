---
name: circleai
description: CircleAI RepoPlan MCP workflow for Cursor agents. Use when orient, WorkOrder, CircleAI, slice, pitch, bet, ADR, issue, RepoPlan, or .circleai/ plan state is involved — before product implementation, after MCP mutators, or when applying file_bundle SOR files.
---

# CircleAI agent workflow

Read `docs/agent-intro.md` from your CircleAI install (`CIRCLEAI_INSTALL`) or from the controlled repo after `circleai cursor install` for the full guide. This skill covers the operational loop.

## Before product work

1. Call MCP tool `orient` (no args).
2. Read `work_order.action`, `work_order.args`, `revision`, `pack`, `warnings`, `recovery`.
3. Do **exactly** that action — do not implement product code unless claimed on a slice.

## Session loop (implementation)

```text
orient → start_slice (only if action=start_slice) → product commits → complete_slice → apply bundle → orient
```

- Mutators: `actor=agent`, `expected_revision` from orient, `session_id` on session tools.
- Product closeout: commit with `CircleAI-Slice: <slice_id>` trailer.
- Human must `arm_dispatch` before you can `start_slice`.

## After mutating MCP tools

If the response includes `file_bundle`:

1. Write each path under `.circleai/` exactly (verify `sha256`).
2. **soft_draft** — save only; no SOR commit.
3. **durable_transition** — save, then `git add .circleai && git commit -m "<suggested_commit_message>"`.
4. Re-`orient`.

See [references/apply-protocol.md](references/apply-protocol.md).

## Human-only (never call)

`arm_dispatch`, `resolve_gate`, `fix_tree`, `issue_accept`, `issue_complete`

## Wait actions

If action is `await_dispatch`, `wait_for_approval`, or `arm_dispatch` — stop and tell the human what gate or arm is needed.

## References

- [workorder-actions.md](references/workorder-actions.md) — action cheat sheet
- [apply-protocol.md](references/apply-protocol.md) — file_bundle apply steps
- `docs/agent-intro.md` at `CIRCLEAI_INSTALL` or in the controlled repo — canonical intro
