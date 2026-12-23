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
opens a failure: FAILED → ANALYZED → REPAIR → RETEST. It closes only when the cause, the change and a later run that passes
the same check are recorded; until then the investigation reads "Failed, not repaired yet".

Every entry has one of 13 evidence labels, and each label must bring something: a "known fact" a source, a "simulated
result" a finished run, "Experimental result" needs a measurement that
the owner typed in, and only the owner can write the statement about it. That is a route for the owner, not a tool, so no model and no agent can enter one. A "validated result" needs an agreement of 20 % or closer with a reference that the owner named: when the assistant chose the reference, the investigation reads "compared with a value the owner has not confirmed". Runs in a record are taken
from the stored executions of VECTOR; a run cannot be typed in. Whether an idea is new is never decided.

## How the calculations work

- **Equations** are parsed into a small set of operations and functions; nothing is run as Python code. Rates are solved by
  LSODA (relative tolerance 1e-8).
- **Which value matters**: Sobol shares by Saltelli's scheme (first order and with partners), with 95 % ranges by resampling.
- **Best setting**: a surface through all runs so far proposes the next ones (radial basis functions), then a local search; the answer says that a slightly better one may exist.
- **Small formula**: power law, straight line, squares (also of the logarithm) or a smooth surface; the error is measured on runs that
  were left out of the fit. The shortest formula that is about as good as the best is shown.
- **Resources**: a study measures its first run and then takes as many runs as fit the time allowed; when it must take
  fewer, it says so. Short jobs come first. Without a graphics processor everything runs on the processor.

## Limits

- "Checked against a published value" means that one result of one setting agrees with a number that was typed in with its
  source. VECTOR does not read whether the source really says so.
- Units in equations are labels; they are not checked.
- Only 2 of the 27 reference cases compare with a measurement (one propeller); the others compare with published or exact
  values, which tests the calculation and not the physics.
- Military and defence technology, the history of weapons and ballistics are reading and history only. The safety boundary is unchanged.
- No partial differential equations in `lab.model`; stress and vibration of parts go through `forge.*`. No flow around
  bodies (CFD), no quantum chemistry, no circuit simulator for any circuit.
- Result sentences are English, also in Arabic mode.
