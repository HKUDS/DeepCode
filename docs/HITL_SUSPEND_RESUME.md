# HITL suspend and resume

Status: design proposal · 2026-12-02

## 1. Problem

Tool approvals are already durable. `ApprovalService.request` writes an
`approvals` row, moves the Turn to `WAITING_APPROVAL`, and polls the row so a
decision from another application process is observed. That makes the
*decision* cross-process, but not the *Turn*.

The executor is still a live coroutine blocked inside
`ApprovalService.request`. If its process dies, `ExecutionCoordinator` proves
the worker dead and `TurnService.recover_orphaned_execution` interrupts the
Turn. A user who comes back the next day cannot approve the request and
continue the work: the snapshots needed to rebuild the loop were never
persisted.

This document describes the missing half: a two-phase interaction that can
suspend a Turn before an external call, persist exactly what is needed to
resume it, and continue the same assistant message after a human answers.

## 2. Goals

- A pending approval may wait for an arbitrary human timescale, across process
  restarts, without holding a worker or a database lease.
- A decision from any DeepCode process resumes the same Turn and assistant
  message.
- Resume revalidates the workspace, project trust, permissions, and execution
  profile before acting.
- A crash during resume never silently repeats a non-idempotent side effect.
- Existing live-wait behavior is unchanged when the feature is disabled.

## 3. Non-goals (v1)

- Multi-tenant approval routing, IM cards, or org-level policy.
- Mid-call interactions that cannot be serialized (MCP elicitation while the
  MCP session is open; browser handoff that depends on a live connection).
- Automatic replay of a tool whose side effect is unknown after a crash.
- Generalizing every interaction kind at once. v1 covers `tool_approval`;
  `ask_user`, OAuth, and browser handoff follow the same state machine later.

## 4. Current pieces and the gap

| Piece | Current behavior | Gap for suspend/resume |
|---|---|---|
| `Approval` / `ApprovalRepository` | Durable row, CAS resolution, grants | No snapshot, expiry, or resume state |
| `ApprovalService.request` | Writes the row, waits in-process, polls the row | A dead process has no waiter to continue |
| `TurnService._execute` | Owns the AgentSession and the tool loop | No entry point that starts from a persisted snapshot |
| `ExecutionCoordinator` | Proves a dead worker and releases claims | Interrupts waiting Turns; never resumes them |
| `TurnStatus` | `queued/running/waiting_approval/...` | `waiting_approval` does not distinguish live waiter from suspended run |
| App Server / TUI | Resolve approvals via RPC; replay events | No resume command or suspended-run state |

The important boundary: **suspend before the external call, not during it.**
Approval, `ask_user`, and OAuth happen before the tool/session call, so the
run can be serialized. MCP elicitation and browser handoff happen while a
live connection exists; they stay short-wait-only and fail closed on timeout.

## 5. Interaction model

A single generic request shape, even if v1 stores only tool approvals:

```text
Interaction
  id, thread_id, turn_id, item_id
  kind: tool_approval | ask_user | mcp_oauth | browser_handoff
  suspendable: bool          # false for mid-call interactions
  request: JSON              # decoded, no c-handles or live objects
  response: JSON | null      # validated per kind
  status: pending | answered | executing | done | failed
          | expired | superseded | cancelled
  owner_instance, lease_until
  expires_at
  created_at, updated_at, resolved_at
```

State machine:

```text
pending -> answered -> executing -> done
   |          |            |
   |          |            +-> failed        (side effect unknown)
   |          +-> done                     (no external call needed)
   +-> expired / superseded / cancelled
```

`answered` means "the human answered"; it does not mean the external call
ran. `executing` is written in the same transaction that claims the resume
attempt, before the call. `done`/`failed` are written with the tool result or
the unknown-side-effect marker.

`suspendable=false` interactions may only use the hot path: if nobody answers
within the short wait, they close as `expired`; they never get a snapshot.

## 6. Data model

### 6.1 v1: extend approvals, add run snapshots

Keep `approvals` as the tool-approval record and add only what suspend/resume
needs:

```sql
ALTER TABLE approvals ADD COLUMN suspendable BOOLEAN NOT NULL DEFAULT 1;
ALTER TABLE approvals ADD COLUMN expires_at TEXT;
ALTER TABLE approvals ADD COLUMN owner_instance TEXT;
ALTER TABLE approvals ADD COLUMN lease_until TEXT;
```

Add a separate table for the state needed to rebuild a run:

```sql
CREATE TABLE run_suspensions (
    turn_id           TEXT PRIMARY KEY REFERENCES turns(id),
    approval_id       TEXT NOT NULL REFERENCES approvals(id),
    snapshot_version  INTEGER NOT NULL,
    snapshot_json     TEXT NOT NULL,
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);
```

Why separate: the approval record is an audit/decision record; the snapshot is
execution state and is deleted after a successful resume. They have different
retention and access rules.

### 6.2 Snapshot contents

A versioned JSON object, never live objects or credentials:

- Turn id, thread id, user prompt item id, assistant message id.
- Model, connection id, reasoning effort, execution profile, and security
  profile (serializable fields only).
- Skill selections and agent preset snapshot.
- Bounded kernel history up to the pending tool call.
- The pending tool call: stable tool-call id, tool name, decoded arguments,
  and the approval id.
- Workspace path and project trust reference (revalidated on resume, not
  trusted from the snapshot).

Not serialized: file handles, MCP/browser sessions, environment secrets, API
keys, sandbox process handles, in-flight model streams.

If the history exceeds a cap, the snapshot stores the compaction boundary and
the post-boundary messages; the existing compaction engine can rebuild the
rest. A snapshot that cannot be bounded is not suspendable.

## 7. Lifecycle

### 7.1 Suspend

