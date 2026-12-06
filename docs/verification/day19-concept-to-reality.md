# Day 19 Concept-to-Reality Engine V0: verification

Date: 2026-12-06. Every check below is an offline test: no network, no model call, no paid
service.

The test concepts are synthetic and harmless:
- a portable cooler;
- a wave-powered generator (Arabic);
- a desk fan;
- a pump;
- a perpetual-motion claim.

A hazardous phrase is used only to check refusal.

**Nothing here is an invention.** A completed report, calculation or simulation does not show
that a concept works. Experimental feasibility is "not demonstrated" unless the user records
scoped measurement evidence.

Classification:
- **fully implemented**: met within the stated V0 scope, by code and tests;
- **partially implemented**: met with a documented restriction;
- **deferred**: not built.

## Audit summary (before implementation)

| Area | Finding | Decision |
|---|---|---|
| Discovery / Day 18 semantics | the semantic extractor missed concept targets (e.g. "500 Wh", "5 kW") | the concept intake has its own EN/AR target extractor (comparison phrase + number + unit) |
| Units | `science.dimensional_check` needs Pint (optional) | the pure library has a small SI dimension parser; Pint stays available as a tool |
| Scientific computing / simulation / engineering | `science.evaluate_model` (≤ 40 definitions, ≤ 50 cases), `science.simulate_ode`, `engineering.analyze` exist behind Guardian | reuse them as nested tool calls; build cases from the user's values and ranges in SI |
| Discovery / research | `discovery.start` and research evidence rows with provenance exist | `concepts.assess` can open a discovery project (nested call) and import research evidence with its reference |
| Persistence | the Day 17 pattern: JSON state, version-checked updates, append-only transitions | migration 0015, same pattern |
| Agents | the engineering agent handles design requests | it proposes `concepts.create`; the scientific agent reads and assesses |
| Constraints | base install, import contracts, HUD frozen | pure library with a new forbidden contract (22 contracts); no frontend change |

## Acceptance criteria

| # | Criterion | Classification | Evidence and restriction |
|---|---|---|---|
| 1 | Receive a concept | fully implemented | `concepts.create` takes EN/AR text or a `concept.spec.v0` specification (`test_english_intake_…`, `test_arabic_intake`, `test_tools_are_guardian_checked_and_persisted`) |
| 2 | Convert it to requirements | **partially implemented** | functions, performance targets, constraints and acceptance criteria. Restriction: patterns, not language understanding; unusual phrasing may need correction through `concepts.decompose` |
| 3 | Separate known from assumed | fully implemented | origin `user` / `inferred` / `research` on every element, `confirmed: false` for inferred ones, an `explicit_vs_inferred` view; every number in a draft occurs in the text (`test_missing_information_is_listed_never_invented`) |
| 4 | Identify missing information | fully implemented | unknowns (targets, environment, energy source, size/mass, acceptance, lifetime), unknown technology parameters, missing evidence, no literature (`test_claim_categories_…`) |
| 5 | Assess plausibility traceably | **partially implemented** | five classifications, each with reasoning, evidence and limitations; conflicts with basis, causing assumption and reframes; numeric Carnot/Betz/physical-bound checks (`test_classifications_…`, `test_conflicts_carry_…`). Restriction: a short textbook catalogue; novelty is never assessed |
| 6 | Generate architectures | **partially implemented** | baseline, alternative, exploratory and reframes, plus user architectures, with every listed attribute; none selected; values never filled (`test_architectures_compete_…`). Restriction: technology classes, not designs |
| 7 | Manage parameters and constraints | fully implemented | dependency graph, cycles, undefined names, missing required values, units, contradictory bounds in SI, physical impossibility, unbounded assumptions (`test_parameter_graph_…`, `test_units`) |
| 8 | Invoke calculations through Guardian | fully implemented | nested `science.evaluate_model` child record with `parent_execution`, audit entry (`test_evaluation_runs_nested_…`) |
| 9 | Invoke simulations through Guardian | fully implemented | nested `science.simulate_ode` (`test_simulation_through_guardian`, SciPy) |
| 10 | Compare engineering alternatives | **partially implemented** | trade-off table, ten dimensions, five separate feasibility levels, nested `engineering.analyze` for a supplied problem (`test_engineering_and_discovery_integration`). Restriction: dimensions without data read "insufficient data" |
| 11 | Produce a staged prototype plan | fully implemented | S0–S3 with pass/fail criteria, measurements, expertise and a safety review; `cannot_specify_responsibly` and `refused` (`test_prototype_roadmap_and_refusals`) |
| 12 | Produce a traceable report | fully implemented | 18 sections, EN/AR headings, bracketed references, unknowns printed as "unknown" (`test_report_has_18_…`) |
| 13 | Preserve history and provenance | fully implemented | specification versions with diff, actor and reason; major changes user-only and resetting derived results; transitions table; demonstration user-only with scoped measurements (`test_corrections_…`, `test_lifecycle_rules`, `test_evaluation_runs_nested_…`) |
| 14 | Pass all tests | fully implemented | see below |
| 15 | Pass every CI job | see the commit's CI run (recorded in the delivery report) |

