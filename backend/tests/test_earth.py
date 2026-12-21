"""Earth digital twin (docs/earth-twin.md).

Every provider answer in this file is a FIXTURE built here (synthetic PNG tiles, a hand-written
USGS GeoJSON, an Open-Meteo JSON and a GHCN-Daily CSV in the providers' documented formats).
None of it is live data. The physical models are checked against closed forms and published
values. The live checks at the end run only with ``EARTH_LIVE=1`` and contact the real hosts.
"""

from __future__ import annotations

import asyncio
import base64
import json
import math
import os
import struct
import zlib
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from vector.earth import (
    EARTH_HOSTS,
    LAYERS,
    EarthError,
    EarthService,
    Fetched,
    ebm,
    openmeteo,
    quakes,
    terrain,
    trend,
)
from vector.earth import ghcn as ghcn_mod
from vector.earth.cache import EarthCache
from vector.earth.png import PngError, decode, encode_rgb
from vector.guardian import AuditLog, Guardian
from vector.guardian.models import CAPABILITIES, Risk
from vector.kernel.events import EventBus
from vector.persistence import Database
from vector.tools import ToolRegistry, ToolService, builtin_tools
from vector.tools.base import ToolContext
from vector.tools.earth import earth_fetcher
from vector.tools.models import ToolError
from vector.tools.net import NetPolicy, WebClient

# ---- fixtures (synthetic, labelled) ------------------------------------------------------


def terrarium_rgb(elev: float) -> tuple[int, int, int]:
    v = elev + 32768.0
    r = int(v // 256)
    g = int(v - r * 256)
    b = round((v - r * 256 - g) * 256)
    return r, g, min(b, 255)


def fixture_tile(z: int, x: int, y: int, fn: Any) -> bytes:
    """A 256x256 Terrarium tile whose pixels encode ``fn(lat, lon)`` at each pixel centre."""
    n = terrain.TILE * (1 << z)
    px = bytearray()
    for j in range(terrain.TILE):
        gy = y * terrain.TILE + j + 0.5
        lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * gy / n))))
        for i in range(terrain.TILE):
            lon = (x * terrain.TILE + i + 0.5) / n * 360.0 - 180.0
            px += bytes(terrarium_rgb(fn(lat, lon)))
    return encode_rgb(terrain.TILE, terrain.TILE, bytes(px))


def hemispheres(lat: float, _lon: float) -> float:
    """FIXTURE world: ocean (-4000 m) south of the equator, land (+1000 m) north of it."""
    return -4000.0 if lat < 0 else 1000.0


QUAKE_FIXTURE = json.dumps(
    {
        "type": "FeatureCollection",
        "metadata": {"generated": 1766300000000, "title": "FIXTURE M4.5+ Past Week"},
        "features": [
            {
                "type": "Feature",
                "id": "fx1",
                "properties": {
                    "mag": 5.1,
                    "time": 1766200000000,
                    "place": "FIXTURE 10 km N of Somewhere",
                    "url": "https://earthquake.usgs.gov/earthquakes/eventpage/fx1",
                    "magType": "mww",
                    "status": "reviewed",
                    "tsunami": 0,
                },
                "geometry": {"type": "Point", "coordinates": [142.3, 38.1, 24.5]},
            },
            {
                "type": "Feature",
                "id": "fx0",
                "properties": {"mag": 4.6, "time": 1766100000000, "place": "FIXTURE early"},
                "geometry": {"type": "Point", "coordinates": [-70.0, -33.0, 100.0]},
            },
            {  # no magnitude: skipped and counted, never filled in
                "type": "Feature",
                "id": "bad",
                "properties": {"mag": None, "time": 1766150000000},
                "geometry": {"type": "Point", "coordinates": [0.0, 0.0, 10.0]},
            },
            {  # outside the valid range: skipped
                "type": "Feature",
                "id": "bad2",
                "properties": {"mag": 4.9, "time": 1766150000000},
                "geometry": {"type": "Point", "coordinates": [200.0, 0.0, 10.0]},
            },
        ],
    }
).encode()


def meteo_fixture(start: date, days: int, value: Any, var: str = "temperature_2m_mean") -> bytes:
    times = [date.fromordinal(start.toordinal() + i).isoformat() for i in range(days)]
    vals = [value(i, t) for i, t in enumerate(times)]
    return json.dumps(
        {
            "latitude": 52.5,
            "longitude": 13.4,
            "elevation": 38.0,
            "daily_units": {"time": "iso8601", var: "°C"},
            "daily": {"time": times, var: vals},
        }
    ).encode()


