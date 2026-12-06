# Parametric Engineering Design & Optimization Engine (V0, Day 20)

`vector.design` turns a concept architecture (Day 19) into a **quantitative, parametric design**.
It declares components, subsystems, interfaces, parameters, design variables, equations,
constraints and objectives, then generates bounded configurations and has every number computed
by the scientific tools. It is a pure library: it never computes or runs anything itself, and it
never invents a value.

Verification of the design model is not a demonstration of a device. No state, level or report
section says "manufactured", "validated" or "ready for production". Manufacturing readiness is
always `not_assessed`.

## Layout

| Module | Role |
|---|---|
| `design/spec.py` | `design.spec.v0`: parameters with provenance, variables, equations, dynamics, constraints, objectives, components, subsystems, interfaces, acceptance; structural validation and limits |
| `design/convert.py` | Drafts a specification from a concept project's structured architecture (concept and architecture versions preserved, links kept) |
| `design/model.py` | Unit scaling to SI, equation order and cycles, dimensional checks of equations and constraints, structure verdict |
| `design/configs.py` | Bounded configuration generation (full factorial or reduced design) and pre-evaluation rejection |
| `design/evaluate.py` | Builds `science.evaluate_model` and `science.simulate_ode` requests, reads results, attaches outputs, constraint checks and eligibility |
| `design/sensitivity.py` | Local one-at-a-time sensitivity, interval spans, high-impact assumptions and unknowns |
| `design/optimize.py` | Multi-objective comparison (reusing `vector.engineering.compare`), Pareto set, bounded refinement |
| `design/verify.py` | `design.verification.v0` with separate levels |
| `design/project.py` | Version history, change application, lifecycle |
| `design/report.py` | 18-section traceable report |
| `tools/design.py` | `DesignService` (persistence, nested tool calls, limits, memory) and the 9 tools |
| `api/design.py` | REST routes under `/api/v1/design` |
| `persistence/migrations/0016_design.*.sql` | `design_project` and the append-only `design_version` log |

Import boundaries are enforced by import-linter. `vector.design` may use `vector.concepts` and the
engineering constraint and comparison modules. It may not import the scientific or simulation
engines, Guardian, storage, tools, agents, the web layer or any process or network module. The
only allowed indirect edges are the engineering module's schema imports. Everything the design
computes goes through the tool service.

## Specification

### Parameters and provenance

Every parameter has a name, a description, a value (or none), a unit, a source, an origin, an
optional valid range and an optional uncertainty.

| Origin | Rule |
|---|---|
| `user_supplied` | Only the user may enter it (403 `user_decision_required` for agents) |
| `measured` | Needs `source.ref`; user-only |
| `manufacturer_specified` | Needs `source.ref` (datasheet); user-only |
| `source_derived` | Needs `source.ref` (research, literature) |
| `calculated` | Needs `source.ref` (the computation) |
| `estimated` | Needs a note or description saying how it was estimated |
| `assumed` | Allowed, but listed as an unresolved assumption in verification and the report |
| `unknown` | Has no value; `required_source` states what would supply it |

A parameter without a value is always `unknown`, and an `unknown` parameter cannot carry a value.
A *measured* uncertainty requires a measured value. Source kinds include `synthetic`, which the
report lists separately as "not data about real parts".

Component and material properties are ordinary parameters referenced by the component, so the
same origins apply: measured, manufacturer-specified, source-derived, estimated, assumed or
unknown. Nothing is looked up or filled from a catalogue: there is no component database.

### Variables, equations, constraints, objectives

