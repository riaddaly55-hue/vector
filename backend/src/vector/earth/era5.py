"""ERA5 weather near the surface: monthly means and anomalies, WeatherBench 2 Zarr copy.

Source (public, no key): ``gs://weatherbench2`` served over HTTPS by ``storage.googleapis.com``.

Variables: 2 m temperature, sea-level pressure, 10 m wind speed, precipitation and sea-surface
temperature (:data:`VARIABLES`). They share one layout, shown here for the first:

* 6-hourly series ``datasets/era5/1959-2023_01_10-6h-64x32_equiangular_conservative.zarr``:
  ``2m_temperature`` shape ``(time, longitude, latitude) = (93544, 64, 32)``, chunks
  ``(100, 64, 32)``, float32 kelvin; ``time`` in hours since 1959-01-01 (chunks of 23386).
* climatology ``datasets/era5-hourly-climatology/1990-2019_6h_64x32_equiangular_conservative.zarr``:
  ``2m_temperature`` shape ``(hour, dayofyear, longitude, latitude) = (4, 366, 64, 32)`` in one
  chunk, the 1990-2019 mean for each 6-hourly slot of each day of the year.

All chunks are Blosc/LZ4 with byte shuffle (decoded by :mod:`vector.earth.blosc`). The array
layouts are checked against the dataset's ``.zmetadata`` on every call and the time coordinate
is read and checked for every month used; nothing is assumed silently.

A monthly mean is the mean of the month's 6-hourly fields; its climatology is the mean of the
climatology's fields for the same days of year (the year's own calendar, as xarray's
``dayofyear``) and the four hours. Anomaly = monthly mean − climatology. The global mean is
area-weighted by the cosine of the cell-centre latitude (cells are equal in longitude and
latitude, 5.625°). Sea-surface temperature has no value on land: those cells stay empty and the
mean is over the sea cells.
"""

from __future__ import annotations

import array
import json
import math
import sys
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from vector.earth import blosc

BUCKET = "https://storage.googleapis.com/weatherbench2/datasets/"
SERIES = BUCKET + "era5/1959-2023_01_10-6h-64x32_equiangular_conservative.zarr/"
CLIMATOLOGY = BUCKET + "era5-hourly-climatology/1990-2019_6h_64x32_equiangular_conservative.zarr/"
NLON, NLAT = 64, 32
EPOCH = datetime(1959, 1, 1)
STEP_H = 6
SERIES_LEN = 93544
TIME_CHUNK = 100
TIME_COORD_CHUNK = 23386
FIRST_MONTH = (1959, 1)
LAST_MONTH = (2022, 12)  # the copy ends 2023-01-10
MAX_CHUNK = 12_000_000  # bytes, compressed (the climatology chunk is about 7 MB)
EXPECTED_SERIES = {"shape": [SERIES_LEN, NLON, NLAT], "chunks": [TIME_CHUNK, NLON, NLAT]}
EXPECTED_CLIM = {"shape": [4, 366, NLON, NLAT], "chunks": [4, 366, NLON, NLAT]}


class Era5Error(ValueError):
    pass


@dataclass(frozen=True)
class Variable:
    array: str  # name in the store
    key: str  # name in the cache
    title: str
    unit: str
    scale: float  # store unit → unit
    span: float  # anomaly at the end of the colour scale (display only)
    lo: float  # plausible global mean of a month
    hi: float
    source: str
    units: tuple[str | None, ...]  # accepted ``units`` attribute of the store
    gaps: float = 0.0  # largest share of cells that may have no value


