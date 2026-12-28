# Earth digital twin: standing track

Status: **E1, E2 (first layers), E3, E4 (first hindcast) and E5 (tool path) built and verified,
with the limits listed below. Round 2 (2026-12-21): the open review items closed and a seismic
relation (Gutenberg–Richter b-value) added; the b-value is verified on synthetic FIXTURE
catalogues only, because the USGS host is still refused by this network. Round 3 (2026-12-22):
live-verified global temperature (HadCRUT5, GISTEMP), a two-layer energy-balance hindcast forced
by the IGCC 2024 historical forcing, ERA5 monthly anomaly maps on the globe with a month
scrubber, and the SCEDC Southern California catalogue with b-value stability and an Omori–Utsu
aftershock fit (Ridgecrest 2019).** It runs alongside the current directive and never blocks the
main work.
Code: `backend/src/vector/earth/` (a pure package with no network of its own),
`backend/src/vector/tools/earth.py`, `backend/src/vector/api/earth.py` and `frontend/src/earth/`.
Tests: `backend/tests/test_earth.py`, `backend/tests/test_earth_round3.py` and
`frontend/src/test/earth.test.tsx`.

## Layers

Every result carries a `provenance` block with the kind, provider, licence, citation, time
coverage, resolution, each source URL with its retrieval time, and whether it came from the network,
the fresh cache or a stale cache after a failed refresh. The HUD shows the same labels on every layer.

| Layer (tool) | Source | Time | Resolution | Kind | Verified live from this network |
| --- | --- | --- | --- | --- | --- |
| `terrain` (`earth.terrain`, `earth.elevation`) | AWS Terrain Tiles, Terrarium PNG (`s3.amazonaws.com`) | static compilation | zoom 0–3 for the globe (39–4.9 km/px at the equator), zoom ≤12 for points; nothing poleward of ±85.05° | reference | yes |
| `ghcn_daily` (`earth.station_daily`) | NOAA GHCN-Daily on AWS (`noaa-ghcn-pds.s3.amazonaws.com`), 16 curated stations | station record up to a few days ago | one station, daily TMAX/TMIN; values with a quality flag are excluded | observation | yes |
| `station_trend` (`earth.station_trend`) | computed from GHCN-Daily | the fit, test and scenario years you choose | one station, annual mean = mean of 12 monthly means; a year counts only when every month passes the WMO 11/5 rule | hindcast: model tested against observation; extrapolation: scenario | yes |
| `energy_balance` (`earth.energy_balance`) | computed here | equilibrium or a time series | global mean | model; scenario when a forcing is given | n/a (no network) |
| `earthquakes` (`earth.earthquakes`) | USGS real-time GeoJSON feeds (`earthquake.usgs.gov`) | rolling hour/day/week/month | individual events as reported, plus the b-value of the feed window (model) | observation (events); model (b-value) | **no: the proxy refuses this host here** |
| `seismic_b` (`earth.gutenberg_richter`) | computed here | the catalogue you give | one b-value above the completeness magnitude | model; a synthetic input is labelled FIXTURE | n/a (no network) |
| `weather_archive` (`earth.weather_archive`) | Open-Meteo archive API, ERA5 (`archive-api.open-meteo.com`) | 1940 to about 5 days ago | ≈0.25° (ERA5), daily | reanalysis (model output, not a measurement) | **no: the proxy refuses this host here** |
| `global_temperature` (`earth.global_temperature`) | HadCRUT5 and GISTEMP v4 via the `datasets/global-temp` data package (`raw.githubusercontent.com`) | HadCRUT5 1850–, GISTEMP 1880–, to the latest month | global mean, monthly; annual only for complete years | observation | yes |
| `climate_hindcast` (`earth.climate_hindcast`) | computed here from IGCC 2024 effective radiative forcing (`ClimateIndicator/forcing-timeseries`, `raw.githubusercontent.com`) and HadCRUT5/GISTEMP | forcing 1750–2024; fit and test years you choose | global mean, annual | model checked against observation | yes |
| `era5_monthly` (`earth.reanalysis_anomaly`) | ERA5, WeatherBench 2 Zarr copy (`storage.googleapis.com/weatherbench2`) | 1959-01 to 2022-12; climatology 1990–2019 | 64 × 32 cells (5.625°), monthly means of 6-hourly fields | reanalysis | yes |
| `regional_catalogue` (`earth.regional_catalogue`) | SCEDC yearly catalogues on AWS (`scedc-pds.s3.amazonaws.com`) | 1932 to the present | local events (eq, local) in 32–37° N, 122–114° W; b-value, Mc and Omori–Utsu are model results | observation (events); model (fits) | yes |

