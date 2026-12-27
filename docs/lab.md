# Virtual laboratory (Directive #8)

From a question to a report that says how far it was checked. Package `vector.inquiry` (pure); tools `lab.*`; REST
`/api/v1/lab/…`; HUD: type "open virtual lab" (العربية: «افتح المختبر الافتراضي»). No product templates: the examples are a
beam, a spring, an infection, a reaction, a cooled chip, a gear pair and a hovering rotor.

| Tool | Risk | What it does |
|---|---|---|
| `lab.model` | R0 | calculates equations written as text; with rates of change (`dx/dt = …`) also their course in time |
| `lab.study` | R0 | experiments on such equations or on any VECTOR calculation without side effects: change one or two values, which value matters, effect of scatter, room before failure, best setting, setting for a wanted result, a small formula instead of the large model |
| `lab.benchmarks` | R0 | 27 reference cases with absolute and relative error, tolerance, source and limits |
| `lab.fields` | R0 | 25 fields: which tools calculate there, what is missing, which reference cases exist |
| `lab.records` | R0 | reads investigations and sources |
| `lab.investigate` | R1 | the whole way in one request: sources, equations, values, runs, analysis, check, report |
| `lab.record` | R1 | adds to an investigation; not offered to the planner |

`POST /lab/jobs` runs a tool in the background (one at a time; cancelling it stops the calculation and everything it started), `GET /lab/resources` shows
processor, memory, disk and graphics processor, `POST /lab/measurements` takes the owner's own measurement.

## The way of an investigation

IDEA → RESEARCH → FORMALIZATION → MODEL → SIMULATION → ANALYSIS → VALIDATION → DOCUMENTATION. A check outside its tolerance
opens a failure: FAILED → ANALYZED → REPAIR → RETEST. It closes only when the cause, the change and a later run of a changed
model are recorded and that run passes the same check: the same result, the same reference, no wider tolerance. A retest that
crashes hands the unmet check on to the next failure, and a run of another model repairs nothing. Until then
the investigation reads "Failed, not repaired yet". An agreement reached that way is marked: the model was changed to meet this
value, so it is no validation; that needs a check of another result. The mark follows the value under another name, in another
unit (`dm = d/1000`) or against a slightly shifted reference. It does not follow a longer calculation from it (`d^2`), nor a value
that is renamed or given another unit in a new run whose settings changed too: who does that on purpose is not stopped. A number
that was put into the model (a given value, a start value) cannot be checked, also not under another name
or in another common unit; a value that never can move counts as given. A formula that hides a given value in another way
(`(F + F)/2`) is not recognised: the record shows the equations, so a reader can.
A result that merely has the same number as an input can. A reference that was typed in wrongly can be corrected by the owner
with a reason: both values stay in the record, and agreement with the corrected one is not counted as a validation.
What was changed and why is the owner's own statement: VECTOR checks that the model did change, not whether the reason is true.

Every entry has one of 13 evidence labels, and each label must bring something: a "known fact" a source, a "simulated
result" a finished run, "Experimental result" needs a measurement that
the owner typed in, and only the owner can write the statement about it. That is a route for the owner, not a tool, so no model and no agent can enter one. A "validated result" needs an agreement of 20 % or closer with a reference that the owner named: when the assistant chose the reference, the investigation reads "compared with a value the owner has not confirmed". Runs in a record are taken
from the stored executions of VECTOR; a run cannot be typed in. Whether an idea is new is never decided.

## How the calculations work

- **Equations** are parsed into a small set of operations and functions; nothing is run as Python code. Rates are solved by
  LSODA (relative tolerance 1e-9; 1e-8 in studies, 1e-7 for shares and scatter), each quantity on its own scale, set anew
  at every step: its size or how far it has moved, whichever is less, so that small changes of a large value (kelvin, a full
  tank) count as much as those of a value that starts at zero. Jumps by the clock (pulses, doses, pulse width control) are found beforehand and the solver stops at each,
  short smooth ones too, down to the limit given below, also several of different width in one expression;
  jumps that depend on the course (contact, `sign(x)`) are located while it runs. Then the course is looked at again at 20,000
  points or more. Where a rate bends sharply inside a step, the rates are added up along that step; when the sum differs anywhere
  from the course (also in the middle, for an event that pushes and pulls alike), the step passed over an event, is thrown away and taken again in small steps. Exactly on a
  border `>` and `>=` differ as written. A switch without a band between on and off is refused with a hint.
  Largest and smallest values are searched on the solution itself, not on the points of the picture.
