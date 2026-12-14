# Wave 1 – Platform & Guardian lane: approvals across a gateway restart

Scope: Guardian approval requests after a gateway restart. Guardian's decisions, autonomy
levels and the list of actions that need approval are unchanged. Mission resumption is out of
scope, and so are `missions/**`, `api/missions.py`, `agents/**`, `memory/**`, the frontend and
the capability catalog.

## Finding: approvals were already durable

The brief assumed approvals live only in memory. That is not true. Since Day 12,
`guardian/approvals.py` (`ApprovalStore`) has kept every approval in a mutable
`guardian_approval` table in the Guardian's own SQLite file, `audit.db`. The hash-chained audit
log is in the same file. Each transition is written to the table before it takes effect in
memory: created, approved, denied, expired, used. On start-up `Guardian.__init__` reloads
`pending` and `approved` rows and expires any whose original deadline has passed.
`docs/security/guardian.md` describes this, and `test_tools.py::test_guardian_approvals_survive_restart_and_expire`
tests it.

The catalog gap for `core.exec.approval` says approvals "do not survive a gateway restart".
That is therefore stale for the approval itself. What does not survive is the **mission** that
was waiting on the approval (see Limits). I have not edited the catalog because it is outside
this lane.

### Why no new migration in `persistence/`

The brief asked for a numbered migration in `vector.db`. I did not add one:

- A second approval table in `vector.db` would create two sources of truth for a security
  decision. Keeping them consistent across crashes is a new failure mode, which is worse than
  the gap it would close.
- `vector.db` is opened after Guardian in `api/app.py::build_context`. Moving Guardian's store
  there means re-ordering `app.py`, which this lane does not own, and a one-off data move out
  of `audit.db`.
- The existing table already has every field the brief lists: id, actor, request (tool,
  capabilities, scopes, risk, summary, taint), fingerprint, reason, created/expiry, status and
  decided_by. The only missing field was decided_at, and it is added below without a schema
  change.

If the owner wants all relational state in `vector.db`, that is a separate consolidation
step: one store, a migration of existing rows, and an `app.py` re-order. It is not an
additive table.

## What changed (`backend/src/vector/guardian/guardian.py` only)

1. **`decided_at`.** `Guardian.resolve` records the time the owner approved or denied. It is
   stored in the existing JSON `meta` column, so existing `audit.db` files need no schema
   change. It is exposed as `decided_at` in `Approval.to_dict()`, which is an additive field in
   `/api/v1/guardian/approvals`.
2. **Expiry is audited.** Before this change, an approval moving to `expired` was written to
   the table but not to the audit chain. Each expiry now adds one `approval.expire` record
   (actor `system:guardian`, outcome `expired`) with the approval id, the tool, the previous
   status and the reason (`deadline_passed` or `fingerprint_mismatch`). That covers expiries
   at start-up and expiries during operation.
3. **Reload is audited.** When start-up reloads any open approval, Guardian appends one
   `approvals.reload` record listing the pending and approved ids. No record is written when
   nothing is open.
4. **Tampered rows are retired durably.** A stored request that no longer matches its
   fingerprint was already treated as expired, but only in memory: the row stayed `pending` on
   disk and was re-read at every start. It is now written as `expired`, audited, and left out of
   the open set.

What stays the same: start-up never approves anything. A reloaded approval keeps its status,
its original deadline, its actor/fingerprint binding and its single use. Only the user can
resolve it. `evaluate`, autonomy defaults and the capability catalogue are untouched.

## Tests (`backend/tests/test_lane_guardian_approvals.py`)

Each test builds the real `AppContext`, closes it, and builds a new one on the same data
directory, which is what a gateway restart does.

| Test | Pins |
|---|---|
| `test_pending_approval_survives_restart_and_owner_can_approve` | The approval is listed by `GET /api/v1/guardian/approvals` with an identical payload after restart. It is reported in `approvals.reload`. The owner approves via the API (`decided_by`, `decided_at` set). The agent can use it exactly once. The audit chain verifies. |
| `test_owner_can_deny_after_restart` | A deny via the API after restart works. A denied approval cannot be used. Denial and `decided_at` survive another restart. |
| `test_reloaded_approval_is_never_auto_approved` | After two restarts the approval is still `pending` with no decider. It cannot be consumed. The same request still gets `ASK`. An agent cannot resolve it. No `approval.resolve: approved` is ever audited. |
| `test_approval_whose_deadline_passed_while_down_is_expired` | An approval whose deadline passed during the outage is `expired`, not listed, and not approvable through the API. It is audited once as `deadline_passed` and written to disk. Another approval that is still valid stays listed. |
| `test_altered_stored_request_cannot_be_approved` | If the stored request is widened on disk (`net.fetch` → `proc.exec`), the approval is retired at load: not listed, not resolvable, audited as `fingerprint_mismatch`, and written as `expired`. |

## Commands run (from `backend/`)

- `nice -n 19 uv run pytest -q tests/test_lane_guardian_approvals.py tests/test_guardian.py tests/test_persistence.py tests/test_api.py "tests/test_tools.py::test_guardian_approvals_survive_restart_and_expire"`: 85 passed
- `nice -n 19 uv run pytest -q tests/test_missions.py`: 19 passed
- `nice -n 19 uv run pytest -q tests/test_missions.py tests/test_tools.py -k approv`: 3 passed
- `nice -n 19 uv run ruff check src tests`: all checks passed
- `nice -n 19 uv run ruff format --check src tests`: already formatted
- `nice -n 19 uv run mypy src`: no issues
- `nice -n 19 uv run lint-imports`: 27 kept, 0 broken

## Limits (honest)

- **A mission waiting on an approval is not resumed after a restart.** The approval survives
  and the owner can still approve or deny it. Nothing will then run the step, because the
  mission runner and its in-memory model-approval waiters (`api/missions.py`,
  `model_approvals`) are gone. Mission resumption is out of scope here.
- **Approved but unused approvals are also reloaded, as before.** Until its original deadline
  (15 minutes by default), the owner-approved request can run once after a restart. It is
  still bound to the same actor and exact request fingerprint. This is unchanged behaviour,
  noted here for visibility.
- **One undecodable row stops start-up.** If a stored request fails validation (for example,
  after a model change), `ActionRequest.model_validate` raises during start-up. That is
  fail-closed, but it is not graceful. This is unchanged.
- **The tool service has a stale error message.** `tools/service.py` still says "approvals do
  not survive a restart" in its `approval_unavailable` message. That is outside this lane.
- **Autonomy grants are still in memory.** A restart resets them to the defaults, which is the
  fail-safe direction. This is unchanged.
