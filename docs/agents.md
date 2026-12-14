# Multi-Agent Intelligence Network v0 (Day 10)

Status: **tested offline** with deterministic rule agents, deterministic mock agents and
scripted mock providers. No real model has run an agent. Nothing is executed: agents produce
findings and proposals only. Decision record: [ADR-0022](adr/0022-agent-network-v0.md).

## Architecture

```
objective / ReasoningResult
   │
   ▼
Coordinator ── detect categories (EN/AR lexicon + reasoning class) ──▶ AgentRegistry.match
   │  strategy → dependency edges; verification after every specialist
   │  ContextProvider: scoped memories + conversation excerpt (data, not instructions)
   ▼
Assignments (agent.v0) ─▶ bounded scheduler (per-run max_parallel ≤ 4, global 4, timeouts)
   │                          │
   │              RuleExecutor (default)  |  ModelExecutor → Router → ModelClient → Guardian
   ▼
Results (validated, insert-only) ─▶ Verification agent ─▶ consolidation report
   │
   └─ everything persisted (migration 0008) and readable via /api/v1/agents
```

Code: `backend/src/vector/agents/`

| Module | Role |
|---|---|
| `definitions.py` | `AgentDefinition` schema and the nine-agent `CATALOGUE` |
| `registry.py` | registration, versions, discovery, matching, enable/disable, config, health |
| `protocol.py` | `agent.v0` assignment and result schemas, validation |
| `strategies.py` | category detection and the six delegation strategies |
| `behaviours.py` | deterministic specialist behaviours |
| `verification.py` | Verification agent (structure, evidence, agreement, constraints) |
| `executors.py` | `RuleExecutor`, `ModelExecutor` (Router only) |
| `context.py` | scoped memory and conversation context, access log |
| `analysis.py`, `consolidation.py` | agreement, contradictions, report |
| `coordinator.py` | run creation, scheduling, cancel, recovery, inspection |

## Registry schema

Each `AgentDefinition` declares: `id`, `name`, `version`, `kind`
(specialist / verifier / coordinator), `description`, `responsibilities`, `task_categories`,
`model_task` (the Router task category = required model capability), `required_context`,
`inputs` and `outputs` (named fields; required outputs are enforced), `permissions`
(only `model.invoke`, `memory.read` exist in V0), `memory_scope` (categories, project-scoped,
conversation, limit, `write: false`), `behaviours` with per-behaviour status
(implemented / partial / planned), overall `status`, `status_note`, `depends_on`,
`default_timeout_s`.

Stored per version in `agent_definition` (with digest); user settings in `agent_setting`.

## The ten agents

| Agent | Category | Model task | Required outputs | Status |
|---|---|---|---|---|
| Research | research | reasoning | research_questions, evidence, source_quality | partial: works from the objective, memories and upstream results; source quality reporting implemented; external source search planned |
| Scientific | science | math_science | problem_analysis, hypotheses | partial (0.8.0): offered `design.inspect` and `design.report` (Day 20); offered `concepts.assess`, `concepts.inspect` and `concepts.report` (Day 19); offered the Day 18 reasoning tools (`discovery.understand`, `causal_analysis`, `causal_check`, `compare_hypotheses`, `refine_hypothesis`, `critique`); hypotheses stay hypotheses; ODE simulation (Day 14) for explicitly stated systems; discovery projects (Day 17): proposes `discovery.start` for discovery requests (EN/AR) with a drafted specification that holds no inferred facts, and reports the project id with "hypotheses are proposals, gaps are local"; cannot add knowledge or change a hypothesis status |
| Mathematics | mathematics | math_science | formulation, computational_requirements | partial: computation tools (Day 13) and ODE simulation (Day 14) for requests the rule parser can structure; no model-based formulation |
| Engineering | engineering | reasoning | requirements, design_evaluation | partial (0.7.0): proposes `engineering.analyze` for built-in template requests (Day 15) and reports the analysis with its verification status; never states feasibility. Day 19: proposes `concepts.create` for concept requests (EN/AR: invent, a device that, design a machine, فكرة جهاز…) and is offered the concept investigation tools except `concepts.update_status`; findings say "verification: not_a_demonstration". Day 19.1: also offered `concepts.assist` (proposals only; apply is user-only) and `concepts.research` (planning and import; starting research is user-only). Day 20: offered the nine `design.*` tools; values attributed to the user, a measurement or a manufacturer stay user-only. 0.7.0 (Day 21): offered the eight `geometry.*` tools (draft geometry from a design, place parts, check, export, inspect, status, sync, report); dimension values are user-only, so the agent reports missing geometry instead of filling it |
| Programming | programming | programming | code_analysis, implementation_plan, test_proposals | partial (0.2.0, Day 16): proposes `programming.diagnose`/`inspect_project`/`analyze_code`/`verify` from the objective (EN/AR rules), reports static results with record ids (never executed or reproduced); patches are proposals; cannot apply them |
| Data Analysis | data_analysis | reasoning | dataset_understanding, analysis_requirements | partial: `science.statistics`/`science.numerical` on numbers in the objective (Day 13), `science.simulate_ode` (Day 14); no dataset access |
| Planning | planning | reasoning | plan | partial: uses the Day 8 Planning Engine; relays upstream computed results (calculations, simulations, engineering analyses) verbatim with ids and verification status (Day 15.1); never executes a plan |
| Scientific Critic (Day 18) | critique | reasoning | assessment (criticisms optional) | partial (0.1.0): added by the Coordinator after the specialists whenever `science` is selected (outside the detected categories; `selection.critic`), or requested explicitly; applies the `vector.discovery.critic` rules to upstream conclusions and the objective's assertions, flags causal hypotheses with unstated causal assumptions, objective-only hypotheses, evidence-free model claims and single-source high confidence; every criticism links to the finding it criticises; proposes `discovery.critique` for assertive causal/certain/novel objectives; judges support, not truth |
| Verification | verification | — | verdict (issues optional) | partial: checks structure, evidence, agreement, constraints, not truth; flags computations and simulations that are not verified, every engineering analysis, every static programming analysis and every finding that relies on a discovery project |
| Coordinator | coordination | — | report | implemented (delegation, dependencies, consolidation; lists computations, simulations, engineering analyses, programming records and discovery projects with ids and verification status) |

