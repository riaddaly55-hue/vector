"""Open-Meteo historical weather archive (ERA5 / ERA5-Land reanalysis), daily values.

Request: ``https://archive-api.open-meteo.com/v1/archive?latitude=..&longitude=..
&start_date=YYYY-MM-DD&end_date=YYYY-MM-DD&daily=<vars>&timezone=UTC``. The answer carries
``daily.time`` and one array per variable (``null`` where the archive has no value) plus
``daily_units``. Values are reanalysis (model output constrained by observations), and every
result says so.

:func:`anomaly` compares a period with the same calendar days in a baseline climatology
(default 1991–2020, the WMO standard normal period).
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
    """Period mean minus the mean of the baseline days with the same month and day."""
    days = {t[5:10] for t in period_time}
    base = [v for t, v in zip(base_time, base_values, strict=True) if t[5:10] in days]
    p = summary(period_values)
    b = summary(base)
    if p["mean"] is None or b["mean"] is None:
        return {"period": p, "baseline": b, "anomaly": None}
    years = sorted({t[:4] for t in base_time})
    return {
        "period": p,
        "baseline": {**b, "years": f"{years[0]}–{years[-1]}" if years else ""},
        "anomaly": round(p["mean"] - b["mean"], 3),
        "method": "mean of the period's daily values minus the mean of the same calendar days "
        "over the baseline years (same source, same grid cell)",
    }
