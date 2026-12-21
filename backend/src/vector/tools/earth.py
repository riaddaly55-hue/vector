"""Earth twin tools (``vector.earth``; docs/earth-twin.md).

* ``earth.layers`` (R0, ``earth.model``): the source registry — kind, provider, licence,
  citation, time coverage and resolution of every layer, and the cache status. No network.
* ``earth.energy_balance`` (R0, ``earth.model``): the zero-dimensional energy-balance model,
  checked against its closed forms on every run. A run with a forcing is labelled a scenario.
* ``earth.gutenberg_richter`` (R0, ``earth.model``): the Gutenberg–Richter b-value (Aki–Utsu
  maximum likelihood, Shi & Bolt uncertainty, explicit completeness magnitude) of a given
  catalogue, or of a synthetic FIXTURE catalogue with a known b for verification. No network;
  ``earth.earthquakes`` reports the same fit for the USGS feed it reads.
* ``earth.terrain``, ``earth.elevation``, ``earth.earthquakes``, ``earth.weather_archive``,
  ``earth.station_daily``, ``earth.station_trend`` (R2, ``net.fetch`` scoped to the layer's
  host): read-only public open data, cached under ``<data_dir>/earth/cache``. The web client
  they use is the platform's SSRF-hardened client, further restricted to the Earth source hosts only
  (:data:`vector.earth.EARTH_HOSTS`, HTTPS on 443). An unreachable host is reported as such:
  the tool fails, or serves a stale cached copy and says so; nothing is invented.

All provider text (place names, titles) is untrusted output.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import date
from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from vector.earth import EARTH_HOSTS, EarthError, EarthService, Fetched, Fetcher, catalogue, ghcn
from vector.earth.openmeteo import Variable
from vector.earth.quakes import Magnitude, Period
from vector.earth.sources import EARTHQUAKES, STATION_TREND, STATIONS, TERRAIN, WEATHER_ARCHIVE
from vector.tools.base import Args, Out, Tool, ToolContext, define
from vector.tools.models import Limits, ToolError
from vector.tools.net import NetPolicy, WebClient

MODEL_CAP = "earth.model"
EARTH_MAX_BYTES = 24 * 1_048_576
EARTH_TIMEOUT_S = 90.0

Lat = Annotated[float, Field(ge=-90, le=90, allow_inf_nan=False)]
Lon = Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)]


def earth_fetcher(web: WebClient) -> Fetcher:
    """A fetcher on a copy of ``web`` that may contact only the Earth source hosts."""
    p = web.policy
    only = EARTH_HOSTS if p.only_hosts is None else (p.only_hosts & EARTH_HOSTS)
    policy: NetPolicy = replace(
        p,
        only_hosts=frozenset(only),
        allowed_hosts=frozenset(),
        max_bytes=EARTH_MAX_BYTES,
        timeout_s=max(p.timeout_s, EARTH_TIMEOUT_S),
    )
    client = WebClient(policy, resolver=web.resolver, tls=web.tls, proxy=web.proxy)

    def fetch(url: str, accept: frozenset[str], max_bytes: int) -> Fetched:
        f = client.fetch(url, accept=accept, max_bytes=max_bytes)
        return Fetched(
            body=f.body, content_type=f.content_type, final_url=f.final_url, truncated=f.truncated
        )

    return fetch


# ---- argument and output models ---------------------------------------------------------


class LayersArgs(Args):
    pass


class EarthOut(Out):
    tool: str
    kind: str
    data: dict[str, Any]
    provenance: dict[str, Any] = Field(default_factory=dict)
    text: str = ""


class TerrainArgs(Args):
    zoom: int = Field(default=2, ge=0, le=3)
    width: Literal[180, 256, 360, 512, 720] = 360
    refresh: bool = False


class Point(Args):
    latitude: Lat
    longitude: Lon
    name: str = Field(default="", max_length=80)


class ElevationArgs(Args):
    points: list[Point] = Field(min_length=1, max_length=20)
    zoom: int = Field(default=12, ge=0, le=12)
    refresh: bool = False


BinWidth = Annotated[float, Field(ge=0.01, le=0.5, allow_inf_nan=False)]
Mc = Annotated[float | None, Field(ge=-2, le=10, allow_inf_nan=False)]


class QuakeArgs(Args):
    magnitude: Magnitude = "4.5"
    period: Period = "week"
    completeness_magnitude: Mc = None
    bin_width: BinWidth = 0.1
    refresh: bool = False


class Synthetic(Args):
    b: float = Field(default=1.0, ge=0.2, le=3.0, allow_inf_nan=False)
    n: int = Field(default=2000, ge=2, le=100_000)
    mc: float = Field(default=3.0, ge=-2, le=10, allow_inf_nan=False)
    seed: int = Field(default=0, ge=0, le=2**31)


class GutenbergArgs(Args):
    magnitudes: list[Annotated[float, Field(ge=-3, le=10.5, allow_inf_nan=False)]] | None = Field(
        default=None, min_length=2, max_length=100_000
    )
    synthetic: Synthetic | None = None
    completeness_magnitude: Mc = None
    bin_width: BinWidth = 0.1

    @model_validator(mode="after")
    def _check(self) -> GutenbergArgs:
        if (self.magnitudes is None) == (self.synthetic is None):
            raise ValueError("give either magnitudes or synthetic (a FIXTURE catalogue)")
        return self


class WeatherArgs(Args):
    latitude: Lat
    longitude: Lon
    start_date: date
    end_date: date
    variables: list[Variable] = Field(
        default_factory=lambda: list[Variable](["temperature_2m_mean"]), min_length=1, max_length=5
    )
    baseline_start_year: int | None = Field(default=None, ge=1940, le=2100)
    baseline_end_year: int | None = Field(default=None, ge=1940, le=2100)
    refresh: bool = False

    @model_validator(mode="after")
    def _check(self) -> WeatherArgs:
        if self.end_date < self.start_date:
            raise ValueError("end_date is before start_date")
        if (self.end_date - self.start_date).days > 3660:
            raise ValueError("at most 10 years per request (a baseline is requested separately)")
        if (self.baseline_start_year is None) != (self.baseline_end_year is None):
            raise ValueError("give both baseline years or neither")
        if self.baseline_start_year is not None and self.baseline_end_year is not None:
            if self.baseline_end_year < self.baseline_start_year:
                raise ValueError("baseline_end_year is before baseline_start_year")
            if self.baseline_end_year - self.baseline_start_year > 30:
                raise ValueError("a baseline spans at most 31 years")
        return self


class StationArgs(Args):
    station_id: str = Field(pattern=r"^[A-Z0-9]{2}[A-Z0-9-]{9}$")
    year: int = Field(ge=1763, le=2100)
    element: Literal["TMAX", "TMIN"] = "TMAX"
    refresh: bool = False


class TrendArgs(Args):
    station_id: str = Field(pattern=r"^[A-Z0-9]{2}[A-Z0-9-]{9}$")
    element: Literal["TMAX", "TMIN"] = "TMAX"
    fit_start_year: int = Field(default=1961, ge=1763, le=2100)
    fit_end_year: int = Field(default=2000, ge=1763, le=2100)
    test_start_year: int = Field(default=2001, ge=1763, le=2100)
    test_end_year: int = Field(default=2024, ge=1763, le=2100)
    scenario_year: int | None = Field(default=None, ge=1763, le=2200)
    refresh: bool = False

    @model_validator(mode="after")
    def _check(self) -> TrendArgs:
        if not self.fit_start_year < self.fit_end_year < self.test_start_year <= self.test_end_year:
            raise ValueError(
                "need fit_start_year < fit_end_year < test_start_year <= test_end_year"
            )
        if self.scenario_year is not None and self.scenario_year <= self.test_end_year:
            raise ValueError("scenario_year must come after test_end_year")
        return self


class EnergyArgs(Args):
    solar_w_m2: float = Field(default=1361.0, gt=0, le=1e5, allow_inf_nan=False)
    albedo: float = Field(default=0.30, ge=0, lt=1, allow_inf_nan=False)
    emissivity: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)
    surface_target_k: float | None = Field(default=288.0, gt=0, le=1000, allow_inf_nan=False)
    forcing_w_m2: float = Field(default=0.0, ge=-100, le=100, allow_inf_nan=False)
    co2_ratio: float | None = Field(default=None, gt=0, le=64, allow_inf_nan=False)
    initial_k: float | None = Field(default=None, gt=0, le=1000, allow_inf_nan=False)
    mixed_layer_m: float = Field(default=70.0, ge=1, le=5000, allow_inf_nan=False)
    years: float = Field(default=50.0, gt=0, le=500, allow_inf_nan=False)
    dt_days: float = Field(default=1.0, ge=0.05, le=30, allow_inf_nan=False)


# ---- helpers ------------------------------------------------------------------------------


def _svc(ctx: ToolContext) -> EarthService:
    if ctx.earth is None:
        raise ToolError("unavailable", "the Earth twin is not configured", status=503)
    svc: EarthService = ctx.earth
    return svc


async def _call(fn: Any, **kwargs: Any) -> dict[str, Any]:
    try:
        out: dict[str, Any] = await asyncio.to_thread(fn, **kwargs)
    except EarthError as exc:
        status = 503 if exc.code == "unavailable" else 422 if exc.code == "invalid" else 502
        raise ToolError(f"earth_{exc.code}", exc.message, status=status) from exc
    return out


def _wrap(tool: str, data: dict[str, Any], text: str) -> EarthOut:
    prov = data.pop("provenance", {})
    kind = str(prov.get("kind", ""))
    inp = data.get("input")
    if isinstance(inp, dict) and inp.get("kind") == "FIXTURE":
        # a model run on synthetic input: the top-level label must not lose the FIXTURE mark
        kind = f"{kind} on FIXTURE input" if kind else "FIXTURE"
    return EarthOut(tool=tool, kind=kind, data=data, provenance=prov, text=text)


def _net_scope(host: str | None) -> Any:
    def scope(_a: Any, _ctx: ToolContext) -> list[tuple[str, str | None]]:
        return [("net.fetch", host)]

    return scope


def _model_scope(_a: Any, _ctx: ToolContext) -> list[tuple[str, str | None]]:
    return [(MODEL_CAP, None)]


def _net_health(ctx: ToolContext) -> tuple[str, list[str]]:
    if ctx.earth is None:
        return "unavailable", ["the Earth twin is not configured"]
    if not ctx.earth.online:
        return "degraded", ["web tools are off: only cached Earth data can be served"]
    return "available", []


def _model_health(ctx: ToolContext) -> tuple[str, list[str]]:
    return ("available", []) if ctx.earth is not None else ("unavailable", ["not configured"])


def _sources(_a: Any, out: Any) -> tuple[str, str, str | None, list[str]]:
    prov = out.provenance or {}
    retrieved = prov.get("retrieved") or []
    ref = retrieved[0]["url"] if retrieved else f"earth:{out.tool}"
    kind = "web" if retrieved else "tool"
    texts = [out.text]
    if out.tool == "earth.earthquakes":
        texts += [str(e.get("place", "")) for e in out.data.get("events", [])[:200]]
    return kind, ref, None, texts


# ---- handlers -----------------------------------------------------------------------------


async def _layers(_a: LayersArgs, ctx: ToolContext) -> EarthOut:
    svc = _svc(ctx)
    items = catalogue()
    return EarthOut(
        tool="earth.layers",
        kind="registry",
        data={"layers": items, "status": svc.status(), "stations": ghcn.stations()},
        text=f"{len(items)} Earth layers registered; network "
        + ("available" if svc.online else "off (cache only)"),
    )


async def _terrain(a: TerrainArgs, ctx: ToolContext) -> EarthOut:
    d = await _call(_svc(ctx).terrain, zoom=a.zoom, width=a.width, refresh=a.refresh)
    passed = sum(1 for c in d["checks"] if c["passed"])
    s = d["stats"]
    return _wrap(
        "earth.terrain",
        d,
        f"terrain grid {d['width']}x{d['height']} from zoom {d['zoom']} tiles; ocean fraction "
        f"{s['ocean_fraction']}, mean ocean depth {s['mean_ocean_depth_m']} m; "
        f"{passed}/{len(d['checks'])} reference checks passed",
    )


async def _elevation(a: ElevationArgs, ctx: ToolContext) -> EarthOut:
    d = await _call(
        _svc(ctx).elevation,
        points=[(p.latitude, p.longitude) for p in a.points],
        zoom=a.zoom,
        refresh=a.refresh,
    )
    for p, row in zip(a.points, d["points"], strict=True):
        if p.name:
            row["name"] = p.name
    text = "; ".join(
        f"{r.get('name') or (r['latitude'], r['longitude'])}: {r['elevation_m']} m"
        for r in d["points"]
    )
    return _wrap("earth.elevation", d, text)


async def _quakes(a: QuakeArgs, ctx: ToolContext) -> EarthOut:
    d = await _call(
        _svc(ctx).earthquakes,
        magnitude=a.magnitude,
        period=a.period,
        completeness_magnitude=a.completeness_magnitude,
        bin_width=a.bin_width,
        refresh=a.refresh,
    )
    text = f"{d['count']} earthquakes in the USGS feed {d['feed']}; largest M{d['max_magnitude']}"
    gr = d.get("gutenberg_richter") or {}
    if "b" in gr:
        text += "; " + _gr_text(gr)
    return _wrap("earth.earthquakes", d, text)


def _gr_text(gr: dict[str, Any]) -> str:
    return (
        f"Gutenberg-Richter b = {gr['b']} ± {gr['b_sigma']} (Shi & Bolt 1σ) from "
        f"{gr['n_used']} events at or above Mc {gr['completeness_magnitude']} "
        f"({gr['mc_method']}); a = {gr['a']}"
    )


async def _gutenberg(a: GutenbergArgs, ctx: ToolContext) -> EarthOut:
    d = await _call(
        _svc(ctx).gutenberg_richter,
        magnitudes=list(a.magnitudes) if a.magnitudes is not None else None,
        synthetic=a.synthetic.model_dump() if a.synthetic is not None else None,
        completeness_magnitude=a.completeness_magnitude,
        bin_width=a.bin_width,
    )
    prefix = "FIXTURE synthetic catalogue (known b): " if a.synthetic is not None else ""
    return _wrap("earth.gutenberg_richter", d, prefix + _gr_text(d))


async def _weather(a: WeatherArgs, ctx: ToolContext) -> EarthOut:
    baseline = (
        (a.baseline_start_year, a.baseline_end_year)
        if a.baseline_start_year is not None and a.baseline_end_year is not None
        else None
    )
    d = await _call(
        _svc(ctx).weather_archive,
        latitude=a.latitude,
        longitude=a.longitude,
        start=a.start_date,
        end=a.end_date,
        variables=list(a.variables),
        baseline=baseline,
        refresh=a.refresh,
    )
    parts = [f"{v}: mean {d['summary'][v]['mean']} {d['units'][v]}" for v in a.variables]
    if "anomaly" in d:
        parts += [f"{v} anomaly {d['anomaly'][v]['anomaly']}" for v in a.variables]
    return _wrap("earth.weather_archive", d, "ERA5 reanalysis (Open-Meteo): " + "; ".join(parts))


async def _station(a: StationArgs, ctx: ToolContext) -> EarthOut:
    d = await _call(
        _svc(ctx).station_daily,
        station_id=a.station_id,
        year=a.year,
        element=a.element,
        refresh=a.refresh,
    )
    return _wrap(
        "earth.station_daily",
        d,
        f"GHCN-Daily {a.station_id} {a.year} {a.element}: {d['days_with_data']} days, mean "
        f"{d['mean']} °C, max {d['max']} °C"
        if d["days_with_data"]
        else f"GHCN-Daily {a.station_id} {a.year} {a.element}: no valid days in this year",
    )


async def _trend(a: TrendArgs, ctx: ToolContext) -> EarthOut:
    d = await _call(
        _svc(ctx).station_trend,
        station_id=a.station_id,
        element=a.element,
        fit_years=(a.fit_start_year, a.fit_end_year),
        test_years=(a.test_start_year, a.test_end_year),
        scenario_year=a.scenario_year,
        refresh=a.refresh,
    )
    f, h = d["fit"], d["hindcast"]
    text = (
        f"GHCN-Daily {a.station_id} annual mean {a.element}: trend "
        f"{f['slope_per_decade']} °C/decade "
        f"over {f['years'][0]}-{f['years'][1]}; hindcast {h['years'][0]}-{h['years'][1]}: RMSE "
        f"{h['rmse']} °C (climatology {h['rmse_climatology']} °C), {h['inside_95']}/{h['n_years']} "
        "years inside the 95 % interval"
    )
    if "scenario" in d:
        sc = d["scenario"]
        text += (
            f"; scenario {sc['year']}: {sc['value']} °C (95 % {sc['interval_95'][0]} to "
            f"{sc['interval_95'][1]}), a statistical extrapolation, not a climate projection"
        )
    return _wrap("earth.station_trend", d, text)


async def _energy(a: EnergyArgs, ctx: ToolContext) -> EarthOut:
    d = await _call(
        _svc(ctx).energy_balance,
        solar=a.solar_w_m2,
        albedo=a.albedo,
        emissivity=a.emissivity,
        surface_target_k=a.surface_target_k,
        forcing_w_m2=a.forcing_w_m2,
        co2_ratio=a.co2_ratio,
        initial_k=a.initial_k,
        mixed_layer_m=a.mixed_layer_m,
        years=a.years,
        dt_days=a.dt_days,
    )
    ok = all(c["passed"] is not False for c in d["checks"])
    return _wrap(
        "earth.energy_balance",
        d,
        f"effective temperature {d['effective_temperature_k']} K; surface equilibrium "
        f"{d['surface_temperature_equilibrium_k']} K (warming {d['warming_k']} K, Planck "
        f"response only); checks {'passed' if ok else 'FAILED'}",
    )


# ---- definitions --------------------------------------------------------------------------


# 0.2.0: earth.earthquakes gained the Gutenberg-Richter fit (description and output)
_NET_VERSIONS = {"earth.earthquakes": "0.2.0"}


def _net_tool(
    tool_id: str, name: str, desc: str, model: type[Args], handler: Any, host: str | None
) -> Tool:
    return Tool(
        define(
            id=tool_id,
            name=name,
            category="earth",
            description=desc,
            input_model=model,
            output_model=EarthOut,
            capabilities=("net.fetch",),
            risk=2,
            side_effect="network_read",
            status="partial",
            note="public open data, read-only; cached under <data_dir>/earth/cache",
            documentation="Only the Earth source hosts are contacted (HTTPS, SSRF-hardened "
            "client). Each result carries its layer's kind, licence, citation and retrieval "
            "times; a failed refresh serves a stale copy and says so. See docs/earth-twin.md.",
            timeout_s=180,
            limits=Limits(max_output_bytes=1_000_000),
            # a changed definition needs a new version (stored definitions are keyed by it)
            version=_NET_VERSIONS.get(tool_id, "0.1.0"),
        ),
        model,
        EarthOut,
        handler,
        _net_scope(host),
        _sources,
        _net_health,
    )


def earth_tools() -> list[Tool]:
    return [
        Tool(
            define(
                id="earth.layers",
                name="Earth layers",
                category="earth",
                description="List the Earth twin's data layers with kind (observation, "
                "reanalysis, reference, model, scenario), provider, licence, citation, time "
                "coverage and resolution, plus the curated GHCN stations and cache status.",
                input_model=LayersArgs,
                output_model=EarthOut,
                capabilities=(MODEL_CAP,),
                risk=0,
                side_effect="none",
                status="implemented",
                documentation="Reads the static source registry; no network.",
            ),
            LayersArgs,
            EarthOut,
            _layers,
            _model_scope,
            _sources,
            _model_health,
        ),
        Tool(
            define(
                id="earth.energy_balance",
                name="Energy-balance climate model",
                category="earth",
                description="Zero-dimensional global energy-balance model: effective and "
                "surface temperature for a solar constant, albedo and greenhouse emissivity; "
                "optional forcing (W/m²) or CO2 ratio as a labelled scenario; time series with "
                "a mixed-layer ocean. Every run is checked against the closed forms.",
                input_model=EnergyArgs,
                output_model=EarthOut,
                capabilities=(MODEL_CAP,),
                risk=0,
                side_effect="none",
                status="implemented",
                documentation="Pure computation (RK4); Planck response only, no feedbacks.",
            ),
            EnergyArgs,
            EarthOut,
            _energy,
            _model_scope,
            _sources,
            _model_health,
        ),
        Tool(
            define(
                id="earth.gutenberg_richter",
                name="Gutenberg-Richter b-value",
                category="earth",
                description="Gutenberg-Richter frequency-magnitude fit of an earthquake "
                "catalogue: b-value by Aki (1965) maximum likelihood with Utsu's binning "
                "correction, Shi & Bolt (1982) uncertainty, a-value, and an explicit "
                "completeness magnitude (given, or maximum curvature + 0.2). Give magnitudes, "
                "or a synthetic FIXTURE catalogue with a known b to verify the estimator. "
                "earth.earthquakes reports the same fit for the live USGS feed.",
                input_model=GutenbergArgs,
                output_model=EarthOut,
                capabilities=(MODEL_CAP,),
                risk=0,
                side_effect="none",
                status="implemented",
                documentation="Pure computation (vector.earth.seismic); no network.",
            ),
            GutenbergArgs,
            EarthOut,
            _gutenberg,
            _model_scope,
            _sources,
            _model_health,
        ),
        _net_tool(
            "earth.terrain",
            "Earth terrain grid",
            "Global terrain and bathymetry grid (metres) from the AWS Terrain Tiles, resampled "
            "to latitude/longitude, with ocean fraction and mean depth checked against "
            "published hypsometry.",
            TerrainArgs,
            _terrain,
            TERRAIN.host,
        ),
        _net_tool(
            "earth.elevation",
            "Point elevation",
            "Elevation (metres) at up to 20 latitude/longitude points from the AWS Terrain "
            "Tiles (zoom up to 12, pixel size reported).",
            ElevationArgs,
            _elevation,
            TERRAIN.host,
        ),
        _net_tool(
            "earth.earthquakes",
            "Recent earthquakes (USGS)",
            "Earthquakes from the USGS real-time GeoJSON feeds (magnitude class and period): "
            "time, magnitude, place, position and depth, as reported; plus the "
            "Gutenberg-Richter b-value of the feed window (labelled model) with its "
            "completeness magnitude and a check against the published global b of about 1.",
            QuakeArgs,
            _quakes,
            EARTHQUAKES.host,
        ),
        _net_tool(
            "earth.weather_archive",
            "Historical weather (ERA5 via Open-Meteo)",
            "Daily historical weather for a latitude/longitude and date range from the "
            "Open-Meteo archive (ERA5 reanalysis), with an optional anomaly against baseline "
            "years (e.g. 1991-2020).",
            WeatherArgs,
            _weather,
            WEATHER_ARCHIVE.host,
        ),
        _net_tool(
            "earth.station_daily",
            "Station daily temperatures (NOAA GHCN-Daily)",
            "Daily maximum or minimum temperature of one GHCN-Daily weather station for one "
            "year, from NOAA's open data on AWS; quality-flagged values excluded.",
            StationArgs,
            _station,
            STATIONS.host,
        ),
        _net_tool(
            "earth.station_trend",
            "Station trend hindcast and scenario (NOAA GHCN-Daily)",
            "Linear trend of a GHCN-Daily station's annual mean TMAX or TMIN fitted on chosen "
            "years, tested (hindcast) on later years it never saw (bias, RMSE, skill against "
            "climatology, 95 % interval coverage), and optionally extrapolated to a scenario "
            "year with a 95 % prediction interval (labelled a statistical scenario).",
            TrendArgs,
            _trend,
            STATION_TREND.host,
        ),
    ]
