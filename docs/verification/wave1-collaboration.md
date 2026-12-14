# Wave 1 – Multi-agent collaboration engine: verification

The collaboration engine extends the existing Mission Engine (`vector.missions`). It is not a
second orchestration system. Missions keep the `mission.v0` contract; every collaboration field
is additive and optional, and the plan digest of a mission that does not use them is unchanged
(`test_missions_team.py::test_digest_is_unchanged_for_missions_without_gates_or_owners`).

## What runs

| Mechanism | Where | What it does |
|---|---|---|
| Dependency-aware task graph | `engine.advance` | A step runs once every `depends_on` step completed; ready steps with no dependency between them run concurrently (`asyncio.gather`). |
| Structured handoffs | `engine._handoffs`, `Mission.handoffs` | Every `$ref` a step consumes is recorded as a handoff (producer step and agent, consumer step and agent, path, kind, size, preview). It is validated **before** the consumer's tool runs: the value must be present, finite and non-empty. An invalid handoff fails the consumer with `handoff_invalid`; its tool is never called. |
| Verification gates | `Step.gates`, `engine._gates_pass`, `Mission.gate_results` | A gate is a cross-check owned by the Verification agent. It is evaluated once, when its two sides exist and before the gated step runs. A failed gate skips the step with `verification_gate_failed`, and the step is never submitted to its tool. |
| Failure and refusal propagation | `engine.root_cause`, `Step.error.root_cause` | A step skipped because a dependency failed, was refused or was gated names the original cause (step or gate, agent, status), followed through chains of skipped steps. |
| Bounded retries | unchanged from v0 | Transient tool failures (timeouts, unavailable workers or providers) are retried, at most 3 attempts per step (`MAX_ATTEMPTS`). No new retry policy. |
| Coordinator consolidation | `api/missions.py::_conclude`, `missions.outcome.consolidate` | Runs for every finished mission (templated or model-planned). The text is written by a model through the Router as `agent:coordinator`, under a Guardian per-call approval. It is accepted only if every number in it appears in the recorded results (`grounded`). |
| Per-agent record | `agents/mission_work.py` | Steps assigned/completed/failed, handoffs sent/received/invalid, gates passed/failed, cross-checks, tool time and attempts, derived from the mission's own records, never from model text. |
| Shared knowledge | `MemoryService.prior_missions`, `Mission.memory_used` | Verified outcomes of earlier runs of the same mission are offered as context with their memory ids and the source mission ids (provenance). Only completed missions are written, one record per mission subject, reinforced or superseded on repeat runs, never once per event. |

The specialist team template is `gear_train_team`:

| Step | Agent | Engine / tool | Consumes |
|---|---|---|---|
| S1 build the virtual prototype | user (stated values) | Reality Engine `reality.create` | – |
| S3 independent calculation | mathematics | Scientific Computing `science.evaluate_model` | – |
| S2 simulate the kinematics | engineering | Reality Engine `reality.simulate` (21 samples) | S1 `scene_id`; gated by `centre_*` |
| S4 output speed from the trajectory | data_analysis | Scientific Computing `science.statistics` (regression) | S2 `times_s`, S2 joint angles |
| S5 related literature (optional) | research | `web.search_scholarly` (live OpenAlex) | gated by `output_speed`, `trajectory_speed` |

Verification owns three cross-checks: the solver's output speed equals the independent
calculation, the modelled centre distance equals m(z1+z2)/2, and the output speed estimated from
the simulated trajectory (regression slope × 60/2π) equals the calculated speed.

**The plan is a deterministic template, not model-planned.** Real-model planning (runs 15–18 in
`master-wave1-dynamic.md`) did not produce a valid plan for this objective and was stopped as
directed.

## Tests (isolated and real-engine)

`backend/tests/test_missions_team.py` (11 tests):

- engine with fake tools: parallel order; recorded handoffs; a failed gate stops the solver step
  and propagates its root cause; an inconsistent trajectory slope is caught by the
  cross-check; a NaN handoff fails the consumer before its tool runs; a Guardian refusal is the
  root cause of every skipped dependant; gate validation (sides must be ancestors); digest
  stability.