GHCN_FIXTURE = (
    b"ID,DATE,ELEMENT,DATA_VALUE,M_FLAG,Q_FLAG,S_FLAG,OBS_TIME\n"
    b"GM000003319,20230101,TMAX,99,,,E,\n"
    b"GM000003319,20240102,TMAX,-15,,,E,\n"
    b"GM000003319,20240101,TMAX,25,,,E,\n"
    b"GM000003319,20240103,TMAX,999,,X,E,\n"  # quality-flagged: excluded
    b"GM000003319,20240101,TMIN,-50,,,E,\n"
)


class FakeFetcher:
    """Serves FIXTURE bodies by URL and records every request; unknown URLs fail."""

    def __init__(self, routes: dict[str, tuple[bytes, str]] | None = None) -> None:
        self.routes = dict(routes or {})
        self.calls: list[str] = []
        self.fail = False

    def __call__(self, url: str, accept: frozenset[str], max_bytes: int) -> Fetched:
        self.calls.append(url)
        if self.fail:
            raise OSError("network down (fixture)")
        for prefix, (body, ctype) in self.routes.items():
            if url.startswith(prefix):
                assert ctype in accept
                return Fetched(body=body[:max_bytes], content_type=ctype, final_url=url)
        raise OSError(f"no fixture for {url}")


def tile_routes(z: int, fn: Any) -> dict[str, tuple[bytes, str]]:
    return {
        terrain.tile_url(z, x, y): (fixture_tile(z, x, y, fn), "image/png")
        for x, y in terrain.tiles_for_zoom(z)
    }


# ---- PNG and Terrarium ---------------------------------------------------------------------


def _png(width: int, height: int, colour: int, rows: list[bytes]) -> bytes:
    def chunk(t: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + t + body + struct.pack(">I", zlib.crc32(t + body))

    ihdr = struct.pack(">IIBBBBB", width, height, 8, colour, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(b"".join(rows)))
        + chunk(b"IEND", b"")
    )


def test_png_decoder_filters_and_refusals() -> None:
    # 2x2 RGB, raw pixels A B / C D; row 0 filter Sub, row 1 filter Up, then Average and Paeth
    a, b, c, d = (10, 20, 30), (40, 50, 60), (15, 25, 35), (200, 210, 220)
    sub0 = bytes([1, *a, *[(b[i] - a[i]) & 0xFF for i in range(3)]])
    up1 = bytes(
        [2, *[(c[i] - a[i]) & 0xFF for i in range(3)], *[(d[i] - b[i]) & 0xFF for i in range(3)]]
    )
    img = decode(_png(2, 2, 2, [sub0, up1]))
    assert [img.rgb(0, 0), img.rgb(1, 0), img.rgb(0, 1), img.rgb(1, 1)] == [a, b, c, d]
    # Average (type 3) and Paeth (type 4) against a zero previous row reduce to Sub-like rules
    avg = bytes([3, *a, *[(b[i] - (a[i] >> 1)) & 0xFF for i in range(3)]])
    paeth = bytes([4, *a, *[(b[i] - a[i]) & 0xFF for i in range(3)]])
    assert decode(_png(2, 1, 2, [avg])).rgb(1, 0) == b
    assert decode(_png(2, 1, 2, [paeth])).rgb(1, 0) == b
    rgba = decode(_png(1, 1, 6, [bytes([0, 1, 2, 3, 255])]))
    assert rgba.channels == 4 and rgba.rgb(0, 0) == (1, 2, 3)
    with pytest.raises(PngError):
        decode(b"GIF89a")
    with pytest.raises(PngError):  # palette images are refused
        decode(_png(1, 1, 3, [b"\x00\x00"]))
    good = _png(1, 1, 2, [b"\x00\x01\x02\x03"])
    with pytest.raises(PngError):  # damaged CRC
        decode(good[:-5] + bytes([good[-5] ^ 1]) + good[-4:])


