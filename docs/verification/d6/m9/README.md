# M9 fiction-to-feasibility analyzer: evidence

These captures were made on 2026-12-23, at the commit that adds this line, on branch `claude/clever-fermi-cvtjzg`:
- the HUD in try mode, driven by Playwright with headless Chromium at 1600×900 and software WebGL;
- the run log is in `hud_run.txt`.

The benchmarks are typed into the workspace; they are not product presets.

## Files

| File | Shows |
|---|---|
| `empty.jpg` | The HUD after "open feasibility". |
| `<benchmark>.jpg` | The workspace after each analysis. |
| `<benchmark>_render.jpg` | The concept render on its own. |
| `renders_grid.jpg` | All five renders side by side. |
| `flight_edited.jpg` | The flight analysis re-run with a 1.5 m rotor entered as an input. |
| `suggest.jpg` | "Plasma lamp": no confident match, so nearby models are offered instead of one being forced. |
| `lib_elevator.jpg`, `lib_car.jpg`, `lib_time.jpg` | Three concepts from the library, with the gap chart. |
| `general.jpg` | "Smart glove that translates sign language": the general screen, with its caveat beside the verdict. |
| `new_wireless_near.jpg`, `new_wireless_far.jpg` | The same idea over 2 m and from a satellite: the distance is read from the words and decides the physics and the verdict. |
| `new_dyson.jpg` | One of the six models added after the third review. |
| `law.jpg` | "Quantum entanglement communicator": the physics screen. |
| `chat_run.txt` | The fusion concept asked in the HUD chat; recognised by rules, no model used. |
| `before.jpg` | The HUD before the workspace opens. |
| `routing_check.txt` | 29 concepts outside the benchmarks: which model analysed each one, the verdict, and how many values and references it gave. |

## Benchmarks (HUD round trip through Guardian)

Times are from `hud_run.txt`. They include the 2.5 s the scene is given to settle before the capture, and the
scene is drawn by a software renderer without a GPU, which takes most of the rest.

| Concept | Model used | As described | Best known path | Requirements / refs | Time |
|---|---|---|---|---|---|
| Palm-sized fusion power source | Compact power source | Requires a technological breakthrough | Established: lower power, longer runtime from batteries | 7 / 5 | 6.1 s |
| Personal flight pack | Personal flight | Difficult but feasible | Difficult: small turbojets | 2 / 3 | 6.1 s |
| Self-healing armour | Protective self-healing material | Requires a technological breakthrough | Established: replaceable modular panels | 3 / 2 | 8.0 s |
| Smart adhesive fibre | Smart adhesive fibre (material and attachment only) | Established | Established: mechanical anchors | 3 / 4 | 7.9 s |
| Gesture-controlled holographic display | Mid-air display | Inconsistent with established physical laws | Established: head-mounted AR or aerial real-image display | 3 / 4 | 5.5 s |

## Found while making these captures

- "Wireless power for a lamp 2 m away" was not recognised, only "wireless power transfer" and
  similar. It is now, and distances up to 5 m use tuned coils (6.78 MHz) instead of a beam.
- The efficiency asked of wireless power is now 50 % from end to end (it was 30 %): the 2007
  experiment, 40 % over 2 m, is "difficult but feasible", no longer "established".

## Changes after the fourth independent review (3/5, one blocker)

1. **A real version no longer lends its verdict to fiction.** "Quantum teleportation of a car" and
   "artificial gravity without a centrifuge" were "Established" because one word matched. Now every
   word of the description must belong to the real version; otherwise the general model decides and
   the real version is listed as an option.
2. **Wireless power reads the distance**: "from a satellite", "in a city", "through 5 m". The
   distance used is stated beside the verdict, and the power per coil area is checked.
3. **Efficiency above 100 %** is read as a number (heat pumps, quantum efficiency and comparisons are
   exempt). Ten more phrasings of impossible claims are caught, three of them Arabic; four ordinary
   sentences that were wrongly "Inconsistent" are not any more.
