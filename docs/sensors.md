# Sensors (Directive #6 M4)

Models of cameras, thermal cameras, distance, environment, motion and diagnostic sensors, with
calibration, fusion and 3D placement. Pure computation: no sensor is read. Every answer says that
it is a model and not a measurement; simulated readings are labelled. Package `vector.sensors`, tools
`sensor.*` (Guardian capability `sensor.model`, R0), REST `POST /api/v1/sensors/{tool}`, HUD: type
"open sensors" (العربية: «افتح المستشعرات»).

| Tool | What it does | Method |
|---|---|---|
| `sensor.library` | 48 common parts with typical values and the maker's document named | table; arithmetic checks between related values |
| `sensor.camera` | field of view, distortion, pixels on a target, depth of field, exposure, noise, motion blur | Brown-Conrady lens; thin lens; EMVA 1288 linear noise model |
| `sensor.thermal` | every thermal camera of the library against the same target; apparent temperature, NETD in other conditions, spot size, detection ranges, simulated picture | Planck band integral; F² scaling of NETD; Johnson criteria |
| `sensor.range` | time of flight, lidar, ultrasonic, radar: noise, range, ambiguity, resolution | four-phase demodulation (Lange & Seitz 2001); lidar range equation; sonar equation with ISO 9613-1 absorption; FMCW radar equation |
| `sensor.environment` | temperature, humidity, pressure, gas, particles | IEC 60751, type K tables, beta formula for thermistors; Magnus (Sonntag 1990); standard atmosphere; Beer-Lambert (infrared cells); Poisson counting |
| `sensor.imu` | simulated movement, gyro alone, simple filter and Kalman filter, Allan deviation | multiplicative extended Kalman filter (Markley 2003) |
| `sensor.fuse` | combine range readings, or follow a moving target | inverse-variance mean with a chi-square test; constant-velocity Kalman filter with outlier gate; every sensor at its own times; starts, and starts again, only where three readings agree |
| `sensor.calibrate` | camera from a flat target, accelerometer from still readings, magnetometer hard and soft iron | Zhang 2000 with least squares on pixel errors; least squares on the length of gravity; ellipsoid fit |
| `sensor.diagnostics` | current shunt, voltage divider, bearing damage, vibration | error budget; envelope spectrum; velocity RMS and ISO 20816-3 zones |
| `sensor.choose` | which sensors of the library meet a need (range, error, rate, view), and what is not stated | comparison with the typical values; radar reach from the radar equation |
| `sensor.budget` | 95 % error of any reading from offset, drift, noise and steps; what averaging can bring | root sum of squares (GUM), 95 % range by simulation of the real shapes |
| `sensor.filter` | low, high, band pass, notch on measured or simulated readings: response, delay, noise left, fold-over | Butterworth and notch filters (SciPy); the delay of a sine is its phase over its angular frequency, negative when it comes out early |
| `sensor.coverage` | what a set of sensors sees around obstacles, or where to put them | fields of view and slab tests on a grid; greedy cover |

Calibration and diagnostics take measured data (`views_px`, `readings`, `acceleration`); without it a
simulated set shows the method and says so.

## Checks

`backend/tests/test_sensors.py`; reference numbers in `tests/fixtures/sensors_reference.json`, made with
OpenCV and allantools in a separate environment (they are not dependencies):

- lens projection and its inverse, and the calibration optimum, against OpenCV;
- calibration errors against their own stated uncertainty over repeated simulations;
- Allan deviation against allantools;
- blackbody band integral against numerical integration and the Stefan-Boltzmann total;
- sound absorption against values of ISO 9613-1;
- time-of-flight noise formula against a Monte Carlo simulation of the four phases;
- platinum and type K tables, dew point, standard atmosphere against tabulated values;
- line of sight against marching along the line; seen areas against closed forms; chosen places
  against the best of all combinations in small cases;
- bearing tones against the textbook formulas, damage found in simulated signals and not found in a
  healthy one.

- fusion over 65 random seeds, five of which lost the target before; shaft knocks and pure tones are not called
  damage; filters and budgets against closed forms.

Comparing with references found two errors in the first version: the time-of-flight noise was half of
the right value, and the accelerometer calibration accepted readings from too few orientations.

## Limits

- **Library values are typical and were typed from memory of the data sheets**; the makers' sites are not
  reachable from the build machine. Every entry is marked "to check". Compare with the current data sheet
  before buying or building.
- Cameras: no lens blur (MTF), vignetting, rolling shutter or colour filter losses beyond one factor.
- Thermal: the air is one transmission number; Johnson ranges are the half-chance ranges for a trained
  observer and a clear background.
- Ranging: noise only. Multipath, crosstalk, glass, rain and laser eye safety are not modelled.
- Choice: a sensor "fits" only when the library states everything asked for. For motion and magnetic sensors it
  holds the noise alone, so they are only named as possible. Errors of temperature, humidity and dust hold over the
  stated range only.
- Bearings: another source knocking at the rate of a damage tone looks the same. Cage damage below about 300 rpm can
  be missed.
- The explaining sentences are English, also for Arabic questions.
- Gas: infrared absorption only; metal-oxide sensors are listed but not modelled.
- Bearing damage: lines of the shaft are left out, because looseness knocks at them. Damage whose rate falls on a
  shaft line, or is faster than the listening band, cannot be judged and is said so.
- IMU and fusion results come from simulated movement; vibration, temperature drift and scale errors in
  flight are not included.
- ISO 20816-3 zones apply to the machine groups of the standard, measured on the bearing housing.
- Coverage is geometry: light, contrast and detection quality are not included. The greedy choice is not
  proven to be the best.
- Time: every calculation ends by itself 7 s before the tool's time limit (20 to 60 s) and when the request
  is cancelled. The slowest inputs found took 10 to 20 s here. Two calculations run at once.
