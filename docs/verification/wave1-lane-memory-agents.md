# Wave 1 – memory and specialist-agent lane: verification

Scope: mission memory lifecycle, inspecting mission memories through the API, and a per-agent
record of a finished mission. It does not touch `missions/**`, `api/missions.py`, `api/app.py`,
Guardian or the frontend.

## What changed

### 1. Mission memory lifecycle (`memory/extraction.py`, `memory/conflicts.py`, `memory/service.py`)

- **Subject = canonical mission key, not mission id.** `mission_key(values, objective)` builds
  `values:<name=value unit;...sorted>|objective:<normalised objective>`. Each value is split on its
  first `=`, and both sides go through `text.canonical`, which ignores case, diacritics,
  punctuation and whitespace runs. The objective is normalised the same way. The memory subject is
  `mission_key:<sha256(key)[:24]>`. It is a digest, so the subject column holds no stated values.
  Provenance keeps `references = {"mission": <first mission id>, "mission_key": <digest>}`.
- **Repeat with the same status → reinforce.** The memory digest is `subject=value`, and the value
  is the outcome status. The existing `duplicate_of` → `_reinforce` path therefore adds one source
  row (quote `"<title> (<mission id>)"`) and increments `seen_count`. `observe_mission` then
  appends the new mission id to `provenance.missions` as a `reinforced` version with an
  explanatory reason. The result is one record that lists every mission id.
- **Changed status → supersede.** `conflicts.decide` has one new rule. When both the candidate and
  the existing record are `system_record` from rule `mission_outcome`, a different value gives
  `supersede` instead of an unresolved conflict. The older record becomes `superseded` with
  `superseded_by`, and a `supersedes` link is added. Its content, sources and versions are kept.
  The version reason reads "replaced by … (newer mission outcome)".
- **The same mission id observed twice** is skipped (`report.skipped`) and changes nothing.
- **User control is unchanged.** If the user deleted a mission outcome, its tombstone means the
  same key+status is not re-learned. If the user edited one (epistemic becomes `user_confirmed`),
  a later run raises an unresolved conflict and does not overwrite the edit.
- `observe_mission`'s signature is unchanged.
- **Bug fix found along the way (`_ingest`).** When the record being superseded was also the
  "similar" record that grouping had just written, the supersede write used a stale version and
  raised `version_conflict`. The supersede loop now re-reads the record before writing. This
  affected any supersede, including `current_objective`, whenever the old and new texts were
  similar enough (Jaccard ≥ 0.8).

### 2. Inspection (`api/memory.py`, `MemoryService.list`)

`GET /api/v1/memory` has three new optional filters:

- `kind` (repeatable), e.g. `task_outcome`. Pushed down to the repository's `kinds` filter.
- `rule`, the extraction rule in provenance, e.g. `mission_outcome`.
- `mission_id`. Matches `provenance.references.mission` or any id in `provenance.missions`, so
  every run of a repeated mission finds the shared record.

`rule` and `mission_id` are matched on provenance, in pages of 500, before `offset`/`limit` are
applied. Superseded outcomes are listed with `status=superseded`. Deleted ones are listed with
`status=deleted`, without content. `GET /{id}`, `GET /{id}/sources` and `DELETE /{id}` were
already there and are unchanged. Delete is still audited (`memory.delete` ok/refused, with ids
and the reason only).

### 3. Specialist-agent record (`agents/mission_work.py`, exported from `vector.agents`)

`mission_agent_work(mission) -> MissionAgentWork` is a pure, deterministic and duck-typed
function. It accepts a `Mission` model, its JSON dump or plain objects, and does not import
`vector.missions`. For each agent, in the order of its first step, it returns:

- `step_ids`, `tools`;
- `steps_assigned`, `steps_run` (completed/check_failed/failed), `steps_completed`,
  `steps_failed` (check_failed/failed), `steps_refused`, `steps_not_run`;
- `checks_passed`, `checks_failed`, `checks_not_evaluable`, taken from the owned steps'
  `check_results`;
