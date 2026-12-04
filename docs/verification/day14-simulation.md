# Day 14 Scientific Simulation Engine v0: acceptance

Date: 2026-12-04. Offline tests only: no network, no model, no paid service. The simulations
here are test fixtures with known closed-form solutions. Nothing here is a scientific
finding, and no simulation result is presented as evidence about reality.

## Acceptance criteria

| # | Criterion | Evidence |
|---|---|---|
| 1 | A structured ODE passes through Guardian | `test_simulation_through_guardian_is_persisted` (audit entry `execute:science.simulate_ode`, capability `compute.structured` R0); `test_simulation_tool_definition_and_guardian` (unknown fields, extra arguments and malformed specifications refused before execution; disabled tools refused); `test_simulation_api_respects_disabled_tools` (403) |
| 2 | The isolated worker executes it | every `@needs_scipy` test in `test_simulation.py` except `test_ode_*_in_process` runs `python -I -m vector.scientific.worker` with the rlimits, network namespace and audit hook; the timeout, CPU-limit and cancellation outcomes in `test_timeout_and_cancellation` can only come from the worker |
| 3 | Results are numerically checked | decay, growth, oscillator and coupled tests assert `numerically_verified` from tolerance refinement plus analytical comparison, and also compare with closed forms in the test itself; `test_verification_failures_are_not_presented_as_verified` |
| 4 | Results are persisted | `test_simulation_through_guardian_is_persisted` reopens the database and reads the completed and the failed simulation (existing table `scientific_computation`, no new migration) |
| 5 | Agents propose and inspect simulations | `test_agents_propose_and_inspect_simulations` (EN and AR objectives → spec → tool call → finding with simulation id, digest, status, reality uncertainty; Coordinator lists it); `test_verification_agent_flags_simulations_that_are_not_numerically_verified` |
| 6 | Research references simulations without treating them as evidence | `test_research_report_keeps_simulations_apart` (`## Simulations` section with the reality statement; evidence, claims, findings and hypotheses unchanged; calculations exclude simulations) |
| 7 | Resource limits are tested | `test_resource_limits` (states, parameters, points, output size, expression size, evaluation budget); `test_timeout_and_cancellation`; governance tests in `test_scientific_ops.py` (see below) |
| 8 | Existing functionality intact | full suite with extras 830 passed; base install 730 passed, 100 skipped; tool count test updated 28 → 29 only |
| 9 | Base install works | `test_base_install_without_scientific_packages` (imports blocked; validation and interpretation work; simulation returns `dependency_unavailable`; no optional module imported); full base suite above; CI base jobs on 3.12 and 3.13 |
| 10 | All CI jobs pass | see the commit's CI run (recorded in the Day 14 report) |

## Required tests (Part 4)

| # | Item | Test(s) in `tests/test_simulation.py` unless noted |
|---|---|---|
| 1 | decay | `test_exponential_decay_matches_the_analytical_solution` |
| 2 | growth | `test_exponential_growth_matches_the_analytical_solution` |
| 3 | oscillator | `test_harmonic_oscillator_conserves_energy_and_follows_cosine` |
| 4 | coupled system | `test_coupled_systems` (linear chain with LSODA, Lotka–Volterra with its conserved quantity), `test_stiff_system_with_an_implicit_solver` (Robertson, BDF) |
| 5 | invalid expressions | `test_invalid_expressions_are_rejected` |
| 6 | unknown variables | `test_unknown_symbols_are_rejected` |
| 7 | invalid initial conditions | `test_invalid_initial_conditions_are_rejected` (NaN, inf, non-numeric, missing) |
| 8 | duplicates | `test_duplicate_missing_and_extra_names_are_rejected` |
| 9 | non-finite results | `test_non_finite_results_stop_the_simulation` (`log` of a state reaching 0: code `non_finite`, state `z`, time ≈ 1) |
| 10 | solver failure | `test_solver_failure_is_reported` (`y' = y²`, blow-up at t = 1) |
| 11 | resource exhaustion | `test_resource_limits`; `test_scientific_ops.py`: `test_capacity_exhausted_when_busy_and_no_queue`, `test_queue_waits_then_runs_or_times_out`, `test_aggregate_memory_budget`, `test_process_wide_hard_cap` |
| 12 | cancellation and timeouts | `test_timeout_and_cancellation` (wall time → `timed_out`, CPU → `cpu_limit`, cancel event → `cancelled`); `test_scientific_ops.py`: `test_cancel_event_and_task_cancellation_kill_the_worker`, `test_kill_all_stops_every_live_worker`, `test_repeated_requests_leave_no_process_or_directory` |
| 13 | verification failure | `test_verification_failures_are_not_presented_as_verified` (false invariant and wrong reference → `not_verified`; no refinement budget → `partially_verified`) |
| 14 | persistence | `test_simulation_through_guardian_is_persisted` |
| 15 | agents | `test_agents_propose_and_inspect_simulations`, `test_verification_agent_flags_simulations_that_are_not_numerically_verified` |
| 16 | research report | `test_research_report_keeps_simulations_apart` |
| 17 | Guardian | `test_simulation_tool_definition_and_guardian`, `test_simulation_api_respects_disabled_tools` |
| 18 | base install without extras | `test_base_install_without_scientific_packages` + full base-install suite |