def test_terrarium_decoding_and_mercator() -> None:
    assert terrain.terrarium(128, 0, 0) == 0.0
    assert terrain.terrarium(*terrarium_rgb(8848.0)) == pytest.approx(8848.0, abs=0.01)
    assert terrain.terrarium(*terrarium_rgb(-10935.5)) == pytest.approx(-10935.5, abs=0.01)
    assert pytest.approx(85.0511287798, abs=1e-9) == terrain.MAX_LAT
    x, y = terrain.lonlat_to_pixel(0.0, 0.0, 0)
    assert (x, y) == pytest.approx((128.0, 128.0))
    x, _ = terrain.lonlat_to_pixel(0.0, 180.0, 1)
    assert x == pytest.approx(512.0)
    # pixel size at the equator, zoom 0: the WGS84 circumference over 256 px
    assert terrain.pixel_size_m(0.0, 0) == pytest.approx(156_543.03, abs=0.01)
    with pytest.raises(ValueError):
        terrain.point_tile(89.0, 0.0, 3)


# ---- cache ---------------------------------------------------------------------------------


def test_cache_fresh_stale_damage_and_eviction(tmp_path: Path) -> None:
    now = [1000.0]
    cache = EarthCache(tmp_path / "c", max_bytes=25, clock=lambda: now[0])
    cache.put("k1", b"0123456789", {"url": "u1"})
    e = cache.get("k1", ttl_s=60)
    assert e is not None and e.fresh and e.body == b"0123456789"
    now[0] += 61
    e = cache.get("k1", ttl_s=60)
    assert e is not None and not e.fresh
    assert cache.get("other", 60) is None
    # damaged body: treated as absent
    body_p, _ = cache._paths("k1")
    body_p.write_bytes(b"tampered!!")
    assert cache.get("k1", 60) is None
    # eviction: oldest first once the total exceeds max_bytes
    cache.put("a", b"x" * 10, {})
    now[0] += 1
    cache.put("b", b"y" * 10, {})
    now[0] += 1
    cache.put("c", b"z" * 10, {})
    assert cache.get("a", 1e9) is None and cache.get("c", 1e9) is not None
    assert cache.stats()["bytes"] <= 25


# ---- service: terrain ----------------------------------------------------------------------


def test_terrain_grid_from_fixture_tiles(tmp_path: Path) -> None:
    fetch = FakeFetcher(tile_routes(1, hemispheres))
    svc = EarthService(tmp_path / "cache", fetch)
    out = svc.terrain(zoom=1, width=180)
    assert out["width"] == 180 and out["height"] == 90 and len(fetch.calls) == 4
    grid = struct.unpack(f"<{180 * 90}h", base64.b64decode(out["data"]))
    # row 0 is the northernmost row: no data poleward of 85.05° (cell centre 89°)
    assert grid[0] == out["nodata"]
    assert grid[10 * 180] == 1000  # 69° N
    assert grid[60 * 180] == -4000  # 31° S
    s = out["stats"]
    # the FIXTURE world is half ocean by area: exact hemispheres, minus the uncovered caps
    assert s["ocean_fraction"] == pytest.approx(0.5, abs=0.01)
    assert s["mean_ocean_depth_m"] == pytest.approx(4000.0, abs=1.0)
    assert s["area_fraction_with_data"] == pytest.approx(math.sin(math.radians(85.0)), abs=0.01)
    names = {c["name"]: c["passed"] for c in out["checks"]}
    assert names["ocean area fraction"] is False  # the fixture is not the real Earth
    prov = out["provenance"]
    assert prov["kind"] == "reference" and prov["origin"] == "network"
    assert prov["licence_url"].startswith("https://")
    # second call: served from the fresh cache, no new request
    again = svc.terrain(zoom=1, width=180)
    assert len(fetch.calls) == 4 and again["provenance"]["origin"] == "cache"


def test_stale_cache_and_unavailable_are_reported(tmp_path: Path) -> None:
    fetch = FakeFetcher({quakes.BASE_URL: (QUAKE_FIXTURE, "application/geo+json")})
    svc = EarthService(tmp_path / "cache", fetch)
    svc.earthquakes()
    fetch.fail = True
    out = svc.earthquakes(refresh=True)
    assert out["provenance"]["origin"] == "stale_cache"
    assert "refresh failed" in out["provenance"]["warnings"][0]
    with pytest.raises(EarthError) as exc:
        svc.earthquakes(magnitude="all", period="hour")
    assert exc.value.code == "unavailable" and "nothing cached" in exc.value.message
    offline = EarthService(tmp_path / "cache2", None)
    with pytest.raises(EarthError) as exc:
        offline.earthquakes()
    assert "no network client" in exc.value.message


