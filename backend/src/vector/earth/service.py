"""The Earth twin service: fetch (through a caller-supplied fetcher), cache, parse, label.

This package never opens a network connection itself. The tools layer supplies a
:data:`Fetcher` built on the SSRF-hardened web client restricted to
:data:`vector.earth.sources.EARTH_HOSTS`; without one, only cached data can be served, and the
result says so. Every result carries a ``provenance`` block: the layer (kind, provider, licence,
citation, resolution), each source URL with its retrieval time, whether it came from the
network, a fresh cache entry or a stale one (after a failed refresh), and warnings.
"""

from __future__ import annotations

import base64
import copy
import math
import struct
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from vector.earth import (
    ebm,
    era5,
    ghcn,
    globaltemp,
    ncedc,
    omori,
    openmeteo,
    quakes,
    scedc,
    seismic,
    terrain,
    trend,
)
from vector.earth.cache import EarthCache
from vector.earth.png import Image, PngError, decode
from vector.earth.sources import (
    CLIMATE_HINDCAST,
    EARTHQUAKES,
    ENERGY_BALANCE,
    ERA5_MONTHLY,
    GLOBAL_TEMPERATURE,
    NORTHERN_QUAKES,
    REGIONAL_QUAKES,
    SEISMIC_B,
    STATION_TREND,
    STATIONS,
    TERRAIN,
    WEATHER_ARCHIVE,
    Layer,
)

NODATA = -32768
JSON_TYPES = frozenset({"application/json", "application/geo+json"})
PNG_TYPES = frozenset({"image/png"})
CSV_TYPES = frozenset({"text/csv", "binary/octet-stream", "application/octet-stream"})
TEXT_CSV_TYPES = frozenset({"text/plain", "text/csv"})
BINARY_TYPES = frozenset({"application/octet-stream", "binary/octet-stream"})


@dataclass(frozen=True)
class Fetched:
    body: bytes
    content_type: str
    final_url: str
    truncated: bool = False


# (url, accepted content types, max bytes) -> Fetched; raises on any failure
Fetcher = Callable[[str, frozenset[str], int], Fetched]


class EarthError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


HINDCAST_FORCING_CAVEAT = (
    "the test years are not fully independent: the IGCC/AR6 aerosol forcing is partly "
    "constrained by the observed warming itself (AR6 WG1 ch. 7 combines process-based and "
    "observational evidence), so the hindcast skill is somewhat optimistic"
)


class Stop:
    """A shared deadline and cancel flag for a long multi-request call.

    The tools layer sets it when the tool is cancelled or times out (the worker thread cannot
    be killed); the service checks it before every request and every decode, so an abandoned
    call stops downloading and decoding instead of running on in the background.
    """

    def __init__(self, deadline_s: float | None = None) -> None:
        self.deadline = None if deadline_s is None else time.monotonic() + deadline_s
        self._flag = threading.Event()

    def set(self) -> None:
        self._flag.set()

    def is_set(self) -> bool:
        return self._flag.is_set()

    def check(self, before: str) -> None:
        if self._flag.is_set():
            raise EarthError("cancelled", f"cancelled before {before}")
        if self.deadline is not None and time.monotonic() > self.deadline:
            raise EarthError("timeout", f"deadline passed before {before}")


def _tile(body: bytes) -> Image:
    """Decode a terrain tile and insist on the 256 x 256 Terrarium size."""
    img = decode(body)
    if img.width != terrain.TILE or img.height != terrain.TILE:
        raise PngError(
            f"tile is {img.width} x {img.height}, expected {terrain.TILE} x {terrain.TILE}"
        )
    return img


class _Trace:
    def __init__(self, layer: Layer) -> None:
        self.layer = layer
        self.retrieved: list[dict[str, Any]] = []
        self.warnings: list[str] = []

    def provenance(self) -> dict[str, Any]:
        origins = {r["from"] for r in self.retrieved}
        overall = (
            "stale_cache"
            if "stale_cache" in origins
            else "network"
            if "network" in origins
            else "cache"
            if origins
            else "computed"
        )
        lay = self.layer
        return {
            "layer": lay.id,
            "title": lay.title,
            "kind": lay.kind,
            "provider": lay.provider,
            "licence": lay.licence,
            "licence_url": lay.licence_url,
            "citation": lay.citation,
            "resolution": lay.resolution,
            "time_coverage": lay.time_coverage,
            "origin": overall,
            "retrieved": self.retrieved[:80],
            "requests": len(self.retrieved),
            "warnings": self.warnings,
        }


