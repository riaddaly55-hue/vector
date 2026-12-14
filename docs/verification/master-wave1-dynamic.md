# Wave 1 — dynamic missions with a real model (interim record)

Status: **interim**. The isolated tests and the real-model planning stages below have run.
The full browser demonstration (execution, coordinator, memory carry-over) has **not** been
recorded yet. This file will be completed with those measurements; until then nothing here
claims an end-to-end real-model mission succeeded.

## Setup

- Model: Qwen3-4B (Q4_K_M GGUF, Apache-2.0), served locally by llama.cpp `llama-server`
  through its OpenAI-compatible endpoint, on CPU (4 threads). No paid service is used.
  Weights live outside the repository.
- Gateway: `scripts/e2e/chat_stack.py --mode local --model-context 16384`.
- Every model call runs as the calling agent (`agent:planning`, `agent:coordinator`) and
  needs a single-use Guardian approval from the owner (`model.invoke` is R2; agents are L1).

## Isolated tests (scripted model)

`backend/tests/test_missions_dynamic.py` — 26 tests: plan validation, repair, eight classes of
invalid plan, missing-input detection, tool selection, cross-check independence, grounding of
the coordinator's outcome, the full API flow with Guardian approvals, refusal, no-model 503,
and Core launch. These use a scripted model and are **not** real-model evidence.

## Real-model planning runs so far