def test_point_elevation_uses_bathymetry_zoom_limit(tmp_path: Path) -> None:
    def world(lat: float, _lon: float) -> float:
        return -3000.0 if lat < 0 else 250.0

    routes: dict[str, tuple[bytes, str]] = {}
    for z, (lat, lon) in ((10, (-10.0, 20.0)), (10, (10.0, 20.0)), (12, (10.0, 20.0))):
        tx, ty, _, _ = terrain.point_tile(lat, lon, z)
        routes[terrain.tile_url(z, tx, ty)] = (fixture_tile(z, tx, ty, world), "image/png")
    svc = EarthService(tmp_path / "cache", FakeFetcher(routes))
    out = svc.elevation([(-10.0, 20.0), (10.0, 20.0), (89.0, 0.0)], zoom=12)
    sea, land, pole = out["points"]
    assert sea["elevation_m"] == pytest.approx(-3000.0, abs=0.5) and sea["zoom"] == 10
    assert "valid only to zoom 10" in sea["note"]
    assert land["elevation_m"] == pytest.approx(250.0, abs=0.5) and land["zoom"] == 12
    assert pole["elevation_m"] is None and "Web Mercator" in pole["note"]


# ---- service: earthquakes, weather archive, stations ----------------------------------------


def test_earthquake_feed_parsing() -> None:
    out = quakes.parse(QUAKE_FIXTURE)
    assert out["count"] == 2 and out["skipped"] == 2 and out["max_magnitude"] == 5.1
    first, last = out["events"]
    assert first["id"] == "fx0" and last["time"] == "2025-12-20T03:06:40Z"
    assert last["depth_km"] == 24.5 and last["url"].startswith("https://earthquake.usgs.gov/")
    assert first["url"] is None
    assert quakes.feed_url("4.5", "week").endswith("/summary/4.5_week.geojson")
    with pytest.raises(quakes.FeedError):
        quakes.parse(b'{"type": "Feature"}')


def test_weather_archive_and_anomaly(tmp_path: Path) -> None:
    period = meteo_fixture(date(2024, 7, 1), 3, lambda i, _t: 20.0 + i)  # 20, 21, 22
    base = meteo_fixture(
        date(1991, 1, 1),
        (date(1992, 12, 31) - date(1991, 1, 1)).days + 1,
        lambda _i, t: 18.0 if t[5:7] == "07" else (None if t.endswith("-15") else 0.0),
    )
    fetch = FakeFetcher()
    fetch.routes[
        openmeteo.archive_url(
            52.5, 13.4, date(2024, 7, 1), date(2024, 7, 3), ["temperature_2m_mean"]
        )
    ] = (period, "application/json")
    fetch.routes[
        openmeteo.archive_url(
            52.5, 13.4, date(1991, 1, 1), date(1992, 12, 31), ["temperature_2m_mean"]
        )
    ] = (base, "application/json")
    svc = EarthService(tmp_path / "cache", fetch)
    out = svc.weather_archive(
        latitude=52.5,
        longitude=13.4,
        start=date(2024, 7, 1),
        end=date(2024, 7, 3),
        variables=["temperature_2m_mean"],
        baseline=(1991, 1992),
    )
    v = "temperature_2m_mean"
    assert out["summary"][v]["mean"] == 21.0 and out["units"][v] == "°C"
    an = out["anomaly"][v]
    assert (
        an["anomaly"] == 3.0 and an["baseline"]["n"] == 6 and an["baseline"]["years"] == "1991–1992"
    )
    assert out["provenance"]["kind"] == "reanalysis" and out["provenance"]["requests"] == 2
    with pytest.raises(openmeteo.ArchiveError):
        openmeteo.parse(b'{"error": true, "reason": "bad"}', [v])
    with pytest.raises(EarthError):
        svc.weather_archive(
            latitude=0, longitude=0, start=date(2024, 1, 2), end=date(2024, 1, 1), variables=[v]
        )


def test_ghcn_station_parsing_and_registry() -> None:
    out = ghcn_mod.parse_year(GHCN_FIXTURE, "GM000003319", 2024, "TMAX")
    assert out["time"] == ["2024-01-01", "2024-01-02"] and out["values"] == [2.5, -1.5]
    assert out["quality_flagged_excluded"] == 1 and out["mean"] == 0.5
    with pytest.raises(ghcn_mod.StationError):
        ghcn_mod.parse_year(b"<html>", "GM000003319", 2024, "TMAX")
    with pytest.raises(ghcn_mod.StationError):
        ghcn_mod.station_url("../etc")
    ids = [s.id for s in ghcn_mod.STATIONS]
    assert len(ids) == len(set(ids)) and all(ghcn_mod.STATION_ID.match(i) for i in ids)


