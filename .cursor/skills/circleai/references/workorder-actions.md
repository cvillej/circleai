# WorkOrder action cheat sheet

From `orient` → follow `work_order.action`:

| Action | Do |
|--------|-----|
| `start_slice` | `start_slice(actor=agent, expected_revision, slice_id, session_id)` |
| `complete_slice` | Product commit + trailer → `complete_slice(...)` |
| `fail_fast` | `fail_fast` with subtype from args/pack |
| `await_dispatch` | Wait — human must `arm_dispatch` |
| `arm_dispatch` | Wait — human-only |
| `wait_for_approval` | Wait on blocking Approval |
| `fill_gap` | `backlog_upsert(gap_fill=true, ...)` |
| `ready_to_ship` | Propose ship or notify human |
| `needs_replan` | `fail_fast(replan_bet)` or replan tools |
| `propose_gate` | `propose_gate(kind=..., ...)` |
| `pitch_*` / `patch_pitch` / `backlog_upsert` | Shaping tools per args |
| `adr_list` / `adr_get` | Read ADRs |
| `unblock` | `unblock(...)` when appropriate |
| `orient_reload` / `retry_transition` | Re-`orient`; follow recovery |
| `fix_tree` | Wait — human-only |
| `reclaim_or_abandon` | Follow recovery |
| `idle` | Shaping/hygiene only — no product impl |

If `dirty=true`, read `recovery` before mutating.