Also: `test_simulation_is_reproducible`, `test_simulation_api` (create, list, retrieve,
specification, bounded data window, verification, 404/409), `test_interpret_english_and_arabic_simulation_requests`,
and in-process ODE tests for coverage.

## Results (local, development container)

| Run | Result |
|---|---|
| ruff check, ruff format | clean |
| mypy `src` | no issues in 178 source files |
| import-linter | 18 contracts kept, 0 broken |
| full suite, `--extra scientific` | **830 passed**, 0 failed (5 min 2 s) |
| full suite, base install (`uv sync --locked`) | **730 passed, 100 skipped**, 0 failed; skips are tests needing SymPy, NumPy/SciPy or Pint |
| `test_scientific.py` + `test_scientific_ops.py` + `test_simulation.py` (real worker) | **183 passed** (1 min 28 s) |
| secret scan (`scripts/scan_secrets.py`) | 442 files, 0 findings |

## Coverage, separated

Overall line coverage (90 % with extras) is **not** evidence that worker-only code is covered.
Three separate measurements:

**A. Operation logic, measured in process** (`-k "in_process or handle_ or interpret"`; the
operations and `worker.handle` called directly, no subprocess):

| Module | Coverage |
|---|---|
| `scientific/ops/statistics.py` | 92 % |
| `scientific/ops/symbolic.py` | 83 % |
| `scientific/ops/numerical.py` | 76 % |
| `scientific/ops/units.py` | 67 % |
| `simulation/ode.py` | 87 % |
| `simulation/spec.py` | 87 % |
| `simulation/understand.py` | 91 % |
| `simulation/summary.py` | 21 % (exercised by the API/agent/report tests, not by this selection) |
| total | 80 % |

Day 13 reported 0 % for `ops/*`: those modules ran only in the worker.

**B. Worker behaviour from the parent process** (`test_scientific_ops.py`): `executor.py`
91 %, `engine.py` 72 %, `worker.py` 34 %. `worker.isolate`, `arm`, `probe` and `main` run only
inside the subprocess, which refuses file writes (`RLIMIT_FSIZE=0` and the audit hook), so
coverage cannot record them. They are tested by behaviour: the isolation probe tests and every
worker-backed test above.

**C. Integration and isolation** (full suite): `engine` 93 %, `executor` 93 %, `catalog` 94 %,
`verify` 97 %, `simulation/spec` 96 %, `simulation/summary` 85 %, `simulation/understand` 91 %.
Line numbers for `ops/*` and `simulation/ode.py` in this run come from the in-process tests
only.

## Security tests

* Guardian: `compute.structured` R0 only; audit entries for each execution; disabled tools,
  unknown fields, extra arguments and invalid specifications refused; the API refuses with tools
  disabled.
* No code path: `test_no_eval_exec_sympify_or_lambdify_in_the_scientific_package`
  (`test_scientific.py`) walks the AST of every module in `vector.scientific` and, since Day 14,
  `vector.simulation`, and fails on any call to `eval`, `exec`, `compile` (other than
  `re.compile`), `sympify`, `parse_expr`, `lambdify` or `S`.
* Import contracts: simulation may not import Guardian, storage, models, agents, the web layer,
  the executor or the engine; agents may not import `simulation.ode` or the worker.
* Isolation probe (Day 13 tests): network connect, file write, socket and process creation
  refused in the worker; network namespace enforced in the development container.
* Governance: capacity exhaustion, queue timeout, aggregate memory, process hard cap, cancellation
  while queued or running, `kill_all`, and repeated requests leaving no process or temporary
  directory.

## Resource measurements (development container, standard profile; not a Chromebook)

| Case | Peak worker RSS | RHS evaluations (solve / refinement) |
|---|---|---|
| isolation probe | ≈ 69 MB | |
| statistics (imports `scipy.stats`) | ≈ 118 MB | |
| decay, RK45 | ≈ 105 MB | 92 / 206 |
| oscillator, DOP853 | ≈ 106 MB | 3218 / 7760 |
| Lotka–Volterra, RK45 | ≈ 106 MB | 1346 / 3230 |
| chain, LSODA | ≈ 105 MB | 223 / 285 |
| Robertson, BDF | ≈ 106 MB | 383 / 916 |

Wall time per simulation ≈ 1.3–1.5 s (≈ 1.0–1.2 s importing NumPy/SciPy). Outputs 6–10 KB
at 101 points. Robertson with RK45 exhausts the 200 000-evaluation budget in ≈ 4.4 s
(`limit_exceeded`). With `low_memory` (512 MB address space, one worker) all fixtures above
fit; the 512 MB aggregate budget admits one simulation worker at a time.

## Defects found

* Day 13 executor read the worker's stdout with one `StreamReader.read(n)` call, which returns
  after the first pipe chunk; outputs over ≈ 64 KB were truncated and misreported as
  `worker_failed`. Found by the Day 14 output-size tests; fixed with a capped read loop.
