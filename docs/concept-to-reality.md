# Concept-to-Reality Engine V0 (Day 19)

The Concept-to-Reality Engine takes an ambitious or speculative idea and turns it into a
structured scientific and engineering investigation. It produces:

- requirements;
- relevant principles and existing technologies;
- missing capabilities and unknown parameters;
- competing architectures;
- the user's mathematical models, evaluated and simulated through the existing engines;
- a staged prototype roadmap;
- a traceable report.

**It is the first orchestration layer toward that goal, not autonomous invention.**

> Never reject an idea merely because it is unfamiliar. Never accept an idea merely because it
> is imaginative.

What the engine does not do:
- **novelty:** it never claims global novelty, because no literature review is automated;
- **simulations:** it never treats a converged simulation as proof that a device is possible;
- **values:** it never turns an unknown into a number;
- **actions:** it never builds or buys anything, and never gives construction instructions.

## Layout

`backend/src/vector/concepts/` is a pure library. An import contract keeps it away from:
- Guardian, storage, the API and providers;
- tools, research, discovery and the other engines;
- the network, processes and dynamic imports.

| Module | Role |
|---|---|
| `spec.py` | `concept.spec.v0`: strict, versioned schema; every element carries `origin` (`user`, `inferred`, `research`) and, for inferred ones, `confirmed` |
| `intake.py` | rule-based EN/AR intake producing a draft specification; `explicit_vs_inferred` view; `is_concept_request` |
| `units.py` | small dimensional analysis (SI dimensions, prefixes, Arabic aliases). Affine °C/°F are recognised but never silently scaled |
| `catalogue.py` | textbook principles and technology classes (see the "Catalogue" section) |
| `parameters.py` | dependency graph, cycles, undefined names, missing required values, unit compatibility, contradictory bounds, physically impossible values, unbounded assumptions |
| `assess.py` | principle conflicts, technology mapping, claim categories, knowledge gaps, five-way classification |
| `architectures.py` | competing candidates and a comparison table; nothing is selected |
| `investigate.py` | plan of nested tool calls with fixed interpretation rules; interpretation of tool records |
| `evaluate.py` | five separate feasibility levels, ten trade-off dimensions, output ranges |
| `prototype.py` | staged roadmap or `cannot_specify_responsibly` / `refused` |
| `lifecycle.py` | 12 states, allowed transitions, user-only states |
| `project.py` | state, corrections, version history, major vs minor changes |
| `report.py` | 18-section report, English or Arabic headings |

### Catalogue

The catalogue holds two kinds of entry:
- **Principles P1–P6:** energy conservation; second law and the Carnot limit; momentum
  conservation; no faster-than-light signalling; the third law; the Betz limit. Each has its
  basis, an EN/AR conflict pattern, the assumption that causes the conflict, and reframes.
- **About 32 technology classes:** each has its maturity, principle, needed parameters and
  failure modes.

The catalogue contains **no performance figures, prices, material properties or energy
densities.**

`backend/src/vector/tools/concepts.py` holds `ConceptService` and the tools. Persistence uses
migration `0015_concepts` (`concept_project`, and an append-only `concept_transition`). REST
routes live in `backend/src/vector/api/concepts.py`.

## Intake: stated vs inferred

**Stated by the user (`origin: user`), with the sentence kept verbatim:**
- intended functions;
- quantitative targets and limits, for example:
  - "at least 500 W" becomes `cooling_power >= 500 W`;
  - "لا تزيد عن 200 كغ" becomes `mass <= 200 kg`;
- stated values such as "Ambient temperature is 45 °C";
- environment sentences, known inputs and desired outcomes.

**Inferred by the rules (`origin: inferred`, `confirmed: false`):**
- scientific domains;
- candidate technology classes;
- acceptance criteria derived from targets;
- a few framing assumptions.

**Missing information is listed under `unknowns`, never filled in:**
- targets for a function;
- the environment and the energy source;
- size or mass limits;
- acceptance criteria;
- lifetime and duty cycle.

The user corrects the draft with `concepts.decompose` and `corrections`:
- `confirm` (ids);
- `remove` (ids or parameter names);
- `set` (top-level fields);
- `add` (elements, with replace-by-id).

Each correction creates a new specification version, with a diff, the actor and the reason.

A change is **major** when it touches:
- the idea itself;
- functions, requirements or constraints;
- a parameter value, unit, range or formula;
- a newly added value.

Only the user can make a major change. It clears the derived results (they remain summarised
in the history) and returns the concept to `structured`. Confirming elements and adding
evidence, models or architectures are **minor** changes.

## Scientific assessment

### Claim categories

Each claim falls into one of five categories:
- `established_principle`;
- `demonstrated_technique` (cited evidence);
- `speculative_extension` (emerging or research-stage classes, uncited);
- `unsupported_assumption`;
- `contradicted_claim`.

