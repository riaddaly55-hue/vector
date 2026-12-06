# Engineering Intelligence v0 (Day 15)

`vector.engineering` runs a structured engineering **analysis**. It receives a versioned
problem specification. It then:

- organises requirements, constraints and missing information;
- builds or receives design candidates;
- runs the calculations and simulations through the existing Guardian-gated tools
  (`science.evaluate_model`, `science.simulate_ode`);
- compares the candidates against stated criteria;
- verifies what the analysis can and cannot support;
- writes a traceable report.

The package computes nothing itself. Every number in a report is either *supplied*, or
*calculated* / *simulated* by a tool execution whose computation id and verification status it
cites.

> **Engineering feasibility not established.** The analysis checks the stated model against the
> stated criteria. It does not establish that a real design is safe, buildable or feasible. That
> needs validated models, real data, applicable codes and standards, testing and review by a
> qualified engineer. A numerically correct simulation does not establish that a real-world
> engineering design is safe or feasible.

The feasibility status of every analysis is always `engineering_feasibility_not_established`.
The statement appears:

- in the record;
- at the top and the bottom of the Markdown report;
- in every tool output and API overview;
- in each agent finding's uncertainties;
- on each research link.

## Architecture

```
agent / API / research ──► ToolService ──► Guardian (engineering.analysis, R0)
                               │
                               ▼  engineering.analyze handler
                      EngineeringService (one analysis at a time; persists the record)
                               │  submit(tool_id, args)  =  ToolService.submit(..., within=parent)
                               ▼
                      EngineeringEngine (vector.engineering.analysis, 12 stages)
                         │                         │
                         ▼                         ▼
          science.evaluate_model          science.simulate_ode       (each a nested tool call:
          (one call, every candidate)     (one call per candidate)    Guardian decides, audited,
                         │                         │                  persisted as a computation)
                         ▼                         ▼
                      ComputeEngine → isolated, resource-limited worker (Day 13/14)
```

Nested calls are ordinary tool calls:

- `ToolService.submit(..., within=<parent execution id>)` records `parent_execution` in the
  child's origin.
- The child runs inside the parent's concurrency slot, so an analysis cannot deadlock the tool
  semaphore.
- The parent must be a running execution; otherwise the call is refused.
- Guardian checks each child against its own capability (`compute.structured`).
- A disabled or refused child is reported in the analysis as `refused`. It is never bypassed.

### Package layout

| Module | Role |
|---|---|
| `spec.py` | `engineering.problem.v0`: strict, versioned pydantic schema (extra keys refused) |
| `templates.py` | four built-in model templates (equations only; every input value must be supplied) |
| `model.py` | merges template and specification; lists known values and **missing** inputs (never filled in) |
| `requirements.py` | rule-based EN/AR requirement extraction and normalisation, with coverage |
| `constraints.py` | collects conditions (constraints, acceptance criteria, requirement criteria, design-variable bounds) and evaluates them |
| `compare.py` | eligibility, Pareto set, trade-offs, weighted score; selection only when justified |
| `analysis.py` | the 12-stage workflow (`EngineeringEngine.analyze`) |
| `verify.py` | nine verification checks, claim checking, epistemic labels, uncertainties, next steps |
| `report.py` | bounded Markdown report (≤ 60 000 characters), overview and short text |
| `understand.py` | rule-based EN/AR reader that turns a request into a specification for a template |

The integration layer:

- `vector.tools.engineering`: `EngineeringService` and the four tools;
- `vector.api.engineering`: the REST routes;
- `vector.scientific.ops.model`: the new `science.evaluate_model` operation.

An import-linter contract keeps the library pure. `vector.engineering` may not import:

- Guardian, persistence, tools, agents, research, Core or the API;
- the worker, executor or engine, or the scientific operations;
- the ODE solver.

## Problem specification (`engineering.problem.v0`)

| Field | Meaning |
|---|---|
| `name`, `statement`, `domain` | problem statement; domain ∈ mechanical, mechanical_vibration, thermal, energy, general |
| `objectives` | `{id, quantity, direction minimize/maximize, weight?}` (≤ 10) |
| `requirements` | `{id, text, priority must/should/may, category, criterion?, verification}` (≤ 40) |
| `constraints` | `{id, condition, kind hard/soft, requirement?}` (≤ 40) |
| `design_variables` | `{name, unit, lower?, upper?}` (≤ 10) |
| `parameters` | `{name, value or null, unit, source supplied/assumed, assumption}`: an assumed value must name an explicit assumption |
| `assumptions` | `{id, text, category, validity?}`: a validity condition is checked per candidate |
| `required_outputs`, `acceptance_criteria`, `verification_methods` | explicit outputs and pass criteria |
| `model` | `{template?, definitions, dynamics?, metrics, horizon, solver, rtol, atol, output_points}` |
| `candidates` | `{id, name, values (design variables only), attributes + attribute_source, cost {value, currency, source}}` (≤ 12) |
| `generation` | `{levels 2/3, max_candidates}`: a bounds grid when no candidates are given |