The Earth tools reach only these seven hosts (`EARTH_HOSTS`), over HTTPS on port 443, through the
platform's SSRF-hardened web client. The USGS and Open-Meteo parsers are tested on fixtures in the
providers' documented formats. They have not been checked against a live answer, because this
development network refuses both hosts (`connect_rejected`, HTTP 403 from the agent proxy). The
same refusal blocks `www.ncei.noaa.gov`, `gml.noaa.gov`, `data.giss.nasa.gov` and
`*.openstreetmap.org`. Round 3 found the global series, the forcing, ERA5 and a regional
earthquake catalogue on hosts this network allows (see the probe below).

## Guardian

- `earth.layers`, `earth.energy_balance` and `earth.gutenberg_richter` use `earth.model` (R0, pure
  computation, no network). An agent can run them without an approval.
- The ten data tools use `net.fetch` (R2) scoped to the layer's host (`earth.reanalysis_anomaly`
  also asks for `raw.githubusercontent.com`, for its HadCRUT5 cross-check, unless
  `compare_hadcrut5` is false). They are read-only and
  audited, with tool status `partial`. The owner (L3) runs them directly. An agent (L1) waits for
  the owner's approval, and the HUD tells you when an approval is pending.
- Cache: `<data_dir>/earth/cache`, entries checked with SHA-256 (a damaged entry is treated as
  absent), at most 512 MiB, oldest removed first. When a refresh fails, the stale copy is served
  and the result says so. If nothing is cached, the call fails with `earth_unavailable`. No value is
  ever invented.

- Privacy: the coordinates you click or type (and the station you pick) go to the layer's provider
  in the request URL, and they are written to the local cache index and the Guardian audit log.
  Nothing else about you is sent. Use the cached copy or a nearby point if that matters to you.
- Host scope: the terrain host is the shared `s3.amazonaws.com` (path-style buckets); only
  URLs the code builds from validated integer z/x/y are fetched there. `raw.githubusercontent.com`
  and `storage.googleapis.com` are shared too: only fixed paths are fetched there (two CSV files,
  and the WeatherBench 2 Zarr store's metadata and chunk keys built from validated integers).
  Each tool run gets a web client limited to the hosts of that tool's own Guardian scope (for
  example `earth.regional_catalogue` reaches only `scedc-pds.s3.amazonaws.com`), so a redirect
  cannot reach another Earth host either; redirects are validated hop by hop. A same-host
  redirect is recorded in the provenance as `final_url`.
- Decoding: the Zarr chunks are decoded by a pure-Python Blosc 1 / LZ4 decoder with explicit
  bounds: the output is limited to the exact size the caller expects, block sizes must be a
  multiple of the type size, no larger than the buffer and at least 128 bytes (the c-blosc
  minimum) unless one block holds the whole buffer, block starts must follow the table and
  strictly increase, and bit shuffle and other codecs are refused. The array layout and time
  coordinate are checked against the store's metadata on every call. The ERA5 tool checks a
  shared deadline and cancel flag before every request and every decode, so a cancelled or
  timed-out run stops instead of downloading on in its worker thread.

## Verification evidence (2026-12-21)

Every number below comes from live data fetched in this session through the product's own
restricted client (`EARTH_LIVE=1 pytest -k live`: 3 passed).

- **Terrain against published hypsometry** (area-weighted by cos φ, 360×180 grid):

  | tiles | ocean fraction (ref 0.708 ± 0.03) | mean ocean depth (ref 3682 m ± 10 %) | extremes |
  | --- | --- | --- | --- |
  | zoom 0 | 0.7226 | 3625.5 m | −6909 / 5381 m |
  | zoom 1 | 0.7022 | 3720.3 m | −7223 / 5657 m |
  | zoom 2 (globe default) | 0.7045 | 3714.5 m | −8134 / 5715 m |
  | zoom 3 | 0.7060 | 3709.7 m | −8507 / 5939 m |

  References: Eakins & Sharman (2010), NOAA NGDC; Charette & Smith (2010), *Oceanography* 23(2).
- **Point elevations:** Everest 8732 m at zoom 12. The surveyed height is 8848.86 m, and a
  ≈38 m pixel smooths the summit. Mariana Trench −10 598 m at zoom 10. Deep-ocean pixels read
  **0 m from zoom 11** (Mariana Trench, observed), so the tool caps points below sea level at zoom 10
  and says so.
- **GHCN-Daily:** all 16 curated station ids, coordinates and elevations match
  `ghcnd-stations.txt`, and `ghcnd-inventory.txt` lists TMAX through 2025 or 2026 for each.
  Berlin-Dahlem 2024 TMAX: 366 days, mean 16.27 °C, max 34.1 °C, min −4.1 °C. An independent
  `awk` pass over the raw CSV gives the same four numbers.
- **Energy balance:** T_e = 254.58 K for S = 1361 W/m² and α = 0.3. 2×CO₂ forcing is
  5.35 ln 2 = 3.708 W/m² (Myhre et al. 1998). The Planck-only warming is 1.11 K, inside the
  1.0–1.3 K literature range. RK4 reaches the closed-form equilibrium within 0.01 K. The
  relaxation after one e-folding time is 0.3667 against e⁻¹ = 0.3679. The effective-temperature
  line is reported as information, not as a passed check.