4. **Time travel to the future** alone is judged on the speed needed, not on travel to the past.
5. A run time that is given is used and not asked for again.

The 16 reported fiction inputs and the new true and false claims are tests in
`backend/tests/test_feasibility.py`. The images were made again after this change.

## Changes after the third independent review (3/5)

1. **No invented numbers.** A concept that nothing in the description sizes gets no numeric value at
   all, only the laws, the parts and a request for mass, power and run time. Before, "Dyson sphere"
   and random letters got the same table.
2. **Six more models**: star-scale collector, terraforming, antimatter, wormhole, mind copying and
   vacuum-tube train.
3. **Time travel to the future** compares the speed needed with the fastest spacecraft (about
   192 km/s). It was shown as "Established".
4. **Wireless power** uses the near-field coil formula inside λ/2π. It reproduces the 2007
   experiment (about 40 % over 2 m) within 5 points with an assumed coupling factor of 0.7 (the plain dipole
   law gives about 53 %), and a car charging pad is now "Established".
5. **Fewer false verdicts**: heat pumps, mills, solar lamps and a "reactionless valve" are no longer
   "Inconsistent"; versions that exist (quantum-state teleportation, cloud seeding, embryo storage,
   cochlear implants) carry their real status.
6. **Eleven more phrasings of impossible claims** are caught, four of them Arabic.
7. **References** are cited only beside the principle or device they support, not beside assumed
   limits. The basis of every requirement is now visible text instead of a tooltip.

All 45 DOIs in the reference tables were looked up in OpenAlex on 2026-12-22 (`doi_check.md`); each
one resolves to the cited work.

## Changes after the second independent review (3/5, two blockers)

1. **Concepts outside the five categories get a real analysis.** Before, they got placeholder text.
   - Sixteen well-known concepts have their own short model (`feasibility/concepts.py`), each computing the number that decides it.
   - Everything else gets a general screen: its functions are read from the description, and one textbook relation per function gives power, energy, store mass and heat. The class stays "Unknown", with the reason beside the verdict, because the claim itself is not modelled.
   - The general screen gives order-of-magnitude numbers only. It cannot tell whether an ordinary product exists: "diesel generator" is also "Unknown".
2. **No more "nan" fuel mass.** The fuel burn now follows the falling weight, m_dry·(e^(g·TSFC·t) − 1). It is finite for every flight time, and a longer flight never gets a softer class (tested at 30-240 min).
3. **Sourced fuel consumption.** The default is now 0.157 kg/(N·h), from a small-turbojet data sheet, instead of an assumed 0.13. Fuel for 10 min is 30.7 kg against a 15 kg budget (2.05×).
4. **More impossible claims are screened**, for example "Perpetuum mobile", "Anti-gravity", "Quantum entanglement communicator" and "100 % efficient heat engine".
5. **The battery alternative to fusion follows the inputs** instead of a fixed sentence.
6. **The smooth-glass limit of the adhesion data** stands beside the verdict.
7. **Concepts without an illustration show a chart of each requirement's gap** instead of a decorative ring.

A test runs every model at the extreme of every parameter and checks that the result is valid JSON without NaN.

## Changes after the first independent review

The first review scored M9 3/5. These changes followed it:

1. **Physics screen.** It runs before any model:
   - covers perpetual motion and over-unity claims, reactionless thrust, antigravity, and faster-than-light travel;
   - such a concept is classed "inconsistent", with the law it breaks, a citation, and the nearest real alternatives.
2. **Confident routing only.**
   - An unrelated concept is no longer forced into a benchmark model. Examples: "solar battery charger", "diesel generator", "carbon fibre bicycle frame", "fiber optic display cable" and "self-healing concrete" now get only the general screen.
   - The workspace shows "Analysed with <model>" next to the verdict.
