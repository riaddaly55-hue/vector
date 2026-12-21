# Earth digital twin: standing track

Status: **E1, E2 (first layers), E3, E4 (first hindcast) and E5 (tool path) built and verified,
with the limits listed below.** It runs alongside Directive #4 and never blocks the main work.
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
| `station_trend` (`earth.station_trend`) | computed from GHCN-Daily | the fit, test and scenario years you choose | one station, annual means (years with ≥330 valid days) | hindcast: model tested against observation; extrapolation: scenario | yes |
| `energy_balance` (`earth.energy_balance`) | computed here | equilibrium or a time series | global mean | model; scenario when a forcing is given | n/a (no network) |
| `earthquakes` (`earth.earthquakes`) | USGS real-time GeoJSON feeds (`earthquake.usgs.gov`) | rolling hour/day/week/month | individual events as reported | observation | **no: the proxy refuses this host here** |
| `weather_archive` (`earth.weather_archive`) | Open-Meteo archive API, ERA5 (`archive-api.open-meteo.com`) | 1940 to about 5 days ago | ≈0.25° (ERA5), daily | reanalysis (model output, not a measurement) | **no: the proxy refuses this host here** |

The Earth tools reach only these four hosts (`EARTH_HOSTS`), over HTTPS on port 443, through the
platform's SSRF-hardened web client. The USGS and Open-Meteo parsers are tested on fixtures in the
providers' documented formats. They have not been checked against a live answer, because this
development network refuses both hosts (`connect_rejected`, HTTP 403 from the agent proxy). The
same refusal blocks `www.ncei.noaa.gov`, `gml.noaa.gov`, `data.giss.nasa.gov` and
`*.openstreetmap.org`, so there are no global temperature or CO₂ series yet.

## Guardian

- `earth.layers` and `earth.energy_balance` use `earth.model` (R0, new capability, pure computation).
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
  fit, scenario 2040):

  | station | trend °C/decade (95 %) | hindcast RMSE | climatology RMSE | skill | inside 95 % |
  | --- | --- | --- | --- | --- | --- |
  | Berlin-Dahlem | 0.35 (0.12…0.58) | 0.91 °C | 1.75 °C | 0.73 | 23/24 |
  | New York Central Park | 0.15 (−0.03…0.32) | 0.64 °C | 0.78 °C | 0.33 | 23/24 |
  | Sydney Airport | 0.11 (−0.00…0.23) | 0.91 °C | 1.23 °C | 0.45 | 16/24 (bias +0.72 °C: recent warming faster than the fitted line) |
  | Tokyo | 0.16 (−0.00…0.33) | 0.56 °C | 0.95 °C | 0.65 | 13/13 |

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

## Gates at the last commit (after merging `claude/clever-fermi-cvtjzg`)

Backend: ruff, ruff format, mypy (414 files) and lint-imports (28 kept) are clean. The full suite
gives 1815 passed and 10 skipped, including test_earth.py at 18 passed with 3 live tests skipped
by default (3 passed with `EARTH_LIVE=1 EARTH_LIVE_CA=<proxy CA>`). Frontend: typecheck, vitest
278 passed (20 files) and build all pass. Secret scan: 0 findings.

## Next

1. Check the USGS and Open-Meteo layers live from a network that allows them, then add the
   Open-Meteo forecast and air-quality layers.
2. A global-mean observed series (for example a GHCN-based composite, or GISTEMP or NOAA
   once reachable) to hindcast the energy-balance model with historical forcing.
3. Time-varying globe layers, such as ERA5 temperature anomaly fields, on the same scrubber.
4. Simple hydrology and seismic relations (Gutenberg–Richter b-value from the USGS feed, with a
   published-value check).
5. Reviews done on 2026-12-21 (main session): security auditor RISK LOW, independent reviewer
   "approve with fixes", no blockers. Fixed after merge: globe marker geometries and materials are
   shared and freed, `dispose()` frees the rim and surface and releases the WebGL context; a
   diverging energy-balance run fails as `earth_invalid` (mixed layer at least 1 m); a station
   trend without a scenario year is labelled `model`; terrain tiles must be 256 x 256 and a short
   IHDR is refused; a body that fails to parse is dropped from the cache; absurd quake timestamps
   are skipped; station ids use a full match; the below-sea-level note covers land depressions.
   Still open (low): per-month completeness for annual means (a year with 330+ days can miss most
   of one season), Open-Meteo anomaly compares a gappy period with a full baseline, tool timeouts
   do not cancel a fetch already running in its thread, decoded tiles are not memoized, a few HUD
   strings ("ref", "skipped", "grid") and all backend provenance text stay English in Arabic mode,
   and old trend results stay on screen after another station is picked.
