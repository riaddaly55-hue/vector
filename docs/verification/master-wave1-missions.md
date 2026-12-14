# Master acceleration, wave 1: Mission Engine v0 — verification

Date: 2026-12-14. This is the first critical-path item from the
[master capability audit](master-capability-audit.md) (`core.exec` → `core.verify` → `missions.engine`).
Decision: [ADR-0027](../adr/0027-mission-engine-v0.md). Design: [missions.md](../missions.md).

## What is claimed, and what is not
| Claimed | Not claimed |
|---|---|
| Missions run real engines (Reality, scientific, research or concepts) as their owning agents, through the tool service and Guardian | Any language-model involvement: no model ran. The chat provider in the browser run is the e2e mock, and the mission path does not call it |
| Guardian pauses the network step for the user's approval, and approval or denial in the HUD resolves it | Restart-safe resumption of a waiting mission |
| Acceptance checks and cross-checks between engines decide the outcome | Physical validation: the checks establish consistency under the stated assumptions |
| Missions start from the workspace and from the conversation (EN/AR phrases) | General objective decomposition: two deterministic templates only |
| Live OpenAlex retrieval in the browser run, after approval | That the retrieved works were assessed for relevance (they are listed, not reviewed) |

## Automated evidence
- `backend/tests/test_missions.py` (19 tests). It covers:
  - compilation (EN, AR, three gears, concept);
  - `needs_input`;
  - privilege rules: unknown tool or agent, a tool outside the agent's list, a user step with references,
    references only to ancestors, cycles;
  - an approval pause, then resume;
  - denial → `completed_with_issues`;
  - a cross-check that catches a wrong sign (−610 vs −600 rpm);
  - a refused first step → dependants skipped → `failed`;
  - a failed check → `failed`;
  - cancel and state rules;
  - a platform run through the real gateway context. Actors are `user:owner`, `agent:engineering`,
    `agent:mathematics` and `agent:research`; the approval is listed by `/guardian/approvals`; the report,
    events and audit are checked;
  - a concept mission;
  - the Core launching a mission, and asking for a missing value.
- `frontend/src/test/missions.test.tsx` (5 tests). It covers dependency layout; rendering agents, tools,
  Guardian decisions and cross-checks; approval; polling only while active; the `needs_input` question;
  and EN/AR command names with full Arabic strings. `chat.test.tsx` covers the `mission.started` event.
- Import-linter: the Mission Engine is a pure library (27 contracts, 0 broken).
- Full suites on the development container:
  - backend: 1,221 passed, 5 skipped;
  - frontend: 194 passed;
  - `tsc` and the production build are clean.

## Browser run in the real application
Command: `scripts/e2e/missions_e2e.cjs` against `scripts/e2e/chat_stack.py --mode mock --scholarly openalex`.

The stack is:
- the real gateway, Core, Guardian, tool service, Reality Engine, scientific worker and SQLite;
- headless Chromium at 1600×900.

**Result: 23 of 23 checks passed.** The recording and screenshots were sent to the owner and are not
committed.

### A: a gear mission started from the workspace
**Objective:** "Create two meshing spur gears with 20 and 50 teeth, module 2 mm, driver speed 1500 rpm".

| Step | Actor | Result | Duration |
|---|---|---|---|
| S1 `reality.create` | user:owner | centre distance 70 mm, contact ratio 1.656, 0 interference positions in 24 samples | 237 ms |
| S2 `reality.simulate` | agent:engineering | solver `kinematics.gear_train` 1.0.0: 1500 → −600 rpm | 3 ms |
| S3 `science.evaluate_model` | agent:mathematics | ratio 0.4, n_out −600, a₁₂ 70 mm, numerically verified | 702 ms |
| S4 `web.search_scholarly` | agent:research | Guardian *ask* (`exceeds_autonomy`, R2 over L1). After approval in the HUD: 5 works from OpenAlex (live) | 440 ms |

- **Cross-checks:**
  - output speed: −600.0000000000001 (solver) vs −600 (calculated), passed;
  - centre distance: 70 vs 70 mm, passed.
- **Outcome:** `completed`, objective achieved. The report quotes the objective verbatim and states that
  no language model contributed.
- **Persistence:** events `created → started → step… → awaiting_approval → resumed → step → finished`.
- **Audit:** `mission.create` and `mission.approvals`.
- The mission's scene opens in the modelling workspace.
- **Timings (development container, not the Chromebook):**
  - 1.5 s from Start to the approval pause;
  - 0.84 s from Approve to finished, including the live OpenAlex call.

### B: a mission launched from the conversation, with the network step denied
- "Vector, run a mission to create two gears with 24 and 36 teeth, module 1.5 mm, driver speed 600 rpm".
- The Core launched it and the workspace opened on it.
- Output speed: −399.99999999999994 vs −400 rpm, passed.
- Deny S4 → S4 `refused`, mission `completed_with_issues`. It is not reported as achieved.

### C: a missing value is asked for
- With no driver speed, the workspace shows "What is the driver gear's speed in rpm? (driver_speed_rpm)".
- No mission is created.

No page errors were logged. The deliberate 422 for C is excluded from that count.

## Catalog effect
The catalog changes are in `docs/vision/capability-catalog.yaml`, regenerated:

| Requirement | Change |
|---|---|
| `core.exec.tools` | M0 → M2 |
| `core.exec.multistep` | M0 → M2 |
| `core.exec.async` | M1 → M2 |
| `core.exec.approval` | M2 → M3 |
| `core.verify.completion` | M1 → M2 |
| `agents.net.tools` | M1 → M2 |
| `missions.engine.decompose` | M0 → M2 |
| `missions.engine.validate` | M0 → M2 |
| `missions.engine.inspect` | M0 → M3 |
| `core.verify.math` | integration 2 → 3 |
| `product.proof.visible` | gains this evidence |

- **Registry:** `core.execution` M1 → M2.
- **Unchanged:** `product.proof.realmodel` stays M0. Real-model verification remains the first open item of
  wave 2.

## Base install versus scientific extras
`science.evaluate_model` verifies itself by an independent method only when the optional scientific
extras (SymPy, SciPy) are installed. On the base install it reports `computed`. In that case:
- S3's "verified" check fails, so S3 is `check_failed`;
- the gear mission ends `completed_with_issues`, with "objective achieved" false;
- the cross-checks still pass.

The mission does not call an unverified calculation verified. CI runs the mission tests in both
configurations: the base jobs check this outcome, and the scientific-extras job checks the verified
path. The browser run above used the development environment, which has the extras installed.

## Known limits
- Deterministic templates only. Free-form planning-engine DAGs are not bound to missions.
- No memory write-back.
- No retry policy.
- Waiting missions do not resume after a restart.
- The workspace polls; no push stream.
- Timings are from the development container only.