def test_source_registry_labels() -> None:
    for layer in LAYERS.values():
        assert layer.kind in {"observation", "reanalysis", "reference", "model", "scenario"}
        assert layer.citation and layer.resolution and layer.time_coverage
        assert (layer.host is None) == (layer.kind == "model")
    assert LAYERS["weather_archive"].kind == "reanalysis"  # never presented as a measurement
    assert {
        "s3.amazonaws.com",
        "earthquake.usgs.gov",
        "archive-api.open-meteo.com",
        "noaa-ghcn-pds.s3.amazonaws.com",
    } == EARTH_HOSTS


# ---- energy-balance model (closed forms, published values) --------------------------------


def test_energy_balance_against_closed_forms_and_published_values() -> None:
    # effective temperature: textbook value about 255 K for S = 1361 W/m², albedo 0.3
    assert ebm.effective_temperature(1361.0, 0.3) == pytest.approx(254.58, abs=0.01)
    # Myhre et al. (1998): doubling CO2 gives 5.35 ln 2 = 3.708 W/m²
    assert ebm.co2_forcing(2.0) == pytest.approx(3.708, abs=0.001)
    # with emissivity 0 the surface radiates as the planet: T_s = T_e
    assert ebm.surface_temperature(1361, 0.3, 0.0) == pytest.approx(254.58, abs=0.01)
    # ε = 1: T_s = 2^(1/4) T_e (single-layer greenhouse)
    assert ebm.surface_temperature(1361, 0.3, 1.0) == pytest.approx(254.58 * 2**0.25, abs=0.02)
    r = ebm.run(co2_ratio=2.0, years=40)
    assert r["kind"] == "scenario"
    assert r["inputs"]["emissivity_calibrated_to_k"] == 288.0
    assert r["surface_temperature_unforced_k"] == pytest.approx(288.0, abs=1e-6)
    # no-feedback (Planck) warming for 2xCO2 is about 1.1-1.2 K in the literature
    assert 1.0 < r["warming_k"] < 1.3
    assert r["planck_response_linear_k"] == pytest.approx(r["warming_k"], rel=0.02)
    assert [c["passed"] for c in r["checks"]] == [None, True, True]
    short = ebm.run(years=1.0)
    assert short["kind"] == "model" and short["checks"][1]["passed"] is None
    with pytest.raises(ValueError):
        ebm.emissivity_for(1361.0, 0.3, 400.0)


# ---- station trend: hindcast and scenario (E4) ---------------------------------------------


def test_t_quantiles_match_published_tables() -> None:
    # two-sided 95 % critical values from standard t tables
    table = {1: 12.706, 2: 4.303, 3: 3.182, 5: 2.571, 10: 2.228, 22: 2.074, 30: 2.042, 120: 1.980}
    for df, ref in table.items():
        assert trend.t_quantile(0.975, df) == pytest.approx(ref, abs=1e-3)
    assert trend.t_quantile(0.995, 10) == pytest.approx(3.169, abs=1e-3)
    with pytest.raises(ValueError):
        trend.t_quantile(0.4, 10)


def test_ols_against_closed_form_and_numpy() -> None:
    np = pytest.importorskip("numpy")
    xs = [float(x) for x in range(1961, 2001)]
    noise = [((i * 37) % 11 - 5) / 10.0 for i in range(len(xs))]  # deterministic, mean ~0
    ys = [10.0 + 0.03 * (x - 1961) + e for x, e in zip(xs, noise, strict=True)]
    fit = trend.ols(xs, ys)
    slope, intercept = np.polyfit(xs, ys, 1)
    assert fit["slope"] == pytest.approx(slope, rel=1e-9)
    assert fit["intercept_at_mean"] == pytest.approx(intercept + slope * fit["x_mean"], rel=1e-9)
    resid = np.array(ys) - (intercept + slope * np.array(xs))
    assert fit["residual_sd"] == pytest.approx(float(np.sqrt((resid**2).sum() / (len(xs) - 2))))
    # exact line: zero residuals, prediction interval collapses
    exact = trend.ols([1.0, 2.0, 3.0, 4.0], [2.0, 4.0, 6.0, 8.0])
    assert exact["slope"] == 2.0 and exact["residual_sd"] == 0.0
    assert trend.predict(exact, 10.0) == (20.0, 0.0)