- **Station trend hindcast** (TMAX annual means, fit 1961–2000, test 2001–2024 never seen by the
  fit, scenario 2040). Rerun live in round 2 with the per-month completeness rule (below):

  | station | trend °C/decade (95 %) | hindcast RMSE | climatology RMSE | skill | inside 95 % |
  | --- | --- | --- | --- | --- | --- |
  | Berlin-Dahlem | 0.35 (0.12…0.58) | 0.92 °C | 1.76 °C | 0.73 | 23/24 |
  | New York Central Park | 0.15 (−0.02…0.33) | 0.64 °C | 0.78 °C | 0.33 | 23/24 |
  | Sydney Airport | 0.11 (−0.01…0.23) | 0.91 °C | 1.23 °C | 0.45 | 16/24 (bias +0.72 °C: recent warming faster than the fitted line) |
  | Tokyo | 0.17 (0.00…0.33) | 0.57 °C | 0.97 °C | 0.65 | 14/15 (bias +0.37 °C) |

  Berlin, New York and Sydney have no excluded year in 1961–2024. Tokyo has 40 fit years and
  15 test years; eight test years fail the rule and are listed in the result with their missing
  days (2013: 253, 2014: 362, 2015: 95, 2020: 293, 2021: 360, 2022: 275, 2023: 358, 2024: 363).
  Under the old 330-day rule Tokyo had 13 test years; two years with a few missing days in
  every month now pass. The round-1 numbers for the other stations moved by at most 0.01.

  Student-t quantiles (Hill 1970) agree with scipy to 1e-4 for df 1–1000 and with the published
  table values. OLS agrees with `numpy.polyfit` to 1e-9. The 2040 value is a **scenario**: a
  statistical extrapolation of the observed line, not a climate projection.
- **End to end:** the gateway was started with the built HUD and driven in headless Chrome
  (SwiftShader WebGL). The command `open earth` opens the globe. Terrain loads with its 3/3
  passed checks. A surface pick at 29.6° N, 87.8° W reads −59 m. The Berlin hindcast and the
  energy-balance scenario render with their labels. Earthquakes show the proxy refusal as an
  error, with no invented data.
- **Chat (E5):** the eight `earth.*` tools are on the planner allowlist. A test sends a scripted
  planner reply, with no model call, that runs `earth.energy_balance` through the Core, the tool
  service and Guardian, and verifies its checks. The live planner model has not been exercised for
  Earth requests.

## Round 2 evidence (2026-12-21)

- **Per-month completeness (GHCN annual means).** A year counts only when each of its 12 months
  has at most 10 missing days and no run of more than 4 consecutive missing days (WMO-No. 1203,
  2017, the 11/5 rule). The annual mean is the mean of the 12 monthly means. Every result lists
  the missing days of each fit and test year and every excluded year in range, with the
  months that failed. FIXTURE test: a year with 333 valid days and a missing January (the old
  330-day rule accepted it) is now refused; a 5-day gap fails a month, two 4-day gaps do not;
  a year with gaps still gives the exact mean of its monthly means (10.000 °C).
- **Open-Meteo anomaly on matching days.** The climatology of each calendar day is the mean of
  its valid baseline values. A period day enters only when it has a value and a climatology.
  The result gives `matched_days`, `skipped_no_value` and `skipped_no_climatology`. In the FIXTURE
  test the old whole-period comparison gives +7.3 °C and the matched comparison gives +1.0 °C.
  Still not checked live: the host is refused.
- **Terrain tiles** are decoded once per call: 3 points in one tile give 1 decode and 1 request.
- **HUD strings.** "ref", "skipped" and "grid" are in the message catalogue, with Arabic.
  Backend provenance text is still English.
- **Station results.** Picking another station clears the previous trend and series. A late
  answer for a station that is no longer picked is dropped. A test checks this and fails
  without the guard. A year without valid days reads "no valid days" instead of "mean None °C", and a feed's `max_magnitude` now covers every event, not only the 2000 returned.
