# Protective engineering (Directive #6 M5)

General protection engineering: cushions, impact, crush tubes, laminates, insulation, spacing of live parts, seals and
enclosures. No product templates, no armour. Package `vector.protection` (pure); tools `protect.*`; REST
`POST /api/v1/protection/{tool}`; HUD: type "open protection lab" (العربية: «افتح مختبر الحماية»).
Every answer says it is a model: protection of people needs certified tests.

| Tool | What it does | Method |
|---|---|---|
| `protect.cushion` | mass dropped on foam: deceleration in time, crush, rebound, HIC of the pulse, least thickness, 11 foams compared | foam stress after Avalle, Belingardi and Ibba (2007) with strain rate; equation of motion in time |
| `protect.strike` | ball on a simply supported plate or beam: contact force in time, movement, bending stress, dent, lasting bend | modes of the target up to the frequencies the blow excites, Hertz contact, stress under a small spot after Westergaard; yield with Cowper-Symonds; lasting bend from the energy and the collapse load (2πMp for plates) |
| `protect.crush` | metal tube folded end-on: mean force, first peak, length used, energy per kilogram | Abramowicz and Jones (1984, 1986; after Alexander) for round, Wierzbicki and Abramowicz (1983) for square tubes, Cowper-Symonds; the weight of the mass goes on pushing |
| `protect.laminate` | stiffness, stresses in every ply, first and last failure, stiffness by direction | classical laminate theory; Tsai-Wu, greatest stress, Hashin (1980); ply-by-ply degradation |
| `protect.wall` | heat through layers, face temperatures, condensation, time until the cold side gets too warm | resistances in series (ISO 6946), fibres and foams conduct more when hot, vapour pressures at 60 depths in each layer (Glaser), finite volumes in time |
| `protect.blanket` | foils in vacuum | radiation, contact and free-molecular gas between the foils in series |
| `protect.spacing` | clearance and creepage, breakdown of air and solids | tables of IEC 60664-1; Paschen's law and the measured law for even fields |
| `protect.seal` | O-ring in a piston, rod or face groove: squeeze, fill, stretch, force, slit, cold and hot | geometry of the cord, Hertz-type squeeze force (Lindley), usual design limits |
| `protect.enclosure` | meaning of an IP code, screws of a sealed cover, bow between them, bending of the cover by water | IEC 60529; beam on the load of the seal; Navier's series |
| `protect.gasket` | ring gasket between flanges: load to seat it, load under pressure, screws | ASME VIII division 1, appendix 2 (factors m and y) |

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
| 10 mm radius steel ball, 3 m/s, steel plate 1 m × 1 m × 2 mm | endless plate (Zener 1941), own integration | within 4 % |
| 50 mm radius ball on 1 mm steel, aluminium and 1 to 3 mm polycarbonate | the reviewer's own solver (force of each step by bisection) | force within 6 %, movement within 5 % |
| Slow stress of a square plate | Roark | within 1 % |
| Crush tubes | energy balance with the weight; square against 52.22 (c/t)^⅓ M0 | exact; within 15 % (order of Alexander's older formula for round tubes only) |
| Laminate [0/30/−45] | A, B, D of Kaw's textbook, example 4.2 | A within 3 MN/m, B within 3 kN, D within 40 N·m |
| One ply along and across | its own strength, all three rules | within 0.1 % |
| Thick wall suddenly heated | error function | within 0.5 K of 100 K |
| Foils of equal emissivity | σ(T₁⁴−T₂⁴)ε/(2−ε)/(n+1) | within 0.1 % |
| 230 V supply, 250 V working, category II, degree 2, FR-4 | 1.5 mm and 2.5 mm; at 3000 m factor 1.14 | the same |
| Air at 1 bar | 4.5 kV at 1 mm, 30 kV at 1 cm, least about 327 V | within 5 %, 3 %, 8 % |
| O-ring 43.8 × 3.53 in a 50 mm bore; face and rod grooves | stretch and squeeze by hand | the same |
| Laminate [0/90]s after its matrix has cracked | fibres of two plies carry each load | within 5 % |
| Square cover under water | Timoshenko's plate coefficients | within 4 % |
| Ring gasket | appendix 2 by hand | the same |

These are closed forms and textbook examples typed from memory of the books; no experiment was made here.

## Limits

- **Material values and the tables of the standards were typed from memory** and are marked to check. Foams differ much
  between makers and temperatures. Compare with the current documents before buying or building.
- Cushion: the body is rigid and falls straight; no edges, no wrinkles, no layers of different foam. HIC describes the
  pulse of this rigid body, not the risk of a head injury.
- Impact: a heavy ball on a thin part chatters: its force peaks are rough then, movement and stress are steadier.
- Impact: elastic up to the first yield; after that only an estimate from the energy. Plates too large and thin for the
  blow are refused. One blow in the middle, simply
  supported edges. No cracks and no perforation. Glass breaks from flaws, so it is only flagged.
- Crush tubes: regular folding of size over wall from 10 to 250; no foam filling, no slanted blow. Hardened steel and Ti-6Al-4V are refused, 6061-T6 is warned about: they crack.
- Laminates: thin plates without holes, edges or delamination; **buckling is not checked**. Failure factors are for a load that grows as a whole.
- Insulation: heat in one direction; no screws, seams or moisture in the material.
- Foams were compared with an ideal foam and an energy balance, not with published drop tests.
- Gaskets: only the loads of the screws; a pressure vessel needs the full rules and an inspector.
- Live parts: up to 1000 V. Product standards can ask for more.
- Enclosures: the IP code is earned by the test, not by calculation.
- The explaining sentences are English, also for Arabic questions.
