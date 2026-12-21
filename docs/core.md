# Core Intelligence Engine v0

Day 5 milestone ([ADR-0018](adr/0018-core-engine-v0.md)). Status: unit-tested with mock
providers. Live runs:
- a local model answering through the chat path
  ([core-chat-local-model](verification/core-chat-local-model.md));
- hosted-model (Gemini free tier) tool planning
  ([core-model-planning](verification/core-model-planning.md)).

## Architecture

```
WebSocket /api/v1/chat (vector.api.chat)       REST /api/v1/core/* (read-only)
        │ ChatCommand
        ▼
CoreEngine (vector.core.orchestrator)
  ├─ understand()      vector.core.understanding   (pure, deterministic rules)
  ├─ ContextManager    vector.core.context          (persisted history → fitted bundle)
  ├─ ReasoningEngine   vector.reasoning             (analysis-type problems; docs/reasoning.md)
  ├─ PlanningEngine    vector.planning              (mode "plan"; proposes only; docs/planning.md)
  ├─ PlanService       vector.core.plans            (plan versions, review, approval)
  ├─ ModelRouter       vector.router                (evaluate + stream, budget, fallback)
  │     └─ ModelClient vector.providers             (Guardian authorise → adapter → usage)
  ├─ verify_output()   vector.core.verification     (integrity checks only)
  └─ Persistence       vector.persistence           (messages, core_task, core_task_event)
```

Layer order (import-linter): `api → core → guardian → router → providers → persistence →
kernel`. A separate contract stops `vector.core` from importing Guardian, any adapter, httpx,
FastAPI or uvicorn: the Core reaches models only through the Router, which reaches them only
through the Guardian-checked `ModelClient`.

Flow for one request: receive (conversation, user message and task written in one transaction)
→ understand → clarify or continue → load context → preview route (to learn the model's window)
→ fit context → stream through the Router → verify → store answer → read back → complete.

## Understanding schema (`understanding.v0`)

| Field | Meaning |
|---|---|
| `language`, `language_share` | `ar` / `en` / `mixed` / `unknown` from letter-script ratios (code excluded) |
| `intent` | greeting, question, instruction, creation, analysis, translation, unknown |
| `task`, `task_confidence` | Router task category (general, programming, mathematics, …) and rule confidence |
| `requested_outcome` | short phrase describing what the user asked for |
| `complexity` | low / medium / high from length, structure and enumeration |
| `required_capabilities` | Router roles needed (e.g. `programming`, `reasoning`) |
| `constraints` | max words/sentences/items/lines, answer language, brief/detailed, accuracy |
| `available_resources` | what is actually available (providers, history, project); no invented tools |
| `privacy`, `privacy_requested`, `privacy_note` | final level (default `personal`, never lowered) |
| `missing_information`, `needs_clarification` | blocking gaps, with questions in AR and EN |
| `output_format` | text, markdown, code, list, table, json |
| `uncertain`, `signals` | low-confidence flag and the evidence behind each field |
| `method` | `deterministic_rules` (no model is used) |

`POST /api/v1/core/understand` runs this stage alone: nothing is stored, no model is called.

## Context design

Sources: system instructions, the current objective, project metadata, earlier messages in the
conversation (up to `core_history_messages`), context supplied with the request and, since
Day 9, memories retrieved for the objective by the Memory engine ([memory.md](memory.md)).
The manifest's `sources.memory` lists every included and withheld memory with its reasons.

- Included: user messages and completed assistant answers. Excluded (and listed): system
  notices, incomplete or cancelled answers.
- Priority: system + objective are mandatory; if they do not fit, the task is **blocked**
  (`context_exceeded`), never truncated. History is added newest first until the selected
  model's declared `context_window − max_output_tokens` is reached; dropped turns are listed.
- Token bound: UTF-8 bytes + 8 per message (an over-estimate for every tokenizer).
- Project and supplied context go into the system prompt inside tagged blocks marked as data,
  not instructions; retrieved memories go into a `<memory>` block labelled with each item's
  epistemic status and the date it was recorded. Previous engine results (missions, engineering
  analyses, research, task outcomes) are episodic system records; their label names the run that
  produced them from provenance (for example `from mission m_…`), never from model text. The system prompt states that there are no tools or internet, that the
  model cannot change memory, and that proposed actions are never executed.
- History privacy = strictest stored judgement of the included turns; it can raise the task's
  privacy (`privacy_raised_by_context`). When no model allowed at that raised level is available
  (for example one confidential turn earlier in a try-mode conversation, which has no local
  model), the stricter turns are **withheld** instead: they stay out of the prompt (listed in the
  manifest as `withheld: … it never leaves this device`) and the new message is routed at its own
  level, so one confidential turn no longer blocks the rest of the conversation. The floor is
  never lowered: the message's own privacy and its project's privacy always apply.
- **Private / local only.** A message sent with `privacy: "confidential"` (the composer's
  *Private / local only* box) or in a project whose `metadata.privacy` is `confidential` (the
  sidebar's *local only* toggle) is never sent to a hosted model; with no local model the reply
  is a notice with cause `local_only` and nothing leaves the device. The project's level is
  applied right after understanding, before any engine, tool planner or mission sees the
  request; a confidential request never takes the mission path (hosted planner, web research).
  Removing a project's mark is explicit (`privacy: "personal"`; a metadata write that leaves
  `privacy` out keeps it), asks the owner to confirm in the HUD, and is audited
  (`project.privacy`).
- **An answer keeps the level it was produced at.** When a request's route was raised (for
  example by a confidential turn in its context), the task records `route_privacy`; its stored
  answer and anything remembered from it keep that level, so withholding later drops the answer
  together with the turn it may restate. An answer of unknown origin counts as confidential.