## Security

| Requirement | Evidence |
|---|---|
| Every tool goes through ToolService and Guardian | nine tools under `concepts.analysis` (R0); nested calls use `submit(..., within=parent)`; the audit chain is verified |
| No arbitrary code execution | expressions pass the spec's forbidden-text check and the scientific engine's safe expression language; no code, path, URL or command arguments; extra fields are refused (`invalid_arguments`) |
| No autonomous external actions | literature is a proposal (`research.start` not started); measurements are never run; prototype plans are documents (`construction_instructions: false`, `purchasing: false`) |
| No hazardous instructions | hazardous applications get no architectures, evaluations or plans (`test_hazardous_concepts_…`); elevated-risk concepts require a professional safety review |
| No automatic promotion | demonstration and rejection are user-only; demonstration needs measurement ids with scope; computation never sets `experimental` |
| Library purity | import contract "Concepts is a pure library" (22 contracts kept) |
| Base-install compatibility | the library runs with SymPy, mpmath, NumPy, SciPy and Pint blocked (`test_base_install_…`) |

## Test results

| Gate | Result |
|---|---|
| Backend, scientific install (`pytest --cov=vector`) | 960 passed, 1 warning; total coverage 89%. New modules: `catalogue` 100%, `intake` 97%, `architectures` 96%, `assess` 93%, `tools/concepts` 92%, `units` 92%, `api/concepts` 91%, `spec` 91%, `prototype` 89%, `evaluate` 88%, `lifecycle` 87%, `parameters` 86%, `investigate` 82%, `report` 81%, `project` 75% |
| Backend, base install | 854 passed, 106 skipped (optional extras), 0 failed |
| Day 19 tests (`tests/test_concepts19.py`) | 26 passed |
| ruff check / format / mypy (247 files) | clean |
| lint-imports | 22 kept, 0 broken |
| secret scan | 523 files, 0 findings |
| frontend typecheck / vitest | clean / 65 passed (no frontend change; the HUD is untouched) |

### Live end-to-end run

The run used `vector serve` with the default profile and a temporary data directory, and took
2.7 s for the whole script. It showed:
- no token: 401;
- 9 tools listed;
- Arabic idea: `power_output >= 5 kW`, `mass <= 200 kg`;
- perpetual motion:
  - conflict P1 "more energy than it consumes";
  - two reframe architectures;
  - prototype `cannot_specify_responsibly`;
- cooler evaluation:
  - one nested `science.evaluate_model`;
  - battery check `depends_on_inputs`;
  - levels: conceptual consistent, mathematical depends_on_inputs, numerical and engineering
    not evaluated, experimental not demonstrated;
- prototype S0–S3;
- demonstration without evidence refused (`invalid_transition`);
- report with 18 sections;
- transitions: structured → … → prototype_plan_proposed.

### Changed existing tests

These changed because behaviour changed; none was weakened:
- `test_tools.py`: 67 registered tools (58 + 9), and the new `concepts` category.

## Resource measurements

These figures come from the development container, not the reference device. The "max spec"
has 120 parameters (60 derived) and 54 requirements.

| Operation | Time | Peak traced memory |
|---|---|---|
| intake, EN 1,170 characters | 28 ms | 0.18 MB |
| intake, AR 636 characters | 12 ms | 0.10 MB |
| parameter checks, max spec | 28 ms | 0.11 MB |
| assessment, max spec | 102 ms | 0.13 MB |
| architectures, max spec | 46 ms | 0.14 MB |
| prototype plan, max spec | 25 ms | 0.10 MB |
| report, max spec (26 k characters) | 12 ms | 0.20 MB |
| `concepts.evaluate` with one nested worker computation (live) | well under 1 s | worker-bound |

Library process max RSS: 39 MB. No dependency was added; no model is used.

## Limitations

- **Intake** uses patterns:
  - generic quantity names are used when no noun matches;
  - an operator is read only from nearby comparison words, or from "for N hours".
- **The catalogue** is about 32 technology classes and six principles:
  - it is not a literature review;
  - prior art and novelty are not assessed.
- **"Established engineering feasibility"** depends on cited evidence that the user or
  research supplies; the engine does not verify the citation itself.
- **Physical models** come only from the user. Expressions are not dimension-checked by the
  library.
- **Model assistance** (the Model Router) is not used by the concept engine in V0.