- **Nothing passed over**: at the end what the rates add up to along the course is compared with how far each quantity moved, within
  0.1 % of all that flowed in and out, however large the quantity itself is. When
  they disagree the course is followed again in shorter steps; when they still disagree the answer says not to rely on the
  numbers, and a study gives no value for that run.
- **Constants** (`g0`, `c0`, …) that a model uses without giving them are named in the answer. `R` and `e` mean several things
  and must be given.
- **Time units**: "for 5 ms" does not say whether the rates count per millisecond or per second. Both are calculated and
  shown; with constants such as `g0` the time is in seconds.
- After a run the course is repeated with a hundredfold coarser tolerance; when the end values differ by more than 0.1 %
  the answer says that the course cannot be followed that far.
- **Which value matters**: Sobol shares by Saltelli's scheme (first order and with partners), with 95 % ranges by resampling.
- **Best setting**: with cheap runs differential evolution over the whole range with restarts and a last search in ever smaller
  steps; with few runs a surface through all runs so far proposes the next ones, and the answer says that a clearly better
  setting may exist.
- **Room before failure**: from today's real value each factor is walked to both ends in small steps, with more of them where a
  result bends or comes near its limit. Without a break the answer gives the number of settings tried, not a promise.
- **Small formula**: power law, straight line, squares (also of the logarithm) or a smooth surface; the error is measured on runs that
  were left out of the fit. The shortest formula that is about as good as the best is shown.
- **Resources**: a study measures its first run and then takes as many runs as fit the time allowed; when it must take
  fewer, it says so. Short jobs come first. Without a graphics processor everything runs on the processor.

## Test results against a calculation (`lab.compare`)

The view **Test data**, or a table pasted in the chat below its equations. The table (CSV; headings may name units) is
compared with equations or with one of VECTOR's own models, row by row:

- **How far apart**: typical and average difference, in the unit and in per cent; the worst row; rows far outside the others.
- **Verdict**: *agrees* or *contradicts* only when the scatter is known, from repeated rows (F test) or given (chi-square), at 95 %.
  Too few repeats never count as agreement: the verdict is then *open*. A difference that grows with a factor or runs in
  waves, or one that lies on the same side nearly everywhere (a shifted zero, a wrong calibration), is reported even without
  repeats; a shift also when the given scatter covers each row by itself. A given scatter that the repeated rows contradict is not used; rows repeated exactly say nothing about the scatter.
- **Units**: headings are turned into the units of the model; the time of a model counts in the unit of its rates and
  times by themselves ("1/h", "min"). "rev/min" or "l/min" do not settle it: the answer then says that the time unit is a guess, and a
  difference gives no verdict on the model. When only
  one side names a unit, or it is unknown, the answer says what was assumed. °C and °F are read as temperatures, not as differences.
- **Chat** also reads "Do they fit y = …?", "Does the model y = … match my data?" and the same in Arabic.
- **Values from the data**: up to a few constants are fitted by least squares, with 95 % ranges. With enough settings a quarter is
  held back and predicted. Constants that the data cannot tell apart, or that end at the edge of their range, are named
  (then a wider range is needed).
- **Checked against** certified values of NIST (Misra1a), R's documented fits (Treloar 1974, Kwan 1976) and Forbes 1857.

The table is taken as given. A model fitted to a table is not proven by the same table.

## Limits

- "Checked against a published value" means that one result of one setting agrees with a number that was typed in with its
  source. VECTOR does not read whether the source really says so.
- Events are kept only as far as they matter to a value: a share below about 1e-5 of what else flows into the same state
  may be lost.
- A change below about 1e-12 of a value (2e11 of 6e23 atoms) is at the limit of the computer's numbers and comes out inexact.
- Something that is on for less than about 1/20,000 of the whole time can be missed; usually the answer then says so. A
  quantity that dies away is known to about 1e-10 of its start, not closer. Missed can also be a break that is narrower than the
  steps of a walk; the answer gives the step. Something that switches more than 20,000 times is refused.
- Models with many short events take time (a bell of a heartbeat over 20 minutes: about ten seconds a run), so studies of them take
  fewer runs or are refused.
- Units in equations are labels; they are not checked.
- Only 2 of the 27 reference cases compare with a measurement (one propeller); the others compare with published or exact
  values, which tests the calculation and not the physics.
- Military and defence technology, the history of weapons and ballistics are reading and history only. The safety boundary is unchanged.
- No partial differential equations in `lab.model`; stress and vibration of parts go through `forge.*`. No flow around
  bodies (CFD), no quantum chemistry, no circuit simulator for any circuit.
- Result sentences are English, also in Arabic mode.
