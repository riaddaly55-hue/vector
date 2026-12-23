# M4 sensors: evidence

HUD in try mode at 9f0458a, 2026-12-23, driven by Playwright with headless Chromium at 1600×900 and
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

## Found and fixed while making this evidence

- The question "which thermal cameras can recognise a 0.5 m object at 15 m" was answered with one
  camera's range and no verdict. The tool now compares every camera of the library and names those that can.
- The fused chart showed only the result; it now shows the readings of every sensor.
