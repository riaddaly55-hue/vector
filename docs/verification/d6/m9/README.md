# M9 fiction-to-feasibility analyzer: evidence

Commit 9e8cb97 (branch `claude/clever-fermi-cvtjzg`). The HUD run used try mode at da8eb85,
which has the same analyzer except for the wording of the physics-excluded reason. Playwright
with headless Chromium at 1600×900. The benchmarks are typed into the workspace: they are not
product presets.

## Before and after

- `before.jpg`: the HUD with no feasibility workspace.
- `empty.jpg`: after "open feasibility".
- `<benchmark>.jpg`: the workspace after each analysis.
- `<benchmark>_render.jpg`: the watermarked concept render on its own.

## Benchmarks (HUD round trip, analysis through Guardian)

| Concept | Category | As described | Best known path | Requirements / references | Time |
|---|---|---|---|---|---|
| Palm-sized fusion power source | compact power source | Requires a technological breakthrough | Established: lower power, longer runtime from batteries | 7 / 6 | 781 ms |
| Personal flight pack | personal flight | Difficult but feasible | Established: small turbojets | 2 / 2 | 1077 ms |
| Self-healing armour | protective self-healing material | Requires a technological breakthrough | Established: replaceable modular panels | 3 / 2 | 1094 ms |
| Smart adhesive fibre | smart adhesive fibre (material and attachment only) | Requires a technological breakthrough | Established: mechanical anchors with a high-strength fibre | 3 / 3 | 983 ms |
| Gesture-controlled holographic display | mid-air display | Inconsistent with established physical laws | Established: head-mounted AR display | 3 / 3 | 792 ms |

Assumption edit (`flight_edited.jpg`): flight pack with a 1.5 m rotor (input) → Established.

## Reference vs result (tests/test_feasibility.py, hand-computed)

| Quantity | Reference (hand) | Analyzer | Error |
|---|---|---|---|
| D-T fuel for 1 MWh(e) at 30 % | 35.5 mg | 35.54 mg | < 0.1 % |
| Ion density for 6.67 GW/m³ at 15 keV | 5.97×10²¹ m⁻³ | same formula | < 0.1 % |
| Confining field at β = 0.05 | 38.0 T | 37.99 T | < 0.1 % |
| Ideal hover power, 120 kg, two 0.3 m fans (Leishman) | 68.6 kW | 68.6 kW | < 0.1 % |
| Battery mass, 10 min (FM 0.7, η 0.85, 250 Wh/kg × 0.7) | 109.8 kg | 109.8 kg | < 0.1 % |
| Turbojet fuel, 10 min at 1.2 W, TSFC 0.13 | 30.6 kg | 30.6 kg | < 0.1 % |
| Hologram pitch, 90° at 532 nm | 376.2 nm | 376.2 nm | < 0.1 % |
| Silk fibre diameter, 800 N × 3 at 1.1 GPa | 1.667 mm | 1.667 mm | < 0.1 % |

Every analysis has 13 non-empty steps. Each value is labelled computed, reference data (always
cited), assumed or input. JSON output contains no NaN or infinity. Out-of-range parameters are
rejected with the allowed range.

## Audits

Security auditor: PASS WITH FIXES, low risk. Both fixes are applied in 2f9d693:
- per-parameter physical bounds;
- strict JSON, with ratio null plus a reason.

The route is token-protected and goes through ToolService and Guardian (`feasibility.model`, R0).
`core/safety.py` and `api/safety_gate.py` are unchanged.

## Limits

- First-order models: no plasma transport, CFD or FEA.
- Assumed values are order-of-magnitude defaults and can be edited in the workspace: the 1 m
  neutron shield, the room-temperature healing time, the synthetic adhesive stress and the
  commercial modulator pitch.
- The concept renders are procedural 2D illustrations (canvas). They are not photorealistic or
  "cinematic" in a film sense; each one is watermarked.
- The independent-reviewer score is pending.
