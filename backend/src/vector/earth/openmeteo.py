"""Open-Meteo historical weather archive (ERA5 / ERA5-Land reanalysis), daily values.

Request: ``https://archive-api.open-meteo.com/v1/archive?latitude=..&longitude=..
&start_date=YYYY-MM-DD&end_date=YYYY-MM-DD&daily=<vars>&timezone=UTC``. The answer carries
``daily.time`` and one array per variable (``null`` where the archive has no value) plus
``daily_units``. Values are reanalysis (model output constrained by observations), and every
result says so.

:func:`anomaly` compares a period with the same calendar days in a baseline climatology
(default 1991–2020, the WMO standard normal period), on matching days only.
"""

from __future__ import annotations

import json
import math
from datetime import date
from typing import Any, Literal
from urllib.parse import urlencode

BASE_URL = "https://archive-api.open-meteo.com/v1/archive"
Variable = Literal[
    "temperature_2m_mean",
    "temperature_2m_max",
    "temperature_2m_min",
    "precipitation_sum",
    "wind_speed_10m_max",
]
MAX_DAYS = 366 * 31  # a 30-year baseline in one request


class ArchiveError(ValueError):
    pass


def archive_url(lat: float, lon: float, start: date, end: date, variables: list[str]) -> str:
    q = {
        "latitude": f"{lat:.4f}",
        "longitude": f"{lon:.4f}",
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "daily": ",".join(variables),
        "timezone": "UTC",
    }
    return f"{BASE_URL}?{urlencode(q)}"


def parse(body: bytes, variables: list[str]) -> dict[str, Any]:
    try:
        doc = json.loads(body)
    except ValueError as exc:
        raise ArchiveError("Open-Meteo returned invalid JSON") from exc
    if not isinstance(doc, dict):
        raise ArchiveError("Open-Meteo returned an unexpected document")
    if doc.get("error"):
        raise ArchiveError(f"Open-Meteo reported an error: {str(doc.get('reason'))[:200]}")
    daily = doc.get("daily")
    if not isinstance(daily, dict) or not isinstance(daily.get("time"), list):
        raise ArchiveError("Open-Meteo answer has no daily series")
    times = [str(t)[:10] for t in daily["time"]]
    series: dict[str, list[float | None]] = {}
    for v in variables:
        raw = daily.get(v)
        if not isinstance(raw, list) or len(raw) != len(times):
            raise ArchiveError(f"Open-Meteo answer lacks the series {v}")
        series[v] = [
            float(x)
            if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
            else None
            for x in raw
        ]
    raw_units = doc.get("daily_units")
    units: dict[str, Any] = raw_units if isinstance(raw_units, dict) else {}
    return {
        "latitude": doc.get("latitude"),
        "longitude": doc.get("longitude"),
        "grid_elevation_m": doc.get("elevation"),
        "time": times,
        "series": series,
        "units": {v: str(units.get(v, "")) for v in variables},
    }


def summary(values: list[float | None]) -> dict[str, Any]:
    vals = [v for v in values if v is not None]
    if not vals:
        return {"n": 0, "missing": len(values), "mean": None, "min": None, "max": None}
    return {
        "n": len(vals),
        "missing": len(values) - len(vals),
        "mean": round(sum(vals) / len(vals), 3),
        "min": min(vals),
        "max": max(vals),
    }


def anomaly(
    period_time: list[str],
    period_values: list[float | None],
    base_time: list[str],
    base_values: list[float | None],
) -> dict[str, Any]:
    """Mean daily departure from the baseline climatology, on matching days only.

    The climatology of a calendar day (month and day) is the mean of that day's valid values
    over the baseline years. Only period days that have a valid value *and* a climatology
    enter the anomaly, so a gap in the period (or a calendar day the baseline lacks) removes
    the same day from both sides instead of comparing a gappy period with a full baseline.
    """
    sums: dict[str, float] = {}
    counts: dict[str, int] = {}
    for t, v in zip(base_time, base_values, strict=True):
        if v is not None:
            md = t[5:10]
            sums[md] = sums.get(md, 0.0) + v
            counts[md] = counts.get(md, 0) + 1
    clim = {md: sums[md] / counts[md] for md in sums}
    diffs: list[float] = []
    obs: list[float] = []
    ref: list[float] = []
    no_value = no_climatology = 0
    for t, v in zip(period_time, period_values, strict=True):
        c = clim.get(t[5:10])
        if v is None:
            no_value += 1
        elif c is None:
            no_climatology += 1
        else:
            diffs.append(v - c)
            obs.append(v)
            ref.append(c)
    years = sorted({t[:4] for t in base_time})
    days = {t[5:10] for t in period_time}
    base = [v for t, v in zip(base_time, base_values, strict=True) if t[5:10] in days]
    out: dict[str, Any] = {
        "period": summary(period_values),
        "baseline": {**summary(base), "years": f"{years[0]}–{years[-1]}" if years else ""},
        "matched_days": len(diffs),
        "skipped_no_value": no_value,
        "skipped_no_climatology": no_climatology,
        "method": "mean over matching days of (daily value minus that calendar day's mean over "
        "the baseline years); a day missing in the period, or with no baseline value, is left "
        "out of both sides (same source, same grid cell)",
    }
    if not diffs:
        return {**out, "anomaly": None, "period_matched_mean": None, "climatology_mean": None}
    n = len(diffs)
    return {
        **out,
        "anomaly": round(sum(diffs) / n, 3),
        "period_matched_mean": round(sum(obs) / n, 3),
        "climatology_mean": round(sum(ref) / n, 3),
    }
