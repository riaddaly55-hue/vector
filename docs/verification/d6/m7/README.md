# M7 materials test lab: evidence

HUD in try mode, 2026-12-23, driven by Playwright with headless Chromium at 1600×900. Before this work the HUD had no
materials test workspace. All data shown are calculated examples or small made-up tables; nothing was measured.

| File | Shows |
|---|---|
| `tensile.jpg` | Stress-strain curve of the metal example with stiffness, proof stress, strength and a drawing of the neck. |
| `rheology.jpg` | Viscosity at three temperatures, the fitted law, and all seven laws ranked. |
| `process.jpg` | Speed of a melt across a channel, pressure, cooling time. |
| `melt_spin.jpg`, `ar_melt_spin.jpg` | A polyester thread from the hole to the winder, coloured by temperature; the same in Arabic. |
| `dry_spin.jpg` | Cut through a drying thread at one moment, with a time slider. |
| `peel.jpg` | Peel curve with the evaluated travel and its mean. |
| `lap.jpg` | Glued overlap with the stress along it and the weak part. |
| `ageing.jpg` | Ageing at four temperatures and the life at 40 °C with its 95 % range. |
| `relax.jpg` | Relaxation, creep, and damping when vibrating. |
| `plan.jpg`, `ar_plan.jpg` | Experiment plan with cube, sheet in random order, steps and dangers. |
| `compare_labs.jpg` | Four made-up laboratories read from a CSV file: which differ, repeatability, reproducibility. |
| `effects.jpg` | Effects of three factors with 95 % ranges. |
| `effects_curve.jpg` | A curved plan in two blocks: squares, blocks taken out, highest point of the model. |
| `chat_en.jpg`, `chat_ar.jpg` | A table pasted into the command bar, analysed in chat by rules. |

## Reviews

- First independent review (f1ecad2): 3/5. Twelve blockers: quoted cells split, similar names merged, unknown units replaced
  by the usual one, long files cut, PET cooling failed, curved plans answered with "no effect", blocks ignored, plan settings
  rounded away, a life for properties that rise, soft rubbers called ductile, slack threads called drawn, relaxation wrong
  between decades. All fixed, each with a test named after it in `backend/tests/test_testlab.py`; also nine of its eleven
  smaller points. Left: sheet yielding is reported, not the breaking load of the joint; fibre stress uses the melt density.
- Security audit (f1ecad2): pass with fixes. A slow pattern in the unit reader froze the server for headings of thousands of
  blanks; melt spinning ran on after its time limit; a recognised table with words such as "then" in a cell went to the
  planner first; formulas in factor names reached the exported sheet. All fixed with tests; the chat now says where a pasted
  table can go.
- Second audit (c194698): pass; three small points fixed.
- Second review (c194698): 3/5. The old blockers were fixed; four new ones: a row of units below the headings, thousands in
  tab tables, broad relaxation curves without noise, a plan without repeats hiding its large pair. All fixed with tests, as
  well as the smaller points on headings, noise and wording.
- Third review (4ca3de2): **4/5, pass**, no blocker. Most small points fixed afterwards (mPa typed for MPa, lines above
  the headings, drifting ovens, wording of effects, exact data). Left: German headings, `‰` and `mil`; damping up to twice too
  high at 3 % noise.

Methods, checks and limits: [`docs/testlab.md`](../../../testlab.md).
