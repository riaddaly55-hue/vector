# Materials test lab (Directive #6 M7)

Reads test data from CSV and calculates polymer flow, fibre spinning, glued joints, ageing and experiment plans. General
materials science, no product templates. Package `vector.testlab` (pure); tools `testlab.*`; REST
`POST /api/v1/testlab/{tool}`; HUD: type "open materials test lab" (العربية: «افتح مختبر المواد»).
VECTOR measures nothing itself: every answer says so, and an empty table gives an example marked "Example with calculated
values, not measured".

| Tool | What it does | Method |
|---|---|---|
| `testlab.tensile` | stiffness, proof stress, yield, strength, strain at break, toughness, elastic energy, hardening, kind of failure; several specimens with their spread | steepest straight part, or 0.05 to 0.25 % (ISO 527); toe compensation; areas under the curve; true stress for the exponent |
| `testlab.rheology` | which flow law describes the data, viscosity at any rate and temperature, activation energy | seven laws fitted to the logarithms and compared by AICc; Arrhenius or WLF shift of all temperatures together |
| `testlab.process` | pressure through a channel, stress and rate at the wall, friction heat, cooling time of a moulded part | flow profile integrated for any law; first term of the heat series |
| `testlab.melt_spin` | diameter, speed, temperature and pull of a melt-spun thread, where it is solid, limit of steady drawing | thin-thread balances of mass, force and heat with air drag and inertia (Kase and Matsuo) |
| `testlab.dry_spin` | how a thread of solution loses its solvent, how thick it ends, coldest point, bubbles, skin | diffusion in shells that move with the polymer, Flory-Huggins vapour pressure, heat and mass transfer to the air |
| `testlab.peel` | peel strength, energy of the bond, sticking and slipping | mean over the evaluated travel; energy from the peel angle |
| `testlab.lap` | stresses along a glued overlap, load it holds, glue or sheet as the weak part | Volkersen for shear, Goland and Reissner for the bending and peeling |
| `testlab.ageing` | life at the temperature of use with its 95 % range | rates at each temperature (even, first order, root of time), Arrhenius line |
| `testlab.relax` | relaxation as springs and dampers, creep, stiffness and damping when vibrating | Prony series with non-negative parts; exact creep of the same model |
| `testlab.plan` | settings, repeats, blocks, random order, sheet to fill in, steps, what to write down, dangers | full, three-level, fractional, central composite and Latin plans; power from the non-central t |
| `testlab.compare` | which groups really differ, repeatability and reproducibility, Weibull strength | Welch, Holm; ISO 5725-2; greatest likelihood |
| `testlab.effects` | which factors of a plan matter and what is mixed | least squares on coded factors with pairs and, from three settings on, squares; blocks taken out; test for lack of fit; too few runs for all pairs: the largest is searched for, the rest is said not to be tested; 95 % ranges |

All are R0 (`testlab.model`): arithmetic only, no device, no network, no files; the HUD reads a chosen file in the browser
and sends its text. Columns are found by their headings and units (N, kN, MPa, %, psi, ksi, °C, K, °F, seconds to years and others; also in a row of their own below the headings; a unit VECTOR does not know is refused); decimal commas and
semicolons are read; commas that could also divide thousands are judged by the values around them or refused. Tables hold at most 200,000 characters.

The chat reads a pasted table with a short line before it, "melt spinning of PET at 1500 m/min" and "cooling time of a 3 mm
PP part" by rules, in English and Arabic; everything else goes through the planner. A table pasted
into the command bar opens in the chat's text field, unsent, because one line cannot hold it.

**Where a pasted table goes.** A table the rules recognise is calculated on this computer. Any other question about it, and
later messages of the same conversation, are personal data: they stay with the local model unless the owner has allowed a
hosted model for personal data. The chat says so under a pasted table; "local only" keeps everything here. A file opened in
the lab is only sent to VECTOR itself.

## Checks

`backend/tests/test_testlab.py`, `frontend/src/testlab/testlab.test.ts`:

| Case | Reference | VECTOR |
|---|---|---|
| True stress 600 ε^0.2 | Considère: necking at 0.2 | exponent within 0.005, K within 1 % |
| Seven flow laws with 1 % scatter | the law and values that made the data | right law, logarithms within 0.06 |
| WLF data | C1 10, C2 80 K | within 1 % |
| Pipe and slit, Newton | Hagen-Poiseuille | within 0.01 % |
| Pipe, power law; Bingham | Rabinowitsch; Buckingham-Reiner | within 0.1 %; within 0.2 % |
| Cooling time of a plate | whole series of 40 terms | within 1 % |
| Thread at constant temperature | closed form | force within 0.01 %, speed within 0.1 % |
| Onset of pulsing (draw resonance) | own linear stability calculation; 20.218 in the literature | 20.218 within 0.01 |
| Wet thread in dry air of 40 °C | wet bulb, 14 °C | within 1.5 K |
| Drying | thickness squared; twice as many shells | ratio 3 to 4.2; within 3 % |
| Lap joint, equal sheets | Volkersen, closed form | within 0.0001 % |
| Bending at the overlap ends | Goland and Reissner: 1 for small, 0.26 for large loads | within 0.02 |
| Ageing data made with 100 kJ/mol | the value itself | within 0.1 %, life within 1 % |
| Spring and damper solid | closed form of creep, storage and loss | within 0.0001 % |
| The same solid, fitted to its curve (time constants 100, 178, 300, 560, 1000 s) | closed forms | stiffness and creep within 0.1 %, greatest damping within 0.3 % |
| Two broad relaxation curves without noise, 0.1 to 1e5 s | greatest damping, 0.191 and 0.477 (reviewer's reference) | within 5 % |
| Surface 5 + 2a − 3a² + ab − b² | top by hand | exact |
| Stiffness 200 GPa with 1 % noise, 30 curves | input | mean within 3 % (spread 4 %) |
| Power of a comparison | Cohen's tables | within 0.003 |
| 2³ pilot plant | Box, Hunter and Hunter: 23, −5, 1.5, 10 | equal |
| Welch test, Weibull line | SciPy | equal; within 0.1 % |
| Precision of three laboratories | ISO 5725-2 by hand | equal |

## Limits

- Material values of nine polymers, five solvents, seven glues and ten sheets are typical ones typed from memory. They
  must be compared with data sheets before use; own data can be given for viscosity only through `testlab.rheology`.
- Spinning is theory for one thread: no crystallisation, no bundle of threads, no swelling at the hole. Melt spinning
  above about 3,500 m/min crystallises in reality and is only marked. Nothing here was compared with a spinning line.
- Lap joints are elastic; the load they hold is an estimate for a short test on clean surfaces.
- Arrhenius lives far below the coldest test are extrapolated; light, water and load are not in them.
- Standards are named from memory; the current edition decides.