A condition is `{quantity, operator <=,<,>=,>,==,between, value, upper?, tolerance?, unit?}`.

Validation rejects:

- names declared twice;
- duplicate ids;
- references to unknown requirements or assumptions;
- candidates setting undeclared variables;
- attributes reusing declared names;
- expressions that do not parse with the safe expression language.

Unknown symbols are not rejected. The analysis reports them as missing.

### Templates (equations only; no material data or prices)

| Template | Definitions | Dynamics / metrics | Checked assumptions |
|---|---|---|---|
| `mass_spring_damper` | ω_n, f_n, ζ, static deflection, settling-time estimate 4/(ζ ω_n) | x′ = v, v′ = (F − c v − k x)/m; max/final displacement, max velocity | MSD-5 underdamped (ζ < 1) where the estimate needs it; cross-check final displacement vs F/k after 3 settling times |
| `lumped_thermal` | C_th, R_th, τ, T_steady, Biot | C dT/dt = Q − hA(T − T∞); final/max/min temperature | LT-1 Biot < 0.1; cross-check final T vs T_steady after 7 τ |
| `axial_member` | stress, strain, elongation, yield ratio σ_y/abs(σ) | — | AX-1 yield ratio > 1; AX-3 states that buckling is **not** analysed |
| `energy_use` | input power, input/useful/loss energy (kWh), energy cost (only with a supplied price) | — | EU-1 0 < η ≤ 1 |

A custom model can declare its own algebraic `definitions` and its own `dynamics`, with states,
equations and metrics.

## Workflow (12 stages, all recorded)

1. **Understanding**: statement, domain, template.
2. **Requirements**:
   - specified requirements plus requirements extracted from the statement (modal verbs in
     English and Arabic);
   - each with its verifying conditions and a coverage of `verifiable`, `not_producible` or
     `not_verifiable`.
3. **Information**:
   - known values and explicit assumptions;
   - **missing** items, never filled in. Reasons:
     - a template input is not supplied;
     - a symbol is undeclared;
     - a parameter has no value;
     - an objective, condition or required output is not produced;
     - a candidate value is absent;
     - the horizon is missing.
   - An optional template input (e.g. the energy price) counts as missing only when a needed
     quantity depends on it. Otherwise it is listed under `optional_not_supplied`.
4. **Constraints**: every condition, with its source and whether it is hard.
5. **Models**: resolved definitions, dynamics, metrics, quantities and units.
6. **Candidates**:
   - supplied candidates, or a bounds grid (G1…);
   - a `baseline` when there are no design variables.
7. **Evaluation plan**: which tool calls are made, with which inputs.
8. **Calculations**: one `science.evaluate_model` call with one case per candidate.
9. **Simulations**:
   - one `science.simulate_ode` call per candidate;
   - `not_run` with the missing inputs when an input is missing;
   - `not_applicable` without dynamics.
10. **Comparison**: eligibility, Pareto set, trade-offs, scores, selection.
11. **Verification**: the nine checks below.
12. **Assessment**:
    - per-candidate status: `meets_stated_criteria_in_model`, `violates_criteria`,
      `incomplete`, `model_assumption_violated` or `no_criteria`;
    - conclusions, each citing its support;
    - an overall result: `criteria_met_by_some_candidates`, `no_candidate_meets_criteria` or
      `incomplete`.

The analysis status is set as follows:

- `failed` when every computation failed;
- otherwise `incomplete` when anything is missing or the assessment is incomplete;
- otherwise `completed`.

## Comparison rules

- Only **eligible** candidates are ranked. A candidate is eligible when every hard condition is
  known and satisfied.
- **Pareto dominance** is computed on all criteria, and trade-offs are listed.
- **Selection** happens only when the criteria and weighting justify it:
  - one criterion, or several with explicit weights → `selected`;
  - best scores within 0.02 → `tie`, with no winner;
  - several criteria without weights, all weights zero, no criteria, or fewer than two complete
    candidates → `not_selected`, with the reason;
  - exactly one eligible candidate → `sole_eligible`, with no ranking.
- **Cost** is compared only from supplied costs in a single currency. No price is ever
  estimated.
- No material property or price is built into any template.

## Verification