def ghcn_series_fixture(years: range, fn: Any) -> bytes:
    """FIXTURE station file: every day of each year carries ``fn(year)`` (tenths of °C)."""
    lines = [b"ID,DATE,ELEMENT,DATA_VALUE,M_FLAG,Q_FLAG,S_FLAG,OBS_TIME"]
    for y in years:
        n = 366 if y % 4 == 0 and (y % 100 != 0 or y % 400 == 0) else 365
        for d in range(n):
            day = date.fromordinal(date(y, 1, 1).toordinal() + d).strftime("%Y%m%d")
            lines.append(f"GM000003319,{day},TMAX,{fn(y)},,,E,".encode())
    lines.append(b"GM000003319,19990101,TMAX,999,,X,E,")  # flagged: excluded
    return b"\n".join(lines) + b"\n"


def test_station_trend_hindcast_and_scenario(tmp_path: Path) -> None:
    # FIXTURE: annual mean rises 0.2 °C per decade with a +/-0.1 °C alternation; 1975 incomplete
    def tenths(y: int) -> int:
        return round(100 + 0.2 * (y - 1960) + (1 if y % 2 else -1))

    body = ghcn_series_fixture(range(1960, 2025), tenths)
    body = b"\n".join(ln for ln in body.split(b"\n") if not ln.startswith(b"GM000003319,1975"))
    fetch = FakeFetcher({ghcn_mod.station_url("GM000003319"): (body, "binary/octet-stream")})
    svc = EarthService(tmp_path / "cache", fetch)
    out = svc.station_trend(
        station_id="GM000003319",
        fit_years=(1961, 2000),
        test_years=(2001, 2024),
        scenario_year=2040,
    )
    assert out["incomplete_years_excluded"] == 0 and out["complete_years"] == 64
    assert out["quality_flagged_excluded"] == 1
    assert out["fit"]["n_years"] == 39  # 1975 missing
    assert out["fit"]["slope_per_decade"] == pytest.approx(0.2, abs=0.01)
    h = out["hindcast"]
    assert (
        h["n_years"] == 24 and abs(h["bias"]) < 0.02 and h["rmse"] == pytest.approx(0.1, abs=0.02)
    )
    assert h["skill_vs_climatology"] > 0.9 and h["inside_95"] == 24
    sc = out["scenario"]
    assert sc["kind"] == "scenario" and "not a climate projection" in sc["assumption"]
    assert sc["value"] == pytest.approx(10.0 + 0.02 * (2040 - 1960), abs=0.05)
    assert sc["interval_95"][0] < sc["value"] < sc["interval_95"][1]
    assert out["provenance"]["kind"] == "scenario" and out["labels"]["input"].startswith(
        "observation"
    )
    with pytest.raises(EarthError):
        svc.station_trend(station_id="GM000003319", fit_years=(1961, 1965), test_years=(2001, 2024))


# ---- tools, Guardian and the restricted web client ---------------------------------------


@dataclass
class EarthEnv:
    svc: ToolService
    fetch: FakeFetcher
    db: Database

    def run(self, tool: str, args: dict[str, Any], actor: str = "user:owner") -> Any:
        return asyncio.run(self.svc.submit(tool, args, actor=actor))


@pytest.fixture
def earth_env(tmp_path: Path) -> Iterator[EarthEnv]:
    ws = tmp_path / "ws"
    ws.mkdir()
    db = Database.open(tmp_path / "tools.db")
    guardian = Guardian(AuditLog(tmp_path / "audit.db"), EventBus(), [ws])
    reg = ToolRegistry(db)
    for t in builtin_tools():
        reg.register(t)
    fetch = FakeFetcher({quakes.BASE_URL: (QUAKE_FIXTURE, "application/geo+json")})
    ctx = ToolContext(earth=EarthService(tmp_path / "cache", fetch))
    yield EarthEnv(ToolService(db, reg, guardian, context=ctx), fetch, db)
    db.close()


