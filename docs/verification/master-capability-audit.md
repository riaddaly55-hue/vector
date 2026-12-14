# Master capability audit (2026-12-14)

The requirement-to-implementation map required by the Master Vision Supplement, Part XXI. It
covers every requirement in the Master Project Vision v1.0, every requirement in the
[supplement](../vision/master-vision-supplement.md), the capability registry
(`backend/src/vector/config/capabilities.yaml`, 76 capabilities) and the implementation and test
evidence in the repository.

| Artefact | Role |
|---|---|
| [`docs/vision/capability-catalog.yaml`](../vision/capability-catalog.yaml) | Source of truth: one entry per requirement, with source section, workstream, weight, the six maturity fields, registry ids, evidence paths, gap and schedule; plus the group dependency graph |
| [`docs/vision/capability-catalog.md`](../vision/capability-catalog.md) | Generated table of every requirement, and the deferred/future list |
| [`master-capability-audit.generated.md`](master-capability-audit.generated.md) | Generated figures: headline metrics, per workstream, maturity distribution, dependency waves, critical path, leverage ranking, requirements scheduled now |
| `scripts/vision/catalog.py` | Validator and generator |
| `backend/tests/test_vision_catalog.py` | CI check: the catalog is valid (unique ids, known registry ids, existing evidence paths, acyclic graph, M3 needs verification, M4 needs production verification) and the generated files are current |
| [`decision-register.md`](../vision/decision-register.md), [`deferred-and-future-capabilities.md`](../vision/deferred-and-future-capabilities.md), [`master-acceleration-roadmap.md`](../roadmap/master-acceleration-roadmap.md) | Supersessions, the deferred scope, and the plan that follows from this audit |

## 1. Method