| Check | Fails when |
|---|---|
| `requirement_coverage` | a *must* requirement has no condition on a quantity the model produces (should/may: inconclusive) |
| `constraint_satisfaction` | every candidate violates a hard condition (inconclusive when values are unknown) |
| `missing_parameters` | required information is missing |
| `assumption_validity` | a checked assumption is violated for a candidate |
| `mathematical_consistency` | a calculation/simulation cross-check disagrees (passed when cross-checks agree, or when every computation was confirmed by an independent evaluation; otherwise inconclusive) |
| `calculation_verification`, `simulation_verification` | a computation is not verified (from the record's own status) |
| `unsupported_conclusions` | a conclusion lacks support, or a checked claim is unsupported or contradicted |
| `uncertainty_disclosure` | the feasibility statement, limitations or uncertainties are absent |

The overall verification status is set as follows:

- `checks_failed` when any check failed;
- `incomplete` when any check is inconclusive;
- otherwise `checks_passed_in_model`. This is never more than "in the stated model".

`engineering.verify` checks claims. Each claim has a kind of `meets_requirement`,
`satisfies_condition`, `best_candidate`, `verified`, `feasible` or `safe`, and gets a verdict of
`supported`, `contradicted` or `unsupported`. **`feasible` and `safe` are always unsupported.**

### Labels

- Values are labelled *supplied*, *calculated* or *simulated*.
- Computed values carry their record's verification status:
  - *numerically verified*;
  - *partially verified*;
  - *not verified*;
  - *computed*, meaning no independent check ran, e.g. without SymPy.
- The analysis is labelled *engineering feasibility not established*.

## `science.evaluate_model` (new operation)

This operation evaluates up to 40 named algebraic definitions in dependency order (topological
sort; cycles are refused) for up to 50 cases of input values.

- It runs in pure Python in the worker, so it works in the **base install**.
- With SymPy installed, each value is re-evaluated at 40 significant digits and compared at a
  relative tolerance of 1e-9. A match gives `numerically_verified`; without SymPy the status is
  `computed`.
- A definition whose inputs are missing, or whose evaluation leaves its domain, is reported for
  that case. It is never guessed.

## Tools (capability `engineering.analysis`, R0)

| Tool | Arguments | Output |
|---|---|---|
| `engineering.analyze` | `{problem, research_id?}` | analysis id, status, overall, verification, candidate statuses, selection, Pareto set, missing, computations (ids), conclusions, feasibility, digest, text (≤ 3000 chars) |
| `engineering.compare` | `{analysis_id, weights, exclude}` | re-comparison of stored results with other weights (no new computation) |
| `engineering.inspect` | `{analysis_id, section, candidate?}` | one bounded section (overview, stages, requirements, information, conditions, model, candidates, results, evaluation, comparison, verification, assessment, provenance, report) |
| `engineering.verify` | `{analysis_id, claims ≤ 20}` | verification checks plus claim verdicts |

All four tools:

- use strict schemas (`additionalProperties: false`);
- have bounded outputs;
- accept no code.

The deliverable handed to agents carries `engineering` with the analysis id, status, overall
result, verification status, selection, missing items and problem digest.

## Persistence (migration 0012)

The `engineering_analysis` table holds:

- id, name, domain, status, verification_status, problem_digest;
- execution_id, actor;
- research_id (FK, `ON DELETE SET NULL`);
- the full record (JSON);
- created_at.

The down migration drops the table. The analysis's calculations and simulations are stored as
ordinary computation records (table `scientific_computation`, migration 0011), linked by execution id.

## API (`/api/v1/engineering`, token required)

| Route | Purpose |
|---|---|
| `GET /templates` | template inputs, definitions, dynamics, assumptions, limitations |
| `POST /interpret` | EN/AR request → specification **preview** (runs nothing) |
| `POST /analyses` | submits `engineering.analyze` (201; 403 when tools are disabled) |
| `GET /analyses`, `GET /analyses/{id}` | list (filter by research or status); overview plus stages |
| `GET /analyses/{id}/sections/{name}` | one section (`candidate` filter for results/evaluation) |
| `GET /analyses/{id}/report?format=markdown\|json` | the report or the full record |
| `POST /analyses/{id}/compare`, `/verify` | submit `engineering.compare` / `engineering.verify` |
| `POST /analyses/{id}/memory` | reference the analysis from a project's memory (Day 15.1; user action, audited `engineering.memory_reference`) |
| `GET /analyses/{id}/memory?project_id=` | the memories that reference the analysis, with status, epistemic label and ids |

Actions go through the tool service, so Guardian decides them and the audit log records them.
Reads return the stored record.

## Agents, research, memory

Audited on Day 15.1 against the code. Changes were kept to the smallest safe step.

| Agent | Integration with engineering results | Status |
|---|---|---|
| Engineering (0.3.0) | offered `engineering.analyze`/`inspect`/`verify`; *proposes* `engineering.analyze` for template requests (EN/AR, permission `engineering.analysis`); the delivered result becomes a `computed` finding "Engineering analysis … (verification: …)" with the feasibility statement and missing inputs as uncertainties; since Day 15.1 also carries upstream computed findings (calculations, simulations) forward | implemented (V0) |
| Mathematics, Scientific, Data Analysis | unchanged. They run before engineering (`engineering_with_support`), so engineering results never reach them as inputs; their `math.*`/`science.*` tools are the ones an analysis calls (nested), so no calculation or ODE code is duplicated | no change needed |
| Planning | runs after engineering when selected; since Day 15.1 it carries upstream computed findings (including engineering analyses) forward verbatim: same `computed` label, ids and verification status, the original tool evidence and a link to the upstream result. Plans stay proposals: nothing executes a plan or an analysis | partial (relay only) |
| Verification | flags every finding that relies on an engineering analysis, or on a simulation that is not numerically verified, **also when another agent relays it** (Day 15.1) → `needs_review` | implemented |
| Coordinator | the run report's tool summary lists `engineering_analyses` (analysis id, status, overall, verification status, selection, feasibility status) | implemented |

No agent executes a tool: proposals go to the tool service, where Guardian decides them.
Relayed findings are never re-evaluated or upgraded.

Routing recognises damper, damping, stiffness, axial, tie rod, lumped thermal and energy
use/efficiency/consumption, plus the Arabic terms مخمد, كفاءة الطاقة and استهلاك الطاقة.

**Research**
- `engineering.analyze` with `research_id` links the analysis to the research project.
- `GET /research/{id}` lists `engineering_analyses`.
- Research reports have their own `engineering` list and a `## Engineering analyses` Markdown
  section (Day 15.1), between Simulations and Hypotheses. Each analysis is listed with:
  - engineering requirements;
  - assumptions and missing information;
  - candidate designs, with eligibility, assessment and selection;
  - calculations and simulations, with computation and execution ids;
  - verification results;
  - uncertainties;
  - unsupported conclusions, which always include real-world feasibility and safety.
- The analysis's calculations and simulations also stay in the Calculations and Simulations
  sections, marked "part of engineering analysis …".
- An analysis is never evidence: findings, evidence comparisons, contradictions and hypotheses
  never cite it.

**Memory (Day 15.1)**
- A user can reference a stored analysis from a project's memory: `POST
  /engineering/analyses/{id}/memory`, or `EngineeringService.remember`. Agents and the system
  cannot (403).
- This stores the following, through the ordinary memory pipeline (classification, secrets
  check, deduplication, tombstones):
  - one **system record** (`completed_work`, project-scoped, active), summarising status,
    overall result, verification and selection, with the feasibility statement;
  - the analysis's conclusions as **candidates** (`lesson`, epistemic `inference`). They are
    not retrieved for model context until the user confirms them through `/memory/{id}/confirm`.
- Provenance keeps the references: `engineering_analysis`, `problem_digest`, `execution_id`,
  `research_id`. Confirming, rejecting or deleting a memory keeps these ids, and a deleted
  memory's tombstone keeps them without content.
- Privacy is the strictest of personal, the project's privacy and the linked research's privacy.
- Re-referencing is idempotent, and a deleted or rejected memory is not re-learned.
- `GET /engineering/analyses/{id}/memory` lists the memories that reference an analysis.
- Only the summary is stored in memory; the analysis itself stays in `engineering_analysis`
  and is untouched by memory deletion.
- Nothing is written to memory automatically.

## Parametric design (Day 20)

The design engine ([design-engine.md](design-engine.md)) reuses this engine's constraint
conditions and its comparison (Pareto set, weights, selection rules) for multi-objective design
comparison. A design evaluation may also run an `engineering.analyze` problem as a nested call.
Unlike this engine, the design engine converts units to SI and checks dimensions.

## Geometry (Day 21)

The geometry engine ([geometry-engine.md](geometry-engine.md)) gives a design's components
sizes and positions: idealised primitives bound to design parameters, assemblies, mates, and
clearance, containment and interference checks that state their method. The Engineering Agent
is offered its eight tools; it can find missing geometry and report overlaps but never enters
a dimension value. It is visualisation-grade geometry, not CAD.

## Limitations (V0)

- Four templates plus user-declared algebraic/ODE models. There is no structural FEM, CFD,
  fatigue, buckling, circuits, CAD, BOM or tolerance stack-up.
- Units are labels: they are compared as written and never converted. A unit mismatch is
  reported, not converted.
- Requirement extraction is rule-based and links a criterion only to a quantity the sentence
  names by its identifier. A number without a named quantity stays unlinked.
- Generated candidates are grid samples within bounds, not optimised designs.
- No uncertainty propagation. Conditions are checked at the computed values, and margins and
  near-limit flags (< 5%) are reported.
- One analysis runs at a time. Each makes at most 1 + 12 worker calls.
- The analysis never establishes feasibility or safety. Real decisions need validated data,
  applicable codes and standards, testing and review by a qualified engineer.
- No weapons, hazardous systems or dangerous construction instructions are in scope. The
  templates are benign textbook models.
