"""Terrain from the AWS Terrain Tiles (Terrarium PNG encoding), resampled for the globe.

Terrarium encoding: ``elevation_m = R * 256 + G + B / 256 - 32768``. Tiles are Web Mercator
(EPSG:3857), 256 x 256 pixels; tile ``(z, x, y)`` covers longitudes ``[x, x + 1] * 360 / 2^z
- 180`` and the Mercator band of row ``y``. Mercator cannot reach the poles: cells poleward of
±85.0511° have no data and are reported as ``None`` (never filled in).

:func:`global_grid` samples the tile mosaic at the centre of each cell of an equirectangular
(plate carrée) grid with bilinear interpolation. :func:`grid_stats` computes area-weighted
statistics (cell weight ``cos(latitude)``) and :func:`checks` compares them with published
hypsometry, which is the independent check of the decoding, the projection and the sampling.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from vector.earth.png import Image

TILE = 256
MAX_LAT = math.degrees(math.atan(math.sinh(math.pi)))  # 85.0511287798...
BASE_URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium"
GLOBE_MAX_ZOOM = 3
POINT_MAX_ZOOM = 12
BATHY_MAX_ZOOM = 10  # deep-ocean pixels read 0 m from zoom 11 (observed: Mariana Trench)

# Published reference values (independent of this dataset) used by ``checks``.
REFERENCES: dict[str, dict[str, Any]] = {
    "ocean_fraction": {
        "value": 0.708,
        "tolerance_abs": 0.03,
        "source": "Ocean area 361.1 million km² of 510.1 million km² (70.8 %); Eakins & "
        "Sharman (2010), NOAA NGDC, Volumes of the World's Oceans from ETOPO1",
    },
    "mean_ocean_depth_m": {
        "value": 3682.0,
        "tolerance_rel": 0.10,
        "source": "Mean ocean depth 3682 m; Charette & Smith (2010), Oceanography 23(2), "
        "doi:10.5670/oceanog.2010.51",
    },
    "max_elevation_m": {
        "value": 8849.0,
        "source": "Mount Everest 8848.86 m (China–Nepal survey, 2020); a resampled grid must "
        "stay below it",
    },
    "min_elevation_m": {
        "value": -10935.0,
        "source": "Challenger Deep about -10 935 m (Greenhofer et al., 2019 survey); a "
        "resampled grid must stay above it",
    },
}


def tile_url(z: int, x: int, y: int) -> str:
    return f"{BASE_URL}/{z}/{x}/{y}.png"


def terrarium(r: int, g: int, b: int) -> float:
    return r * 256.0 + g + b / 256.0 - 32768.0


def lonlat_to_pixel(lat: float, lon: float, z: int) -> tuple[float, float]:
    """Global Mercator pixel coordinates (continuous) at zoom ``z``."""
    n = TILE * (1 << z)
    x = (lon + 180.0) / 360.0 * n
    phi = math.radians(lat)
    y = (1.0 - math.log(math.tan(phi) + 1.0 / math.cos(phi)) / math.pi) / 2.0 * n
    return x, y


def tiles_for_zoom(z: int) -> list[tuple[int, int]]:
    k = 1 << z
    return [(x, y) for y in range(k) for x in range(k)]


class Mosaic:
    """Decoded tiles of one zoom level, sampled in global pixel coordinates."""

    def __init__(self, z: int, tiles: Mapping[tuple[int, int], Image]) -> None:
        self.z = z
        self.tiles = tiles
        self.n = TILE * (1 << z)

    def pixel(self, px: int, py: int) -> float | None:
        px %= self.n  # longitude wraps
        if not 0 <= py < self.n:
            return None
        img = self.tiles.get((px // TILE, py // TILE))
        if img is None:
            return None
        return terrarium(*img.rgb(px % TILE, py % TILE))

    def sample(self, lat: float, lon: float) -> float | None:
        if abs(lat) >= MAX_LAT:
            return None
        x, y = lonlat_to_pixel(lat, lon, self.z)
        # pixel centres sit at +0.5; clamp rows to the mosaic, wrap columns
        fx, fy = x - 0.5, min(max(y - 0.5, 0.0), self.n - 1.0)
        x0, y0 = math.floor(fx), math.floor(fy)
        tx, ty = fx - x0, fy - y0
        y1 = min(y0 + 1, self.n - 1)
        v00, v10 = self.pixel(x0, y0), self.pixel(x0 + 1, y0)
        v01, v11 = self.pixel(x0, y1), self.pixel(x0 + 1, y1)
        if v00 is None or v10 is None or v01 is None or v11 is None:
            return None
        top = v00 * (1 - tx) + v10 * tx
        bottom = v01 * (1 - tx) + v11 * tx
        return top * (1 - ty) + bottom * ty


def global_grid(mosaic: Mosaic, width: int) -> list[float | None]:
    """Row-major ``width x width/2`` grid, row 0 northernmost, column 0 at 180° W."""
    height = width // 2
    d = 360.0 / width
    out: list[float | None] = []
    for j in range(height):
        lat = 90.0 - (j + 0.5) * d
        for i in range(width):
            lon = -180.0 + (i + 0.5) * d
            out.append(mosaic.sample(lat, lon))
    return out


def grid_stats(grid: list[float | None], width: int) -> dict[str, Any]:
    height = width // 2
    d = 360.0 / width
    w_all = w_ocean = w_land = 0.0
    s_ocean = s_land = 0.0
    hi, lo = -math.inf, math.inf
    cells = covered = 0
    for j in range(height):
        wt = math.cos(math.radians(90.0 - (j + 0.5) * d))
        for i in range(width):
            v = grid[j * width + i]
            cells += 1
            if v is None:
                continue
            covered += 1
            w_all += wt
            hi, lo = max(hi, v), min(lo, v)
            if v < 0:
                w_ocean += wt
                s_ocean += wt * v
            else:
                w_land += wt
                s_land += wt * v
    sphere = sum(math.cos(math.radians(90.0 - (j + 0.5) * d)) for j in range(height)) * width
    return {
        "cells": cells,
        "cells_with_data": covered,
        "area_fraction_with_data": round(w_all / sphere, 5) if sphere else 0.0,
        "ocean_fraction": round(w_ocean / w_all, 5) if w_all else None,
        "mean_ocean_depth_m": round(-s_ocean / w_ocean, 1) if w_ocean else None,
        "mean_land_elevation_m": round(s_land / w_land, 1) if w_land else None,
        "max_elevation_m": round(hi, 1) if covered else None,
        "min_elevation_m": round(lo, 1) if covered else None,
        "note": "below sea level counts as ocean (a few inland depressions such as the Caspian "
        "and Dead Sea basins are counted with it); area-weighted by cos(latitude); "
        "poleward of ±85.05° is not covered",
    }


def checks(stats: Mapping[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    r = REFERENCES
    of = stats.get("ocean_fraction")
    if of is not None:
        ref = r["ocean_fraction"]
        out.append(
            {
                "name": "ocean area fraction",
                "value": of,
                "reference": ref["value"],
                "tolerance": f"± {ref['tolerance_abs']}",
                "passed": abs(of - ref["value"]) <= ref["tolerance_abs"],
                "source": ref["source"],
            }
        )
    md = stats.get("mean_ocean_depth_m")
    if md is not None:
        ref = r["mean_ocean_depth_m"]
        out.append(
            {
                "name": "mean ocean depth",
                "value": md,
                "reference": ref["value"],
                "tolerance": f"± {int(ref['tolerance_rel'] * 100)} %",
                "passed": abs(md - ref["value"]) <= ref["tolerance_rel"] * ref["value"],
                "source": ref["source"],
            }
        )
    hi, lo = stats.get("max_elevation_m"), stats.get("min_elevation_m")
    if hi is not None and lo is not None:
        out.append(
            {
                "name": "extremes inside the physical range",
                "value": [lo, hi],
                "reference": [r["min_elevation_m"]["value"], r["max_elevation_m"]["value"]],
                "tolerance": "resampled extremes must lie inside the surveyed extremes",
                "passed": r["min_elevation_m"]["value"] <= lo
                and hi <= r["max_elevation_m"]["value"]
                and hi > 3000
                and lo < -5000,
                "source": f"{r['max_elevation_m']['source']}; {r['min_elevation_m']['source']}",
            }
        )
    return out


def point_tile(lat: float, lon: float, z: int) -> tuple[int, int, int, int]:
    """(tile x, tile y, pixel x, pixel y) of the pixel containing the point."""
    if abs(lat) >= MAX_LAT:
        raise ValueError(f"latitude {lat} is outside the Web Mercator range (±{MAX_LAT:.4f}°)")
    x, y = lonlat_to_pixel(lat, lon, z)
    n = TILE * (1 << z)
    px, py = int(x) % n, min(int(y), n - 1)
    return px // TILE, py // TILE, px % TILE, py % TILE


def pixel_size_m(lat: float, z: int) -> float:
    """Ground size of one pixel at latitude ``lat`` (WGS84 equatorial circumference)."""
    return 40_075_016.686 * math.cos(math.radians(lat)) / (TILE * (1 << z))