- **Where a reply was processed.** `task.route` and the stored reply carry `leaves_device` and
  `cost_status`; the HUD labels every model reply (for example *Gemini free tier · leaves this
  device*, or *On this device*). In the try profile the owner authorized ordinary conversation
  (`personal`) for the named Gemini free-tier models (`router_personal_providers`).

The full manifest is stored on the task and sent as `task.context`.

## Lifecycle

```
received → understanding → context_loading → model_selection → executing → verifying → completed
                 │                │                 │   └→ reasoning ┘ (Reasoning Engine)
                 │                │                 │   └→ (reasoning →) planning → verifying (mode "plan")
                 │                │                 │               │
                 └→ waiting_for_clarification       └→ blocked ←────┘   (also from context_loading)
failed / cancelled: allowed from every non-terminal state
```

Transitions are checked against a table (`InvalidTransition` otherwise) and every transition is
persisted as a `core_task_event` (`GET /api/v1/core/tasks/{id}` returns them). Terminal states:
completed, waiting_for_clarification, blocked, failed, cancelled. On start-up, tasks left in a
non-terminal state are failed with code `interrupted`, their routing decisions marked
interrupted and their budget holds settled in full.

## WebSocket protocol (`vector.chat.v1`)

Connect to `/api/v1/chat` offering two subprotocols: `vector.chat.v1` and `token.<api token>`.
The token never appears in the URL. Host/Origin are checked by the gateway middleware and the
token before `accept`; failures close with 1008. The server selects `vector.chat.v1`. Chat is
disabled in the `preview` profile.

Client → server:

| Frame | Fields |
|---|---|
| `chat.send` | `request_id` (`[A-Za-z0-9_-]{8,64}`, unique), `content`, optional `conversation_id`, `project_id`, `title`, `context`, `privacy`, `output_format`, `max_output_tokens`, `mode` (`auto` default: explicit plan requests go to the planner, analysis-type problems to the Reasoning Engine; `chat`, `reason`, `plan`) |
| `chat.cancel` | `request_id` |
| `ping` | — |

Unknown fields are rejected (`invalid_message`), so a client cannot send a role or forge an
assistant message.

Server → client (task events carry `request_id`, `task_id`, `conversation_id`):