- real engines (Reality Engine, scientific worker, Guardian, SQLite): the team mission
  completes with trajectory ≈ −600 rpm; a repeat run is offered the prior verified outcome; a
  stated 70.5 mm centre distance fails the gate; a stated 75 mm centre distance passes into the
  Reality Engine, which refuses it (contact ratio −0.392).

`backend/tests/test_missions_dynamic.py::test_an_expired_model_approval_is_not_reported_as_the_users_refusal`
covers the fix below. `frontend/src/test/missions.test.tsx` (9 tests) covers the workspace
rendering: handoffs, gates, root causes, agent activity, origin label, team checkbox, and a
templated mission with an empty planning record.

## Browser demonstration (real gateway, real local model)

`node scripts/e2e/team_e2e.cjs <url-file> <out> --scholarly` against
`scripts/e2e/chat_stack.py --mode local --model-context 16384 --scholarly openalex`. This is the
real gateway: Mission Engine, tool service, Guardian, Reality Engine, scientific worker, SQLite.
The model is a local Qwen3-4B (Q4_K_M) under llama.cpp, on a 4-vCPU Xeon development container
with no GPU. Both missions are created and approved from the Missions workspace in Chromium.
All 17 checks passed, with no page errors.

### Mission A – consistent values: "20 and 50 teeth, module 2 mm, driver speed 1500 rpm"

| | Result |
|---|---|
| Gate `centre_1_2` (verification) | passed before the solver ran: 70 vs 70 mm |
| Handoffs (all valid) | S1(user)→S2(engineering) `scene_id` text×36; S2(engineering)→S4(data_analysis) `times_s` list×21; S2→S4 `joint_angles_rad.j_shaft_2` list×21 |
| S2 Reality Engine | Solver kinematics.gear_train 1.0.0: j_shaft_1 1500 rpm, j_shaft_2 −600 rpm |
| S4 Scientific Computing | regression on the handed-off trajectory |
| Cross-checks | solver −600.0000000000001 = calculation −600 = trajectory −600.000000 rpm |
| S5 research | passed both gates, waited for Guardian (`exceeds_autonomy`), owner approved; then **failed: OpenAlex answered HTTP 429** (rate limit) |
| Mission | `completed_with_issues`, objective achieved = **false**: S5 is optional, so every required step produced output, but the objective counts as achieved only when the mission is `completed` with no open issue. The failure is reported, not hidden |
| Coordinator | Guardian asked; the owner approved in the workspace 645 ms after it was shown; local model, **496.9 s**, grounded = true |

Coordinator text (real model output, unedited):

> Mission to create two meshing spur gears with 20 and 50 teeth, module 2 mm, driver speed 1500
> rpm was completed with one issue. Virtual prototype built with centre distance 70 mm and contact
> ratio 1.65576, kinematics simulation confirmed driver speed 1500 rpm and output speed -600 rpm.
> Independent calculations verified ratio 0.4, output speed -600 rpm, and centre distance 70 mm.
> All cross-checks passed. Issue: S5 Retrieve related literature failed with HTTP 429 error.

Per-agent record (from the mission's own records):

| Agent | Steps | Handoffs in / out | Gates passed / failed | Tool time |
|---|---|---|---|---|
| user (stated values) | 1/1 | 0 / 1 | – | 343.1 ms |
| mathematics | 1/1 | 0 / 0 | – | 940.8 ms |
| engineering | 1/1 | 1 / 2 | – | 4.0 ms |
| data_analysis | 1/1 | 2 / 0 | – | 1028.8 ms |
| research | 0/1 | 0 / 0 | – | 342.0 ms |
| verification | – | – | 3 / 0 | – |

In an earlier run of the same script (same day), OpenAlex answered, S5 completed and the
mission was `completed` with objective achieved = true; that run's Coordinator call lapsed (see
below).

### Mission B – controlled inconsistency: "… centre distance 70.5 mm …"

| | Result |
|---|---|
| Gate `centre_1_2` | **failed**: modelled 70.5 mm vs m(z1+z2)/2 = 70 mm |
| S2 solver | skipped with `verification_gate_failed`; never submitted to its tool |
| S4, S5 | skipped; root cause `{"gate":"centre_1_2","agent":"verification","status":"failed"}` |
| Mission | `failed`, objective achieved = false |
| Coordinator | owner approved after 532 ms; local model, 387.6 s, grounded = true |

