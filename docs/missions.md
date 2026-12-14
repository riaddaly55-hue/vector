# Mission Engine v0

A **mission** is one objective carried out as a set of bound steps. Each step is owned by an agent (or by
the user) and runs one tool through the tool service and Guardian. Before a result is reported it is
checked: acceptance checks on each step, and cross-checks between engines.
Decision record: [ADR-0027](adr/0027-mission-engine-v0.md). Evidence:
[verification/master-wave1-missions.md](verification/master-wave1-missions.md).

## Where the code is
| Part | Path |
|---|---|
| Library (schema, references, checks, templates, engine, report) | `backend/src/vector/missions/` |
| Service, tool and agent ports, REST routes, Core port | `backend/src/vector/api/missions.py` |
| Core intent and launch | `backend/src/vector/core/missions.py`, `core/orchestrator.py` (`_mission`) |
| Persistence | migration `0019_missions`, `SqliteMissions` |
| Workspace | `frontend/src/missions/` |
| Tests | `backend/tests/test_missions.py`, `frontend/src/test/missions.test.tsx` |
| Browser run | `scripts/e2e/missions_e2e.cjs` |

## Templates
**`gear_train_investigation`** is chosen when the objective is a gear modelling request (EN/AR, two or
more gears). It needs the teeth counts, the module and the driver speed; if any is missing the request is
answered with `needs_input` and a question, and no mission is created.

| Step | Owner | Tool | Purpose | Acceptance checks |
|---|---|---|---|---|
| S1 | user (stated values) | `reality.create` | build the virtual prototype | scene exists; every pair meshes; no interference; contact ratio ≥ 1.2 (a guideline) |
| S2 | engineering | `reality.simulate` | kinematics solver | solver ok; solver implemented (not a placeholder) |
| S3 | mathematics | `science.evaluate_model` | independent calculation of ratio, output speed, centre distances | numerically verified; no failed definition |
| S4 (optional) | research | `web.search_scholarly` (OpenAlex) | related literature | at least one work retrieved |

Cross-checks:
- the solver's output speed (S2) against the calculated `n_out` (S3);
- each modelled centre distance (S1) against `m(z1+z2)/2` (S3). This one is skipped when the user stated
  a centre distance.

**`concept_investigation`** is used for any other objective. It is a chain of six steps:
create → assess → architectures → evaluate → prototype plan → report. The steps are owned by the
engineering and scientific agents, and an optional research step is added. Its checks keep to the
Concept engine's own rules: novelty is never asserted, and no construction instructions are given.

## Lifecycle
- **Statuses:** `draft` → `running` → (`awaiting_approval` ⇄ `running`) → `completed` |
  `completed_with_issues` | `failed` | `cancelled`.
- **Running:** steps whose dependencies have completed run concurrently.
- **Approvals:** a step that Guardian answers with *ask* pauses the mission. Approve or deny it with
  `POST /missions/{id}/approvals`; this resolves the Guardian approval as the user. A denial marks the
  step `refused`.
- **Skips:** a step whose dependency did not complete is `skipped`.
- **Outcomes:**
  - `completed`: every step completed and every check and cross-check passed;
  - `completed_with_issues`: every required step produced output, but something did not hold;
  - `failed`: anything else.

## API (`/api/v1/missions`, token required; tools must be enabled)
| Method | Path | |
|---|---|---|
| GET | `/templates` | templates and their steps |
| POST | `` | `{objective, template?, research=true, start=false}`. Returns 201 with the mission, or 422 `needs_input` with `question` and `missing` |
| GET | `` | recent missions |
| GET | `/{id}` | the document, plus `running` and `digest` |
| GET | `/{id}/events?after=` | the persisted event log |
| GET | `/{id}/report` | Markdown report (409 until finished) |
| POST | `/{id}/start` | 202 |
| POST | `/{id}/approvals` | `{approve: [step], deny: [step]}`; 202; needs admin actions enabled |
| POST | `/{id}/cancel` | |

## From the conversation
The Core starts a mission only from an explicit phrase:
- "mission: …"
- "run / start / launch / execute a mission to …"
- "مهمة: …"
- "نفذ / ابدأ / شغل مهمة …"

It replies with the bound steps. It does not claim a result, because the checks have not run yet. It then
emits `mission.started`, and the HUD opens the missions workspace on that mission. A missing value is
answered with a clarification and nothing is started.