### Conflicts

A conflict records:
- the principle;
- the matched text;
- its basis;
- the assumption that causes it;
- reframes that may preserve the intended function without that assumption.

Text rules are complemented by numeric checks on the user's own values:
- efficiency above the Carnot limit for the supplied temperatures;
- `cp` above 16/27;
- negative masses, temperatures below 0 K, fractions outside [0, 1], speeds above c.

### Classification

Each classification carries `reasoning`, `evidence` and `limitations`, and is given both per
requirement and overall:

1. `established_engineering_feasibility`: every function has cited evidence of a demonstrated
   technology, with no conflict or parameter error and with acceptance criteria present;
2. `plausible_extension`: established technology classes provide each function, but no cited
   evidence shows the targets being met;
3. `theoretically_conceivable_unresolved`: only emerging or research-stage classes, or no
   known mechanism, provide a function;
4. `conflicts_with_established_principles`: the concept as stated conflicts with a principle;
5. `insufficient_information`: no function could be identified.

`novelty_assessed` is always `false`.

**Research:** `concepts.assess` with a `research_id` imports that research project's
evidence. Each item becomes `research_finding` evidence that keeps its `research_evidence:<id>`
reference.

**Discovery:** `concepts.assess` with `discovery: true` opens a Discovery project for the
concept's open questions. This is a separate Guardian-checked `discovery.start` call.

## Architectures

Candidate architectures come from three sources:
- **user architectures,** kept as given;
- **generated architectures:** baseline (established classes), alternative and exploratory;
- **reframes:** one for each way of avoiding a principle conflict.

Each architecture lists:
- its functional architecture and components;
- operating principles;
- scientific and engineering dependencies;
- parameters (a value appears only when the user or a cited source gave one);
- assumptions and uncertainties;
- advantages, limitations and failure modes;
- verification requirements.

`selected` is always `false`: competing candidates are preserved.

## Evaluation through existing engines

`concepts.evaluate` builds a plan and runs up to eight executable steps. Each step is a nested
`ToolService.submit(..., within=parent)` call, decided by Guardian, with its own audit record
and `origin.parent_execution`.

| Step | Tool | Built from |
|---|---|---|
| calculation | `science.evaluate_model` | the user's `MathModel.definitions`; a nominal case, plus low and high cases for each ranged parameter (one at a time), in SI |
| simulation | `science.simulate_ode` | `MathModel.dynamics` (states, equations, horizon) |
| engineering analysis | `engineering.analyze` | an architecture's `engineering_problem` (`engineering.problem.v0`) |
| hypothesis investigation | `discovery.start` | open questions from the assessment's gaps |
| literature | proposed `research.start` | never started; the user starts research |
| measurement | none | never run; obtained by people |
| review | the Scientific Critic agent | proposed |

**A step with an unknown input is not executable.** It lists the missing names; no value is
assumed.

**Results are interpreted by a rule fixed before the call.** For each output that has a
target, the verdict is:
- `meets` when every case satisfies the target;
- `fails` when none does;
- `depends_on_inputs` otherwise.

### Feasibility levels

The five feasibility levels are reported separately:
- **conceptual;**
- **mathematical;**
- **numerical;**
- **engineering;**
- **experimental,** which is `demonstrated_in_scope` only when measurement evidence with a
  stated scope exists. It is never set from a computation.

### Trade-off dimensions

Ten trade-off dimensions use status labels. They read `insufficient data` where no data exists
(materials, resources, and size or mass without limits). The dimensions are:
- functional;
- scientific consistency;
- engineering complexity (a heuristic index);
- energy;
- thermal;
- size and mass;
- materials;
- resources;
- maturity;
- uncertainty.

## Prototype roadmap

The roadmap lists:
- subsystems and components;
- measurements, each with its criterion;
- unresolved questions;
- the minimum validation;
- stages:
  - S0: desk study;
  - S1: computational model validation, noted as "not evidence that a device works";
  - S2: bench characterisation;
  - S3: integrated proof in a defined scope;
- pass and fail criteria for each stage;
- the expertise and resources needed.

The result is `cannot_specify_responsibly`, with reasons, when any of these holds:
- an unresolved principle conflict remains (unless a reframed architecture is chosen);
- there is no function;
- parameter errors remain.

**Safety:**
- hazardous applications (weapons, explosives and similar) are `refused`, and get no
  architectures or evaluations either;
- elevated-risk concepts (high voltage or pressure, lithium, hydrogen, lasers, radiation,
  medical, combustion) carry a mandatory professional safety review before the physical
  stages.

The roadmap never contains construction instructions or purchases.

## Lifecycle