- **Variables** (at most 8). Kinds:
  - `continuous`: lower < upper, 2 to 7 points or explicit levels;
  - `discrete`: at least 2 levels;
  - `choice`: at least 2 options. An option sets declared parameters (for example a cell's energy and mass) and can name the component it selects.
- **Equations** (at most 40): `name = expression` in the scientific expression language, with
  a declared unit, source and origin (`user_supplied`, `source_derived`, `concept_model`,
  `convention`). Forbidden content (attributes, imports, strings) is refused at validation.
- **Constraints** (at most 40): quantity, operator (`<=`, `<`, `>=`, `>`, `==`, `between`),
  value(s), unit, hard/soft, category, and the requirement they trace to.
- **Objectives**: quantity, direction, optional weight and unit.
- **Dynamics** (optional): at most 6 ODE states for `science.simulate_ode`, with a horizon.

## Checks

`model.check` returns `design.checks.v0`:

- **Per-equation status:**
  - `consistent`;
  - `partially_checked`;
  - `inconsistent`;
  - `not_checkable` (undefined names);
  - `no_reference` (no declared unit).
- **Per-constraint unit status:**
  - `compatible`;
  - `incompatible`;
  - `unit_unverified` (an unknown unit or dimension);
  - `undefined_quantity`.
- **Coverage:** `full`, `partial` or `none`, with a statement.

A design is **structurally valid** when it has no circular equations, no undefined or
inconsistent equation, every constraint is on a defined quantity with compatible units, and its
interfaces and subsystems refer to known components. Only then can it move past `draft`. A draft
converted from a concept is normally still a `draft`, because the concept's targets name
quantities that no equation defines yet.

## Configurations

`configs.generate` uses a full factorial design when the design space fits within the limit, at
most 48 per round. Otherwise it uses a reduced design: the centre, one-at-a-time sweeps and the
corners. The `left_out` count is reported. A version holds at most 96 configurations.

Hard constraints on fixed quantities, such as a variable's own bound, reject configurations
**before** evaluation, with the rejecting constraint recorded.

## Evaluation

All of these are nested tool calls (`within` the design call):

- **Calculation.** Configurations are batched (at most 50 cases and 40 definitions per batch)
  into `science.evaluate_model`. The engine checks the result independently and reports its
  own verification status.
- **Missing inputs.** A configuration whose inputs include an unknown is `not_evaluable`, and
  the missing names are listed. Nothing is assumed in its place.
- **Simulation.** At most 3 configurations go through `science.simulate_ode` (21 points), with
  eligible configurations first. Simulation reports `not_executable` for unknown inputs and
  `unavailable` without the optional numerical extra.
- **Engineering analysis.** Optional: an engineering problem passed to `design.evaluate` is run
  through `engineering.analyze`.
- **Budget.** At most 8 nested calls per design tool call (`limit_exceeded`, 429). On top of
  that apply the tool service's limits: depth 3, 40 children per execution, cancellation (the
  `cancel` event is checked before every nested call), timeouts and output limits.

Each evaluated configuration records its outputs (SI value, value in the declared unit,
`method: calculation`), every constraint check, and its eligibility:

- `eligible`: every hard constraint is satisfied, with every constraint known;
- `violates`;
- `unknown`;
- `rejected`.

## Sensitivity

`design.sensitivity` runs on the Pareto set when one exists. Otherwise it takes eligible
configurations first, at most 3. For each one it computes:

- **Local coefficients.** Each input is stepped ±5 %, and the coefficient is the relative change in the output over the relative change in the input.
- **Interval spans.** These use the declared uncertainty with its basis, else the valid range, else the variable's bounds.
- **High-impact assumptions.** These are assumed or estimated inputs with |S| ≥ 0.5.

When an output depends on an unknown, or the configuration was not evaluated, the result is
`cannot_be_performed_responsibly`, and the high-impact unknowns are named. Sensitivity is local
and one-at-a-time. It is not a reliability, safety or uncertainty-propagation result, and the
report says so.

## Comparison and optimisation

`design.optimize` compares the configurations with the engineering comparison engine:

- **Eligibility.** Only eligible configurations are compared.
- **Pareto set.** The Pareto set and pairwise trade-offs are reported.
- **Selection.** A single configuration is selected only when explicit weights justify it.
  Otherwise the result is `not_selected` or `tie`.
- **Cost.** Cost is compared only when it was supplied in a currency unit. It is never estimated.
- **Refinement.** Optional, at most 2 rounds. Around each Pareto configuration, continuous
  variables get the midpoints to their neighbouring levels, and choices are restricted to those
  present in the Pareto set. New configurations are deduplicated, bounded by the per-version
  limit, and evaluated the same way.