- **Gutenberg–Richter b-value** (`vector/earth/seismic.py`). Aki (1965) maximum likelihood
  with Utsu's binning correction, `b = log10 e / (M̄ − (Mc − Δm/2))`. Shi & Bolt (1982) σ.
  `a = log10 n + b·Mc`. The Tinti & Mulargia (1987) exact binned estimate is given as a
  cross-check. The completeness magnitude Mc is explicit: you give it, or it is maximum
  curvature + 0.2 (Woessner & Wiemer 2005), and the result says which. Fewer than 50 events
  gives a warning. Mixed magnitude types in the feed give a warning. The `significant` feed
  gives a warning that its b is not meaningful.
  Verification on **synthetic FIXTURE catalogues** with a known b (Δm = 0.1, Mc = 3.0):

  | true b | n | Aki–Utsu b ± σ (Shi & Bolt) | Tinti–Mulargia |
  | --- | --- | --- | --- |
  | 0.8 | 5000 | 0.8084 ± 0.0114 | 0.8108 |
  | 1.0 | 5000 | 1.0099 ± 0.0142 | 1.0145 |
  | 1.5 | 5000 | 1.5064 ± 0.0210 | 1.5218 |

  Over 200 catalogues (b = 1, n = 2000), the mean is 0.9956. The residual −0.44 % binning
  bias matches the closed form (0.9955). The scatter is 0.0212 against a mean Shi & Bolt σ
  of 0.0221. Without Utsu's correction, b comes out 1.137 (+14 %). A hand example (5 events)
  matches the closed form to 1e-4 (b = 1.3160). With an incomplete tail below M3.0, maximum
  curvature + 0.2 picks Mc = 3.2 and gives b = 0.987 ± 0.023. A forced Mc = 2.5 gives 0.529,
  which shows why Mc matters. The HUD button (b = 1, n = 2000, seed 0) shows 0.9899 ± 0.0284,
  Mc 3.2, 1286 events.
- **Global b ≈ 1.0 check against live data: BLOCKED.** `earth.earthquakes` reports the b-value
  of the feed window, with a check against the published worldwide b ≈ 1 (0.8–1.2; Frohlich &
  Davis 1993, Kagan 1999). The check counts only with 100 or more events above Mc; below that
  it is informational. It ran only on a FIXTURE feed in the USGS format (800 synthetic events,
  b = 1): it passed. The live test (`test_live_usgs_b_value_near_global_average`) was **skipped,
  not passed**: `earthquake.usgs.gov` is refused by the agent proxy (HTTP 403,
  `connect_rejected`). No live b-value has been computed.
- **Global-mean observed series (item 3): not done.** The only allowed climate host,
  `noaa-ghcn-pds`, holds GHCN-Daily only (`csv/`, `csv.gz/`, `parquet/`, station lists). There
  is no GHCN-Monthly and no gridded product. An honest land-only composite would need
  hundreds of well-spread stations, or the by-year files, which are far beyond the 24 MiB
  per-request limit. It would still miss the ocean (71 % of the surface). A composite of the
  16 curated stations would not be a global mean, so none is shown.

## Review and audit of round 2 (2026-12-21)

Independent reviewer: approve with fixes (estimator, WMO 11/5 completeness and labelling correct).
Security auditor: MEDIUM, one finding, fixed:

- USGS feed magnitudes outside −3…10.5 are skipped.
- `frequency_magnitude` refuses more than 2000 bins.
- Non-finite magnitudes raise a labelled `SeismicError` instead of an overflow
  (`test_feed_magnitudes_are_bounded`).
- A model run on a synthetic catalogue now has the top-level kind "model on FIXTURE input".

Still open (nits):

- A b-value outside 0.8–1.2 on a live feed is a property of the data; it should be shown as
  informational rather than "failed".
- Warn when Mc is at the feed floor.

## Gates (round 2, 2026-12-21)

Backend: ruff, ruff format, mypy (417 files) and lint-imports (28 kept) are clean. The full suite
gave 1838 passed and 11 skipped (run on the first round-2 commit). After the last small changes,
test_earth, test_tools, test_toolplan and test_result_shapes gave 129 passed and 4 skipped.
test_earth alone: 30 passed and 4 live tests skipped (31 after the review fix test). With `EARTH_LIVE=1 EARTH_LIVE_CA=<proxy CA>`
the three GHCN and terrain live tests passed, and the USGS live test was skipped because the
host is refused. Registry: 128 tools (9 Earth). API list: 138. Frontend: typecheck clean,
vitest 285 passed (20 files; earth.test.tsx 16), build passed. Secret scan: 0 findings.

**End to end (round 2).** A gateway on a spare port, with the built HUD, was driven in headless
Chrome. `open earth` opens the workspace. "Verify on a synthetic catalogue" shows the FIXTURE
b-value panel: 0.9899 ± 0.0284, Mc 3.2, 1286/2000 events, the FMD chart and 2/2 passed checks.
The earthquake layer shows the refusal for `earthquake.usgs.gov` as an error, with no data.
The Berlin-Dahlem hindcast loads live from GHCN (0.3489 °C/decade, 23/24). Switching to Tokyo
clears it.

## Round 3 evidence (2026-12-22)

### Reachable-source probe (one small request each, from this network)

