# M9 fiction-to-feasibility analyzer: evidence

These captures were made at commit 1e929d4 on branch `claude/clever-fermi-cvtjzg`:
- the HUD in try mode, driven by Playwright with headless Chromium at 1600×900 and software WebGL;
- the run log is in `hud_run.log`.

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
| `chat_run.txt` | The fusion concept asked in the HUD chat; recognised by rules, no model used. |
| `before.jpg` | The HUD before the workspace opens. |
| `routing_check.txt` | 15 concepts: which model analysed each one and the verdict. |

## Benchmarks (HUD round trip through Guardian)

Times are from `hud_run.log`. They include the 2.5 s the scene is given to settle before the capture, and the
scene is drawn by a software renderer without a GPU, which takes most of the rest.

| Concept | Model used | As described | Best known path | Requirements / refs | Time |
|---|---|---|---|---|---|
| Palm-sized fusion power source | Compact power source | Requires a technological breakthrough | Established: lower power, longer runtime from batteries | 7 / 5 | 4.8 s |
| Personal flight pack | Personal flight | Difficult but feasible | Difficult: small turbojets | 2 / 1 | 9.7 s |
| Self-healing armour | Protective self-healing material | Requires a technological breakthrough | Established: replaceable modular panels | 3 / 2 | 10.1 s |
| Smart adhesive fibre | Smart adhesive fibre (material and attachment only) | Established | Established: mechanical anchors | 3 / 4 | 10.3 s |
| Gesture-controlled holographic display | Mid-air display | Inconsistent with established physical laws | Established: head-mounted AR or aerial real-image display | 3 / 4 | 10.3 s |

## Changes after the independent review

The first review scored M9 3/5. These changes followed it:

1. **Physics screen.** It runs before any model:
   - covers perpetual motion and over-unity claims, reactionless thrust, antigravity, and faster-than-light travel;
   - such a concept is classed "inconsistent", with the law it breaks, a citation, and the nearest real alternatives.
2. **Confident routing only.**
   - An unrelated concept is no longer forced into a benchmark model. Examples: "solar battery charger", "diesel generator", "carbon fibre bicycle frame", "fiber optic display cable" and "self-healing concrete" now report "no principle model".
   - Such a concept still gets 13 filled steps, plus an optional energy budget from `power_w`, `duration_s` and `mass_kg`.
   - The workspace shows "Analysed with <model>" next to the verdict.
3. **Alternatives are grouped.** Battery against turbojet, and gecko against synthetic adhesion, are alternatives. The verdict takes the best member of each group and the worst result across requirements that must all hold.
4. **Flight closes the mass loop.** The energy store is lifted too.
   - Electric with two 0.3 m fans does not close, and the analysis says so.
   - Turbojet fuel is 28.3 kg against a 15 kg energy budget (1.89×).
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
| Turbojet fuel, m = k·m_dry / (1 − k), k = g·TSFC·t | 28.33 kg | 28.33 kg |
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