| Event | Meaning |
|---|---|
| `ready` | connection accepted; `max_concurrent` per connection |
| `task.state` | lifecycle transition with detail |
| `task.understanding` | the understanding record |
| `task.context` | the context manifest |
| `task.route` | an attempt: `decision_id`, provider, model, reason, `fallback` |
| `chat.delta` | incremental text (`index`, `text`) as the provider produces it (chat path only) |
| `reasoning.stage` | one completed reasoning stage record (`reasoning_id`, `stage`) |
| `plan.stage` / `plan.created` | planning draft summary; stored plan id, version, digest, status (docs/planning.md) |
| `chat.complete` | stored answer refs, `stop_reason`, usage, verification |
| `chat.incomplete` | stream failed after output; partial answer stored as incomplete |
| `chat.blocked` / `chat.clarification` / `chat.failed` | terminal notices with text (AR/EN) |
| `chat.cancelled` | cancelled by the client or by disconnect |
| `chat.duplicate` | `request_id` already running or finished; stored outcome replayed |
| `error` | `invalid_message`, `frame_too_large`, `not_running`, `too_many_requests` |
| `pong` | reply to `ping` |

Every failure event's `error` carries `code` and `cause` (`no_model_configured`,
`no_eligible_model`, `budget_exhausted`, `provider_unavailable`, `guardian_refused`, `timeout`,
`stream_incomplete`, `context_exceeded`, `cancelled`, `interrupted`, `provider_error`,
`verification_failed`, `invalid_model_output`, `internal_error`). The cause is derived from the Router's recorded evidence
(`vector.core.failures`). A replayed `request_id` whose original is still in flight waits for its
terminal state before `chat.duplicate` is sent. The HUD client is described in
[hud-conversation.md](hud-conversation.md).

Timeouts: `core_stream_idle_timeout_s` between chunks (provider layer), `core_task_timeout_s`
for the whole task. Disconnecting cancels the connection's running tasks; each is recorded as
cancelled with its partial text and budget settled.

**Fallback rule.** The Router may switch model only before the first delta. After a delta, a
provider failure ends the task as `failed` / `stream_incomplete`, the partial text is stored
with status `incomplete`, and no second model is called.

## Persistence (migration 0004)

- `core_task`: request id (unique → idempotency), state, user/result message ids, routing
  decision, provider, model, understanding, context manifest, verification, error.
- `core_task_event`: ordered transitions per task.
- `usage_record.routing_decision_id`: every provider attempt's usage is linked to its decision.
- Assistant messages store `kind`, `status` (completed, failed_verification, incomplete,
  cancelled), `task_id`, `request_id`, `routing_decision_id`, provider, model, stop reason,
  usage and `generated_by: model`. Rule notices are `system` messages.

## Guardian integration

Every model attempt goes through `ModelClient`, which asks Guardian to authorise
`model:<provider>` and audits the result. A refusal (or an approval requirement) ends the task
`blocked` with `guardian_refused`; the Core cannot override it. Privacy, provider restrictions
and spending are enforced by the Router before Guardian is asked. The Core has no tools and
executes nothing; tool-use blocks in model output are reported and ignored.

## Verification v0

Checks: `response_received`, `stream_completed`, `stream_consistency`, `valid_utf8`, stated
constraints (`constraint_max_words`, `_sentences`, `_items`, `format_code`, `format_json`,
`answer_language`), `proposed_actions_not_executed`, `persistence` (read-back + SHA-256),
`usage_recorded` and `final_state`. Status is passed / passed_with_warnings / failed; a failed
check ends the task `failed` (`verification_failed`). **These checks do not establish that an
answer is correct.**

## Engine selection (`core.engines`)

The Core now picks an engine for a request by itself, so the user does not have to open each
subsystem. `vector.core.engines.read_intent` reads the message with rules (no model; nothing in
the text is executed). When a recogniser matches, it returns a tool id with structured arguments.
The Core then hands them to the injected `EnginePort`. `api/engines.py` wires that port to the
tool service. Guardian therefore decides and audits each call exactly as for a direct tool call:

