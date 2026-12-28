# M4 sensors: evidence

HUD in try mode, 2026-12-23 (fusion, distance, thermal, diagnostics, coverage and the three new views after the
review fixes, the others at 9f0458a), driven by Playwright with headless Chromium at 1600×900 and
software WebGL. All readings are simulated and no sensor is connected. Before this work the HUD had
no sensor workspace.

| File | Shows |
|---|---|
| `coverage__aim.jpg` | What three cameras see around two obstacles; blind floor stays dark. |
| `ar_coverage.jpg` | Places chosen for three sensors, in Arabic (the calculation text is English). |
| `camera.jpg` | Field of view, lens distortion grid, noise curve. |
| `thermal.jpg` | Simulated thermal picture and detection chance over distance. |
| `range_ultrasonic_0_4.jpg`, `range_lidar_0_4.jpg` | Distance sensors: signal over distance and largest range. |
| `imu__0_7.jpg` | Simulated movement: gyro alone, simple filter, Kalman filter. |
| `fuse.jpg`, `ar_fuse.jpg` | Three distance sensors and the fused track with its ±2σ band. |
| `calibrate_camera.jpg`, `calibrate_magnetometer.jpg` | Calibration before and after. Remaining errors are drawn larger than they are; the picture says by how much. |
| `diagnostics_bearing.jpg` | Outer-race damage found in the envelope spectrum. |
| `environment_humidity.jpg`, `library.jpg` | Dew point; 48 parts with typical values, marked to check. |
| `choose.jpg`, `ar_choose.jpg`, `budget.jpg`, `filter.jpg` | Choice of a sensor for 3 m ± 3 cm; error budget; low-pass filter with its delay. |
| `chat_en.jpg` | "field of view of the IMX219 at 2 m", read by rules. |

Checks against OpenCV, allantools, standards and closed forms: [`docs/sensors.md`](../../../sensors.md).

## Largest inputs the tools accept

Measured on this machine, one at a time:

| Tool | Time | Limit |
|---|---|---|
| `sensor.imu` | 10.3 s | 60 s |
| `sensor.calibrate`, 20 simulated views | 1.0 s | 60 s |
| `sensor.calibrate`, random points (refused) | 9.6 s | 60 s |
| `sensor.coverage` | 1.8 s | 60 s |
| `sensor.fuse` | 1.4 s | 30 s |

Peak memory of the process: 167 MB.

## First independent review: 3/5, fixed

It found a fused track that could lock on a false first reading (7 of 300 seeds), air loss counted twice in the thermal
camera, sensors simulated at other rates than asked for, a calibration that ignored a noise of 0.2, and bearing damage
reported for a loose shaft. Each fix has a test that failed before. Choice of a sensor, a general error budget and
filters were missing and are new.

The second review (3.5/5) found library values that did not reach the distance model through the API, sensors that "fit"
beyond their range, a wrong delay of filters, and damage on a shaft line reported as none. The third gave PASS, 4/5.

## Found and fixed while making this evidence

- The question "which thermal cameras can recognise a 0.5 m object at 15 m" was answered with one
  camera's range and no verdict. The tool now compares every camera of the library and names those that can.
- The fused chart showed only the result; it now shows the readings of every sensor.

A two-step request planned by the model is recorded in [`live`](../live/README.md).
