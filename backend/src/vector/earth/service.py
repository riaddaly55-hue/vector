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
import struct
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from vector.earth import ebm, ghcn, openmeteo, quakes, seismic, terrain, trend
from vector.earth.cache import EarthCache
from vector.earth.png import Image, PngError, decode
from vector.earth.sources import (
    EARTHQUAKES,
    ENERGY_BALANCE,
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
                trace.retrieved.append(
                    {"url": url, "from": "network", "fetched_at": meta["fetched_at"]}
                )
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
    ) -> dict[str, Any]:
        """b-value of a given catalogue, or of a synthetic FIXTURE catalogue with a known b."""
        if (magnitudes is None) == (synthetic is None):
            raise EarthError("invalid", "give either magnitudes or a synthetic catalogue")
        try:
            if synthetic is not None:
                mags = seismic.synthetic_catalogue(dm=bin_width, **synthetic)
            else:
                mags = list(magnitudes or [])
            out = seismic.gutenberg_richter(mags, mc=completeness_magnitude, dm=bin_width)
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

    def status(self) -> dict[str, Any]:
        return {
            "online": self.online,
            "cache": self.cache.stats(),
            "cache_dir": "<data_dir>/earth/cache",
        }
