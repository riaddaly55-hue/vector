"""SCEDC yearly earthquake catalogues (``scedc-pds`` on the AWS Open Data Registry).

Format (``earthquake_catalogs/SCEC_DC/YYYY.catalog``): ``#`` comment lines, then one event per
line, whitespace-separated::

    #YYY/MM/DD HH:mm:SS.ss ET GT MAG  M    LAT     LON     DEPTH Q  EVID     NPH NGRM
    2019/07/06 03:19:53.04 eq  l 7.10 w    35.770 -117.599   8.0 C 38457511   95 3397

ET is the event type (``eq`` earthquake, ``qb`` quarry blast, ``sn`` sonic, ``nt`` nuclear
test, ``ex`` explosion, ...), GT the geographic type (``l`` local, ``r`` regional, ``t``
teleseism), M the magnitude type (``l`` ML, ``w`` Mw, ``h``, ``c``, ``d``, ``n``, ...), Q the
location quality. Only local earthquakes (ET ``eq``, GT ``l``) are kept; every other line is
counted by reason, never silently dropped.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from datetime import UTC, datetime
from typing import Any

BASE_URL = "https://scedc-pds.s3.amazonaws.com/earthquake_catalogs/SCEC_DC/"
FIRST_YEAR = 1932
MAX_BYTES = 16_000_000
_DATE = re.compile(r"^\d{4}/\d{2}/\d{2}$")


class CatalogueError(ValueError):
    pass


def catalogue_url(year: int) -> str:
    if not FIRST_YEAR <= year <= 2100:
        raise CatalogueError(f"year must be {FIRST_YEAR} or later")
    return f"{BASE_URL}{int(year)}.catalog"


def parse(body: bytes) -> dict[str, Any]:
    """Local earthquakes of one catalogue file, sorted by time."""
    try:
        text = body.decode("ascii")
    except UnicodeDecodeError as exc:
        raise CatalogueError("the catalogue is not ASCII text") from exc
    events: list[dict[str, Any]] = []
    skipped: Counter[str] = Counter()
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        f = line.split()
        if len(f) < 11 or not _DATE.match(f[0]):
            skipped["malformed"] += 1
            continue
        et, gt = f[2], f[3]
        if et != "eq":
            skipped[f"event type {et}"] += 1
            continue
        if gt != "l":
            skipped[f"geographic type {gt}"] += 1
            continue
        try:
            sec = float(f[1][6:])
            hh, mm = int(f[1][0:2]), int(f[1][3:5])
            y, mo, d = int(f[0][0:4]), int(f[0][5:7]), int(f[0][8:10])
            whole = int(sec)
            t = datetime(y, mo, d, hh, mm, min(whole, 59), tzinfo=UTC)
            mag, lat, lon, depth = float(f[4]), float(f[6]), float(f[7]), float(f[8])
        except (ValueError, IndexError):
            skipped["malformed"] += 1
            continue
        vals = (mag, lat, lon, depth)
        if (
            not all(math.isfinite(v) for v in vals)
            or not -3 <= mag <= 10.5
            or not -90 <= lat <= 90
            or not -180 <= lon <= 180
        ):
            skipped["non-physical value"] += 1
            continue
        events.append(
            {
                "time_ms": round(t.timestamp() * 1000 + (sec - whole) * 1000),
                "time": f"{f[0].replace('/', '-')}T{f[1][:8]}Z",
                "magnitude": mag,
                "magnitude_type": f[5],
                "latitude": lat,
                "longitude": lon,
                "depth_km": depth,
                "quality": f[9],
                "id": f[10],
            }
        )
    if not events:
        raise CatalogueError("no local earthquakes in the catalogue")
    events.sort(key=lambda e: e["time_ms"])
    return {
        "events": events,
        "skipped": dict(skipped),
        "magnitude_types": dict(Counter(e["magnitude_type"] for e in events)),
    }


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance (haversine, mean Earth radius 6371 km)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0 * math.asin(min(1.0, math.sqrt(a)))
