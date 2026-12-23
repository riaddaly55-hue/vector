# Protective engineering (Directive #6 M5)

General protection engineering: cushions, impact, crush tubes, laminates, insulation, spacing of live parts, seals and
enclosures. No product templates, no armour. Package `vector.protection` (pure); tools `protect.*`; REST
`POST /api/v1/protection/{tool}`; HUD: type "open protection lab" (العربية: «افتح مختبر الحماية»).
Every answer says it is a model: protection of people needs certified tests.

| Tool | What it does | Method |
|---|---|---|
| `protect.cushion` | mass dropped on foam: deceleration in time, crush, rebound, HIC of the pulse, least thickness, 11 foams compared | foam stress after Avalle, Belingardi and Ibba (2007) with strain rate; equation of motion in time |
| `protect.strike` | ball on a simply supported plate or beam: contact force in time, movement, bending stress, dent, lasting bend | modes of the target with Hertz contact; yield with Cowper-Symonds; plastic hinges from the energy (upper bound) |
| `protect.crush` | metal tube folded end-on: mean force, first peak, length used, energy per kilogram | Alexander (1960) for round, Abramowicz and Wierzbicki for square tubes, Cowper-Symonds |
| `protect.laminate` | stiffness, stresses in every ply, first and last failure, stiffness by direction | classical laminate theory; Tsai-Wu, greatest stress, Hashin (1980); ply-by-ply degradation |
| `protect.wall` | heat through layers, face temperatures, condensation, time until the cold side gets too warm | resistances in series (ISO 6946), vapour pressures (ISO 13788), finite volumes in time |
| `protect.blanket` | foils in vacuum | radiation, contact and free-molecular gas between the foils in series |
| `protect.spacing` | clearance and creepage, breakdown of air and solids | tables of IEC 60664-1; Paschen's law and the measured law for even fields |
| `protect.seal` | O-ring in a piston, rod or face groove: squeeze, fill, stretch, force, slit, cold and hot | geometry of the cord, Hertz-type squeeze force (Lindley), usual design limits |
| `protect.enclosure` | meaning of an IP code, screws of a sealed cover, bow between them | IEC 60529; beam on the load of the seal |

All are R0 (`protect.model`): arithmetic only, no device, no network, no files. The chat reads fully stated questions by
rules in English and Arabic (meaning of an IP code, creepage and clearance, a drop on a named foam, an O-ring for a
bore); everything else goes through the planner.

## Checks

`backend/tests/test_protection.py`, `frontend/src/protection/protection.test.ts`:

| Case | Reference | VECTOR |
|---|---|---|
| Ideal foam of constant stress | energy balance by hand | crush within 1 %, deceleration within 2 % |
| 20 mm steel ball, 1 m/s, steel plate 200 × 200 × 8 mm | about 1.39 kN (Karas' example as given in textbooks) | 1.4 kN, within 5 % |
| Ball on a very thick plate | Hertz, closed form | within 5 % |
| Crush force of tubes | formulas by hand without the speed factor | round exact, square within 15 % |
| Laminate [0/30/−45] | A, B, D of Kaw's textbook, example 4.2 | A within 3 MN/m, B within 3 kN, D within 40 N·m |
| One ply along and across | its own strength, all three rules | within 0.1 % |
| Thick wall suddenly heated | error function | within 0.5 K of 100 K |
| Foils of equal emissivity | σ(T₁⁴−T₂⁴)ε/(2−ε)/(n+1) | within 0.1 % |
| 230 V supply, 250 V working, category II, degree 2, FR-4 | 1.5 mm and 2.5 mm; at 3000 m factor 1.14 | the same |
| Air at 1 bar | 4.5 kV at 1 mm, 30 kV at 1 cm, least about 327 V | within 5 %, 3 %, 8 % |
| O-ring 43.8 × 3.53 in a 50 mm bore | stretch and squeeze by hand | the same |

These are closed forms and textbook examples typed from memory of the books; no experiment was made here.

## Limits

- **Material values and the tables of the standards were typed from memory** and are marked to check. Foams differ much
  between makers and temperatures. Compare with the current documents before buying or building.
- Cushion: the body is rigid and falls straight; no edges, no wrinkles, no layers of different foam. HIC describes the
  pulse of this rigid body, not the risk of a head injury.
- Impact: elastic up to the first yield; after that only the upper bound from the energy. One blow in the middle, simply
  supported edges. No cracks and no perforation. Glass breaks from flaws, so it is only flagged.
- Crush tubes: regular folding of size over wall from 10 to 250; no foam filling, no slanted blow.
- Laminates: thin plates without holes, edges or delamination. Failure factors are for a load that grows as a whole.
- Insulation: heat in one direction; no screws, seams or moisture in the material.
- Live parts: up to 1000 V. Product standards can ask for more.
- Enclosures: the IP code is earned by the test, not by calculation.
- The explaining sentences are English, also for Arabic questions.
