# Machine systems (Directive #4, capabilities 8 and 10 to 12)

Package `vector.systems` (pure); tools `system.*` (R0, capability `system.model`); REST `/api/v1/systems/…`. The
defaults of every tool are a generic axis, motor or bench machine.

| Tool | What it does | Checked against |
|---|---|---|
| `system.control` | PID for an axis, a motor speed or any num(s)/den(s): gains for a wanted crossover and phase margin, margins, step and disturbance with sampling, limit and one sample of delay, C code | python-control (margins); roots of the closed loop for random loops; closed-form gain limits with dead time; the C code compiled and compared with the simulation over 400 steps |
| `system.feedback` | optimal state feedback (LQR), poles, course from a start position | closed form of the double integrator |
| `system.power` | power budget, smallest battery of five cell types, voltage, current and temperature in time, protection limits, wire and fuse | energy balance; closed forms |
| `system.heat` | network of parts with heat capacity, natural and forced convection and radiation at the temperatures reached, on-off cycles | closed forms; Incropera example 9.2 (7.0 W/m²K, within 3 %) |
| `system.failures` | failure modes and effects of usual machine parts, own rows, priority with severity first | – |
| `system.faults` | fault tree: smallest combinations, exact probability with shared events, importance | all combinations counted |
| `system.reliability` | chance to work through a mission, k of n, mean life | closed forms |
| `system.stop` | stopping way and time; checks that every fault leads to a safe state from everywhere | closed form; a table with a known gap |

## Limits

- Battery cells are typical ones of their size, typed in from general knowledge, not the data of a maker. One temperature
  for the whole pack, no ageing.
- Severity, occurrence and detection are starting values. The priority is an own rule, not the table of AIAG and VDA.
- Failure rates are what is entered; constant, no repair, events independent.
- The C code was compiled and compared on a computer, never on a microcontroller.
- The wire formula is a heat balance of one wire in still air; bundles get hotter. It does not replace a standard.
- `system.stop` checks the logic as written. It is no safety assessment to ISO 13849 or IEC 61508.
- Heat: one temperature per part. Not covered here: circuit boards, circuit simulation, bus protocols, firmware builds.