VARIABLES: dict[str, Variable] = {
    "temperature": Variable(
        "2m_temperature", "t2m", "2 m temperature", "K", 1.0, 6.0, 285.0, 290.5,
        "Jones, P.D. et al. (1999) Rev. Geophys. 37, 173: global mean 14.0 °C (1961–1990), "
        "seasonal cycle about 12–16 °C", ("K",),
    ),
    "sea_level_pressure": Variable(
        "mean_sea_level_pressure", "msl", "sea-level pressure", "hPa", 0.01, 12.0, 1009.0, 1013.5,
        "the mass of the air is nearly constant; near the standard 1013.25 hPa, a little less "
        "because water vapour and warm air over the sea dominate", ("Pa",),
    ),
    "wind_speed": Variable(
        "10m_wind_speed", "ws10", "10 m wind speed", "m/s", 1.0, 3.0, 4.5, 7.5,
        "plausibility: about 3 m/s over land and 7 m/s over the sea (Archer & Jacobson 2005, "
        "JGR 110, D12110), less here because each cell is an average over 5.6°",
        ("m s**-1", None),
    ),
    "precipitation": Variable(
        "total_precipitation_6hr", "tp6", "precipitation", "mm/day", 4000.0, 6.0, 2.6, 3.3,
        "Hersbach et al. (2020) QJRMS 146, 1999: ERA5 about 2.9 mm/day, a little above the "
        "satellite and gauge analysis GPCP (about 2.7)", ("m",),
    ),
    "sea_surface_temperature": Variable(
        "sea_surface_temperature", "sst", "sea-surface temperature", "K", 1.0, 3.0, 288.0, 293.5,
        "plausibility: about 18 °C over all seas; higher here where coastal and icy cells are "
        "empty", ("K",), 0.6,
    ),
}  # fmt: skip
VAR = VARIABLES["temperature"].array


