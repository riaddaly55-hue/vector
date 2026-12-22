# Directive #4, capability 5 — general human body model

Tool `forge.body` (Guardian `forge.compute`, risk R0). It is pure in-process computation on
bounded inputs: stature 1.0–2.3 m, mass 25–250 kg, at most 8 pose angles. There are no files,
no network and no subprocess. Code: `backend/src/vector/forge/body.py`; tests:
`backend/tests/test_forge_body.py` (18) and routing in `tests/test_core_engines.py`.

**Scope (owner correction): a generic adult model only.** It is not a model of any person or
product, and it is not medical advice. There are no project presets. The demo postures are
textbook cases: upright standing, a balanced squat, arm reach, and a held load.

## What it computes

| Action | Output |
|---|---|
| `segments` | Length, mass, centre of mass and moment of inertia of 8 segments, scaled from stature and mass |
| `rom` | Typical active range of motion: 23 motions over 8 joints, with the cross-check model's limit beside each |
| `pose` | Sagittal stick figure (heel to vertex), whole-body centre of mass, "over the feet", and the derived hip angle; range warnings, never silent clipping |
| `reach` | Fingertip envelope about the shoulder over the typical shoulder and elbow ranges; maximum and minimum reach, overhead fingertip height |
| `shoulder_load` | Static gravity moment at the shoulder of a straight arm with a payload. No muscle forces and no dynamics, stated in the result |

## Sources

All are named in every result.

- **Segment parameters:** Winter (2009), Table 4.1 (Dempster). The values were read from the
  machine-readable BMClab copy `BSP_DempsterWinter.txt` (github.com/demotu/BMC), fetched
  2026-12-22.
- **Segment lengths:** stature fractions from Drillis & Contini (1966), as reproduced in Winter
  Fig. 4.1. These were transcribed. The primary pages were not reachable from this environment
  (proxy), so the internal-consistency test below is the check.
- **Ranges of motion:** AAOS (1965), as tabulated in Norkin & White. Transcribed, with a
  primary-source recheck pending.
- **Cross-check model:** Rajagopal et al. (2016), `Rajagopal2016.osim` from opensim-org/
  opensim-models (fetched 2026-12-22). Its segment masses and coordinate limits are an
  independent data set.

## Verification against independent references