- `cross_checks_passed`, `cross_checks_failed`, `cross_checks_not_evaluable` for cross-checks
  whose `left`/`right` reference (`S<n>.…`) points into one of the agent's steps. Each
  cross-check counts once per involved agent.

Cross-check results with no definition, or whose references name no known step, are reported in
`unattributed_cross_checks` and are not credited to any agent. `.as_dict()` gives a
JSON-serialisable form.

**Call for the missions lane to add** (in `api/missions.py`, after the mission reaches a
terminal status, for example next to `_remember` in the outcome step):

```python
from vector.agents import mission_agent_work

m.outcome = {**m.outcome, "agents": mission_agent_work(m).as_dict()["agents"]}
# or keep the whole record: mission_agent_work(m).as_dict()
```

It reads only `m.id`, `m.status`, `m.steps[*].{id, owner, tool_id, status, check_results[*].status}`,
`m.cross_checks[*].{id, left, right}` and `m.cross_check_results[*].{id, status}`. It writes
nothing.

## Tests actually run

All tests ran under `nice -n 19` in `backend/`:

```
$ nice -n 19 uv run pytest -q tests/test_lane_memory_agents.py tests/test_memory.py \
    "tests/test_missions_dynamic.py::test_dynamic_mission_through_the_platform"
49 passed, 1 warning in 6.93s

$ nice -n 19 uv run pytest -q tests/test_agents.py
28 passed, 1 warning in 3.78s

$ nice -n 19 uv run ruff check src tests            -> All checks passed!
$ nice -n 19 uv run ruff format --check src tests   -> 372 files already formatted
$ nice -n 19 uv run mypy src/vector/memory src/vector/agents src/vector/api/memory.py
                                                    -> Success: no issues found in 28 source files
$ nice -n 19 uv run lint-imports                    -> Contracts: 27 kept, 0 broken.
```

The 1 warning is the existing Starlette `httpx` deprecation warning. Because a benchmark was
running on the machine, the full suite was **not** run.

`tests/test_lane_memory_agents.py` (6 tests) covers:

- the canonical key ignores order, case and spacing, and differs for a changed value or
  objective;
- a repeat reinforces: one record, two source rows, `missions == ["m-1", "m-2"]`, the same
  mission id twice is a no-op, and a different value creates a new record;
- a changed status supersedes: both records are inspectable, the `supersedes` link and reason are
  present, `mission_id` still finds the old record, and a third run supersedes the second;
- cross-mission retrieval: `for_context` on a related later objective returns the record, and
  after a supersede only the current outcome is returned;
- API: list filtered by `rule`, `kind` and `mission_id`; `/sources` shows both runs;
  `status=superseded` listing; delete is audited (ok, then refused/404); a deleted outcome is not
  re-learned; the tombstone is listed without content;
- `mission_agent_work`: step, check and cross-check counts per agent, unattributed cross-checks,
  determinism, and equality between the model and its JSON dump and plain objects.

## Limits

- Records created before this change are keyed `mission:<id>`. They are not migrated, so the
  first run after upgrading creates a new keyed record next to them.
- The key is exact after normalisation. `2 m` and `2000 mm`, or two objectives with different
  wording, are different missions. Unit conversion and semantic matching of objectives are not
  attempted.
- A reinforced record keeps the content (title and verified results) of its first run. Later runs
  with the same status add a source and a mission id but do not rewrite the content.
- A repeat with the same status always reinforces, even if the verified results differ, because
  the status is the compared value.
- The `rule`/`mission_id` filters scan provenance in Python, at most about 20,000 rows per
  request. There is no index on them.
- `mission_agent_work` attributes a cross-check only through `S<n>` prefixes in `left`/`right`.
  Other reference shapes are counted as unattributed.

## Changes suggested outside this lane

- `api/missions.py` (missions lane): add the `mission_agent_work` call above. Optionally
  include `rep.skipped` in what `_remember` reports, so that a mission already remembered is
  visible.
- `docs/memory.md` (not in this lane's ownership): document the mission-outcome lifecycle and the
  new `kind`/`rule`/`mission_id` list filters.