| Run | Context | Result |
|-----|---------|--------|
| plan2, plan3 | 8k | Understanding ~52–55 s (736–812 in / 308–319 out tokens). Asked-for outputs listed as missing inputs → `needs_input`. Fixed with a `to_compute` field and reclassification. |
| plan4 | 8k | Understanding passed; plan stage refused by the router (`context_exceeded`, conservative byte bound). |
| plan5 | 8k | Understand 48 s (831→312), select tools 17 s (850→58), plan 368 s (1415→1481, parsed). Validator **rejected** the plan with 26 errors (invented numbers, wrong argument schemas, poor tool choice). Repair then hit `context_exceeded`. |
| plan6 | 16k, 1 slot | Understand 61 s (831→321), select tools 50 s (2300→58), plan 551 s (1577→1932, parsed). **Rejected, 19 errors**: invented settings (`concept_version = 1`, `design_version = 1`), 16 argument-schema violations in `design.create`/`geometry.create`, one wrong owner. The first repair was still generating when the 28-minute cap stopped the run. **Failure.** Tool selection: 9 tools, of which `reality.create`, `reality.simulate` and `science.evaluate_model` were relevant and 6 were unnecessary (design, geometry, `science.numerical`). |
| plan7 | hybrid planner | Understand 57 s (831→260), select tools 23 s (941→59), plan 162 s + 2 repairs 180 s each (~800 output tokens each, against 1,932 before). **Failure** after 2 repairs. No invented numbers; all 14 errors were missing arguments for tools without a contract. Cause: tool selection. Reality tools were not chosen; design, `simulate_ode` and `quantity` were picked instead. The area descriptions were the tools' first sentences ("Run a registered solver"). Fixed with accurate area and tool summaries, plus ranking areas by word overlap with the objective. |
| plan8 | + area summaries | Understand 53 s, select tools 9 s, plan 250 s + 2 repairs ~270 s each, all at the 1,200-token cap and **not valid JSON**. **Failure.** The model again chose design, ODE, quantity and sensitivity tools, even though the Reality Engine was ranked first and described accurately. Conclusion: this 4B model cannot reliably choose between ~100 tools. Capability matching is now partly deterministic: when the best-matching area has tools with contracts, only contracted tools are offered (the others are named in the trace). |
| plan9 | contracted tools only | Understand 48 s (709→254), no selection stage (5 tools offered), plan 116 s (1085→633) + 2 repairs ~117 s each. **Failure**, but only 4 errors: correct tools (build, simulate, two calculation steps) and no invented numbers. Both calculation steps had no formulas, and the repairs returned the same plan. Fixed with per-tool step shapes in the decoding schema: calculation tools must have formulas, slot tools must have inputs. Rejected replies are now kept in the trace. |
| plan10 | per-tool step shapes | Understand 45 s (709→267), plan 101 s (1098→582). **First valid plan, first attempt, no repairs.** The model chose 4 steps: build the assembly (user), simulate (engineering), and two formula steps (mathematics) using `driver_speed * driver_teeth / driven_gear_teeth` and `module * (driver_teeth + driven_gear_teeth) / 2`. The binder wrote every argument from stated values. **But** its two cross-checks named outputs that do not exist (`S2.outputs…` without `data.`, the centre distance on the simulate step, right side `S3.formulas.0.name`), and the validator accepted them because it only checked step ids. They would have failed at run time. Fixed: cross-check sides are now checked against declared outputs and formula names (a unique missing prefix is completed and noted). The sign convention of simulated speeds is shown on the tool card. This plan was **not executed**. |
| plan11 | path-checked cross-checks | Understand 36 s (709→250), plan 100 s + 2 repairs ~113 s (~605 output tokens each). **Failure**: steps, tools and formulas were right again (`driven_gear_rpm`, `centre_distance_m`), but the model could not write valid cross-check paths even when given the list of valid outputs. Fixed by taking paths away from the model: a cross-check now names a formula and a checkable quantity (`shaft_speed`, `centre_distance`, `contact_ratio`, with an optional shaft or pair number), and the binder finds the producing step, the declared path, the index (output shaft and first pair by default) and the unit scale. |
| **plan12** | named cross-checks | **First real-model mission planned and executed end to end.** Understand 46 s (709→253), plan 135 s (1092→622), valid on the first attempt; model calls approved by the owner (e2e). Execution 36 s. S1 `reality.create` (user): scene built, centre distance 70 mm, contact ratio 1.65576, 0 interference positions. S2 `reality.simulate` (engineering): j_shaft_1 1500 rpm, j_shaft_2 −600 rpm. S3/S4 `science.evaluate_model` (mathematics): 600 and 70, each numerically verified. Cross-checks: centre distance **passed** (70 = 70 mm, scale 1000 from units); output speed **failed** (−600 vs +600: the model's formula ignored the stated sign convention). Mission status **completed_with_issues**, objective_achieved false. The Coordinator (34 s, 466→114 tokens) was grounded but called the failure a "minor discrepancy"; its instructions now say a sign difference means opposite directions. One episodic memory record kept. |
| plan13 | repeat of plan12 | Understand 70 s, plan 163 s + 2 repairs ~148 s. **Failure.** The model added a `science.unit_convert` step with a string where a number belongs, and the repairs returned the same plan. Cause: `unit_convert` was the only contracted tool without binder slots, so the model had to write its arguments. Fixed: it is now bindable (value from a stated value, `from_unit` from that value's stated unit, target unit as text). **Not reproducible yet:** same objective, different plan. |
| plan14 | unseen objective (conveyor, 960 rpm, 16/64 teeth, module 3 mm) | Understand 59 s (718→282), plan 124 s + 2 repairs. First attempt: one value bound to the wrong input (rpm as teeth, rejected by the unit check) and formulas using an undeclared name. After one repair those were fixed. **Failure** caused by a binder defect: long value names (`number_of_teeth_of_the_pinion`) exceeded the evaluator's 24-character variable names. Fixed: names are capped at 24 characters and kept distinct. |
| plan15 | unseen conveyor objective again, after the name cap; sampled decoding | Understand 50 s (718→287), plan 136 s (1133→724) + 2 repairs ~150 s (~720 output tokens each). **Failure.** The tools were right. Errors: a formula wrote `driver_rpm` (the build tool's input name) instead of the stated `motor_speed` that the same plan had bound to that input; a cross-check compared a speed with a dimensionless "direction" formula (refused by the unit check). The repairs repeated the same errors. Cause: **input binding**. The model mixes the tool's input names with the objective's value names. |
| plan16 | repeat of the gear objective; sampled decoding | **Failure.** A `unit_convert` input was given another step's output path (`S4.result.cases.0.values.centre_distance`) where a stated value name belongs. Cause: **input binding**. The decoding schema let any string through where only a stated name can bind. |
| plan17 | conveyor objective; schema-limited inputs + input-name rewrite + fixed sampling | Understand 52 s (718→296), plan 147 s (1122→765) + 2 repairs ~150 s (~750 out). **Failure.** The rewrite applied where it could (a formula's `module_mm` → the stated `module`, recorded), and the schema produced no path inputs. Remaining errors: `driver_rpm` was used in a formula but never bound in S1 (so there was nothing to rewrite to), and a formula used `shaft_distance`, a name defined in another formula step. Fixed sampling made all three replies identical. |
| plan18 | gear objective; same corrections | Understand 46 s (709→257), plan 151 s (1113→766) + 2 repairs 240 s and 207 s. **Failure on one error:** `output_speed` was defined in two formula steps, so the cross-check could not pick one. All three replies were identical. |

Observed generation speed: ~6.5–8.8 tok/s idle, ~3–4 tok/s under CPU load.

## Run 8: the decisive validation of the first hybrid planner (requested record)

| Item | Result |
|---|---|
| Planning latency | understand 52.6 s (831→316 tokens); select tools 8.9 s (958→48); plan 250.4 s; repair 1 280.2 s; repair 2 258.2 s; **850 s of model time in total** (7,281 in / 3,964 out tokens, cost 0) |
| Capability areas | ranked by the planner: reality first. The model's own area choice was not recorded in the trace for this run |
| Selected tools | design.create, design.evaluate, science.simulate_ode, science.quantity, design.sensitivity, design.report, science.evaluate_model (the Reality Engine tools were **not** selected) |
| Validation errors | every plan reply hit the 1,200-token cap and was **not valid JSON** (3 of 3) |
| Invented values | not measurable: no reply parsed |
| Repair attempts | 2 (the limit), both failed |
| Final plan validity | **invalid** → `plan_invalid`; nothing executed |

Verdict: **Run 8 failed.** After it, unrestricted planning attempts stopped. Each later run (9–16) tested one structural correction.

### Where the failures came from (runs 5–16)

| Cause | Evidence | Correction (architecture, not prompt wording) |
|---|---|---|
| Capability selection / tool discovery | runs 5–8: the model picked design, geometry or ODE tools over the Reality Engine, even when the Reality Engine was ranked first and described accurately | deterministic capability matching: when the best-matching area has contracted tools, only those are offered (run 9 picked the right tools) |
| Input binding | runs 5–7: invented settings, schema-invalid arguments for tools without contracts | the deterministic binder writes every argument from stated values (no invented numbers since run 7) |
| Output wiring | runs 10–11: valid steps and formulas, invalid cross-check paths even with the valid list in the error | named cross-checks (formula + quantity); the binder resolves step, path, index and units |
| Context limits | runs 4–5: `context_exceeded` | 16k context; compact sketch output (~600 tokens against 1,900) |
| Model reasoning limits | run 12: ignored the documented sign convention (−600 against +600); run 14: rpm bound to a tooth-count input (caught by the unit check) | none in the planner: the verifier reports these honestly. A stronger model would reduce them; it needs the owner's approval (paid) |
| Reproducibility | runs 12 and 13: same objective, different plans; no temperature was set, so provider-default sampling was used | **smallest correction (implemented):** deterministic decoding (temperature 0, fixed seed) for planning calls |
| Input binding (names) | runs 15–16: formulas wrote a tool input name instead of the stated name bound to it; a value input was given an output path | **smallest correction (implemented):** (a) the decoding schema gives each slot tool its own step shape, and a value input may only be one of the stated value names (references: a step id; text: a short string); (b) an input name used in a formula resolves to the one stated value the same plan bound to that input, and the rewrite is recorded. Nothing unstated can bind; the binder still checks units, counts and order |
| Binder defects (mine) | run 13: `unit_convert` had no slots; run 14: value names longer than the evaluator's 24 characters | fixed, with tests |

Validation and Guardian were not weakened by any of these: every argument is still checked against the tool's input model, every cross-check against declared outputs, and every model and tool call goes through Guardian.

## End of the bounded validation (runs 15–18)

Per the owner's instruction, unrestricted Qwen3-4B planning attempts have stopped. After runs 9–18:

- **Fixed and no longer seen:**
  - tool selection;
  - invented numbers;
  - schema-invalid arguments for tools with contracts;
  - output-path wiring;
  - value inputs that are not stated names.
- **Still failing, in every run:** consistency of names across the plan (a value used without being bound, a formula referencing a name from another step, a name defined twice). That is cross-step reasoning, which this 4B model does not do reliably at temperature 0.
- **Why repairs did not help:** with fixed sampling, a repair that receives the same errors returns the same plan.

The next corrections supported by this evidence, neither implemented:

1. Merge all formulas into one calculation step that the binder assembles. The model would then list only `name = expression` lines, removing the cross-step and duplicate-name classes.
2. A stronger planning model, which needs the owner's approval (paid/hosted).

**Real-model success so far:** run 12 planned and executed end to end; runs 10 and 12 produced valid plans. Run 12 is not reproducible under sampled decoding.

## Honest limits (so far)

- A 4B local model on CPU is slow (minutes per plan) and has not yet produced a plan that
  passes validation for the gear objective. The validator is doing its job; plan quality is
  the open problem.
- Each model call needs an owner approval. Removing that would raise agent autonomy, a
  security-boundary decision left to the owner.
