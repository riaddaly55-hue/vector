# Head-mounted displays, audio and radio (Directive #6 M6)

General models for wearable displays and audio. Nothing here is a finished device: there are no
product templates. Package `vector.headset`; ray tracing in the sandboxed forge worker
(`vector.forge.ops.optics`, Optiland, MIT licence). Tools `headset.*`; REST
`POST /api/v1/headset/{tool}`; HUD: type "open headset" (العربية: «افتح مختبر البصريات»). Every answer says it
is a model; simulated movement, sensors and sound are labelled.

| Tool | What it does | Method |
|---|---|---|
| `headset.optics` | single lens, aspheric lens, Erfle eyepiece, birdbath, tilted combiner: field of view, blur, colour error, distortion and its correction, eyebox, light to the eye, contrast to the scene, lens mass | sequential ray tracing with Optiland from the eye to the display; the aspheric shape is optimised for blur |
| `headset.display` | which of 15 small displays gives the wanted view, sharpness and brightness | similar triangles, light share |
| `headset.overlay` | how far a drawing is from the real thing, display alignment from sighted points, simulated view while the head moves | error budget; single point active alignment (Tuceryan and Navab 2000) |
| `headset.track` | head pose from gyro, accelerometer and camera, with the camera covered for a while | 15-state error-state Kalman filter; pose from markers by Gauss-Newton; prediction over the display delay |
| `headset.speaker` | closed box: resonance, −3 dB point, loudness, cone travel, safe listening time | Small 1972; NIOSH 98-126 |
| `headset.microphones` | beam pattern, gain, simulated voice in noise before and after, as pictures and sound | delay and sum or superdirective weights; Wiener filter with decision-directed estimate (Ephraim and Malah 1984) |
| `headset.radio` | BLE, Wi-Fi, LoRa: received power, reserve, reach, air time | Friis and log-distance loss; IEEE 802.11 sensitivities; Semtech AN1200.13 |
| `headset.fit` | share of men and women a range of sizes serves, torque on the neck, counterweight | normal distributions; lever arms at the head joint |
| `headset.surroundings` | heat index, noise, gases, oxygen, fine dust against published limits | US National Weather Service, NIOSH, OSHA, WHO 2021 |

`headset.optics` has the Guardian capability `forge.compute`; the others `headset.model` (R0). The chat reads
fully stated questions by rules (link budget, heat index, neck load, choice of display) in English and Arabic;
everything else goes through the planner.

"What the eye sees" in the HUD is computed from the traced rays: every pixel is looked up where its ray
landed on the display, with the traced blur, colour error and light loss.

## Checks

`backend/tests/test_headset.py`:

- rays through a thick lens against a second ray tracer written out in the test (agreement below 1 µm on the
  display), focal length and field of view of a thin lens, mirror focus at half its radius, astigmatism of a
  tilted mirror (Coddington), colour error from the Abbe number, index values against Optiland's catalogue;
- alignment recovers an exact projection; delay error equals head speed times delay; the filter's errors match the
  uncertainty it states; without a camera the error is the gyro bias;
- closed box against Small's formulas; array gain against its known limits (10 log N, N² for a dense line);
- eyebox against rays shot again to the edges of the display; the unequal stretch of a tilted mirror; outdoor loss
  at 10 km against the two-ray formula;
- free-space loss, LoRa sensitivity and air time against Semtech's calculator; the reach is where the
  reserve ends;
- heat index against the Weather Service table; listening times against NIOSH.

## Limits

- **Display values, body sizes and typical receiver values were typed from memory** of data sheets and surveys and
  are marked to check. Compare with the current documents before buying or building.
- Optics: sequential rays only. No ghosts, stray light, diffraction, polarisation, coatings or tolerances;
  waveguides, pancake and freeform designs are not modelled. The birdbath's splitter has no thickness.
- Overlay and tracking: simulated movement. The camera is ideal apart from pixel noise; markers must be known.
- Microphones: free field, synthetic voice, no room echo and no shadow of the head. A decibel gain is not a
  measure of how well speech is understood.
- Loudspeaker: small-signal closed box; an ear cup or an ear canal changes the response.
- Radio: typical loss exponents. Indoors they were measured to about 100 m, so no longer reach is given.
  Outdoors: flat ground, free line of sight, antenna heights as given (two-ray model); no hills, trees or buildings. Radiated power is
  compared with usual European limits (915 MHz: US); that is not a compliance check.
- Fit: head circumference and eye distance only; no comfort, pressure points or glasses.
- Surroundings: not a certified safety device.
- Time: the slowest accepted inputs took 6.2 s (microphones), 3.7 s (tracking) and about 9 s in the HUD
  (eyepiece, including the start of the worker); see the table in `docs/verification/d6/m6/README.md`.
- The overlay view is a simulation inside the HUD; there is no renderer for a real headset yet.
- Surroundings: readings are typed in; live telemetry is a separate item. Prediction is assumed to remove 90 % of the
  delay error in the error budget; the simulated view beside it uses the real prediction.
- Sound made for listening is stored with the run (up to 0.8 MB each).