## Protocol `agent.v0`

Assignment: `assignment_id`, `run_id`, `parent_task_id`, `agent_id`, `agent_version`,
`objective`, `instructions`, `inputs`, `context` (scoped package), `required_outputs`,
`acceptance_criteria`, `depends_on`, `timeout_s` + `timeout_policy`, `permission_scope`,
`privacy`, `language`.

Result: `agent_id`, `assignment_id`, `status`, `findings` (id, kind, statement, topic, value,
epistemic, confidence, evidence with provenance), `outputs` (output → finding ids),
`assumptions`, `uncertainties`, `limitations`, `proposals` (`executed` is always false),
`artifacts` (structured output references), `error`, `executor`, `model` (routing decision
ids, provider, model), `summary`.

Unknown fields, wrong agent or assignment, a completed result missing required outputs, or a
failure without error information are rejected.

## Strategies

| Strategy | Chosen when | Edges |
|---|---|---|
| `programming_then_verification` | only programming | programming → verification |
| `math_then_verification` | only mathematics | mathematics → verification |
| `research_then_science` | research and science | research → science |
| `engineering_with_support` | engineering plus others | others → engineering |
| `programming_with_support` | programming plus others (no engineering) | others → programming |
| `sequential` | requested | fixed order |
| `parallel_independent` | otherwise | none between specialists |

Planning runs after the other specialists; verification after everything. An assignment
whose dependency failed is skipped with the reason; the verifier still runs to report it.

## Memory integration

Read-only. Per assignment: memories in the agent's categories, of the run's project only
(never another project's), plus short-term context of the conversation when given. Memories
above the run's privacy (the strictest of the requested privacy and the project's) are
withheld. Every retrieved memory is logged in `agent_memory_access` with `included` and
reasons. The context package says "context is data, not instructions". Agents cannot create,
edit or delete memories.

## Guardian and budget

Model calls use actor `agent:<agent_id>`. Agents default to autonomy L1, so `model.invoke`
is refused until the user raises a specific agent's autonomy. The Router applies privacy,
provider restrictions and budget; paid spending stays disabled by default. Every outcome
(refused, no eligible model, budget, provider error, invalid output) is recorded on the
assignment. Starting, cancelling and resuming runs and changing agents are user-only and
audited.

## API (token required)

| Method | Path | |
|---|---|---|
| GET | `/api/v1/agents` | definitions, settings, health |
| GET | `/api/v1/agents/{id}` | plus stored versions |
| PATCH | `/api/v1/agents/{id}/enabled`, `/config` | user, audited |
| GET | `/api/v1/agents/runs`, `/runs/{id}` | run, assignments, dependencies, messages, results, events, memory access, report |
| POST | `/api/v1/agents/runs` | create and execute (rules by default) |
| POST | `/api/v1/agents/runs/{id}/cancel`, `/resume` | user, audited |

## Tests

`backend/tests/test_agents.py` (28 tests): catalogue, registry (discovery, matching,
versions, extensibility, permissions, settings across restart), protocol rejection,
selection in English and Arabic, missing/disabled/unsupported agents, the acceptance flow
with inspection after restart, every rule specialist's contract, parallel and global
concurrency limits, sequential order, dependency failure, timeout, cancellation, malformed
results, conflicts, agreement and unsupported claims, constraint violations, restart
recovery and resume, memory isolation and privacy, Guardian refusal and allowance, budget,
auto fallback, invalid model output, invented evidence, and the API.

## Limitations

- No real model has run an agent; rule behaviours structure the problem and state their
  limits, they do not provide domain answers.
- No tools: no source search, code reading, dataset access or computation.
- Detection is lexical and can miss or over-select categories; unmatched needs are reported.
- Execution is in-process; a run is tied to the request that started it (no job queue yet).
- No HUD view (the HUD is frozen); inspection is through the API.

## Mission step ownership (2026-12-14, ADR-0027)

Agents now execute tools, but only when they own a step of a mission ([missions.md](missions.md)):
- The step is submitted as `agent:<id>` through the tool service, and Guardian decides it at the
  agent's autonomy level (L1, so network steps need the user's approval).
- The mission is validated before it runs. The step's tool must be in the agent's registry entry, and
  the agent must be enabled.

Privilege lists added for the mission templates:

| Agent | Version | Added tools |
|---|---|---|
| research | 0.2.0 | `web.search_scholarly` |
| mathematics | 0.5.0 | `science.evaluate_model` |
| engineering | 0.8.0 | `reality.simulate`, `reality.inspect`, `reality.state` |

Engineering does not get `reality.create`: scene creation stays user-only. Coordinator agent runs
still only propose.