> Mission failed to create meshing spur gears with 20 and 50 teeth, module 2 mm, centre distance
> 70.5 mm, driver speed 1500 rpm. S2 simulation skipped due to verification failure, S4 and S5
> skipped due to dependencies. Cross-check of centre distance failed (observed 70.5 vs expected
> 70.0). Output speed estimation not evaluable. Objective not achieved.

### Performance (development container, CPU only)

| Measurement | Value |
|---|---|
| Engines, mission A (create → awaiting S5 approval) | 2.52 s |
| Coordinator model call, mission A | 496.9 s (local 4B model, ~16k context, CPU) |
| Coordinator model call, mission B | 387.6 s |
| Owner's click → approval recorded | 532–645 ms (browser automation) |

The Coordinator call dominates. It is a 4B model on four CPU cores; this is a development
container figure, not a target-hardware one.

### Real model vs fixtures

| Part | Real or fixture |
|---|---|
| Plan | deterministic template (`origin: template`), no model |
| Reality Engine, scientific tools, Guardian, persistence, workspace | real |
| Research step | real live OpenAlex (answered 429 in the recorded run) |
| Coordinator text | real local model in this run; `chat_stack.py --mode mock` produces no Coordinator text (`model_unavailable`) and is used only for layout checks |
| `test_missions_team.py` engine tests | fake tools (fixtures); the four real-engine tests use the real engines |

## Defects found by the demonstration and fixed

1. **Workspace crash on templated missions** (`Calls` read `.length` of an absent planning
   trace). Fixed in 431dfec with a regression vitest.
2. **An expired approval was reported as the user's refusal.** The demo stack uses the test
   profile, where Guardian approvals expire after 60 s. The script waited for the mission to
   finish before approving, but a mission stays `running` while its Coordinator waits, so it sat
   out the full 60 s. Guardian expired the approval, and the mission said "the user did not
   approve the agent:coordinator model call". The audit showed no decision at all. Now:
   - the waiter returns only on `approved` / `denied`;
   - an expiry or time-out raises `approval_expired` ("… was not decided before its approval
     expired");
   - a regression test fails before the fix and passes after;
   - the script stops waiting as soon as the Coordinator's approval is pending.
3. **Gate rows overlapped** in the verification panel (the gate id was placed in the 14 px mark
   column). They now use the same mark/description layout as the other checks (checked on a
   screenshot of the fixed build).

## Guardian

- Per-call approvals are unchanged. Every agent tool call and every Coordinator / Planning model
  call is decided by Guardian as that agent. Research (`web.search_scholarly`) and the
  Coordinator's model call each asked the owner. Nothing in the collaboration engine raises an
  agent's autonomy, and agents still execute only tools on their privilege lists.
- The Platform & Guardian lane (commit 9d7e8f8, `wave1-lane-guardian-approvals.md`) found that
  approvals already survived a gateway restart. It added `decided_at`, audited every expiry
  (`approval.expire`) and every reload (`approvals.reload`), and made the retirement of
  tampered rows durable. Start-up never approves anything.
- **Mission-scoped approvals are a documented future option only, not implemented.** One
  approval would cover a named set of tool calls of one mission, with fixed arguments and a
  deadline. It would remove the repeated prompts, but it raises agent autonomy, so it needs the
  owner's explicit decision on scope, expiry and revocation before any work.

## Limits

- The team plan is a deterministic template; real-model planning of this objective failed in
  every bounded run (15–18).
- The Coordinator's consolidation takes 6–8 minutes on this container's CPU.
- After a gateway restart a mission waiting for the owner still waits and continues on the owner's
  decision; a mission cut off mid-run is reported `interrupted` and is not re-run
  (`tests/test_missions_restart.py`). A model call's approval prompt does not survive a restart.
- Retries remain v0's (at most 3 attempts for transient tool errors); there is no
  alternative-route recovery.
- The workspace's step graph scrolls horizontally; the fifth column is partly off-screen at
  1600 px until scrolled.