def test_earth_tools_risk_classes_and_execution(earth_env: EarthEnv) -> None:
    assert CAPABILITIES["earth.model"].min_risk == Risk.R0
    assert CAPABILITIES["net.fetch"].min_risk == Risk.R2
    defs = {
        t.definition.id: t.definition for t in builtin_tools() if t.definition.category == "earth"
    }
    assert len(defs) == 8
    for tid, d in defs.items():
        net = tid not in ("earth.layers", "earth.energy_balance")
        assert d.risk == (2 if net else 0)
        assert d.required_capabilities == (("net.fetch",) if net else ("earth.model",))
    rec = earth_env.run("earth.earthquakes", {"magnitude": "4.5", "period": "week"})
    assert rec.status == "completed", rec.error
    out = rec.result["output"]
    assert out["kind"] == "observation" and out["data"]["count"] == 2
    assert out["provenance"]["citation"].startswith("USGS")
    rec = earth_env.run("earth.energy_balance", {"co2_ratio": 2.0, "years": 30})
    assert rec.status == "completed" and rec.result["output"]["kind"] == "scenario"
    rec = earth_env.run("earth.layers", {})
    assert rec.status == "completed" and len(rec.result["output"]["data"]["layers"]) == len(LAYERS)
    # an agent (lower autonomy) needs the owner's approval for the R2 network read
    rec = earth_env.run("earth.earthquakes", {}, actor="agent:test")
    assert rec.status == "awaiting_approval"
    # invalid arguments are refused before anything runs
    bad = earth_env.run(
        "earth.weather_archive",
        {"latitude": 95, "longitude": 0, "start_date": "2024-01-01", "end_date": "2024-01-02"},
    )
    assert bad.status == "refused"


def test_earth_fetcher_contacts_only_earth_hosts() -> None:
    web = WebClient(NetPolicy(allowed_hosts=frozenset({"public.test"})))
    fetch = earth_fetcher(web)
    for url in ("https://example.com/x", "http://earthquake.usgs.gov/x", "https://public.test/x"):
        with pytest.raises(ToolError) as exc:
            fetch(url, frozenset({"application/json"}), 1000)
        assert "host" in str(exc.value).lower() or "https" in str(exc.value).lower()
    narrowed = earth_fetcher(
        WebClient(NetPolicy(only_hosts=frozenset({"earthquake.usgs.gov", "x.test"})))
    )
    with pytest.raises(ToolError):
        narrowed(
            "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/0/0/0.png",
            frozenset({"image/png"}),
            1000,
        )


def test_earth_api_routes(client: Any, auth: dict[str, str]) -> None:
    assert client.get("/api/v1/earth/layers").status_code == 401
    layers = client.get("/api/v1/earth/layers", headers=auth).json()
    assert {x["id"] for x in layers["layers"]} == set(LAYERS)
    assert layers["kinds"]["reanalysis"].startswith("a model")
    r = client.post("/api/v1/earth/energy-balance", headers=auth, json={"co2_ratio": 2})
    assert r.status_code == 200
    body = r.json()
    assert body["execution"]["status"] == "completed"
    assert body["output"]["kind"] == "scenario"
    assert body["output"]["provenance"]["layer"] == "energy_balance"


# ---- Core chat integration (E5) ----------------------------------------------------------


def test_core_plans_an_earth_model_through_guardian(ctx: Any) -> None:
    """A SCRIPTED planner reply (no model call) asks for the energy-balance tool; the Core runs it
    through the tool service and Guardian and verifies the plan's checks."""
    from tests.test_toolplan import Router, Sink, plan, step
    from vector.core.orchestrator import ChatCommand
    from vector.core.toolplanner import ToolPlanner

    p = plan(
        [step("s1", "earth.energy_balance", {"co2_ratio": 2.0, "years": 40})],
        [
            {
                "step": "s1",
                "path": "data.warming_k",
                "op": "between",
                "value": 1.0,
                "upper": 1.3,
            },
            {"step": "s1", "path": "data.checks[1].passed", "op": "equals", "value": True},
        ],
        answer_template="Doubling CO2 warms the surface by {s1.data.warming_k} K "
        "(Planck response only).",
    )
    ctx.core.toolplanner = ToolPlanner(Router([p]), ctx.core.engines)
    sink = Sink()
    text = "Use the energy balance model to estimate the warming from doubling CO2 and verify it"
    out = asyncio.run(ctx.core.handle(ChatCommand(request_id="earth-plan-1", content=text), sink))
    (checked,) = sink.of("plan.checked")
    assert checked["verified"] is True, json.dumps(checked["checks"], default=str)[:800]
    assert "Doubling CO2 warms the surface by 1.1" in out.text


