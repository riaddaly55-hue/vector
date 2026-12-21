# Earth digital twin: standing track

Status: **E1, E2 (first layers), E3, E4 (first hindcast) and E5 (tool path) built and verified,
with the limits listed below. Round 2 (2026-12-21): the open review items closed and a seismic
relation (Gutenberg–Richter b-value) added; the b-value is verified on synthetic FIXTURE
catalogues only, because the USGS host is still refused by this network.** It runs alongside Directive #4 and never blocks the main work.
Code: `backend/src/vector/earth/` (a pure package with no network of its own),
`backend/src/vector/tools/earth.py`, `backend/src/vector/api/earth.py` and `frontend/src/earth/`.
Tests: `backend/tests/test_earth.py` and `frontend/src/test/earth.test.tsx`.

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

The Earth tools reach only these four hosts (`EARTH_HOSTS`), over HTTPS on port 443, through the
platform's SSRF-hardened web client. The USGS and Open-Meteo parsers are tested on fixtures in the
providers' documented formats. They have not been checked against a live answer, because this
development network refuses both hosts (`connect_rejected`, HTTP 403 from the agent proxy). The
same refusal blocks `www.ncei.noaa.gov`, `gml.noaa.gov`, `data.giss.nasa.gov` and
`*.openstreetmap.org`, so there are no global temperature or CO₂ series yet.

## Guardian

- `earth.layers`, `earth.energy_balance` and `earth.gutenberg_richter` use `earth.model` (R0, pure
  computation, no network). An agent can run them without an approval.
- The six data tools use `net.fetch` (R2) scoped to the layer's host. They are read-only and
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
  URLs the code builds from validated integer z/x/y are fetched there.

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

## Next

1. Check the USGS and Open-Meteo layers live from a network that allows them. That includes the
   live b-value against the global b ≈ 1 (`EARTH_LIVE=1 pytest -k live_usgs`) and the
   matched-day anomaly. Then add the Open-Meteo forecast and air-quality layers.
2. A global-mean observed series to hindcast the energy-balance model with historical forcing.
   It needs a host that serves GISTEMP, NOAAGlobalTemp or HadCRUT, which are refused here. See
   round 2 for why no GHCN-Daily composite is shown.
3. Time-varying globe layers, such as ERA5 temperature anomaly fields, on the same scrubber.
4. Seismic follow-ups: Mc by goodness of fit or b-value stability (Wiemer & Wyss 2000;
   Cao & Gao 2002) next to maximum curvature; b-value maps per region; Omori–Utsu aftershock
   decay. Hydrology relations are still open.
5. Still open (low): tool timeouts do not cancel a fetch already running in its thread; all
   backend provenance and method text stays English in Arabic mode.
   Closed in round 2: per-month completeness, matched-day anomaly, tile memo, the three HUD
   strings, stale station results, "mean None °C", and a feed's `max_magnitude` now covers every event, not only the 2000 returned.