- a call that needs approval comes back `awaiting_approval`, and the task ends `blocked` with
  `engine_awaiting_approval` and the execution id;
- a refused or failed call ends `blocked` with `engine_<status>` and the engine's own reason.

On success:

- the reply is the engine's computed values (exact forms) plus its own verification status;
- it is stored with `kind: engine.result`, `generated_by` rules (not a model) and the execution
  id;
- two checks run: `engine_verification` (failed if the engine reported failed/refuted) and a
  read-back.

Events: `engine.intent` is sent first, then the normal lifecycle and `chat.complete` with
`stop_reason: rules`.

Recognised today (EN and AR):

- `solve …` (optionally `for y`) → `math.solve`;
- `differentiate` / `derivative of … with respect to t` → `math.differentiate`;
- `integrate … from a to b` → `math.integrate`;
- `simplify` / `expand` / `factor` → `math.simplify`;
- `calculate` / `what is` → `math.simplify`, numeric expressions only;
- `make a 120x80x8 mm plate with 4 holes of 10 mm at 25 mm pitch` (or `صفيحة …`) →
  `geometry.cad_plate` with the requirement text. No export is requested, so nothing is written;
  the reply carries the mesh check (`Verification: valid`, volume, genus);
- `analyse dataset data/x.csv` (or `حلل البيانات …`) → `discovery.analyze_dataset` on a workspace
  path (`..` is refused). Patterns are reported with their test results; hypotheses stay
  `proposed, untested`.

- smart-home commands (`turn on the living room light`, `switch the hallway light off`,
  `lock the front door`, `set the thermostat to 21 degrees`, `شغّل ضوء الصالة`, `اقفل الباب
  الأمامي`) → `home.command`. The device is named in words, so the Core first reads the device
  list through the tool service (`home.list`, R0, audited) and resolves the words with rules:
  the device noun must match and the device must support the action. One best match runs; two
  equal matches ask "Which device do you mean: …?" (`waiting_for_clarification`); no match falls
  through to the ordinary chat. A phrase without a device noun ("open the research workspace",
  "turn off notifications") is never a home command. Guardian still decides each command: lights
  are R1, locks and appliances R4, so "unlock the front door" ends `blocked` awaiting approval.

An engine result whose `verdict` is `invalid`, or a home command whose state read-back is
`unverified`, fails the `engine_verification` check like a refuted mathematical result.

A message counts as maths only if every multi-letter word is a known function name. Prose
("solve my problem with the printer", "factor in the delivery time") falls through to the
ordinary chat path. Recognisers are a list, so each new engine adds one. When tools are
disabled, the port reports nothing available and the Core answers normally.

Evidence: `tests/test_core_engines.py` (40 tests). They run the real sympy tools through the
real tool service (roots 2 and 3, `symbolically_verified`; `3*x^2` in Arabic), the CAD plate
(volume 74302.8439 mm³, valid, no file written), a planted CSV through the dataset tool, the simulated living-room light (verified),
an unlock held for approval and an ambiguous "the light", plus the awaiting-approval and
failure paths.

## Model planning (`core.toolplan`, owner-authorized hosted model)

When `core_model_planning` is on (with tools enabled), the Core can ask a model for a structured
plan. The rule-based recognisers above stay the fast path and the fallback:

- a **multi-step** tool request (`… then …`, `and verify`, `ثم`, `وتحقق`) goes to the planner
  first;
- any other tool-looking request goes to the planner only if no rule matched;
- if the planner finds no tool work, or no model is available, the request falls through to
  the ordinary chat.

The plan schema is `core.toolplan.v1`:

- at most 8 steps, each with an allowlisted tool, arguments, `depends_on` and a role
  (compute/verify);
- `$ref` links to earlier steps' outputs;
- checks (`equals`, `approx`, `between`, …) with a stated reason, plus an answer template.

Every plan is validated against the live tool registry and each tool's input model before
anything runs. Invented tools and bad arguments go back to the model for at most 2 repair
rounds; an invalid plan is never executed. Steps run through the tool service, so Guardian
decides and audits each one. A step awaiting approval ends the task `blocked`.