| Source | Host | Answer | Used |
| --- | --- | --- | --- |
| ERA5 on AWS (`era5-pds`) | `era5-pds.s3.amazonaws.com` | HTTP 403 AccessDenied **from S3** (the bucket refuses anonymous listing; not the proxy) | no |
| NOAA GHCN-Daily | `noaa-ghcn-pds.s3.amazonaws.com` | 200 | yes (since round 1) |
| NOAA GFS | `noaa-gfs-bdp-pds.s3.amazonaws.com` | 200 (listing) | no (forecast GRIB2; not needed yet) |
| SCEDC catalogue | `scedc-pds.s3.amazonaws.com` | 200, yearly files 1932–2026 | **yes** |
| NCEDC catalogue | `ncedc-pds.s3.amazonaws.com` | 200, yearly `.ehpcsv` 1966– | yes (round 4) |
| WeatherBench 2 ERA5 Zarr | `storage.googleapis.com` | 200 / 206 | **yes** |
| ARCO-ERA5 (0.25°) | `storage.googleapis.com` | 206 | no (one 0.25° field per chunk; 64 × 32 is enough for the globe) |
| HadCRUT5 + GISTEMP (`datasets/global-temp`) | `raw.githubusercontent.com` | 200 | **yes** |
| IGCC 2024 forcing (`ClimateIndicator/forcing-timeseries`) | `raw.githubusercontent.com` | 200 (`ERF_best_aggregates_1750-2024.csv`; 2025 files 404) | **yes** |
| AR6 forcing (`chrisroadmap/ar6`) | `raw.githubusercontent.com` | 200 (1750–2019) | no (superseded by IGCC 2024) |
| GISTEMP gridded netCDF | `huggingface.co` | 200 (API listing) | no (HDF5; no stdlib reader) |
| USGS real-time feeds | `earthquake.usgs.gov` | proxy 403 `connect_rejected` | still blocked |

The forcing source is real data (IGCC 2024 best estimate), not an approximation. The
`datasets/global-temp` package is a third-party mirror (its `datapackage.json` says `GCAG` is its
legacy code for HadCRUT5, against 1961–1990, and `GISTEMP` is against 1951–1980), so the tool checks
it against the providers' published 2024 numbers and the two analyses against each other.

### Live results (product client through the agent proxy; `EARTH_LIVE=1 EARTH_LIVE_CA=<proxy CA> pytest -k live`: 7 passed, 1 skipped: USGS refused)

- **Global temperature** (`earth.global_temperature`, 1 request): HadCRUT5 2024 against
  1850–1900 = **1.5264 °C** (Met Office: 1.53, passed ±0.03). GISTEMP 2024 against 1951–1980 =
  **1.2818 °C** (NASA: 1.28, passed). HadCRUT5 against GISTEMP, 1880–2025, both against 1951–1980:
  RMS difference **0.0475 K**, correlation **0.9936** (passed: < 0.10 K, > 0.98). Latest month
  2026-07; 2026 is listed as incomplete (7 months) and is not averaged.
- **Forced two-layer hindcast** (`earth.climate_hindcast`, 2 requests). Model: Held et al.
  (2010), Geoffroy et al. (2013) CMIP5-mean C = 7.3, C_d = 106 W yr m⁻² K⁻¹, γ = 0.73 W m⁻² K⁻¹;
  only λ fitted. Forcing: IGCC 2024 total ERF 1750–2024 (anthropogenic 2024 = 2.974 W/m², the
  published 2.97). Closed-form step response against RK4 at 5, 50 and 100 years: error < 1e-5 K.

  | fit years | λ (W m⁻² K⁻¹) | implied ECS | test years (unseen) | RMSE | bias | RMSE climatology / linear trend | skill vs climatology / trend |
  | --- | --- | --- | --- | --- | --- | --- | --- |
  | **1850–1990 (default)** | **1.2402** | **3.17 K** | **1991–2024** | **0.193 °C** | **+0.124 °C** | 0.850 / 0.531 °C | 0.949 / 0.868 |
  | 1850–1970 | 1.3538 | 2.90 K | 1971–2024 | 0.135 °C | +0.031 °C | 0.747 / 0.498 °C | 0.967 / 0.927 |
  | 1850–2000 | 1.2014 | 3.27 K | 2001–2024 | 0.236 °C | +0.217 °C | 0.912 / 0.537 °C | 0.933 / 0.807 |

  The uncalibrated CMIP5-mean λ = 1.13 gives RMSE 0.247 °C, bias +0.185 °C on 1991–2024. The
  model runs warm in recent decades (bias +0.12 to +0.22 °C): with efficacy 1 for every agent and
  fixed ocean parameters it does not capture everything; this is reported, not tuned away. The
  implied ECS (3.2 K) is inside the AR6 very likely range 2–5 K; that line is informational.
  FIXTURE check: "observations" made by the model itself with λ = 1.3 are fitted back to
  λ = 1.3 ± 0.002 with RMSE < 0.001 °C.