def nino34(anom: list[float]) -> float | None:
    """Mean anomaly of the box 5.6° S–5.6° N, 171.6–120.9° W: this grid's version of the
    Niño 3.4 region (5° S–5° N, 170–120° W)."""
    vals = [anom[i * NLAT + j] for i in range(34, 43) for j in (NLAT // 2 - 1, NLAT // 2)]
    return None if any(math.isnan(v) for v in vals) else sum(vals) / len(vals)


def chunk_url(root: str, name: str, *index: int) -> str:
    return root + name + "/" + ".".join(str(i) for i in index)


def check_metadata(
    body: bytes, which: str, var: Variable = VARIABLES["temperature"]
) -> dict[str, Any]:
    """Check the ``.zmetadata`` of the series or the climatology against the expected layout."""
    try:
        meta = json.loads(body)["metadata"]
        arr = meta[f"{var.array}/.zarray"]
        attrs = meta[f"{var.array}/.zattrs"]
        dims = attrs["_ARRAY_DIMENSIONS"]
    except (ValueError, KeyError, TypeError) as exc:
        raise Era5Error(f"the Zarr metadata has no {var.array} array") from exc
    exp = EXPECTED_SERIES if which == "series" else EXPECTED_CLIM
    want_dims = (
        ["time", "longitude", "latitude"]
        if which == "series"
        else ["hour", "dayofyear", "longitude", "latitude"]
    )
    comp = arr.get("compressor") or {}
    problems = []
    if arr.get("shape") != exp["shape"] or arr.get("chunks") != exp["chunks"]:
        problems.append(f"shape {arr.get('shape')} / chunks {arr.get('chunks')}")
    if arr.get("dtype") != "<f4" or arr.get("order") != "C" or arr.get("filters"):
        problems.append(f"dtype {arr.get('dtype')} order {arr.get('order')}")
    if comp.get("id") != "blosc" or comp.get("cname") != "lz4":
        problems.append(f"compressor {comp}")
    if dims != want_dims:
        problems.append(f"dimensions {dims}")
    if attrs.get("units") not in var.units:
        problems.append(f"units {attrs.get('units')!r}")
    if which == "series":
        units = meta.get("time/.zattrs", {}).get("units")
        if units != "hours since 1959-01-01":
            problems.append(f"time units {units!r}")
    if problems:
        raise Era5Error(f"unexpected {which} layout: " + "; ".join(problems))
    return arr  # type: ignore[no-any-return]


def floats(chunk: bytes, n: int, *, typecode: str = "f") -> array.array[Any]:
    """Decode a chunk of exactly ``n`` values; the decoder refuses to produce more bytes."""
    itemsize = array.array(typecode).itemsize
    try:
        raw = blosc.decompress(chunk, max_bytes=n * itemsize)
    except blosc.BloscError as exc:
        raise Era5Error(str(exc)) from exc
    a = array.array(typecode, raw)
    if sys.byteorder != "little":  # pragma: no cover - the arrays are little-endian
        a.byteswap()
    if len(a) != n:
        raise Era5Error(f"chunk holds {len(a)} values, expected {n}")
    return a


def month_steps(year: int, month: int) -> tuple[int, int]:
    """[first, last) 6-hourly indices of the month in the series."""
    if not FIRST_MONTH <= (year, month) <= LAST_MONTH:
        raise Era5Error(
            f"{year}-{month:02d} is outside the copy "
            f"({FIRST_MONTH[0]}-{FIRST_MONTH[1]:02d} to {LAST_MONTH[0]}-{LAST_MONTH[1]:02d})"
        )
    start = datetime(year, month, 1)
    end = datetime(year + month // 12, month % 12 + 1, 1)
    i0 = int((start - EPOCH).total_seconds()) // 3600 // STEP_H
    i1 = int((end - EPOCH).total_seconds()) // 3600 // STEP_H
    return i0, min(i1, SERIES_LEN)


def check_times(times: array.array[Any], offset: int, i0: int, i1: int) -> None:
    """The time coordinate must read exactly 6 h × index over the month (no gap, no shift)."""
    for i in (i0, i1 - 1, (i0 + i1) // 2):
        v = times[i - offset]
        if v != i * STEP_H:
            raise Era5Error(f"time coordinate at index {i} is {v} h, expected {i * STEP_H} h")


def days_of_year(year: int, month: int) -> list[int]:
    first = date(year, month, 1)
    nxt = date(year + month // 12, month % 12 + 1, 1)
    d0 = first.timetuple().tm_yday
    return list(range(d0, d0 + (nxt - first).days))


def monthly_mean(chunks: dict[int, array.array[Any]], i0: int, i1: int) -> list[float]:
    """Mean over [i0, i1) of the (longitude, latitude) fields, from decoded time chunks."""
    cell = NLON * NLAT
    acc = [0.0] * cell
    for i in range(i0, i1):
        c = chunks[i // TIME_CHUNK]
        base = (i % TIME_CHUNK) * cell
        field = c[base : base + cell]
        for k in range(cell):
            acc[k] += field[k]
    n = i1 - i0
    return [v / n for v in acc]


def climatology_mean(clim: array.array[Any], doys: list[int]) -> list[float]:
    """Mean over the four hours and the given days of year (1-based) of the climatology."""
    cell = NLON * NLAT
    acc = [0.0] * cell
    count = 0
    for h in range(4):
        for d in doys:
            base = (h * 366 + (d - 1)) * cell
            field = clim[base : base + cell]
            for k in range(cell):
                acc[k] += field[k]
            count += 1
    return [v / count for v in acc]


def latitudes() -> list[float]:
    """Cell-centre latitudes, south to north (the source order)."""
    d = 180.0 / NLAT
    return [-90.0 + d * (j + 0.5) for j in range(NLAT)]


def longitudes() -> list[float]:
    """Cell-centre longitudes, 0 to 354.375 °E (the source order)."""
    return [360.0 / NLON * i for i in range(NLON)]


def global_mean(field: list[float]) -> float:
    """Area-weighted (cos latitude) mean of a field in source layout [lon][lat], over the cells
    that have a value."""
    w = [math.cos(math.radians(lat)) for lat in latitudes()]
    num = den = 0.0
    for i in range(NLON):
        for j in range(NLAT):
            v = field[i * NLAT + j]
            if not math.isnan(v):
                num += v * w[j]
                den += w[j]
    if not den:
        raise Era5Error("the field has no values")
    return num / den


def to_display(field: list[float]) -> list[float]:
    """Source [lon 0..360][lat S..N] → row-major rows north to south, columns from 180° W
    (column 0 centred on 180°)."""
    out: list[float] = []
    half = NLON // 2
    for j in reversed(range(NLAT)):
        for c in range(NLON):
            i = (c + half) % NLON
            out.append(field[i * NLAT + j])
    return out