**Inventory.** The repository was read rather than its reports: the 95 registered tools, the 10
agents, the API routes, the 18 migrations, the 26 import contracts, every engine package and its
tests, and the Phase C verification documents. Statements in earlier reports (including the
supplement's Part XIX) were checked against code and tests before they were used.

**One entry per requirement.** The original specification (Part I §1–§31, Part II §1–§9) and the
supplement (Parts I–XX) were broken into 233 individual requirements. Where both documents state
the same requirement it has one entry citing both sources. Superseded requirements (the cyan
HUD, the Chromebook target) are not entries; the newer decision is, and the supersession is in
the decision register.

**Classification (supplement §44).** Each requirement has a *maturity* (functional completeness)
and five separate fields:

| Field | 0 | 1 | 2 | 3 | 4 |
|---|---|---|---|---|---|
| **M** maturity | not implemented | design, architecture or prototype only | implemented and partially verified | functionally implemented and verified in the supported environment | production |
| **I** integration | none | standalone library | exposed through the API or tools | used by Core / agents in the unified flow | hardened cross-engine contracts |
| **V** verification | none | unit tests | integration tests in CI | end-to-end, real-data or live evaluation | validated on target devices in production |
| **P** performance | unmeasured | measured on the development container | against an acceptance budget | on target hardware | production SLOs |
| **S** security | not addressed | designed | enforced by Guardian and tested | adversarially tested or reviewed | hardened |
| **D** demonstration | none | test output only | scripted demonstration or report | interactive demonstration with a recording | user-facing feature |

Security and performance are *n/a* where there is no surface. Scores are conservative: mock-model,
fake-camera and recorded-fixture evidence never raises verification above 2, and no requirement
is M4 (nothing has been validated for production).

The registry keeps its own older M0–M5 scale for its 76 capabilities; the two scales are not
mixed ([D-09](../vision/decision-register.md)). Each catalog entry lists the registry ids it
relates to, so the registry and the catalog can be cross-checked.

**Weights.** 5 = on the unified-intelligence spine or a safety principle; 4 = a core capability of
a major engine; 3 = an important capability; 2 = supporting; 1 = peripheral or deferred.

**Completion figures (supplement §45).** All are requirement-weighted and computed from the
catalog; the formulas are printed in the generated audit:

- capability implementation = Σ w·M / 4Σ w
- cross-engine integration = Σ w·I / 4Σ w
- verification maturity = Σ w·V / 4Σ w
- production readiness = Σ w·min(M, V, P, S) / 4Σ w
- full vision coverage = share of weight at M ≥ 2 (also M ≥ 1 and M ≥ 3), with and without the
  owner-deferred requirements

Commits, tests, files and days are not inputs.

## 2. Results (baseline before the §47 implementation)

| Scope | Requirements | Implementation | Integration | Verification | Production readiness | Coverage M≥2 |
|---|---|---|---|---|---|---|
| In scope (deferred excluded) | 228 | 44.3% | 42.5% | 37.3% | 9.0% | 61.7% |
| Full vision | 233 | 44.2% | 42.6% | 37.3% | 9.0% | 61.8% |

Maturity distribution: 44 × M0, 55 × M1, 70 × M2, 64 × M3, 0 × M4. The current figures, after
later changes, are always in the [generated audit](master-capability-audit.generated.md).

How to read them:

- **About 44% implemented, 62% of the weighted vision at M2 or better.** Breadth is real: most
  engines exist with Guardian-checked tools, persistence, reports and CI tests.
- **Production readiness of 9%** is the honest figure for "could this ship": almost nothing has
  performance budgets, target-device validation or adversarial security testing.
- **Verification (37%) trails implementation**, because every model-assisted path has met only
  mocks, and the perception and reality work only fake cameras and the development container.
- **By workstream** (in scope): G identity/interface 63%, C research/science 52%, A unified
  intelligence 46%, F platform 45%, E perception 42%, B memory/agents 38%, D engineering/
  simulation 37% implementation.

## 3. Principal gaps

1. **No execution.** Plans are proposals (`docs/planning.md`: "no executor"); agents' actions are
   proposals (`docs/agents.md`: "Nothing is executed"). Tools run only when called one by one.
   `core.exec.*`, `core.verify.completion` and `missions.engine.*` are M0–M1. This is the
   critical path.
2. **No real-model verification.** The router, Core, agents and every model-assisted engine path
   have been tested only with mocks and recorded HTTP fixtures (`product.proof.realmodel`, M0).
3. **No semantic memory.** `memory/vector_index.py` is a port with `NoEmbeddings`; retrieval is
   lexical; engines do not recall each other's results.
4. **No shared contracts** for task specifications, epistemic status and solvers (supplement §40).
5. **No sandbox, secrets vault or queue**, so code cannot be executed, external credentials
   cannot be held safely and long work blocks a request.
6. **Simulation breadth.** ODEs and gear kinematics only; no structural, thermal-field, fluid,
   electromagnetic or optical solver.
7. **No smart-home, lifestyle, knowledge-graph, mobile or full-application work** (M0–M1, planned).

What is solid: Guardian (policy, approvals, hash-chained audit, file scopes, device consent),
the tool registry and service, scientific computing, research retrieval and reporting, the
engineering/concepts/design/geometry/reality chain as separately callable engines, the approved
Supertonic 3 voice (M3; with the known limits recorded in the catalog), the official Orb and
home screen (protected), and the Day 4–5 foundations (M2: mock model, fake camera).

## 4. Status that must not be overstated

- Voice: M3 approved; one automated intelligibility check failed on one English word; Egyptian
  Arabic is weak; physical microphone/speaker tests are incomplete; the wake word needs mic
  activation; real-model end-to-end is unvalidated.
- Orb motion: M-1 and M-2 pass; the owner is not satisfied; M-3 is outstanding; refinement is
  postponed. The animation is not approved.
- Reality (Day 4) and spatial intelligence (Day 5) are M2 foundations: Day 5 was verified with a
  fake camera and a mock model only; the reality solver is closed-form gear kinematics.

## 5. Next step (supplement §47)

The highest-priority implementation that is ready is the mission engine v0 on the critical path
(`core.exec` → `core.verify` → `missions.engine`): its dependencies — planning (M3), the tool
registry and service (M3), Guardian (M2–M3) and SQLite persistence (M3) — are usable now. See the
[roadmap](../roadmap/master-acceleration-roadmap.md), Wave 1. Its own verification document
records what was built and demonstrated.

## 6. After wave 1 (Mission Engine v0, 2026-12-14)

The mission engine v0 has been implemented and demonstrated. Evidence is in
[master-wave1-missions.md](master-wave1-missions.md), and the catalog has been regenerated.

| Scope | Implementation | Integration | Verification | Readiness | Coverage M≥2 |
|---|---|---|---|---|---|
| In scope, baseline | 44.3% | 42.5% | 37.3% | 9.0% | 61.7% |
| In scope, after wave 1 | 46.5% | 46.0% | 40.6% | 9.7% | 66.5% |

**Maturity distribution:**
- M0: 44 → 39
- M1: 55 → 52
- M2: 70 → 76
- M3: 64 → 66
- M4: still none.

**Critical path:** the same groups. The remaining weighted gap falls from 193 to 127.
`core.exec` rises from a mean M of 0.78 to 2.04, and `missions.engine` from 0.00 to 1.78.

`product.proof.realmodel` is still M0. Every model path, including the Core's, is verified only with
mocks; the missions themselves use no model. Real-model verification is the first item of wave 2.