3. **Alternatives are grouped.** Battery against turbojet, and gecko against synthetic adhesion, are alternatives. The verdict takes the best member of each group and the worst result across requirements that must all hold.
4. **Flight closes the mass loop.** The energy store is lifted too.
   - Electric with two 0.3 m fans does not close, and the analysis says so.
   - Turbojet fuel was 28.3 kg against a 15 kg energy budget at that time.
   - Electric with 1.5 m rotors closes at 24.7 kg of battery.
5. **References corrected.**
   - Synthetic adhesion now comes from Bartlett et al. 2012 (3×10⁵ Pa on glass), so the fibre moves to "Established" on smooth surfaces.
   - The ITER values are cited to the 2007 ITER Physics Basis.
   - Aerial real-image displays (Yamamoto et al. 2014) are added as the established display alternative.
6. **Cinematic renders.** Each category now gets a three.js PBR scene:
   - image-based environment light, ACES tone mapping, soft shadows, fog, bloom on the glowing parts, and a slow camera move;
   - these follow the analysis: device volume, coil thickness (field) and glow; fan diameter, number and
     energy pack; plate area, thickness, impact and healing time; fibre, pad and load size; image width,
     viewing angle and free-space or not. Everything else is artistic;
   - the watermark "CONCEPT RENDER · NOT A VALIDATED ENGINEERING MODEL" sits over the canvas;
   - the old 2D drawing is kept only as the fallback when WebGL is unavailable.

## Reference vs result (`backend/tests/test_feasibility.py`, hand-computed)

| Quantity | Reference (hand) | Analyzer |
|---|---|---|
| D-T fuel for 1 MWh(e) at 30 % | 35.5 mg | 35.54 mg |
| Ion density for 6.67 GW/m³ at 15 keV (computed Bosch-Hale ⟨σv⟩ = 2.74×10⁻²² m³/s) | 5.88×10²¹ m⁻³ | 5.875×10²¹ m⁻³ |
| Confining field at β = 0.05 | 37.7 T | 37.67 T |
| Turbojet fuel, m = m_dry·(e^k − 1), k = g·TSFC·t | 30.72 kg | 30.72 kg |
| Specific work from the ground to geostationary height | 48.42 MJ/kg | 48.42 MJ/kg |
| Space-elevator taper with 5.8 GPa fibre, safety factor 2 | 10^11.31 | 10^11.31 |
| Beam efficiency, 0.3 m antennas, 5 m, 5.8 GHz | 0.0721 | 0.0721 |
| Battery closure coefficient c (0.3 m fans) | 0.0835: no fixed point | does not close |
| Hologram pitch, 90° at 532 nm | 376.2 nm | 376.2 nm |
| Silk fibre diameter, 800 N × 3 at 1.1 GPa | 1.667 mm | 1.667 mm |
| Synthetic adhesion contact area / pad (0.0024 / 0.01 m²) | 0.80 | 0.80 |

The independent reviewer also re-derived the hover power and the first three rows by hand, with the
earlier rounded reactivity.

## Security audit (summary)

The security auditor's verdict was **PASS WITH FIXES, low risk**. Both fixes were applied in 2f9d693:
- **Per-parameter physical bounds.** Out-of-range values are rejected as `invalid_params` with the allowed range.
- **Strict JSON output.** A ratio that cannot be computed is null and carries a reason instead.

Confirmed clean:
- the route needs the token;
- the route checks `tools_enabled` and runs through ToolService and Guardian (`feasibility.model`, R0);
- the package is pure (an import-linter contract checks this);
- the frontend renders React text only, and DOI links come only from the static reference table;
- `core/safety.py` and `api/safety_gate.py` are unchanged.

A second audit (fa4ddc3) covered routing and the chat recogniser. Its findings, a chat pattern that could
stall the server and unrelated questions being captured, were fixed in 1e929d4.

## Limits

- The models are first-order. There is no plasma transport, CFD or FEA, and the armour model does not test protection against an impact standard.
- Assumed values are labelled and can be edited.
- The renders are real-time WebGL scenes, not offline path-traced films.
- Chat answers one-step feasibility questions by rules, for concepts it has a model for. A multi-step
  request that uses the tool through the planner has not been recorded.