## Verification record

| Level | Values |
|---|---|
| `structurally_valid` | passed / failed |
| `mathematically_evaluated` | passed / not_run |
| `numerically_verified` | verified / partially_verified / failed / computed_not_verified / not_run |
| `simulation` | completed / partial / not_run |
| `engineering_constraints_satisfied` | `satisfied_in_model_by_N_configuration(s)` / not_satisfied / unknown |
| `experimentally_demonstrated` | always `not_demonstrated` |
| `manufacturing_readiness` | always `not_assessed` |

The record also lists:

- requirements and constraints checked, with result counts;
- equations checked and dimensional verification;
- calculation, simulation and sensitivity execution ids;
- unresolved assumptions and synthetic values;
- missing information with its required source;
- failures.

## Versions and lifecycle

Lifecycle: `draft → specified → configured → evaluated → compared → verification_recorded`.
Moves are forward only.

A change (`set` / `add` / `replace` / `remove` / `title` / `notes`) never overwrites:

- It creates the next version with its actor, reason, parent and diff, and keeps a summary of
  the previous version's results.
- It clears the derived results, and appends a row to the `design_version` log.
- A no-op change is refused.
- A new value without an origin is refused.

For agents, the resulting specification is compared with the previous one. Any added or changed
value attributed to the user, a measurement or a manufacturer is refused, whatever form the
change takes.

## Tools, API and agents

Tools (category `design`, risk 0, capability `design.analysis`):

- `design.create`, `design.update`, `design.generate`, `design.evaluate`, `design.sensitivity`
- `design.optimize`, `design.verify`, `design.inspect`, `design.report`

REST (`/api/v1/design`, token required):

- `GET /capabilities`
- `POST /projects` and `GET /projects?concept_id=`
- `GET` and `DELETE /projects/{id}`
- `GET /projects/{id}/versions`
- `POST /projects/{id}/` followed by `update`, `generate`, `evaluate`, `sensitivity`, `optimize`, `verify` or `memory`
- `GET /projects/{id}/report?format=markdown|json`

Agents:

- The Engineering agent (0.6.0) may use all 9 tools.
- The Scientific agent (0.8.0) may use `design.inspect` and `design.report`.
- Values from the user, a measurement or a manufacturer stay user-only in the service.

Memory:

- `POST …/memory` (user-only) records a system memory that references the design project,
  its version and its specification digest.
- Verification levels are recorded as candidates.

## Integration

| Engine | Integration |
|---|---|
| Concept-to-Reality | `design.create` from a concept and architecture; links the concept id, concept version and architecture id; hazardous or rejected concepts are refused |
| Engineering | Constraint conditions and comparison reused; optional `engineering.analyze` call |
| Scientific | Every calculation is `science.evaluate_model` |
| Simulation | Dynamics run through `science.simulate_ode` |
| Research, Discovery | Links to research and discovery projects (validated to exist) |
| Memory | Design references with provenance (user-only) |
| Coordinator and agents | Through the tool registry and agent tool lists |

## Limits (summary)

| Limit | Value |
|---|---|
| Parameters / variables / equations / constraints / components | 80 / 8 / 40 / 40 / 40 |
| Configurations per round / per version | 48 / 96 |
| Cases per calculation batch / definitions | 50 / 40 |
| Simulations per evaluation | 3 (21 points each) |
| Sensitivity configurations / inputs | 3 / 16 |
| Refinement rounds | 2 |
| Nested calls per design tool call | 8 (plus the tool service's depth 3 and 40 children) |
| Versions kept in state / persisted | 30 / all |
| Report | 120 000 characters |

## Deferred

- Component and material databases (every property is supplied with its source, or stays unknown).
- Global, gradient or stochastic optimisation.
- Monte Carlo uncertainty propagation.
- Tolerance stacks.
- CAD, circuits and BOM. (Day 21 adds visualisation-grade geometry bound to design parameters,
  [geometry-engine.md](geometry-engine.md); a CAD kernel is still deferred.)
- Cost models.
- Manufacturing readiness assessment.
- Experimental validation.
