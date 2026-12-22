"""Global mean surface temperature series and historical effective radiative forcing (parsers).

* :func:`parse_monthly` reads the ``datasets/global-temp`` data package's ``monthly.csv``
  (``Source,Year,Mean``; ``Year`` is ``YYYY-MM``). ``Source`` is ``GCAG`` (the package's legacy
  code for the Met Office **HadCRUT5** analysis, anomaly against 1961-1990) or ``GISTEMP``
  (NASA GISTEMP v4, anomaly against 1951-1980), as the package's ``datapackage.json`` states.
* :func:`annual` makes annual means from the monthly values: a year counts only when all
  12 months are present; the incomplete current year is reported, never filled.
* :func:`rebaseline` shifts a series so that its mean over a reference period is zero.
* :func:`parse_forcing` reads the IGCC ``ERF_best_aggregates_1750-YYYY.csv`` table (first column
  the mid-year, e.g. ``1850.5``; one column per forcing agent, plus ``anthro`` and ``total``),
  in W/m² relative to 1750.

Stdlib only; every malformed row is counted, never guessed.
"""

from __future__ import annotations

import csv
import io
import math
from typing import Any

BASE_URL = "https://raw.githubusercontent.com/datasets/global-temp/main/data/"
MONTHLY_URL = BASE_URL + "monthly.csv"
FORCING_URL = (
    "https://raw.githubusercontent.com/ClimateIndicator/forcing-timeseries/main/output/"
    "ERF_best_aggregates_1750-2024.csv"
)
MAX_BYTES = 2_000_000
DATASETS: dict[str, dict[str, Any]] = {
    "hadcrut5": {
        "code": "GCAG",
        "name": "HadCRUT5 (Met Office Hadley Centre / CRU)",
        "native_baseline": (1961, 1990),
    },
    "gistemp": {
        "code": "GISTEMP",
        "name": "GISTEMP v4 (NASA GISS)",
        "native_baseline": (1951, 1980),
    },
}
FORCING_COLUMNS = ("CO2", "anthro", "total", "aerosol", "volcanic", "solar")


class SeriesError(ValueError):
    pass


def parse_monthly(body: bytes, dataset: str) -> dict[tuple[int, int], float]:
    """``{(year, month): anomaly °C}`` for one dataset of ``monthly.csv``."""
    if dataset not in DATASETS:
        raise SeriesError(f"unknown dataset {dataset!r}")
    code = DATASETS[dataset]["code"]
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SeriesError("the series is not UTF-8 text") from exc
    rows = csv.reader(io.StringIO(text))
    header = next(rows, None)
    if header is None or [h.strip() for h in header[:3]] != ["Source", "Year", "Mean"]:
        raise SeriesError("unexpected header (expected Source,Year,Mean)")
    out: dict[tuple[int, int], float] = {}
    for row in rows:
        if len(row) < 3 or row[0].strip() != code:
            continue
        ym = row[1].strip()
        try:
            y, m = int(ym[:4]), int(ym[5:7])
            v = float(row[2])
        except ValueError as exc:
            raise SeriesError(f"malformed row {row[:3]}") from exc
        if len(ym) != 7 or ym[4] != "-" or not 1 <= m <= 12 or not math.isfinite(v):
            raise SeriesError(f"malformed row {row[:3]}")
        if not -10.0 < v < 10.0:
            raise SeriesError(f"anomaly {v} °C for {ym} is not physical")
        out[(y, m)] = v
    if not out:
        raise SeriesError(f"no rows for {code} in the series")
    return out


def annual(monthly: dict[tuple[int, int], float]) -> dict[str, Any]:
    """Annual means of the complete years (12 months) and the list of incomplete years."""
    by_year: dict[int, list[float]] = {}
    for (y, _m), v in monthly.items():
        by_year.setdefault(y, []).append(v)
    years = {y: sum(v) / 12.0 for y, v in by_year.items() if len(v) == 12}
    incomplete = {y: len(v) for y, v in by_year.items() if len(v) != 12}
    return {"years": dict(sorted(years.items())), "incomplete": incomplete}


def rebaseline(series: dict[int, float], period: tuple[int, int]) -> tuple[dict[int, float], float]:
    """The series minus its mean over ``period`` (every year of the period must be present)."""
    y0, y1 = period
    vals = [series.get(y) for y in range(y0, y1 + 1)]
    if any(v is None for v in vals):
        missing = [y for y in range(y0, y1 + 1) if y not in series]
        raise SeriesError(f"the baseline {y0}-{y1} lacks years {missing[:10]}")
    offset = sum(v for v in vals if v is not None) / len(vals)
    return {y: v - offset for y, v in series.items()}, offset


def parse_forcing(body: bytes) -> dict[str, dict[int, float]]:
    """``{column: {year: W/m²}}`` for the columns in :data:`FORCING_COLUMNS`."""
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SeriesError("the forcing table is not UTF-8 text") from exc
    rows = csv.reader(io.StringIO(text))
    header = next(rows, None)
    if header is None:
        raise SeriesError("empty forcing table")
    names = [h.strip() for h in header]
    idx = {c: names.index(c) for c in FORCING_COLUMNS if c in names}
    if "total" not in idx or "anthro" not in idx:
        raise SeriesError("the forcing table has no 'total' or 'anthro' column")
    out: dict[str, dict[int, float]] = {c: {} for c in idx}
    for row in rows:
        if not row or not row[0].strip():
            continue
        try:
            t = float(row[0])
            vals = {c: float(row[i]) for c, i in idx.items()}
        except (ValueError, IndexError) as exc:
            raise SeriesError(f"malformed forcing row {row[:3]}") from exc
        if abs(t - math.floor(t) - 0.5) > 1e-6:
            raise SeriesError(f"forcing time {t} is not a mid-year value")
        if not all(math.isfinite(v) and -50 < v < 50 for v in vals.values()):
            raise SeriesError(f"forcing row {row[0]} has a non-physical value")
        y = math.floor(t)
        for c, v in vals.items():
            out[c][y] = v
    years = sorted(out["total"])
    if not years or years != list(range(years[0], years[-1] + 1)):
        raise SeriesError("the forcing years are not a contiguous annual series")
    return out