# ---- live checks (real hosts; run with EARTH_LIVE=1) ----------------------------------------

LIVE = os.environ.get("EARTH_LIVE") == "1"


def live_service(tmp: Path) -> EarthService:
    import ssl

    from vector.tools.proxy import from_environment

    tls = ssl.create_default_context()
    ca = os.environ.get("EARTH_LIVE_CA")
    if ca:
        tls.load_verify_locations(ca)
    web = WebClient(NetPolicy(), tls=tls, proxy=from_environment(os.environ, remote_dns=True))
    return EarthService(tmp, earth_fetcher(web))


@pytest.mark.skipif(not LIVE, reason="live network check; set EARTH_LIVE=1")
def test_live_terrain_matches_published_hypsometry(tmp_path: Path) -> None:
    out = live_service(tmp_path).terrain(zoom=2, width=360)
    assert all(c["passed"] for c in out["checks"]), out["checks"]


@pytest.mark.skipif(not LIVE, reason="live network check; set EARTH_LIVE=1")
def test_live_station_trend_hindcast(tmp_path: Path) -> None:
    out = live_service(tmp_path).station_trend(
        station_id="GM000003319",
        fit_years=(1961, 2000),
        test_years=(2001, 2024),
        scenario_year=2040,
    )
    assert out["fit"]["n_years"] >= 35 and out["hindcast"]["n_years"] >= 20
    assert 0.0 < out["fit"]["slope_per_decade"] < 1.0
    assert out["hindcast"]["skill_vs_climatology"] > 0


@pytest.mark.skipif(not LIVE, reason="live network check; set EARTH_LIVE=1")
def test_live_station_record(tmp_path: Path) -> None:
    out = live_service(tmp_path).station_daily(station_id="GM000003319", year=2024)
    assert out["days_with_data"] >= 360 and -20 < out["mean"] < 30


# ---- review and audit regressions (2026-12-21) ----------------------------------------------


def test_review_regressions_overflow_labels_and_malformed_inputs(tmp_path: Path) -> None:
    svc = EarthService(tmp_path / "cache", None)
    # a 1 cm mixed layer diverges with the default step: a clean "invalid", not a crash
    with pytest.raises(EarthError) as exc:
        svc.energy_balance(mixed_layer_m=0.01, co2_ratio=2.0, years=5.0)
    assert exc.value.code == "invalid" and "diverged" in exc.value.message

    # a short IHDR is refused as malformed PNG, not a struct error
    sig = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">II", 4, 4)  # 8 bytes instead of 13
    body = sig + struct.pack(">I", len(ihdr)) + b"IHDR" + ihdr
    body += struct.pack(">I", zlib.crc32(b"IHDR" + ihdr))
    with pytest.raises(PngError):
        decode(body)

    # a tile that is not 256 x 256 is refused and forgotten, so it is never served again
    small = encode_rgb(2, 2, bytes(12))
    url = terrain.tile_url(3, 1, 1)
    fetch = FakeFetcher({url: (small, "image/png")})
    tsvc = EarthService(tmp_path / "cache2", fetch)
    for _ in range(2):
        with pytest.raises(EarthError) as exc:
            tsvc.elevation([(40.0, -112.0)], zoom=3)
    assert len(fetch.calls) == 2  # the bad body was dropped from the cache, so fetched again

    # an absurd timestamp is skipped, never an OverflowError
    feed = json.loads(QUAKE_FIXTURE)
    feed["features"][0]["properties"]["time"] = 1e30
    parsed = quakes.parse(json.dumps(feed).encode())
    assert "fx1" not in {e["id"] for e in parsed["events"]}

    # station ids: a trailing newline does not pass the pattern
    with pytest.raises(ghcn_mod.StationError):
        ghcn_mod.station_url("GM000003319\n")


def test_station_trend_without_scenario_is_labelled_model(tmp_path: Path) -> None:
    body = ghcn_series_fixture(range(1960, 2025), lambda y: 100 + (y - 1960) // 5)
    fetch = FakeFetcher({ghcn_mod.station_url("GM000003319"): (body, "binary/octet-stream")})
    out = EarthService(tmp_path / "cache", fetch).station_trend(
        station_id="GM000003319", fit_years=(1961, 2000), test_years=(2001, 2024)
    )
    assert "scenario" not in out or not out["scenario"]
    assert out["provenance"]["kind"] == "model"