1. `ApprovalService.request` writes the approval and enters a hot wait
   (`DEEPCODE_APPROVAL_HOT_WAIT_SECONDS`, default 120; 0 disables the feature).
2. If the decision arrives, behavior is exactly today's.
3. If the hot wait expires and the approval is suspendable:
   - Write the snapshot in the same transaction that marks the approval
     `pending` with no owner and sets `expires_at` (if configured).
   - Raise `SuspensionRequested` from the approval callback.
   - `TurnService._execute` catches it, releases the execution claim, writes a
     `turn.suspended` event, and leaves the Turn in `WAITING_APPROVAL` with no
     live owner. The assistant message stays open.
4. If the process crashes before the snapshot commit, orphan recovery keeps
   today's behavior: interrupt the Turn, cancel the approval.

The snapshot is written **when entering the interaction**, before the hot
wait, so a crash during the hot wait can also be recovered. The hot wait is
only a latency optimization; the durable record is the source of truth.

### 7.2 Answer

1. Any process calls `ApprovalService.respond` (CLI, TUI, desktop, RPC).
2. The existing CAS resolves the approval and publishes the event.
3. If a live waiter exists, it wakes and the Turn continues as today.
4. If no live waiter exists and a `run_suspensions` row exists, a
   `ResumeCoordinator` claims the Turn:
   - Take the Turn execution claim/lease.
   - Revalidate thread, workspace, project trust, permission profile, and
     approval scope.
   - Load the snapshot and build a fresh AgentSession with the persisted
     history.
   - Write `executing` for the approval + tool-call id.
   - Execute the pending tool call once with the approved arguments.
   - Append the tool result to the same assistant message and continue the
     model loop from there.
   - Commit `done` (or `failed` with an unknown-side-effect marker), delete the
     snapshot, and settle the Turn.
5. If the snapshot version is unknown or a required resource is gone, fail
   closed with a typed error and keep the approval visible for a human.

### 7.3 Supersede, cancel, expire

- A new user message, steering, rewind, or thread deletion supersedes a
  suspended run; the approval becomes `superseded`, the snapshot is deleted,
  and the Turn is settled without replay.
- A user cancel marks the approval `cancelled` and settles the Turn.
- `expires_at` is optional and disabled by default for tool approvals (the
  current "wait as long as the human needs" invariant). When configured, the
  reaper only expires **suspended** runs with no live claim; live waiters keep
  their unbounded wait.
- The reaper must stop if a resume lease is valid; expiry and resume race on
  the same CAS.

## 8. Idempotency and crash safety

The dangerous window is after the external call ran but before its result was
persisted. Rules:

- Write `executing` with the stable `tool_call_id` before the call.
- After the call, write the result and `done` in one transaction.
- If a resume finds `executing` without a result, it does **not** retry
  automatically. It marks the approval `failed` with
  `side_effect_unknown=true`, surfaces the tool call and arguments, and asks
  the human to retry or reconcile.
- A retry is a new decision/attempt with a new `tool_call_id`; the old attempt
  stays in the audit log.
- The existing event log is the source of truth for what the model already saw.

## 9. Security

- The snapshot is untrusted input on read: validate the version, cap sizes,
  and reject paths outside the recorded workspace/project.
- Re-evaluate the permission engine and approval scope on resume; never trust
  the snapshot's old permission decision.
- Re-check project trust and hook approval; a suspended run must not bypass a
  trust change that happened while it waited.
- Do not store credentials, API keys, environment variables, or live session
  handles in the snapshot. Reload them from the normal configuration path.
- Validate the response payload per interaction kind. Destructive approvals
  remain human-only; the model cannot answer its own request.
- The resume command is an authenticated local operation, like the approvals
  CLI added in #344.

## 10. Compatibility and rollout

- Existing `ApprovalService.respond` remains the only decision entry point.
- `TurnStatus` does not need a new value for v1: `waiting_approval` plus "no
  live claim + snapshot exists" means suspended. This avoids touching every
  client's status switch. A dedicated status can be added later if the UI
  needs a distinct badge.
- Existing live-wait behavior is unchanged when the hot-wait feature is off.
- Suggested PR sequence:
  1. This design document.
  2. Migration + snapshot writer behind
     `DEEPCODE_APPROVAL_SUSPEND=1` (default off); no resume yet.
  3. Resume coordinator + `deepcode approvals resume <turn_id>` behind the
     same flag; test with a killed owner process.
  4. Enable by default after the crash matrix passes.
  5. Generalize `ask_user` / OAuth / browser interactions.

## 11. Test matrix

| Case | Expected |
|---|---|
| Answer arrives during hot wait | Today's behavior, no snapshot/resume |
| Hot wait expires, answer from another process | Turn resumes, same assistant message, tool called once |
| Owner process killed, answer later | Resume from snapshot; no duplicate side effect |
| Crash after tool side effect, before result commit | `failed` + `side_effect_unknown`; no auto-retry |
| Snapshot version mismatch | Fail closed; approval remains visible |
| Project untrusted while waiting | Resume refuses; approval stays pending/cancelled by policy |
| New user message while suspended | Superseded; snapshot deleted; no replay |
| Two resumes race | One claim wins; the loser observes `done/executing` |
| Non-suspendable interaction times out | Expired; no snapshot |
| Feature flag off | Byte-identical current behavior |

## 12. Open questions

- Should the hot-wait default be 120s or shorter for local CLI runs?
- Do we add `TurnStatus.SUSPENDED` for UI clarity, or keep the snapshot
  marker on `waiting_approval`?
- Which interaction kinds can share the `approvals` table, and when should a
  generic `interactions` table replace it?
- How much kernel history can be persisted before the compaction boundary is
  the better representation?
- Should `deepcode approvals resume` be implicit on answer, explicit, or both?