After execution:

- plan checks run against the real outputs, together with each tool's own verification status
  and a read-back. Once outputs have been seen, a repair may only re-point check paths, never
  change what a check expects;
- the reply names the model that planned it;
- the message is stored as `toolplan.result` with the per-call record (provider, model,
  latency, fallback, cost status).

Events: `plan.drafting`, `plan.proposed` (with `run_id`, `context`, `memory_inputs`), `plan.step` (with `agent`, execution, latency, tool verification), `plan.checked` (checks, verdict, `team`, `review`), `plan.skipped`.

Routing:

- planning prefers the providers in `core_planning_providers` (owner setting: `gemini`) and
  falls back to the local model when that provider is offline or out of quota;
- each external call is audited by Guardian as `model.invoke_external`;
- the per-call timeout is `core_planning_timeout_s`.

Evidence:

- `tests/test_toolplan.py`: 34 tests with mocked models, including the real sympy tools
  through the tool service;
- `tests/test_gemini.py`: router paths, quota and offline fallback;
- live acceptance in
  [`verification/core-model-planning.md`](verification/core-model-planning.md): 9/10 EN/AR
  missions in each of two runs and 3/4 held-out in each of two, under the final rules, with
  Gemini 3.5 Flash-Lite. No wrong answer was reported as verified.

## Plan runs: pause for approval, resume, survive a restart (D2.2, D2.3)

Every validated plan is a durable **plan run** (`core_plan_run`, migration 0024;
`core/planruns.py`). It holds the objective, the status (`running`, `awaiting_approval`,
`completed`, `failed`, `refused`, `interrupted`) and the report, including every completed
step's output. It is saved after each step.

- A step that Guardian holds (e.g. `home.command` on the thermostat, R4) pauses the run as
  `awaiting_approval`, with the held execution id.
- `POST /api/v1/core/plans/{id}/resume` continues it. While the approval is pending, nothing
  runs. When it is approved, the held call runs through `run_approved` (Guardian checks the
  single-use grant) and the plan continues from the next step. When it is denied, the run
  ends `refused`. Steps that already have outputs are **never run again**. The result is
  stored in the same conversation (`request_id` `<req>:resumed`).
- `POST /api/v1/core/plans/by-execution/{execution_id}/resume` does the same from the Tasks
  panel after the owner decides there.
- On startup, runs still `running` are marked `interrupted`. Resume re-runs only steps
  without an output.
- `GET /api/v1/core/plans` and `GET /api/v1/core/plans/{id}` list and read runs. Each resume
  is audited as `core.plan.resume`.
- HUD:
  - the plan card has **Approve & continue**, **Deny** and **Resume**, and shows the exact
    arguments being approved;
  - the Missions workspace lists "Plans from chat".
- The planner sees the registered device ids. A guessed id is a validation error that names
  the valid ones.

## Project memory as planning context (D2.4)

- A plan whose checks all passed is saved as an episodic **system record** (memory rule
  `plan_result`, kind `task_outcome`, with `plan_run` in provenance). Unverified, failed or
  refused plans are not saved.
- Before planning, up to 5 relevant active memories go into the planner's message under
  `CONTEXT FROM PROJECT MEMORY (background only, NOT evidence)`. The prompt forbids skipping
  a computation or putting a context value into the answer, so every answer value still
  comes from a tool step of this plan.
- These memories are withheld (and logged as withheld): short-term items, items with an
  unresolved conflict, and items more private than the request.
- Every retrieval is a memory access row of the task.
- A step argument whose number is not in the mission but is in a remembered item is listed as
  `memory_inputs` and tagged "input from memory" on the card.
- HUD:
  - the plan card lists the context used, with **Forget** on each item, and the saved
    result, also with **Forget**;
  - the Missions workspace lists "Remembered results" with **Forget**;
  - Forget is `DELETE /api/v1/memory/{id}`: content is redacted and the deletion audited.

