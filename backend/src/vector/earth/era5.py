"""ERA5 2 m temperature: monthly means and anomalies from the WeatherBench 2 Zarr copy.

Source (public, no key): ``gs://weatherbench2`` served over HTTPS by ``storage.googleapis.com``.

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
latitude, 5.625°).
"""

from __future__ import annotations

import array
import json
import math
import sys
from datetime import date, datetime
from typing import Any

from vector.earth import blosc

BUCKET = "https://storage.googleapis.com/weatherbench2/datasets/"
SERIES = BUCKET + "era5/1959-2023_01_10-6h-64x32_equiangular_conservative.zarr/"
CLIMATOLOGY = BUCKET + "era5-hourly-climatology/1990-2019_6h_64x32_equiangular_conservative.zarr/"
VAR = "2m_temperature"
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


def chunk_url(root: str, name: str, *index: int) -> str:
    return root + name + "/" + ".".join(str(i) for i in index)


def check_metadata(body: bytes, which: str) -> dict[str, Any]:
    """Check the ``.zmetadata`` of the series or the climatology against the expected layout."""
    try:
        meta = json.loads(body)["metadata"]
        arr = meta[f"{VAR}/.zarray"]
        dims = meta[f"{VAR}/.zattrs"]["_ARRAY_DIMENSIONS"]
    except (ValueError, KeyError, TypeError) as exc:
        raise Era5Error("the Zarr metadata has no 2m_temperature array") from exc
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
    """Area-weighted (cos latitude) mean of a field in source layout [lon][lat]."""
    w = [math.cos(math.radians(lat)) for lat in latitudes()]
    num = den = 0.0
    for i in range(NLON):
        for j in range(NLAT):
            num += field[i * NLAT + j] * w[j]
            den += w[j]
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
