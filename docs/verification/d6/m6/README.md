# M6 headset lab: evidence

HUD in try mode, 2026-12-23, driven by Playwright with headless Chromium at 1600×900. Everything is computed or
simulated; no device is connected. Before this work the HUD had no headset workspace.

| File | Shows |
|---|---|
| `optics_aspheric.jpg`, `optics_aspheric_fixed.jpg` | Aspheric lens: traced rays and what the eye sees, without and with software correction. |
| `optics_combiner_fixed.jpg` | The tilted combiner after software correction: the circle is round again. |
| `optics_birdbath.jpg`, `optics_combiner.jpg`, `optics_eyepiece.jpg` | Two see-through designs and an Erfle eyepiece. |
| `overlay__0_4.jpg` | Drawing on a box and a wall while the head moves; error 1.0 px rms with prediction. |
| `track.jpg` | Head angle error of gyro, camera and both; camera covered from 8 to 11 s. |
| `microphones__listen.jpg` | Beam pattern and three spectrograms; the filtered sound is playing. |
| `speaker.jpg`, `radio_lora.jpg`, `radio_wifi.jpg` | Closed box; link budgets with the weakest signal of each setting. |
| `fit.jpg`, `display.jpg`, `surroundings.jpg` | People served and neck load; 15 displays; readings against published limits. |
| `ar_optics_birdbath.jpg`, `ar_microphones.jpg` | The same in Arabic (the calculation text is English). |
| `chat_lora.jpg` | "How far does LoRa reach outdoors?": 4278 m with both antennas 1.7 m above flat ground. |
| `chat_en.jpg`, `chat_ar.jpg` | A radio and a heat question in chat, read by rules. |

Methods, checks and limits: [`docs/headset.md`](../../../headset.md).

Worst accepted inputs, in process on this machine (`NUMBA_DISABLE_JIT=1`): tracking 3.7 s, microphones 6.2 s and
367 MB, overlay 0.02 s, optics 3.6 to 4.4 s. The security audit measured 4.5 s, 13 s, 0.5 s and 8.1 s while a test
suite was loading the machine. All limits are 30 s or more.

First independent review: 3/5. Its four errors are corrected here: the eyebox counted rays beyond the edge of the
display (48 mm instead of 24 mm for the combiner); the combiner's unequal stretch (17.7 %) was hidden; LoRa outdoors
ignored the ground ("more than 10 km" instead of 4.3 km); heat levels were not those of the Weather Service.

Found and fixed while making this evidence: the simulated picture showed too little blur (a wrong pixel scale);
LoRa "reached 3117 m through an office", far past the distance for which the loss figures were measured, and
now says "more than 100 m".