- **ERA5 monthly anomaly maps** (`earth.reanalysis_anomaly`, 2016, 22 requests cold, 4.0 s;
  0.8 s from the cache). The 7.0 MB climatology chunk (12 MB raw) decodes in 0.13 s. The time
  coordinate reads exactly 6 h × index at the start, middle and end of every month used; the
  latitude coordinate matches the 5.625° grid to 1e-6. Area-weighted global means 286.14–289.73 K
  (passed: 285–290.5 K). Global-mean anomaly against 1990–2019, ERA5 / HadCRUT5 (same baseline):

  | 2016 | Jan | Feb | Mar | Apr | May | Jun | Jul | Aug | Sep | Oct | Nov | Dec |
  | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
  | ERA5 (K) | 0.533 | 0.679 | 0.604 | 0.531 | 0.420 | 0.312 | 0.396 | 0.477 | 0.424 | 0.396 | 0.422 | 0.326 |
  | HadCRUT5 (K) | 0.566 | 0.666 | 0.612 | 0.479 | 0.388 | 0.276 | 0.262 | 0.417 | 0.346 | 0.279 | 0.298 | 0.278 |

  Largest difference 0.134 K (July), passed (< 0.15 K, chosen before the run after Simmons et al.
  2017). 2022: January 0.261 / 0.269 K, July 0.415 / 0.278 K (0.137 K).
- **SCEDC 2019 and the Ridgecrest aftershocks** (`earth.regional_catalogue`, 1 request, 5.5 MB):
  65 856 local earthquakes (skipped and counted: 691 quarry blasts, 60 regional events);
  magnitude types ML 65 354, `lr` 249, Mw 173, `h` 80 (a warning says they are not converted).
  (These Round 3 stability numbers used a six-value window; they are superseded by the corrected
  five-value window, see "Review and audit fixes" below.)
  b-value stability gives Mc 3.4 and b = **1.163 ± 0.047** (671 events); below 3.4 the b-value
  rises steadily with Mc (0.63 at M0.8, 0.80 at M1.8, 0.91 at M3.0), so no lower Mc is stable in
  this year, which is dominated by one sequence with early incompleteness and mixed magnitude
  types. Mainshock: M7.1 Mw, 2019-07-06 03:19:53 UTC, 35.770° N 117.599° W. 44 488 events within
  50 km afterwards; their own Mc (stability) 3.4, b = 1.189 ± 0.050. Omori–Utsu (M ≥ 3.4,
  0.1–178.9 days): **p = 1.118 ± 0.050**, c = 0.0007 ± 0.038 days (not constrained), K = 37.6,
  245 events; KS distance 0.052 against the 5 % critical 0.087. Sensitivity: M ≥ 2.5 from 0.05 d,
  p = 1.137 ± 0.016 (2134 events); M ≥ 3.0 from 0.1 d, p = 1.152 ± 0.033; a later start (0.5 d)
  gives p = 1.17–1.27 with c ≈ 0.2–0.5 d. The p-value check (0.9–1.5, Utsu et al. 1995) is a
  plausibility range, not a published value for this sequence.
  SCEDC 2023 (no large sequence): 12 986 events, Mc 1.5 by stability, b = **0.916 ± 0.016**
  (3090 events), close to the b ≈ 1.0 of Hutton, Woessner & Hauksson (2010).
- **Estimators on FIXTURE data.** b-value stability on a catalogue complete above M3.0 (b = 1)
  with a thinned tail below: Mc = 3.0, b = 1.010 ± 0.014 (maximum curvature + 0.2 gives 3.2).
  Omori–Utsu on synthetic sequences (n = 3000, 0–100 days): p = 1.1 → 1.084 ± 0.013;
  p = 0.9 → 0.869 ± 0.021; p = 1.3 → 1.289 ± 0.012; p = 1.0 recovered too; all within 3σ, KS
  below its critical value.

### End to end in the HUD (2026-12-22)

A gateway with the built HUD (`scripts/e2e/chat_stack.py --mode none`, proxy from the
environment) was driven in headless Chrome (SwiftShader WebGL), 12/12 checks passed. `open earth`
opens the workspace; terrain loads live. "Observed global temperature (HadCRUT5)" shows the series
and 4/4 passed checks; "Hindcast: fit 1850–1990, test 1991–2024" shows λ = 1.2402 with the chart
(unseen years shaded). ERA5 2016 loads (4.7 s cold, 1.1 s cached), the month scrubber moves the
coloured globe to 2016-07 (+0.396 K) and a surface pick reads the local anomaly. SCEDC 2019 with
aftershocks loads in 2.2 s, the globe turns to Southern California, the time scrubber plays the
2000 largest events and the Omori panel shows p = 1.1177 ± 0.0496 with the rate chart.
Screenshots: `docs/verification/earth-round3/earth-r3-hindcast.png`,
`earth-r3-era5-july-2016.png`, `earth-r3-scedc-omori.png`.

### Gates (round 3)

