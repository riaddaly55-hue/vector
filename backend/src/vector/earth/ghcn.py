"""NOAA GHCN-Daily station records from the AWS Open Data Registry (``noaa-ghcn-pds``).

``https://noaa-ghcn-pds.s3.amazonaws.com/csv/by_station/<ID>.csv`` holds a station's full
record: ``ID,DATE,ELEMENT,DATA_VALUE,M_FLAG,Q_FLAG,S_FLAG,OBS_TIME`` with ``DATE`` as
``YYYYMMDD`` and temperatures in tenths of °C. Rows with a non-empty quality flag (``Q_FLAG``)
failed NOAA's quality checks and are excluded (counted, never repaired).

:data:`STATIONS` is a curated set of long-running stations spread across the continents, each
with its coordinates and elevation copied from ``ghcnd-stations.txt`` and an element inventory
checked in ``ghcnd-inventory.txt`` (2026-12-21) that covers 2025.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any, Literal

BASE_URL = "https://noaa-ghcn-pds.s3.amazonaws.com/csv/by_station"
Element = Literal["TMAX", "TMIN"]
STATION_ID = re.compile(r"^[A-Z0-9]{2}[A-Z0-9-]{9}$")
MAX_STATION_BYTES = 24 * 1_048_576


@dataclass(frozen=True)
class Station:
    id: str
    name: str
    country: str
    latitude: float
    longitude: float
    elevation_m: float


STATIONS: tuple[Station, ...] = (
    Station("EG000062414", "Aswan", "Egypt", 23.9667, 32.7831, 200.0),
    Station("UKM00003772", "London Heathrow", "United Kingdom", 51.4780, -0.4610, 25.3),
    Station("GM000003319", "Berlin-Dahlem", "Germany", 52.4639, 13.3017, 51.0),
    Station("IC000004030", "Reykjavik", "Iceland", 64.1269, -21.9025, 52.0),
    Station("KEM00063741", "Nairobi/Dagoretti", "Kenya", -1.3000, 36.7500, 1798.0),
    Station("SFM00068816", "Cape Town Intl", "South Africa", -33.9650, 18.6020, 46.0),
    Station("IN022021900", "New Delhi/Safdarjung", "India", 28.5830, 77.2000, 216.0),
    Station("CHM00054511", "Beijing", "China", 39.9330, 116.2830, 55.0),
    Station("JA000047662", "Tokyo", "Japan", 35.6830, 139.7670, 36.0),
    Station("SNM00048698", "Singapore Changi", "Singapore", 1.3500, 103.9940, 6.7),
    Station("ASN00066037", "Sydney Airport", "Australia", -33.9465, 151.1731, 6.0),
    Station("USW00026451", "Anchorage Intl", "United States", 61.1692, -150.0278, 38.1),
    Station("USW00094728", "New York Central Park", "United States", 40.7789, -73.9692, 42.7),
    Station("MXM00076680", "Mexico City", "Mexico", 19.4000, -99.1830, 2303.0),
    Station("BR00E3-0520", "Sao Paulo (airport)", "Brazil", -23.6170, -46.6500, 802.0),
    Station("AR000875850", "Buenos Aires Observatorio", "Argentina", -34.5830, -58.4830, 25.0),
)
BY_ID = {s.id: s for s in STATIONS}


class StationError(ValueError):
    pass


def station_url(station_id: str) -> str:
    if not STATION_ID.fullmatch(station_id):
        raise StationError(f"{station_id!r} is not a GHCN-Daily station id")
    return f"{BASE_URL}/{station_id}.csv"


def stations() -> list[dict[str, Any]]:
    return [asdict(s) for s in STATIONS]


def parse_year(body: bytes, station_id: str, year: int, element: str) -> dict[str, Any]:
    """The station's daily values of ``element`` in ``year`` (°C), quality-flagged rows
    excluded."""
    prefix = f"{station_id},{year:04d}".encode()
    tag = element.encode()
    days: list[str] = []
    values: list[float] = []
    flagged = 0
    header_ok = body[:40].startswith(b"ID,DATE,ELEMENT,DATA_VALUE")
    if not header_ok:
        raise StationError("the station file does not have the GHCN-Daily CSV header")
    for line in body.splitlines():
        if not line.startswith(prefix):
            continue
        parts = line.split(b",")
        if len(parts) < 6 or parts[2] != tag:
            continue
        if parts[5].strip():
            flagged += 1
            continue
        try:
            v = int(parts[3]) / 10.0
        except ValueError:
            flagged += 1
            continue
        d = parts[1].decode("ascii", "replace")
        days.append(f"{d[0:4]}-{d[4:6]}-{d[6:8]}")
        values.append(v)
    order = sorted(range(len(days)), key=days.__getitem__)
    days = [days[i] for i in order]
    values = [values[i] for i in order]
    return {
        "station": station_id,
        "year": year,
        "element": element,
        "unit": "°C",
        "time": days,
        "values": values,
        "days_with_data": len(days),
        "quality_flagged_excluded": flagged,
        "mean": round(sum(values) / len(values), 2) if values else None,
        "max": max(values) if values else None,
        "min": min(values) if values else None,
    }


# WMO-No. 1203 (2017), Guidelines on the Calculation of Climate Normals, sec. 4.2: a monthly
# value is not computed when more than 10 daily values are missing or 5 or more consecutive
# daily values are missing (the "11/5 rule").
MAX_MISSING_PER_MONTH = 10
MAX_CONSECUTIVE_MISSING = 4
COMPLETENESS_RULE = (
    "a year counts only when each of its 12 months has at most "
    f"{MAX_MISSING_PER_MONTH} missing days and no run of more than {MAX_CONSECUTIVE_MISSING} "
    "consecutive missing days (WMO-No. 1203, 2017, the 11/5 rule); the annual mean is the mean "
    "of the 12 monthly means, so a gap in one season cannot bias it"
)


def _month_days(year: int, month: int) -> int:
    if month == 2:
        return 29 if year % 4 == 0 and (year % 100 != 0 or year % 400 == 0) else 28
    return 30 if month in (4, 6, 9, 11) else 31


def _longest_gap(present: set[int], n: int) -> int:
    best = run = 0
    for d in range(1, n + 1):
        run = 0 if d in present else run + 1
        best = max(best, run)
    return best


def annual_means(body: bytes, station_id: str, element: str) -> dict[str, Any]:
    """Per-year mean of the station's daily ``element`` values (°C), quality-flagged rows
    excluded, with the per-month completeness of :data:`COMPLETENESS_RULE`.

    Each year carries ``days`` (valid days), ``missing_days`` (calendar days without a valid
    value), ``failed_months`` (months that break the rule) and ``complete``. ``mean`` is the
    mean of the 12 monthly means for a complete year and ``None`` otherwise.
    """
    if not body[:40].startswith(b"ID,DATE,ELEMENT,DATA_VALUE"):
        raise StationError("the station file does not have the GHCN-Daily CSV header")
    prefix = f"{station_id},".encode()
    tag = element.encode()
    # (year, month) -> {day: value}; a repeated date keeps the last row
    months: dict[tuple[int, int], dict[int, float]] = {}
    flagged = 0
    for line in body.splitlines():
        if not line.startswith(prefix):
            continue
        parts = line.split(b",")
        if len(parts) < 6 or parts[2] != tag:
            continue
        if parts[5].strip():
            flagged += 1
            continue
        try:
            d = parts[1]
            year, month, day = int(d[:4]), int(d[4:6]), int(d[6:8])
            v = int(parts[3]) / 10.0
        except ValueError:
            flagged += 1
            continue
        if not (1 <= month <= 12 and 1 <= day <= _month_days(year, month)):
            flagged += 1
            continue
        months.setdefault((year, month), {})[day] = v
    years: dict[int, dict[str, Any]] = {}
    for year in sorted({y for y, _ in months}):
        valid = 0
        missing = 0
        failed: list[int] = []
        monthly: list[float] = []
        for m in range(1, 13):
            vals = months.get((year, m), {})
            n = _month_days(year, m)
            miss = n - len(vals)
            valid += len(vals)
            missing += miss
            if miss > MAX_MISSING_PER_MONTH or _longest_gap(set(vals), n) > MAX_CONSECUTIVE_MISSING:
                failed.append(m)
            else:
                monthly.append(sum(vals.values()) / len(vals))
        complete = not failed
        years[year] = {
            "mean": sum(monthly) / 12.0 if complete else None,
            "days": valid,
            "missing_days": missing,
            "failed_months": failed,
            "complete": complete,
        }
    return {
        "station": station_id,
        "element": element,
        "unit": "°C",
        "years": years,
        "quality_flagged_excluded": flagged,
        "completeness_rule": COMPLETENESS_RULE,
    }