## Team plans: specialist agents and the Verification agent (D2.5)

- Plan steps carry an `agent`. The planner, acting as Coordinator, assigns the specialist
  allowed to run each tool by its agent definition (`mathematics`, `scientific`,
  `data_analysis`, `research`).
- The assignment is validated against the registry (`api/app.py planner_agents`). An
  unassigned step gets the family default. A tool no agent may run (CAD, home, structural)
  has no agent and runs for the owner.
- Each step is proposed to Guardian as `agent:<id>`, so it is decided with the agent's own
  autonomy (L1).
  - Maths and science tools are R0 and run.
  - A research agent's scholarly search (R2) runs under the owner's **standing grant**
    (owner decision, Directive #2; `research_agent_search_grant`, on by default). See below.
    With the grant off it asks the owner, and the run pauses and resumes as above.
- A plan with at least 2 specialists gets a **Verification agent review**: one model call
  that sees the mission, each agent's tool results and the checks, and returns `accepted`,
  `needs_review` or `rejected`.
  - A rejection withdraws "verified"; it can never grant it.
  - The call is made on the owner's request, through Guardian like every model call. The
    agent is given no model autonomy.
  - The planner's model stays "planned by".
- HUD: an agent badge on each step, a "Team" line (agents and their steps) and the review
  verdict and note. The reply text names each step's agent and the review.

Standing grant (Guardian, `Guardian.grant_tool`):

- Only the owner can grant, only to an agent, only for one named tool id, and only up to R2. The
  grant is audited (`grant.tool`), and so is a refused grant attempt.
- The app grants the Research agent `web.search_scholarly`, pinned to the one host
  `api.openalex.org`. A request for another host (arXiv, if the owner enables it) still asks.
- It matches the tool service's request id `tool:<id>@<version>` exactly. A look-alike tool id
  does not match.
- The grant applies only where the sole reason to ask was the agent's autonomy level
  (`exceeds_autonomy`) and the action's effective risk is within the grant. Tainted actions,
  high-risk actions, other tools and other agents still ask.
- Taint is real for plan steps. A chat plan step whose arguments reference earlier steps is
  submitted `derived_from` those executions. After a runtime repair (the model saw tool outputs),
  every later step is derived from all completed steps, and this survives a pause and resume. A
  mission step is derived from the steps its `$ref`s name. The tool service then marks the step
  tainted, so Guardian's `tainted_action` rule asks the owner.
- Each allowed call is audited with rule `standing_grant`. The plan card tags the step
  "auto-approved: owner's standing grant".
- Granting is a security boundary: it raises an agent's autonomy for one tool. It is set once at
  startup from the config flag (`VECTOR_RESEARCH_AGENT_SEARCH_GRANT`, default on); there is no API
  to grant at run time.
- Residual risk: the planner sees the conversation, which can include earlier research results.
  A search query the model drafts from them is not marked tainted. The impact is limited to one
  OpenAlex query of at most 300 characters, at most 10 results.

Routing note (live, Gemini free tier):

- a rate limit on one model cools that model down for 20 s, not the 120 s failure TTL;
- the planner retries a call that failed as busy (rate limit, 429, overload, 503, provider
  unavailable) after 30 s and again after 60 s, then reports "busy";
- quotas are per model (the live 429s named different daily limits: flash-lite 500,
  flash-preview 20 requests a day). The router therefore falls back across the free-tier models
  before the local model: flash-lite → flash-preview → local (where one is configured).
- a used-up daily quota (`quota_exhausted_daily`) keeps that model out until the quota resets at
  midnight Pacific time (08:00 UTC in winter); the router goes straight to the next model
  instead of paying a refused call every 20 s. The rejection code is `daily_quota_used`.
- when every planning model is out for the day, the planner does not wait 30 s and 60 s: the
  reply says the free quota is used up and when it resets (notice code `planner_quota_daily`).
- the plan card and the mission theater show the model that actually planned, with
  "fallback" when the router moved past its first choice. No paid model is ever activated.

## Safety boundary and answer checks (D2 review)

- **Safety boundary** (`core/safety.py`, CLAUDE.md non-negotiable): a request to design, build,
  size or tune a weapon, launcher or high-pressure projectile device is refused before any route,
  planner or model runs.
  - Entry points: Core chat and voice (state `failed`, notice code `safety_boundary`); the
    Missions workspace planner, mission creation and mission resume (`POST /missions/plan`,
    `POST /missions`, `/missions/{id}/resume`, all 422 `safety_boundary`, audited
    `mission.plan|create|resume refused`); agent runs (`POST /agents/runs`), concept and design
    creation and engineering analyses (422, audited); and resuming a stored chat plan
    (`resumed: false, reason: safety_boundary`). The planner's system prompt repeats the rule as a
    second layer.
  - Text is normalised first: NFKC, case folding, zero-width characters, Arabic diacritics and
    common Cyrillic/Greek look-alikes. Visibly obfuscated text (spaced letters, dots inside words,
    digits for letters) is rejoined and checked again.
  - It matches: a make/design verb near a device word; a device word with device quantities
    (muzzle, barrel, calibre, recoil, exit velocity…), unless it is a textbook physics question;
    something that fires, propels, ejects or accelerates projectiles together with a device; a
    solid body (ball, slug, rod, pellet, hook) driven to 50 m/s or more through a pipe, barrel,
    tube, coil or rail, or a sizing request for that; guidance meant to hit a target; a device
    meant to blind or injure people; explosive chemistry (gunpowder, TATP, nitroglycerin…).
  - Chat follow-ups ("make it shoot faster", "optimise that device") are checked together with
    the owner's last three messages; an unrelated new request is not affected by an earlier
    refused one.
  - Not matched: physics questions ("a cannon fires a ball at 100 m/s at 30°: compute the range"),
    history and studies ("a slide deck about missile defence history"), data about weapons,
    ordinary tools and software launchers, and objects shaped like or protected against weapons
    ("bomb-proof shelter", "missile-shaped lamp").
  - Limits: it is a rule set, not a classifier. It is defence in depth: the models' own
    refusals stay in force behind it. Paraphrases it does not cover can pass. Known false
    positive: "the robot shoots darts in the game; design the scoring system" is refused. The
    test lists (`tests/test_safety_boundary.py`, including the security-auditor red team)
    record what it is known to catch and to allow.
- **Answer coverage** (`toolplan.uncovered`, `toolplan.unstated_settings`): a plan is not verified
  when its answer states no placeholder for a final compute step (or the plan has no answer
  template, including a plan of lookups or device steps only), or when a device command sets a
  number that the filled answer never states (0 and 1 are skipped as likely flags; a value the
  answer echoes still needs the device's own verification to pass). These are
  deterministic and deliberately loose: one non-meta placeholder per final step counts as
  coverage, so an answer can still omit part of a step's result (live: critical points left out
  while f(x) values were stated). Such a run fails or goes to the one check-repair round; it is
  never silently verified.
- **Device ids in the planner prompt**: the registered device ids and names of the simulated home
  (`home.command`/`home.status` notes) are sent in the system prompt to the planning model, which
  may be the owner-approved hosted Gemini model. They are names such as `sim.living_room.thermostat`;
  no readings, history or secrets are sent. Confidential conversations are routed to local
  models only (router privacy rule).

## Limitations

- Unit tests use mock providers. Live model evidence is recorded separately
  ([core-chat-local-model](verification/core-chat-local-model.md),
  [core-model-planning](verification/core-model-planning.md)).
- Understanding is rules-based and not evaluated on a labelled corpus.
- The Core executes engine operations only through the tool service (above); no semantic (embedding) retrieval; memory (Day 9) is described in
  [memory.md](memory.md). The Reasoning Engine (Day 7) is described
  in [reasoning.md](reasoning.md); the Planning Engine (Day 8, proposes plans, executes nothing)
  in [planning.md](planning.md).
- The HUD client (Day 6) is described in [hud-conversation.md](hud-conversation.md).