class EarthService:
    def __init__(self, cache_dir: Path, fetch: Fetcher | None = None) -> None:
        self.cache = EarthCache(cache_dir)
        self.fetch = fetch
        self.hosts: frozenset[str] | None = None  # set on a per-tool view by scoped()

    def scoped(self, hosts: frozenset[str]) -> EarthService:
        """A view sharing this cache whose network reads are limited to ``hosts``.

        The tools layer passes the hosts of the tool's own Guardian scope. If the fetcher can
        narrow itself (``fetch.only(hosts)``, as the tools layer's does), its web client is
        limited to those hosts, so a redirect cannot leave them either; every URL is also
        checked here before the cache or the network is consulted.
        """
        view = copy.copy(self)
        view.hosts = frozenset(hosts) if self.hosts is None else self.hosts & frozenset(hosts)
        narrow = getattr(self.fetch, "only", None)
        if callable(narrow):
            view.fetch = narrow(view.hosts)
        return view

    @property
    def online(self) -> bool:
        return self.fetch is not None

    # ---- fetch + cache ---------------------------------------------------------------------

    def _get(
        self,
        trace: _Trace,
        key: str,
        url: str,
        accept: frozenset[str],
        max_bytes: int,
        *,
        refresh: bool = False,
    ) -> bytes:
        if self.hosts is not None and urlsplit(url).hostname not in self.hosts:
            raise EarthError(
                "forbidden", f"{urlsplit(url).hostname} is outside this tool's approved hosts"
            )
        ttl = trace.layer.refresh_s
        entry = self.cache.get(key, ttl)
        if entry is not None and entry.fresh and not refresh:
            trace.retrieved.append(
                {"url": url, "from": "cache", "fetched_at": entry.meta.get("fetched_at")}
            )
            return entry.body
        failure: str
        if self.fetch is None:
            failure = "no network client is configured (web tools are off)"
        else:
            try:
                f = self.fetch(url, accept, max_bytes)
                if f.truncated:
                    raise EarthError("too_large", f"the response exceeded {max_bytes} bytes")
                meta = self.cache.put(
                    key,
                    f.body,
                    {"url": url, "final_url": f.final_url, "layer": trace.layer.id},
                )
                got: dict[str, Any] = {
                    "url": url,
                    "from": "network",
                    "fetched_at": meta["fetched_at"],
                }
                if f.final_url and f.final_url != url:
                    got["final_url"] = f.final_url  # a same-host redirect
                trace.retrieved.append(got)
                return f.body
            except Exception as exc:  # any fetch failure: fall back to the cache, or say so
                failure = f"{type(exc).__name__}: {getattr(exc, 'message', None) or exc}"
        if entry is None:
            raise EarthError("unavailable", f"{failure[:300]}; nothing cached for {url}")
        trace.warnings.append(
            f"refresh failed ({failure[:200]}); serving the cached copy from "
            f"{entry.meta.get('fetched_at')}"
        )
        trace.retrieved.append(
            {"url": url, "from": "stale_cache", "fetched_at": entry.meta.get("fetched_at")}
        )
        return entry.body

    # ---- terrain ---------------------------------------------------------------------------

    def terrain(self, *, zoom: int = 2, width: int = 360, refresh: bool = False) -> dict[str, Any]:
        if not 0 <= zoom <= terrain.GLOBE_MAX_ZOOM:
            raise EarthError("invalid", f"zoom must be 0–{terrain.GLOBE_MAX_ZOOM}")
        trace = _Trace(TERRAIN)
        tiles = {}
        for x, y in terrain.tiles_for_zoom(zoom):
            body = self._get(
                trace,
                f"terrain:tile:{zoom}/{x}/{y}",
                terrain.tile_url(zoom, x, y),
                PNG_TYPES,
                2_000_000,
                refresh=refresh,
            )
            key = f"terrain:tile:{zoom}/{x}/{y}"
            try:
                tiles[(x, y)] = _tile(body)
            except PngError as exc:
                self.cache.drop(key)
                raise EarthError("malformed", f"tile {zoom}/{x}/{y}: {exc}") from exc
        grid = terrain.global_grid(terrain.Mosaic(zoom, tiles), width)
        stats = terrain.grid_stats(grid, width)
        packed = struct.pack(
            f"<{len(grid)}h",
            *(NODATA if v is None else max(-32767, min(32767, round(v))) for v in grid),
        )
        return {
            "width": width,
            "height": width // 2,
            "zoom": zoom,
            "layout": "row-major, row 0 northernmost (cell centres from 90° − d/2), "
            "column 0 at 180° W; d = 360° / width",
            "encoding": "int16 little-endian, metres, base64",
            "nodata": NODATA,
            "data": base64.b64encode(packed).decode("ascii"),
            "stats": stats,
            "checks": terrain.checks(stats),
            "provenance": trace.provenance(),
        }

    def elevation(
        self, points: list[tuple[float, float]], *, zoom: int = 12, refresh: bool = False
    ) -> dict[str, Any]:
        if not 0 <= zoom <= terrain.POINT_MAX_ZOOM:
            raise EarthError("invalid", f"zoom must be 0–{terrain.POINT_MAX_ZOOM}")
        trace = _Trace(TERRAIN)
        out: list[dict[str, Any]] = []
        memo: dict[str, Image] = {}  # decoded tiles, shared by the points of this call
        for lat, lon in points:
            try:
                v, z = self._pixel(
                    trace, lat, lon, min(zoom, terrain.BATHY_MAX_ZOOM), refresh, memo
                )
                note = ""
                if zoom > terrain.BATHY_MAX_ZOOM:
                    if v < 0:
                        note = (
                            f"below sea level, read at zoom {z}: the tiles' ocean bathymetry is "
                            f"valid only to zoom {terrain.BATHY_MAX_ZOOM}, so every point below "
                            "sea level is read there; for a land depression (such as the Dead "
                            "Sea) this is coarser than the zoom you asked for"
                        )
                    else:
                        v, z = self._pixel(trace, lat, lon, zoom, refresh, memo)
            except ValueError as exc:
                out.append(
                    {"latitude": lat, "longitude": lon, "elevation_m": None, "note": str(exc)}
                )
                continue
            tx, ty, _, _ = terrain.point_tile(lat, lon, z)
            out.append(
                {
                    "latitude": lat,
                    "longitude": lon,
                    "elevation_m": round(v, 1),
                    "zoom": z,
                    "tile": f"{z}/{tx}/{ty}",
                    "pixel_size_m": round(terrain.pixel_size_m(lat, z), 1),
                    "note": note,
                }
            )
        return {
            "zoom": zoom,
            "points": out,
            "note": "the value of the tile pixel containing each point (no interpolation); a "
            "summit or a pit is smoothed over the pixel size. Land points use the requested "
            f"zoom; points below sea level use zoom {terrain.BATHY_MAX_ZOOM} at most (observed "
            "2026-12-21: deep-ocean pixels such as the Mariana Trench read 0 m from zoom 11)",
            "provenance": trace.provenance(),
        }

    def _pixel(
        self,
        trace: _Trace,
        lat: float,
        lon: float,
        z: int,
        refresh: bool,
        memo: dict[str, Image],
    ) -> tuple[float, int]:
        tx, ty, px, py = terrain.point_tile(lat, lon, z)
        key = f"terrain:tile:{z}/{tx}/{ty}"
        img = memo.get(key)
        if img is None:
            body = self._get(
                trace, key, terrain.tile_url(z, tx, ty), PNG_TYPES, 2_000_000, refresh=refresh
            )
            try:
                img = _tile(body)
            except PngError as exc:
                self.cache.drop(key)
                raise EarthError("malformed", f"tile {z}/{tx}/{ty}: {exc}") from exc
            memo[key] = img
        return terrain.terrarium(*img.rgb(px, py)), z

    # ---- earthquakes -----------------------------------------------------------------------

    def earthquakes(
        self,
        *,
        magnitude: str = "4.5",
        period: str = "week",
        completeness_magnitude: float | None = None,
        bin_width: float = 0.1,
        refresh: bool = False,
    ) -> dict[str, Any]:
        trace = _Trace(EARTHQUAKES)
        url = quakes.feed_url(magnitude, period)
        body = self._get(
            trace, f"usgs:{magnitude}_{period}", url, JSON_TYPES, 8_000_000, refresh=refresh
        )
        try:
            parsed = quakes.parse(body)
        except quakes.FeedError as exc:
            self.cache.drop(f"usgs:{magnitude}_{period}")
            raise EarthError("malformed", str(exc)) from exc
        mags = parsed.pop("_magnitudes")
        gr: dict[str, Any]
        try:
            gr = seismic.gutenberg_richter(mags, mc=completeness_magnitude, dm=bin_width)
            gr["checks"] = [seismic.global_check(gr)] if magnitude != "significant" else []
            gr["kind"] = "model"
            gr["label"] = (
                "model: a maximum-likelihood fit to the observed USGS events of this feed window"
            )
            if len(parsed["magnitude_types"]) > 1:
                gr["warnings"].append(
                    "the feed mixes magnitude types ("
                    + ", ".join(parsed["magnitude_types"])
                    + "); they are not converted to one scale"
                )
            if magnitude == "significant":
                gr["warnings"].append(
                    "the 'significant' feed is selected by impact, not by magnitude: it is not "
                    "a complete catalogue and its b-value is not meaningful"
                )
        except seismic.SeismicError as exc:
            gr = {"error": str(exc), "kind": "model"}
        return {
            "feed": f"{magnitude}_{period}",
            **parsed,
            "gutenberg_richter": gr,
            "provenance": trace.provenance(),
        }

    def gutenberg_richter(
        self,
        *,
        magnitudes: list[float] | None = None,
        synthetic: dict[str, Any] | None = None,
        completeness_magnitude: float | None = None,
        bin_width: float = 0.1,
        mc_rule: str = "maxc",
    ) -> dict[str, Any]:
        """b-value of a given catalogue, or of a synthetic FIXTURE catalogue with a known b."""
        if (magnitudes is None) == (synthetic is None):
            raise EarthError("invalid", "give either magnitudes or a synthetic catalogue")
        try:
            if synthetic is not None:
                mags = seismic.synthetic_catalogue(dm=bin_width, **synthetic)
            else:
                mags = list(magnitudes or [])
            out = seismic.gutenberg_richter(
                mags, mc=completeness_magnitude, dm=bin_width, mc_rule=mc_rule
            )
        except seismic.SeismicError as exc:
            raise EarthError("invalid", str(exc)) from exc
        if synthetic is not None:
            b_true = float(synthetic["b"])
            err = abs(out["b"] - b_true)
            out["input"] = {
                "kind": "FIXTURE",
                "label": "FIXTURE: synthetic catalogue drawn from the Gutenberg–Richter law with "
                "a known b (verification only, not observed data)",
                **synthetic,
            }
            out["checks"] = [
                {
                    "name": "recovers the known b of the synthetic catalogue",
                    "value": out["b"],
                    "reference": b_true,
                    "tolerance": f"within 3 σ (σ = {out['b_sigma']})",
                    "passed": err <= 3 * out["b_sigma"],
                    "source": "synthetic catalogue (FIXTURE)",
                },
                {
                    "name": "exact binned MLE agrees (Tinti & Mulargia 1987)",
                    "value": out["b_tinti_mulargia"],
                    "reference": b_true,
                    "tolerance": f"within 3 σ (σ = {out['b_sigma']})",
                    "passed": out["b_tinti_mulargia"] is not None
                    and abs(out["b_tinti_mulargia"] - b_true) <= 3 * out["b_sigma"],
                    "source": "synthetic catalogue (FIXTURE)",
                },
            ]
        else:
            out["input"] = {"kind": "catalogue", "label": "the magnitudes you supplied"}
            out["checks"] = []
        prov = _Trace(SEISMIC_B).provenance()
        return {**out, "provenance": prov}

    # ---- weather archive -------------------------------------------------------------------

    def weather_archive(
        self,
        *,
        latitude: float,
        longitude: float,
        start: date,
        end: date,
        variables: list[str],
        baseline: tuple[int, int] | None = None,
        refresh: bool = False,
    ) -> dict[str, Any]:
        if end < start:
            raise EarthError("invalid", "end date is before start date")
        if (end - start).days > openmeteo.MAX_DAYS:
            raise EarthError("invalid", "the period is too long (at most 31 years)")
        trace = _Trace(WEATHER_ARCHIVE)
        url = openmeteo.archive_url(latitude, longitude, start, end, variables)
        body = self._get(trace, f"openmeteo:{url}", url, JSON_TYPES, 4_000_000, refresh=refresh)
        try:
            data = openmeteo.parse(body, variables)
        except openmeteo.ArchiveError as exc:
            self.cache.drop(f"openmeteo:{url}")
            raise EarthError("malformed", str(exc)) from exc
        result: dict[str, Any] = {
            **data,
            "summary": {v: openmeteo.summary(data["series"][v]) for v in variables},
        }
        if baseline is not None:
            y0, y1 = baseline
            burl = openmeteo.archive_url(
                latitude, longitude, date(y0, 1, 1), date(y1, 12, 31), variables
            )
            bbody = self._get(trace, f"openmeteo:{burl}", burl, JSON_TYPES, 8_000_000)
            try:
                base = openmeteo.parse(bbody, variables)
            except openmeteo.ArchiveError as exc:
                self.cache.drop(f"openmeteo:{burl}")
                raise EarthError("malformed", str(exc)) from exc
            result["anomaly"] = {
                v: openmeteo.anomaly(
                    data["time"], data["series"][v], base["time"], base["series"][v]
                )
                for v in variables
            }
        result["provenance"] = trace.provenance()
        return result

    # ---- stations --------------------------------------------------------------------------

    def station_daily(
        self, *, station_id: str, year: int, element: str = "TMAX", refresh: bool = False
    ) -> dict[str, Any]:
        trace = _Trace(STATIONS)
        try:
            url = ghcn.station_url(station_id)
        except ghcn.StationError as exc:
            raise EarthError("invalid", str(exc)) from exc
        body = self._get(
            trace, f"ghcn:raw:{station_id}", url, CSV_TYPES, ghcn.MAX_STATION_BYTES, refresh=refresh
        )
        try:
            data = ghcn.parse_year(body, station_id, year, element)
        except ghcn.StationError as exc:
            raise EarthError("malformed", str(exc)) from exc
        meta = ghcn.BY_ID.get(station_id)
        return {
            **data,
            "station_meta": None
            if meta is None
            else {
                "name": meta.name,
                "country": meta.country,
                "latitude": meta.latitude,
                "longitude": meta.longitude,
                "elevation_m": meta.elevation_m,
            },
            "provenance": trace.provenance(),
        }

    def station_trend(
        self,
        *,
        station_id: str,
        element: str = "TMAX",
        fit_years: tuple[int, int],
        test_years: tuple[int, int],
        scenario_year: int | None = None,
        refresh: bool = False,
    ) -> dict[str, Any]:
        trace = _Trace(STATION_TREND)
        try:
            url = ghcn.station_url(station_id)
        except ghcn.StationError as exc:
            raise EarthError("invalid", str(exc)) from exc
        # same cache key as station_daily: one download serves both
        body = self._get(
            trace, f"ghcn:raw:{station_id}", url, CSV_TYPES, ghcn.MAX_STATION_BYTES, refresh=refresh
        )
        try:
            ann = ghcn.annual_means(body, station_id, element)
        except ghcn.StationError as exc:
            raise EarthError("malformed", str(exc)) from exc
        years = ann["years"]
        complete = {y: v["mean"] for y, v in years.items() if v["complete"]}
        try:
            result = trend.hindcast(
                complete, fit_years=fit_years, test_years=test_years, scenario_year=scenario_year
            )
        except ValueError as exc:
            raise EarthError("invalid", str(exc)) from exc
        for row in result["fit_series"] + result["hindcast"]["rows"]:
            row["missing_days"] = years[row["year"]]["missing_days"]
        lo, hi = fit_years[0], test_years[1]
        excluded = []
        for y in range(lo, hi + 1):
            v = years.get(y)
            if v is None:  # no valid value at all in that year
                n = 366 if y % 4 == 0 and (y % 100 != 0 or y % 400 == 0) else 365
                excluded.append({"year": y, "missing_days": n, "failed_months": list(range(1, 13))})
            elif not v["complete"]:
                excluded.append(
                    {
                        "year": y,
                        "missing_days": v["missing_days"],
                        "failed_months": v["failed_months"],
                    }
                )
        meta = ghcn.BY_ID.get(station_id)
        prov = trace.provenance()
        # a hindcast alone is a model tested against observation; only an extrapolated
        # scenario year makes the result a scenario
        prov["kind"] = "scenario" if result.get("scenario") else "model"
        return {
            "station": station_id,
            "station_name": meta.name if meta else None,
            "element": element,
            "unit": "°C",
            "complete_years": len(complete),
            "incomplete_years_excluded": len(years) - len(complete),
            "incomplete_years_in_range": excluded,
            "completeness_rule": ann["completeness_rule"],
            "quality_flagged_excluded": ann["quality_flagged_excluded"],
            "labels": {
                "input": "observation (NOAA GHCN-Daily)",
                "hindcast": "model checked against observed years it never saw",
                "scenario": "scenario (statistical extrapolation, not a climate projection)",
            },
            **result,
            "provenance": prov,
        }

    # ---- models ----------------------------------------------------------------------------

    def energy_balance(self, **kwargs: Any) -> dict[str, Any]:
        try:
            out = ebm.run(**kwargs)
        except ValueError as exc:
            raise EarthError("invalid", str(exc)) from exc
        except (OverflowError, ZeroDivisionError) as exc:
            raise EarthError(
                "invalid",
                "the integration diverged (heat capacity too small for the time step); "
                "use a deeper mixed layer or a shorter step",
            ) from exc
        trace = _Trace(ENERGY_BALANCE)
        prov = trace.provenance()
        prov["kind"] = out["kind"]
        return {**out, "provenance": prov}

    # ---- global temperature and the forced hindcast ------------------------------------------

    def _global_monthly(self, trace: _Trace, refresh: bool) -> bytes:
        return self._get(
            trace,
            "globaltemp:monthly",
            globaltemp.MONTHLY_URL,
            TEXT_CSV_TYPES,
            globaltemp.MAX_BYTES,
            refresh=refresh,
        )

    def _annual(self, body: bytes, dataset: str) -> dict[str, Any]:
        try:
            return globaltemp.annual(globaltemp.parse_monthly(body, dataset))
        except globaltemp.SeriesError as exc:
            self.cache.drop("globaltemp:monthly")
            raise EarthError("malformed", str(exc)) from exc

    def global_temperature(
        self,
        *,
        dataset: str = "hadcrut5",
        baseline: tuple[int, int] = (1850, 1900),
        refresh: bool = False,
    ) -> dict[str, Any]:
        if dataset not in globaltemp.DATASETS:
            raise EarthError("invalid", f"dataset must be one of {sorted(globaltemp.DATASETS)}")
        trace = _Trace(GLOBAL_TEMPERATURE)
        body = self._global_monthly(trace, refresh)
        try:
            monthly = globaltemp.parse_monthly(body, dataset)
        except globaltemp.SeriesError as exc:
            self.cache.drop("globaltemp:monthly")
            raise EarthError("malformed", str(exc)) from exc
        ann = globaltemp.annual(monthly)
        had = self._annual(body, "hadcrut5")["years"]
        gis = self._annual(body, "gistemp")["years"]
        try:
            series, offset = globaltemp.rebaseline(ann["years"], baseline)
            had_pi, _ = globaltemp.rebaseline(had, (1850, 1900))
            gis_51, _ = globaltemp.rebaseline(gis, (1951, 1980))
            had_51, _ = globaltemp.rebaseline(had, (1951, 1980))
        except globaltemp.SeriesError as exc:
            raise EarthError("invalid", str(exc)) from exc
        common = sorted(set(had_51) & set(gis_51))
        diffs = [had_51[y] - gis_51[y] for y in common]
        rms = math.sqrt(sum(d * d for d in diffs) / len(diffs))
        corr = _correlation([had_51[y] for y in common], [gis_51[y] for y in common])
        checks = [
            _value_check(
                "HadCRUT5 2024 anomaly against 1850–1900",
                had_pi.get(2024),
                1.53,
                0.03,
                "Met Office (10 Jan 2025): HadCRUT5 2024 = 1.53 °C (1.45–1.62) above 1850–1900",
            ),
            _value_check(
                "GISTEMP 2024 anomaly against 1951–1980",
                gis_51.get(2024),
                1.28,
                0.03,
                "NASA GISS (10 Jan 2025): 2024 was 1.28 °C above the 1951–1980 mean",
            ),
            {
                "name": f"HadCRUT5 and GISTEMP agree ({common[0]}–{common[-1]}, both against "
                "1951–1980): RMS difference",
                "value": round(rms, 4),
                "reference": "< 0.10 K",
                "passed": rms < 0.10,
                "source": "two independent analyses (Morice et al. 2021; Lenssen et al. 2019); "
                "published uncertainties are a few hundredths of a kelvin in recent decades",
            },
            {
                "name": "HadCRUT5 and GISTEMP annual anomalies: correlation",
                "value": round(corr, 4),
                "reference": "> 0.98",
                "passed": corr > 0.98,
                "source": "same comparison",
            },
        ]
        months = sorted(monthly)
        return {
            "dataset": dataset,
            "dataset_name": globaltemp.DATASETS[dataset]["name"],
            "native_baseline": list(globaltemp.DATASETS[dataset]["native_baseline"]),
            "baseline": list(baseline),
            "baseline_offset_c": round(offset, 4),
            "unit": "°C (anomaly)",
            "annual": {
                "years": list(series),
                "anomaly": [round(v, 4) for v in series.values()],
            },
            "monthly": {
                "time": [f"{y}-{m:02d}" for y, m in months],
                "anomaly": [round(monthly[k] - offset, 4) for k in months],
            },
            "incomplete_years": [
                {"year": y, "months": n} for y, n in sorted(ann["incomplete"].items())
            ],
            "latest_month": f"{months[-1][0]}-{months[-1][1]:02d}",
            "comparison": {"years": [common[0], common[-1]], "rms_k": round(rms, 4)},
            "checks": checks,
            "provenance": trace.provenance(),
        }

    def climate_hindcast(
        self,
        *,
        fit_years: tuple[int, int] = (1850, 1990),
        test_years: tuple[int, int] = (1991, 2024),
        dataset: str = "hadcrut5",
        refresh: bool = False,
    ) -> dict[str, Any]:
        if dataset not in globaltemp.DATASETS:
            raise EarthError("invalid", f"dataset must be one of {sorted(globaltemp.DATASETS)}")
        trace = _Trace(CLIMATE_HINDCAST)
        body = self._global_monthly(trace, refresh)
        obs = self._annual(body, dataset)["years"]
        fbody = self._get(
            trace,
            "globaltemp:forcing",
            globaltemp.FORCING_URL,
            TEXT_CSV_TYPES,
            globaltemp.MAX_BYTES,
            refresh=refresh,
        )
        try:
            forcing = globaltemp.parse_forcing(fbody)
        except globaltemp.SeriesError as exc:
            self.cache.drop("globaltemp:forcing")
            raise EarthError("malformed", str(exc)) from exc
        baseline = (1850, 1900) if dataset == "hadcrut5" else (1880, 1910)
        try:
            out = ebm.hindcast_forced(
                forcing["total"], obs, fit_years=fit_years, test_years=test_years, baseline=baseline
            )
        except ValueError as exc:
            raise EarthError("invalid", str(exc)) from exc
        lam = out["lambda_w_m2_k"]
        _, ends = ebm.two_layer([3.93] * 100, lam=lam, substeps=48)
        closed = [ebm.two_layer_step_response(3.93, t, lam=lam)["T"] for t in (5, 50, 100)]
        numeric = [ends[4], ends[49], ends[99]]
        step_err = max(abs(a - b) for a, b in zip(closed, numeric, strict=True))
        h = out["hindcast"]
        lo, hi = ebm.ECS_AR6_VERY_LIKELY
        checks = [
            {
                "name": "two-layer integration reproduces the closed-form step response "
                "(5, 50, 100 years, F = 3.93 W/m²)",
                "value": round(step_err, 6),
                "reference": "max error < 0.001 K",
                "passed": step_err < 1e-3,
                "source": "Geoffroy et al. (2013) J. Climate 26, 1841, eqs. 9–12",
            },
            _value_check(
                "IGCC anthropogenic ERF in 2024 (read from the table)",
                forcing["anthro"].get(2024),
                2.97,
                0.01,
                "Forster et al. (2025) ESSD 17: anthropogenic ERF 2024 = 2.97 W/m² (1750 baseline)",
            ),
            {
                "name": f"hindcast {h['years'][0]}–{h['years'][1]} beats the fit-period "
                "climatology",
                "value": h["skill_vs_climatology"],
                "reference": "> 0 (RMSE skill score)",
                "passed": (h["skill_vs_climatology"] or 0) > 0,
                "source": "test years never seen by the fit",
                "caveat": HINDCAST_FORCING_CAVEAT,
            },
            {
                "name": f"hindcast {h['years'][0]}–{h['years'][1]} beats the extrapolated "
                "fit-period linear trend",
                "value": h["skill_vs_linear_trend"],
                "reference": "> 0 (RMSE skill score)",
                "passed": (h["skill_vs_linear_trend"] or 0) > 0,
                "source": "test years never seen by the fit",
                "caveat": HINDCAST_FORCING_CAVEAT,
            },
            {
                "name": "implied equilibrium climate sensitivity F2x/λ",
                "value": out["implied_ecs_k"],
                "reference": f"IPCC AR6 very likely range {lo}–{hi} K",
                "passed": None,
                "note": "informational: λ fitted to the historical record is an effective "
                "feedback (pattern effects make it differ from the equilibrium value)",
                "source": "IPCC AR6 WG1 ch. 7 (Forster et al. 2021); F2x = 3.93 W/m²",
            },
        ]
        if out["lambda_at_search_bound"]:
            trace.warnings.append("the fitted λ sits at its search bound")
        prov = trace.provenance()
        return {
            "dataset": dataset,
            "observed_label": "observation ("
            + globaltemp.DATASETS[dataset]["name"]
            + "), annual means of complete years",
            "forcing_label": "IGCC 2024 best-estimate total effective radiative forcing "
            "(W/m², relative to 1750; 2024 values are the assessment's own estimate)",
            **out,
            "checks": checks,
            "caveats": [HINDCAST_FORCING_CAVEAT],
            "assumptions": [
                "global mean, two layers (surface/mixed layer and deep ocean); no geography",
                "C, C_d and γ fixed at the CMIP5 multi-model means of Geoffroy et al. (2013); "
                "only the feedback λ is fitted, on the fit years alone",
                "efficacy of every forcing agent taken as 1 (volcanic and aerosol forcing "
                "counted at face value)",
                "starts from rest in 1750; anomalies of model and observation both against the "
                "same baseline years",
                "internal variability (El Niño, etc.) is not modelled: year-to-year scatter is "
                "expected in the residuals",
            ],
            "provenance": prov,
        }

    # ---- ERA5 monthly anomaly ----------------------------------------------------------------

    def era5_anomaly(
        self,
        *,
        year: int,
        months: list[int] | None = None,
        variable: str = "temperature",
        compare: bool = True,
        refresh: bool = False,
        stop: Stop | None = None,
    ) -> dict[str, Any]:
        months = sorted(set(months or list(range(1, 13))))
        stop = stop or Stop()
        var = era5.VARIABLES.get(variable)
        if var is None:
            raise EarthError("invalid", "variable must be one of " + ", ".join(era5.VARIABLES))
        compare = compare and variable == "temperature"
        if not months or any(not 1 <= m <= 12 for m in months):
            raise EarthError("invalid", "months must be 1–12")
        trace = _Trace(ERA5_MONTHLY)
        try:
            steps = {m: era5.month_steps(year, m) for m in months}
        except era5.Era5Error as exc:
            raise EarthError("invalid", str(exc)) from exc

        def get(key: str, url: str, max_bytes: int) -> bytes:
            stop.check(f"reading {key}")
            return self._get(trace, key, url, BINARY_TYPES, max_bytes, refresh=refresh)

        def decode(key: str, body: bytes, n: int, typecode: str = "f") -> Any:
            stop.check(f"decoding {key}")
            try:
                return era5.floats(body, n, typecode=typecode)
            except era5.Era5Error as exc:
                self.cache.drop(key)
                raise EarthError("malformed", f"{key}: {exc}") from exc

        try:
            era5.check_metadata(
                get("era5:series:meta", era5.SERIES + ".zmetadata", 2_000_000), "series", var
            )
            era5.check_metadata(
                get("era5:clim:meta", era5.CLIMATOLOGY + ".zmetadata", 2_000_000),
                "climatology",
                var,
            )
        except era5.Era5Error as exc:
            self.cache.drop("era5:series:meta")
            self.cache.drop("era5:clim:meta")
            raise EarthError("malformed", str(exc)) from exc
        lat_key = "era5:series:latitude"
        lats = decode(
            lat_key, get(lat_key, era5.chunk_url(era5.SERIES, "latitude", 0), 100_000), 32, "d"
        )
        if any(abs(a - b) > 1e-6 for a, b in zip(lats, era5.latitudes(), strict=True)):
            raise EarthError("malformed", "the latitude coordinate differs from the 5.625° grid")
        clim_key = f"era5:clim:{var.key}"
        clim = decode(
            clim_key,
            get(clim_key, era5.chunk_url(era5.CLIMATOLOGY, var.array, 0, 0, 0, 0), era5.MAX_CHUNK),
            4 * 366 * era5.NLON * era5.NLAT,
        )
        cell = era5.NLON * era5.NLAT
        time_chunks: dict[int, Any] = {}
        data_chunks: dict[int, Any] = {}
        frames = []
        if compare:
            stop.check("reading HadCRUT5")
        hadcrut = self._hadcrut_month_anomalies(trace, refresh) if compare else None
        for m in months:
            i0, i1 = steps[m]
            for tc in {i0 // era5.TIME_COORD_CHUNK, (i1 - 1) // era5.TIME_COORD_CHUNK}:
                if tc not in time_chunks:
                    key = f"era5:series:time:{tc}"
                    n = min(era5.TIME_COORD_CHUNK, era5.SERIES_LEN - tc * era5.TIME_COORD_CHUNK)
                    time_chunks[tc] = decode(
                        key, get(key, era5.chunk_url(era5.SERIES, "time", tc), 400_000), n, "q"
                    )
            for i in (i0, i1 - 1, (i0 + i1) // 2):
                tc = i // era5.TIME_COORD_CHUNK
                try:
                    era5.check_times(time_chunks[tc], tc * era5.TIME_COORD_CHUNK, i, i + 1)
                except era5.Era5Error as exc:
                    raise EarthError("malformed", str(exc)) from exc
            for c in range(i0 // era5.TIME_CHUNK, (i1 - 1) // era5.TIME_CHUNK + 1):
                if c not in data_chunks:
                    key = f"era5:series:{var.key}:{c}"
                    n = min(era5.TIME_CHUNK, era5.SERIES_LEN - c * era5.TIME_CHUNK) * cell
                    data_chunks[c] = decode(
                        key, get(key, era5.chunk_url(era5.SERIES, var.array, c, 0, 0), 4_000_000), n
                    )
            k = var.scale
            mean = [v * k for v in era5.monthly_mean(data_chunks, i0, i1)]
            base = [v * k for v in era5.climatology_mean(clim, era5.days_of_year(year, m))]
            anom = [a - b for a, b in zip(mean, base, strict=True)]
            empty = sum(math.isnan(v) for v in anom)
            if any(math.isinf(v) for v in anom) or empty > var.gaps * cell:
                self.cache.drop(clim_key)
                for c in data_chunks:
                    self.cache.drop(f"era5:series:{var.key}:{c}")
                raise EarthError("malformed", f"the {var.title} field has holes or infinite values")
            try:
                g_mean, g_anom = era5.global_mean(mean), era5.global_mean(anom)
            except era5.Era5Error as exc:
                raise EarthError("malformed", str(exc)) from exc
            known = [v for v in anom if not math.isnan(v)]
            frame: dict[str, Any] = {
                "month": f"{year}-{m:02d}",
                "steps": i1 - i0,
                "global_mean": round(g_mean, 3),
                "global_anomaly": round(g_anom, 3),
                "anomaly": [None if math.isnan(v) else round(v, 2) for v in era5.to_display(anom)],
                "mean": [None if math.isnan(v) else round(v, 2) for v in era5.to_display(mean)],
                "anomaly_range": [round(min(known), 2), round(max(known), 2)],
            }
            if variable == "sea_surface_temperature":
                n34 = era5.nino34(anom)
                frame["nino34_anomaly"] = None if n34 is None else round(n34, 2)
            if hadcrut is not None:
                ref = hadcrut.get((year, m))
                frame["hadcrut5_anomaly"] = None if ref is None else round(ref, 3)
            frames.append(frame)
        checks = [
            {
                "name": f"area-weighted global mean of the {var.title}, every month",
                "value": [f["global_mean"] for f in frames],
                "reference": f"{var.lo:g}–{var.hi:g} {var.unit}",
                "passed": all(var.lo <= f["global_mean"] <= var.hi for f in frames),
                "source": var.source,
            },
        ]
        if hadcrut is not None:
            pairs = [
                (f["global_anomaly"], f["hadcrut5_anomaly"])
                for f in frames
                if f.get("hadcrut5_anomaly") is not None
            ]
            worst = max((abs(a - b) for a, b in pairs), default=None)
            checks.append(
                {
                    "name": "ERA5 global-mean anomaly against HadCRUT5 (same month, both "
                    "against 1990–2019)",
                    "value": None if worst is None else round(worst, 3),
                    "reference": "largest monthly difference < 0.15 K",
                    "passed": None if worst is None else worst < 0.15,
                    "source": "independent observational analysis (Morice et al. 2021); "
                    "Simmons, A.J. et al. (2017) QJRMS 143, 101: reanalyses and HadCRUT agree "
                    "on monthly global means to about 0.1 K",
                }
            )
        return {
            "year": year,
            "months": months,
            "variable": variable,
            "title": var.title,
            "unit": var.unit,
            "anomaly_span": var.span,
            "grid": {
                "width": era5.NLON,
                "height": era5.NLAT,
                "layout": "row-major, row 0 northernmost (cell centres from 87.1875° N), "
                "column 0 centred on 180° (cell centres every 5.625° eastward)",
                "lon0": -180.0,
                "lat0": 90.0 - 180.0 / era5.NLAT / 2,
                "step_deg": 360.0 / era5.NLON,
            },
            "climatology": "WeatherBench 2 ERA5 6-hourly climatology 1990–2019",
            "frames": frames,
            "checks": checks,
            "method": "monthly mean of the 6-hourly fields; anomaly against the mean of the "
            "climatology's fields for the same days of year and hours; global means weighted "
            "by cos(latitude)"
            + (
                "; empty cells: land and coast; Niño 3.4: mean anomaly of 5.6° S–5.6° N, "
                "172–121° W on this grid, against 1990–2019, so it differs a little from the "
                "index NOAA publishes"
                if variable == "sea_surface_temperature"
                else ""
            ),
            "provenance": trace.provenance(),
        }

    def _hadcrut_month_anomalies(
        self, trace: _Trace, refresh: bool
    ) -> dict[tuple[int, int], float] | None:
        """HadCRUT5 monthly anomalies against each calendar month's 1990–2019 mean, or None
        (with a warning) when the series cannot be read."""
        try:
            body = self._global_monthly(trace, refresh)
            monthly = globaltemp.parse_monthly(body, "hadcrut5")
        except (EarthError, globaltemp.SeriesError) as exc:
            trace.warnings.append(f"HadCRUT5 comparison skipped: {getattr(exc, 'message', exc)}")
            return None
        out: dict[tuple[int, int], float] = {}
        for m in range(1, 13):
            base = [monthly.get((y, m)) for y in range(1990, 2020)]
            if any(v is None for v in base):
                continue
            clim = sum(v for v in base if v is not None) / 30.0
            for (y, mm), v in monthly.items():
                if mm == m:
                    out[(y, m)] = v - clim
        return out

    # ---- regional catalogues (SCEDC, NCEDC) --------------------------------------------------

    def regional_catalogue(
        self,
        *,
        year: int,
        region: str = "southern_california",
        box: tuple[float, float, float, float] | None = None,
        completeness_magnitude: float | None = None,
        mc_rule: str = "mbs",
        aftershocks: bool = False,
        radius_km: float = 50.0,
        omori_start_days: float = 0.1,
        omori_min_magnitude: float | None = None,
        max_events: int = 2000,
        refresh: bool = False,
    ) -> dict[str, Any]:
        north = region == "northern_california"
        if not north and region != "southern_california":
            raise EarthError("invalid", "region must be southern_california or northern_california")
        trace = _Trace(NORTHERN_QUAKES if north else REGIONAL_QUAKES)
        source = ncedc if north else scedc
        try:
            url = source.catalogue_url(year)
        except scedc.CatalogueError as exc:
            raise EarthError("invalid", str(exc)) from exc
        key = f"{'ncedc' if north else 'scedc'}:{year}"
        body = self._get(trace, key, url, BINARY_TYPES, source.MAX_BYTES, refresh=refresh)
        try:
            parsed = ncedc.parse(body, year) if north else scedc.parse(body)
        except scedc.CatalogueError as exc:
            self.cache.drop(key)
            raise EarthError("malformed", str(exc)) from exc
        events = parsed["events"]
        if parsed.get("note"):
            trace.warnings.append(parsed["note"])
        if box is not None:
            s, n, w, e = box
            events = [ev for ev in events if s <= ev["latitude"] <= n and w <= ev["longitude"] <= e]
        if len(events) < 2:
            raise EarthError("invalid", "fewer than 2 events in the selected region")
        mags = [ev["magnitude"] for ev in events]
        try:
            gr = seismic.gutenberg_richter(mags, mc=completeness_magnitude, mc_rule=mc_rule)
        except seismic.SeismicError as exc:
            raise EarthError("invalid", str(exc)) from exc
        gr["kind"] = "model"
        if len(parsed["magnitude_types"]) > 1:
            gr["warnings"].append(
                "the catalogue mixes magnitude types ("
                + ", ".join(f"{k}: {v}" for k, v in sorted(parsed["magnitude_types"].items()))
                + "); they are not converted to one scale"
            )
        enough = gr["n_used"] >= seismic.MIN_EVENTS_FOR_GLOBAL_CHECK
        checks = [
            {
                "name": "b-value against the usual value"
                if north
                else "b-value against the published Southern California value",
                "value": gr["b"],
                "reference": "≈ 1.0 (0.8–1.2)",
                "passed": (0.8 <= gr["b"] <= 1.2) if enough else None,
                "source": "Frohlich & Davis (1993) JGR 98(B1), 631–644: b is close to 1 in "
                "most catalogues (a general value, not one for this region)"
                if north
                else "Hutton, Woessner & Hauksson (2010) BSSA 100(2), 423–446: b close to "
                "1.0 for the SCSN catalogue",
                "note": "scored only with at least 100 events at or above Mc; a year dominated "
                "by one aftershock sequence can legitimately differ from the long-term value"
                if enough
                else "not scored: fewer than 100 events at or above Mc",
            }
        ]
        mixed = [w for w in gr["warnings"] if w.startswith("the catalogue mixes magnitude types")]
        if mixed:
            checks[0]["caveat"] = mixed[0]  # shown beside the pass mark, not only in the warnings
        result: dict[str, Any] = {
            "year": year,
            "region": region,
            "box": list(box) if box else None,
            "count": len(events),
            "skipped": parsed["skipped"],
            "magnitude_types": parsed["magnitude_types"],
            "max_magnitude": max(mags),
            "gutenberg_richter": gr,
        }
        if aftershocks:
            result["aftershocks"] = self._aftershocks(
                events,
                year,
                radius_km=radius_km,
                start=omori_start_days,
                min_mag=omori_min_magnitude,
                checks=checks,
            )
        shown = sorted(events, key=lambda ev: -ev["magnitude"])[:max_events]
        shown.sort(key=lambda ev: ev["time_ms"])
        result["events"] = [
            {
                **ev,
                "place": ev.get("place")
                or f"{ev['latitude']:.3f}°, {ev['longitude']:.3f}° "
                + ("(NCEDC)" if north else "(SCEDC local)"),
            }
            for ev in shown
        ]
        result["returned"] = len(shown)
        result["checks"] = checks
        result["provenance"] = trace.provenance()
        return result

    def _aftershocks(
        self,
        events: list[dict[str, Any]],
        year: int,
        *,
        radius_km: float,
        start: float,
        min_mag: float | None,
        checks: list[dict[str, Any]],
    ) -> dict[str, Any]:
        main = max(events, key=lambda ev: (ev["magnitude"], -ev["time_ms"]))
        t0 = main["time_ms"]
        end_ms = datetime(year + 1, 1, 1, tzinfo=UTC).timestamp() * 1000
        end = (end_ms - t0) / 86_400_000
        seq = [
            ev
            for ev in events
            if ev["time_ms"] > t0
            and scedc.distance_km(
                main["latitude"], main["longitude"], ev["latitude"], ev["longitude"]
            )
            <= radius_km
        ]
        out: dict[str, Any] = {
            "mainshock": {k: main[k] for k in ("id", "time", "magnitude", "magnitude_type")}
            | {"latitude": main["latitude"], "longitude": main["longitude"]},
            "radius_km": radius_km,
            "count": len(seq),
            "end_days": round(end, 3),
        }
        if len(seq) < 10 or end <= start:
            out["error"] = "too few aftershocks (or too little time left in the year) to fit"
            return out
        try:
            gr = seismic.gutenberg_richter([ev["magnitude"] for ev in seq], mc_rule="mbs")
        except seismic.SeismicError as exc:
            out["error"] = str(exc)
            return out
        mc = gr["completeness_magnitude"] if min_mag is None else min_mag
        times = [(ev["time_ms"] - t0) / 86_400_000 for ev in seq if ev["magnitude"] >= mc - 1e-9]
        try:
            fit = omori.fit(times, start, end)
        except omori.OmoriError as exc:
            out["error"] = str(exc)
            return out
        fit["kind"] = "model"
        fit["min_magnitude"] = mc
        fit["min_magnitude_rule"] = (
            "the aftershocks' own completeness magnitude (b-value stability)"
            if min_mag is None
            else "given by the caller"
        )
        lo, hi = omori.P_TYPICAL
        checks.append(
            {
                "name": "Omori–Utsu p of the aftershock sequence",
                "value": fit["p"],
                "reference": f"typical {lo}–{hi}",
                "passed": lo <= fit["p"] <= hi,
                "source": "Utsu, Ogata & Matsu'ura (1995) J. Phys. Earth 43, 1–33 (plausibility, "
                "not a published value for this sequence)",
                **({"caveat": "; ".join(fit["warnings"])} if fit["warnings"] else {}),
            }
        )
        out["aftershock_b"] = {
            k: gr[k] for k in ("b", "b_sigma", "completeness_magnitude", "n_used", "mc_method")
        }
        out["omori"] = fit
        out["observed_rate"] = omori.binned_rates(times, start, end)
        out["fitted_rate"] = omori.rate_curve(fit["K"], fit["c_days"], fit["p"], start, end)
        return out

    def status(self) -> dict[str, Any]:
        return {
            "online": self.online,
            "cache": self.cache.stats(),
            "cache_dir": "<data_dir>/earth/cache",
        }


def _value_check(
    name: str, value: float | None, reference: float, tol: float, source: str
) -> dict[str, Any]:
    return {
        "name": name,
        "value": None if value is None else round(value, 4),
        "reference": reference,
        "tolerance": f"± {tol}",
        "passed": None if value is None else abs(value - reference) <= tol,
        "source": source,
    }


def _correlation(a: list[float], b: list[float]) -> float:
    n = len(a)
    ma, mb = sum(a) / n, sum(b) / n
    cov = sum((x - ma) * (y - mb) for x, y in zip(a, b, strict=True))
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((y - mb) ** 2 for y in b)
    return cov / math.sqrt(va * vb) if va > 0 and vb > 0 else 0.0