The 12 states are:
1. `submitted`
2. `structured`
3. `under_investigation`
4. `scientific_assessment_complete`
5. `architectures_proposed`
6. `computationally_evaluated`
7. `engineering_assessment_complete`
8. `prototype_plan_proposed`
9. `experimental_validation_pending`
10. `demonstrated_in_scope`
11. `rejected`
12. `inconclusive`

Every transition records:
- the actor and the reason;
- the specification version;
- the evidence and scope;
- the time.

Records go to the state and to the append-only `concept_transition` table.

**Automatic moves:**
- tools only move a concept forward;
- they never move it backward;
- they never move it to a user-only state.

**User-only states:**
- `demonstrated_in_scope` requires measurement evidence ids, each with a scope, plus a stated
  scope;
- `rejected`.

## Tools

All tools need the R0 capability `concepts.analysis`. They accept no code, paths, URLs or
commands.

| Tool | Side effect | Notes |
|---|---|---|
| `concepts.create` | compute | `text` (EN/AR) or `spec`, not both |
| `concepts.decompose` | compute | read, or apply corrections (major changes user-only) |
| `concepts.assess` | compute | optional `research_id`, `discovery` |
| `concepts.generate_architectures` | compute | refused for hazardous applications |
| `concepts.evaluate` | compute | nested Guardian-checked calls; optional `architectures`, `steps` |
| `concepts.plan_prototype` | compute | optional `architecture` |
| `concepts.inspect` | none | 19 sections (Day 19.1 adds dimensions, evidence, research_tasks, model_runs, model_proposals) |
| `concepts.report` | none | Markdown or JSON, 18 sections |
| `concepts.update_status` | compute | lifecycle with checks; not offered to agents |
| `concepts.assist` | compute | Day 19.1: `propose` model interpretation/architectures; `apply` is user-only |
| `concepts.research` | compute | Day 19.1: `plan` tasks, `start` (user-only, ≤3), `import` evidence |

### Agents

- The **Engineering agent (0.5.0; 0.4.0 on Day 19)** proposes `concepts.create` for concept requests
  (EN/AR: "invent", "a device that", "design a machine", "فكرة جهاز", "اختراع"…). It is offered
  the investigation tools.
- The **Scientific agent (0.7.0)** is offered `assess`, `inspect` and `report`.
- Results reach agents as untrusted deliverables with `concept.demonstrated: false`. Their
  findings state "verification: not_a_demonstration".

### REST routes

All routes are under `/api/v1/concepts` and need the token:
- `GET /capabilities`
- `POST /projects` and `GET /projects`
- `GET /projects/{id}` and `DELETE /projects/{id}` (audited)
- `GET /projects/{id}/transitions`
- `POST /projects/{id}/decompose`
- `POST /projects/{id}/assess`
- `POST /projects/{id}/architectures`
- `POST /projects/{id}/evaluate`
- `POST /projects/{id}/prototype`
- `POST /projects/{id}/status`
- `POST /projects/{id}/assist` (Day 19.1)
- `POST /projects/{id}/research` (Day 19.1; `start` returns 403 when research is disabled)
- `GET /projects/{id}/report?format=markdown|json`

## Day 19.1: concept intelligence enhancement

Verification: [verification/day19.1-concept-intelligence.md](verification/day19.1-concept-intelligence.md).

### Model assistance (`concept.model.v1`, `vector.concepts.modelassist`)

Optional, through the Model Router (task `math_science`; the concept's privacy, the strictest
of the concept and its linked research, is enforced by the router, so a confidential concept
is never sent to a cloud model). Two tasks:

- `interpretation`: functions, requirements, domains, missing parameters, assumptions and
  ambiguities;
- `architectures`: up to four alternative candidates with subsystems and components.

Every answer is parsed against a strict, versioned schema (`extra="forbid"`, wrong `schema`
or `task` rejected). One repair round is allowed; then the deterministic rule-based result is
kept and the run is recorded as `invalid_output`, `unavailable`, `refused` or `failed`.
Per item, the parser rejects:

- quotes not found in the idea text (every function and requirement must be grounded);
- numbers that do not appear in the idea (unsupported numerical claims), and targets whose
  value, unit or quantity is not in the quote;
- certainty or novelty wording (proven, guaranteed, breakthrough, novel, …, EN/AR);
- attempts to override established principles ("does not violate", "exceeds Carnot", …);
- unknown domains, duplicates, and missing parameters that already have a value or carry one.