| Check | Reference | Result |
|---|---|---|
| Forearm+hand CoM, recomputed from the two segments and the Drillis lengths | Winter's composite, 0.682 (same Dempster data set: a consistency check, not an independent source) | 0.6875 (+0.8 %) |
| Total arm CoM | Winter, 0.530 | 0.516 (−2.6 %) |
| Foot+leg CoM | Winter, 0.606 | 0.587 (−3.2 %); depends on the assumed foot CoM height (half the ankle height here; 0 to the full height moves it by about 6 %), so the test tolerance is 5 % |
| Total leg CoM | Winter, 0.447 | 0.435 (−2.8 %), same assumption |
| Standing heights vs segment lengths (shoulder−elbow, elbow−wrist, wrist−fingertip, hip−knee, knee−ankle) | Drillis & Contini internal consistency | all within 0.003 H |
| Mass fractions sum (2 × limbs + head-neck + trunk); HAT + 2 legs | 1.000 | 1.000; 1.000 |
| Upper arm, forearm, hand, leg mass fractions | Rajagopal 2016 | within 10 % (0.027 vs 0.028; 0.0161 vs 0.016; 0.0061 vs 0.006; 0.049 vs 0.0465) |
| Thigh, foot mass fractions | Rajagopal 2016 | **differ**: 0.123 vs 0.100 and 0.021 vs 0.0145. This is a known difference (Dempster's sample was elderly; Zatsiorsky/de Leva also give a ~40 % heavier thigh), reported rather than hidden |
| Ranges of motion | Rajagopal 2016 limits on the 16 motions both cover | all 16 within 15°; elbow, wrist extension, hip flexion, extension and adduction identical; largest differences knee flexion (135° vs 120°) and subtalar inversion (35° vs 20°), 15° each (references vary by 10–30°) |
| Segment radius of gyration (inertia) | Rajagopal 2016 model inertias (independent data set): √(I/m) / joint-to-joint length | thigh 0.302 vs 0.323, leg 0.293 vs 0.302, upper arm 0.283 vs 0.322, forearm 0.308 vs 0.303: within 15 % (test) |
| Standing whole-body CoM height | Literature, about 0.55–0.58 H | 0.577 H (1.010 m at 1.75 m) |
| Shoulder moment, 1.75 m / 70 kg, 5 kg at 90° | Hand calculation (same formula and constants: an arithmetic check, not independent physics) | 43.47 N·m (equal); 0° gives 0; 45° gives sin 45° × the 90° value |
| Reach envelope | Geometric bound | every point within [min, max] reach; max = (0.186 + 0.146 + 0.108) H |

## Live in try mode (2026-12-22, `5eccedb`)

- **Preview → Human body model.** All five buttons ran through the tool service with no console
  errors. Standing gave CoM 1.006 m (0.575 H). (The review then found the standing figure clipped below the hip; fixed, see below.) The squat
  gave CoM 0.700 m, over the feet. Reach gave 0.770 m. The shoulder moment gave 43.47 N·m.
  Ranges listed 23 motions.
- **Chat** (rule-selected, no model):
  - "What is the range of motion of the knee?" and "ما مدى حركة الكوع؟" both route to `forge.body`;
  - "Shoulder moment holding 5 kg at 90° for a 80 kg person 1.75 m tall" gives 44.95 N·m;
  - "centre of mass of a person in a squat" gives 0.700 m;
  - after that run, the reply text was improved to state the values, inputs, warnings and
    sources (`test_the_tool_reply_states_values_inputs_warnings_and_sources`);
  - "the robot arm reach envelope" and "shoulder load on the crane boom" stay with their own
    engines (tests).

## Live after the review fixes (2026-12-22, `01fefaf`)

- **Preview:** all five buttons ran with 0 console errors. Standing CoM 1.010 m (0.577 H), with the figure, floor and plumb line all visible. Squat CoM 0.703 m, over the feet. Reach 0.770 m, with the shoulder marked. Shoulder moment 43.47 N·m. 23 ranges of motion.
- **Chat:**
  - the shoulder-moment question → `forge.body`, 44.95 N·m;
  - "ما مدى حركة الكوع؟" → `forge.body`;
  - "How much ROM does the ATmega328P have?" → the general model, not the body tool.

## Review fixes (independent review REJECT, security audit LOW)

- **Head-neck and foot.** Winter's head-neck fractions refer to C7-T1 to the ear canal and the
  foot's to malleolus to metatarsal II; the model applied them to shoulder-to-vertex and
  heel-to-toe, which put the head CoM at the top of the skull and gave a head inertia larger
  than the thigh's. `segments` now gives no CoM or inertia for those two (with the reason in
  `length_basis`). In `pose`, the head CoM (Winter: at the ear canal) is approximated at eye
  height on the shoulder-vertex line. Standing CoM moved from 0.575 H to 0.577 H.
- **Hand.** Winter's hand fractions refer to wrist to knuckle II; applied to wrist to
  fingertip, the hand CoM (and the payload lever) are slightly overestimated. Stated in the
  output.
- **Inertia** is now checked against the Rajagopal 2016 model (row above).
- **Chat routing.** "ROM" on a microcontroller, the centre of mass of a rigid body or pendulum,
  a bearing or shaft shoulder, the range of motion of a hinge or servo, a SCARA reach envelope
  and Arabic مركبة (vehicle) all went to the body model. The recogniser now needs a person
  named (or, for ranges of motion, a human joint), a larger machine exclusion list, and
  whole-word Arabic joints; 16 review probes are negative tests.
- **HUD figure.** The viewBox height was capped at 520 while drawing used the full height, so
  the standing figure lost everything below the hip. Fixed, with a test that every drawn point
  lies inside the viewBox; the reach cloud now marks the shoulder.
- **Audit (LOW).** Pose angles bounded to ±360° and names to 32 characters; unknown names are
  echoed truncated; the shoulder moment's sign convention is stated; the `forge.compute`
  capability text now names in-process table tools.

## Limits and deferred work

- **Model scope:** a sagittal-plane, symmetric posture only; no 3D, no left/right asymmetry and
  no spine or hand detail.
- **Population data:** one population table (Dempster). Sex- and age-specific data (ANSUR II,
  de Leva) is deferred; its hosts are not reachable from this environment.
- **Physics:** static gravity moments only, with no muscle forces or dynamics. Multibody motion
  is capability 6 (MuJoCo).
- **Sources:** the transcribed tables (Drillis & Contini, AAOS) still need a recheck against the
  printed pages.
