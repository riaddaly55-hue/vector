# M5 protective engineering: evidence

HUD in try mode, 2026-12-23, driven by Playwright with headless Chromium at 1600×900. Everything is calculated; nothing
was tested in the real world. Before this work the HUD had no protection workspace.

| File | Shows |
|---|---|
| `cushion.jpg`, `ar_cushion.jpg` | 5 kg dropped from 1 m on 30 mm of foam at the deepest moment; 11 foams compared; the same in Arabic. |
| `strike.jpg` | A steel ball on a steel plate at the moment of greatest force, movements enlarged. |
| `crush.jpg` | A steel tube before and after taking 4.4 kJ. |
| `laminate.jpg` | Eight plies with fibre directions, their reserves, stiffness by direction. |
| `wall.jpg`, `ar_wall.jpg` | Temperature through a wall and the joint where water condenses. |
| `blanket.jpg` | Foil insulation in vacuum. |
| `spacing.jpg` | Clearance and creepage for 230 V, drawn as the smallest allowed arrangement. |
| `seal.jpg`, `ar_seal.jpg` | O-ring squeezed in its groove, cold and hot. |
| `enclosure.jpg` | IP67 cover with its screws. |
| `gasket.jpg` | Ring gasket between flanges with its screws. |
| `inside.jpg` | Water condensing inside a layer whose faces are dry. |
| `chat_en.jpg`, `chat_ar.jpg` | A drop on foam and the meaning of IP67 in chat, read by rules. |

## Reviews

First independent review 3/5. It found, among others: a face-groove O-ring calculated with a false stretch, a ring of any
size accepted on a rod, the weight of the falling mass left out for crush tubes, forces on large thin plates that did not
converge, condensation inside a layer missed, and the jet pressure of IP69 put on the whole cover. All are fixed and
tested; a gasket tool was added. The second and third reviews (again 3/5) confirmed these and found one
more: forces far too high for a heavy ball on a thin part, because the force of each step was found by plain repetition. It
is now solved exactly, and the run goes on until the ball has turned round. Warnings for crushed gaskets, cold and crowded screws were added.
The fourth review: PASS, 4/5; the rebound of a heavy ball on a beam, which it found too low, is fixed and tested.
Security audit: PASS WITH FIXES, low risk (two calculations could not be stopped quickly; fixed).

Methods, checks and limits: [`docs/protection.md`](../../../protection.md).