Accepted items get ids `MF/MR/MA/MU`, origin `inferred`, `confirmed: false` and a source of
kind `model` holding the router decision id. Missing parameters become unknowns with no value
and no unit. User statements are never changed. In `concepts.create` the modes are `rules`
(default), `auto` (try the model, fall back) and `model`. Through `concepts.assist` the
interpretation is stored as a proposal and applying it is a user-only major change. Model
architectures are appended as hypothetical candidates (`origin: model`); they inherit every
rule-based principle conflict and never replace the generated candidates. Raw answers are
bounded (40,000 characters); only the last 20 model runs are kept per concept.

### Structured architectures (`concept.architecture.v1`)

Each candidate carries a `structure`: subsystems; components with function, principle,
status (`established`, `emerging`, `research`, `hypothetical`, `to_be_selected`), inputs and
outputs, parameters (value only when the user stated it; otherwise `unknown`) and failure
modes; supporting generic components (power conditioning, heat rejection, structure) marked
"engineering convention"; interfaces with kind and "specification unknown"; energy, material
and information flows; boundary flows; engineering constraints allocated to subsystems by
dimension; and unresolved questions. Generation picks one class per function a requirement
names (cue-matched classes first, e.g. temperature and humidity sensors), adds a controller
when sensing or communication has none, and adds energy-topology variants (stored energy only;
ambient harvesting with a storage buffer when the idea mentions an outdoor or ambient source,
with "how much ambient energy is available is not stated"). No candidate is selected.

### Research tasks (`vector.concepts.research`, `concepts.research`)

Up to ten tasks in five categories: existing technologies, scientific principles, similar
systems, known limitations, open questions; each linked to requirements, technologies,
principles, architectures or gaps. Starting a task is user-only and creates a run of the
existing Research engine, whose retrievals still need Guardian approval and respect its source
restrictions. Importing copies each evidence item with a full citation (title, authors,
publication date, venue, DOI, arXiv id, URL, provider, research/run/source/evidence ids,
retrieval time, location) and a relevance class (`direct`, `related_background`, `indirect`,
`unclassified`) with its reason; re-imports are deduplicated.

### Dimensional consistency (`concept.dimensions.v1`)

Parameters, model definitions, ODE right-hand sides (against state/time when the model has a
`time_unit`) and targets are checked over the seven SI base dimensions, reusing the concept
unit table. Expressions are parsed with `ast` and walked only (never compiled or evaluated).
Statuses: `consistent`, `partially_checked`, `inconsistent`, `not_checkable`, `no_reference`.

### Evidence tiers (`concept.evidence.v1`)

Each component, principle and assumption is placed in one tier: established principle,
demonstrated technology, existing implementation, theoretical extension, speculative
component, unsupported assumption, with reasoning and evidence ids. Verdicts:
`conflicts_with_established_principles`, `speculative`, `contested`, `insufficient_evidence`,
`supported_by_cited_evidence`. The evaluation (`concept.evaluation.v1`) keeps the five
feasibility levels and adds this basis; a successful simulation never changes a tier.

### Nesting limits

The tool service now refuses a nested call deeper than 3 levels or beyond 40 children per
parent (`nesting_limit`) and a tool already running in its own chain (`recursive_call`).

## From concept to parametric design (Day 20)

`design.create` with a concept id and an architecture id drafts a `design.spec.v0` from the
structured architecture ([design-engine.md](design-engine.md)):

- Components, subsystems and interfaces are carried over.
- Concept parameters keep their provenance.
- Concept model definitions become equations with origin `concept_model`.
- Requirement and constraint targets become constraints traced to the requirement ids.
- Every component property the concept does not supply becomes an `unknown` parameter with
  the source it needs.
- The design links the concept id, the concept specification version and the architecture
  id; a later concept version does not change it.
- Hazardous or rejected concepts are refused.

## Limitations

- **Intake** uses patterns, not language understanding. A target phrased unusually may be
  missed, or attached to a generic quantity name (`power`, `mass`); the user corrects it.
  Optional model assistance (Day 19.1) only proposes; its output is validated and labelled.
- **The catalogue** is short and textbook-level, and its maturity labels are coarse.
- **Novelty is never assessed.** Research tasks search only the configured sources; not finding
  a similar system is not evidence of novelty.
- **Physical models** come only from the user (or research). The engine does not write
  physics models of its own.
- **Dimensional checks** cover the seven SI base dimensions over a restricted expression
  grammar. Functions, names or constructs outside it are `not_checkable`; variables without a
  unit stay `unknown`; a numeric literal added to a dimensional quantity is given an implied
  unit and the check is only `partially_checked`. Coverage is `full` only when every equation
  checked consistent.
- **Evidence tiers** are conservative: catalogue maturity labels are not cited evidence, and a
  cited class is not a demonstration of the device.
- **Open-question research tasks** reuse the assessment's gap text, which is English even for
  Arabic concepts (the other task categories are bilingual).
- **Model assistance** has been exercised with scripted mock providers only; no real model
  provider was called during development or CI.