## Workspace
Open it with "open missions" or "افتح المهام", or from a Core launch. It shows:
- the steps in dependency columns, each with its owner, tool, Guardian verdict and rule, summary and
  duration;
- an approval banner with Approve and Deny buttons;
- the verification panel: statement, cross-checks, acceptance checks, assumptions and limitations;
- the report;
- "Open the scene in Modeling" for gear missions.

It polls every 600 ms while a mission is active.

## Dynamic missions (Wave 1)
Decision: [ADR-0028](adr/0028-dynamic-missions-real-model.md). Code: `backend/src/vector/missions/dynamic.py`
(planner, validation, coordinator), `binding.py` (deterministic argument binding) and `contracts.py`
(input slots, output units, documented outputs and checks per tool); the API
wiring is in `api/missions.py`.

With a model configured (`GET /missions/planner` → `model_available`), "Plan with the model" in the
workspace, or "mission: …" in the conversation, starts a **planning job**:

| Stage | Who | Output (JSON, schema-constrained, then validated) |
|---|---|---|
| understand | Planning agent (model) | summary, capability areas, stated values with their source, quantities to compute, missing inputs |
| select tools | Planning agent (model) | at most 8 tools; the chosen areas are listed in full, the rest of the catalogue by id |
| plan | Planning agent (model) | a **sketch**: steps (one tool each, owner), which stated value feeds which input, which earlier step a step reads, formulas over value names for independent checks, cross-checks, assumptions, limitations |
| bind | deterministic binder | arguments from the tool contracts; units checked, never converted; `$ref`s; cross-check scales from output units |
| repair (≤ 2) | Planning agent (model) | the whole sketch again, given the validator's errors |
| run | agents, through the tool service | as for every mission: Guardian per step, acceptance checks, cross-checks |
| verify | Verification agent (deterministic) | blocks `completed` if a computed result has no independent cross-check |
| consolidate | Coordinator (model) | an outcome in plain text; every number must appear in the recorded results |
| remember | memory | one episodic system record: stated values and results that passed their checks |

Validation rules, failure codes (`needs_input`, `understanding_failed`, `plan_invalid`,
`guardian_refused`, `model_unavailable`) and the reasons are in the ADR. A value the model computed
instead of reading it from the objective is rejected; nothing is assumed when an input is missing.

Every model call is an agent's call (`agent:planning`, `agent:coordinator`). At autonomy L1 Guardian asks
the owner first. The workspace shows the request with Approve/Deny, and an approved call runs once with
its single-use approval.

| Method | Path | |
|---|---|---|
| GET | `/planner` | `model_available` and the tools the planner may offer, with owners |
| POST | `/plan` | `{objective, start=false}` → 202, a planning job |
| GET | `/plan/{plan_id}` | status (`planning`, `awaiting_approval`, `planned`, `started`, `needs_input`, `failed`), the live trace (each model call: stage, actor, model, latency, tokens, router decision, cost), rejected attempts, notes, error, memories offered, the pending approval |
| GET | `/model-approvals` | model calls waiting for the owner |
| POST | `/model-approvals/{approval_id}` | `{approve}`; needs admin actions |

To run with a local model, serve an OpenAI-compatible endpoint on loopback, for example llama.cpp:
`llama-server -m <model.gguf> --host 127.0.0.1 --port 8088 -c 16384 -np 1 --jinja`. Then start the
gateway with `openai_compat_base_url=http://127.0.0.1:8088/v1`, `openai_compat_is_local=true`, and the
model declared in `<data_dir>/models.local.yaml`. `scripts/e2e/chat_stack.py --mode local` does all of
this for tests.

## Limits (v0)
- Without the optional scientific extras, S3 reports `computed` rather than `numerically_verified`. The
  gear mission then ends `completed_with_issues`, by design.
- Template missions (no model configured) use two deterministic templates. Dynamic missions depend on the
  model's quality: a small local model is slow and often needs repairs or fails validation (measured in
  [master-wave1-dynamic.md](verification/master-wave1-dynamic.md)).
- Only verified outcomes of dynamic missions are written to memory, as episodic system records. There is
  no synthesis across missions beyond offering those records to the next planner.
- A mission awaiting approval is resumed only by the running gateway; after a restart it stays waiting.
- Retry covers transient tool failures only (timeouts, unavailable workers or providers: at most 3 attempts).
  There is no alternative-route recovery.
- Checks establish internal consistency under the stated assumptions, not physical validation.