Backend: ruff and ruff format clean; lint-imports 28 kept; mypy clean for every file except five
`import-not-found` errors for numpy/cadquery in `forge/ops` (those extras are not installed in
this worktree's environment; no Earth file is involved). test_earth + test_earth_round3:
45 passed, 9 skipped in this worktree (8 live tests and one numpy check); 46 passed, 8 skipped
where numpy is installed (the coordinator's run after the merge). With the live flag 7 passed and
the USGS one skipped. test_earth, test_earth_round3, test_tools, test_toolplan, test_result_shapes:
136 passed, 19 skipped. Registry 134 tools (13 Earth), API list 144. Frontend: typecheck clean,
vitest 298 passed (20 files; earth.test.tsx 21), build passed. Secret scan: 0 findings.
Full backend suite (once, at the end): 1694 passed, 180 skipped, 2 failed. One failure was mine:
the tool-digest snapshot lacked the four new tools and `earth.gutenberg_richter@0.2.0`; it was
refreshed with `UPDATE_TOOL_DIGESTS=1` (additions only, no definition changed in place) and now
passes. The other, `test_forge.py::test_frontend_fixtures_match_the_engine`, needs numpy, which is
not installed in this worktree's environment (forge code, not touched here).

## Review and audit fixes of round 3 (2026-12-22)

The review accepted round 3 with no blockers and the security audit rated it LOW. The follow-ups:

- **Blosc bounds.** `era5.floats` passes `max_bytes = n × itemsize` (the exact expected size).
  The decoder refuses a block size larger than the buffer, not a multiple of the type size, or
  below 128 bytes with more than one block, and block starts that do not strictly increase from
  the end of the table.
- **Recorded real-encoder fixture.** `backend/tests/fixtures/earth/era5_t2m_1959-01-01T00_64x32.blosc`
  (6021 bytes, SHA-256 `76d4b710…`): the first 6-hourly step of the store's chunk
  `2m_temperature/0.0.0`, encoded by the reference c-blosc 1.21.7 (numcodecs 0.17.1) with the
  store's settings (LZ4, clevel 5, byte shuffle, float32). Our decoder reproduces c-blosc's
  decoded SHA-256 (`96e0378d…`). A live test also decodes the full provider chunk (580 139 bytes,
  two blocks, the second a non-split leftover) and matches c-blosc's decoded SHA-256
  (`cdf3d9f9…`); it passed.
- **Cancel and deadline.** `EarthService.era5_anomaly` takes a `Stop` (deadline 170 s inside the
  tool's 180 s timeout); the tools layer sets it when the run is cancelled or times out. Checked
  before every request and decode (tests: cancel before start, a passed deadline, cancel after
  the third request, and the tool wrapper setting the flag on cancellation).
- **Per-tool hosts.** `EarthService.scoped(hosts)` gives each tool run a view with the hosts of
  its own scope; the tools layer's `EarthFetcher.only(hosts)` rebuilds the web client with exactly
  those `only_hosts`. Any URL outside them is refused (`earth_forbidden`) before the cache or the
  network is consulted. `final_url` enters the provenance when it differs from the URL.
- **SCEDC input.** Event type, geographic type, magnitude type and quality codes must be 1–4
  letters or digits (else `other`); an event id must be 1–12 digits (else the line counts as
  malformed); at most 20 distinct skip reasons are kept (the rest count under `other`). The year
  is capped at the current year (argument validation and URL builder).
- **b-value stability window.** The docstring and code disagreed (six trials Mc … Mc + 0.5 in
  the code, "5 bins" in the text). The code now follows Woessner & Wiemer (2005), eq. 5 (divisor
  5 for Δm = 0.1) and the SeismoStats implementation of the Swiss Seismological Service
  (`estimate_mc_b_stability`, `stability_range = 0.5`, "5x0.1 in the original paper"): b_ave over
  the w = window / Δm trials Mc … Mc + window − Δm. A window that is not a whole number (≥ 2) of
  bins is refused; `gutenberg_richter` rounds the 0.5 window to whole bins for other Δm. The
  computation is now O(n + bins) with suffix sums of the count, ΣM and ΣM²; a test checks every
  trial against `b_value()` and the five-trial mean.
  **Effect on the live numbers (honest change):** SCEDC 2019 now gives Mc 1.9, b = **0.811 ±
  0.008** (10 154 events; maximum curvature + 0.2 gives Mc 1.1, b = 0.706). This is inside the
  0.8–1.2 reference, but only just, and is likely lowered by early-aftershock incompleteness and
  mixed magnitude scales in a year dominated by Ridgecrest. Ridgecrest aftershocks (their own
  Mc 1.9, b = 0.796 ± 0.009): Omori–Utsu **p = 1.167 ± 0.013**, c = 0.256 d, 6375 events; the KS
  distance 0.0213 now exceeds the 5 % critical value 0.0170, so one Omori–Utsu law does not
  describe the whole window at this lower magnitude; this is now a warning in the fit and a caveat
  on the check. SCEDC 2023 is unchanged: Mc 1.5, b = 0.916 ± 0.016. The FIXTURE catalogue
  (complete above M3.0, b = 1) is unchanged: Mc 3.0, b = 1.010 ± 0.014.
- **Wording.** The SCEDC b-value note now reads "scored only with at least 100 events at or above
  Mc; a year dominated by one aftershock sequence can legitimately differ from the long-term
  value" (or "not scored: fewer than 100 events at or above Mc").
- **Hindcast caveat.** The output carries `caveats` and both skill checks a `caveat`: the IGCC/AR6
  aerosol forcing is partly constrained by the observed warming itself, so the test years are not
  fully independent and the skill is somewhat optimistic.
- **HUD.** A check's `caveat` (mixed magnitude scales, the hindcast forcing caveat, a rejected
  KS test) is shown beside its pass mark ("passed ⚠ caveat: …"), not only in the warning list.

Gates for these fixes: ruff and ruff format clean (502 files); lint-imports 28 kept; mypy clean
except six `import-not-found` errors for numpy/cadquery in `forge/` (extras not installed here).
test_earth + test_earth_round3: 53 passed, 10 skipped (9 live tests, one numpy check); with
`EARTH_LIVE=1` 8 passed and the USGS one skipped. test_earth, test_earth_round3, test_tools,
test_toolplan, test_result_shapes, test_tool_digests: 145 passed, 20 skipped (no tool definition
changed). Frontend: typecheck clean, vitest 300 passed (21 files; earth.test.tsx 21), build passed.
Secret scan: 1069 files, 0 findings. Full backend suite: 1707 passed, 183 skipped, 1 failed
(`test_forge.py::test_frontend_fixtures_match_the_engine` needs numpy, not installed here).

## Round 4 evidence (2026-12-28)

**Five weather fields from the same ERA5 store** (`earth.reanalysis_anomaly` 0.2.0, `variable`): air
temperature, sea-level pressure, 10 m wind, precipitation, sea-surface temperature. The globe shows the
anomaly against 1990–2019 or the monthly mean, on one scale for the whole year. Metadata checks now
include the unit. HadCRUT5 is compared for air temperature only. Cells without a value (sea temperature
on land) stay empty: 1040 of 2048. Live results, 1–4 s per call:

| Field | Result | Check |
|---|---|---|
| Sea-surface temperature, Dec 2015 | global +0.343 K; Niño 3.4 **+2.43 K** (Nov +2.54) | El Niño of 2015/16 |
| the same, Dec 1997 and Jan 1999 | Niño 3.4 +2.59 K and −1.73 K | El Niño of 1997/98, La Niña of 1998/99 |
| Sea-level pressure 2016 | global mean 1011.33–1011.59 hPa | inside the physical range |
| 10 m wind 2016 | 6.13–6.22 m/s | inside the physical range |
| Precipitation 2016 | 2.94–3.06 mm/day | inside the physical range |

The Niño 3.4 value is the mean over 5°S–5°N, 170–120°W on a 5.6° grid against 1990–2019. It is not
NOAA's index, which uses other data and base periods. ±0.5 K sets the words shown beside it.

**Northern California** (`earth.regional_catalogue` 0.2.0, `region`; host `ncedc-pds.s3.amazonaws.com`):

| Year | Events | b (Mc) | Aftershocks |
|---|---|---|---|
| 1989 (Loma Prieta, M6.9) | 24,058 | 0.834 ± 0.019 (2.4) | p = 1.117 ± 0.028, c = 0.79 d, 3862 events; KS 0.0133 below the 5 % value 0.0219 |
| 2023 | 26,629 | 0.674 (0.9): **check not passed** | 7 events, no fit |

The low b of 2023 comes with mostly duration magnitudes at a low Mc; it is shown as failed, not
explained away. In the 1989 file the M6.9 itself has an unreadable type code. Such events are kept, and
the HUD says so.

**Globe:** coast lines, computed from the terrain grid where it crosses sea level (so dry land below sea
level, such as the Caspian depression, also gets one).

Pictures in `docs/verification/earth-round4/`: `sst.jpg` (December 2015), `rain.jpg` (July 2016, monthly
mean), `quake.jpg` (1989). The red USGS message in them is this network refusing that host.

## Next

1. USGS and Open-Meteo layers live (still refused here): the live b-value against the global
   b ≈ 1 and the matched-day anomaly.
2. Climate: a forcing-efficacy option (volcanic, aerosol) and a deep-ocean heat-uptake check for
   the two-layer model (its recent warm bias, +0.12 °C on 1991–2024, is open); GISTEMP-based
   hindcast numbers recorded; the 2025 forcing when IGCC publishes it.
3. ERA5: a "same month across years" scrubber; a finer grid (1.5°) if the globe needs it.
4. Seismic: b-value maps per region, Mc by goodness of fit next to stability, ETAS-free
   declustering before the b-value of a sequence year; hydrology relations still open.
5. Still open (low): a timed-out tool stops ERA5 at its next request or decode, but a single
   request already in flight runs to its own network timeout, and the other data tools (one or a
   few requests each) do not take the cancel flag yet; all backend provenance and method text stays English in Arabic mode; the review nits from round 2
   (live b outside 0.8–1.2 shown as informational; warn when Mc sits at the feed floor).
