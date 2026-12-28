"""NCEDC yearly earthquake catalogues (``ncedc-pds`` on the AWS Open Data Registry).

Format (``earthquake_catalogs/NCEDC/YYYY.ehpcsv``): the comma-separated layout of the USGS event
pages, one event per line, times in UTC. Kept are lines whose type is ``eq``; every other line is
counted by reason. Three oddities of the source, seen in the files of 1989 and 2023:

* a few type codes are a control character instead of letters. The largest event of 1989, the
  M6.9 of 18 October, is one of them. Such an event is kept as an earthquake and counted, so
  that the result can say so.
* events without a magnitude carry ``Unk`` and 0.00; they are not magnitude 0 and are left out.
* a few events have the position 0°, 0°; they are left out.
"""

from __future__ import annotations

import csv
import io
import math
import re
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from vector.earth.scedc import MAX_SKIP_KEYS, CatalogueError, last_year

BASE_URL = "https://ncedc-pds.s3.amazonaws.com/earthquake_catalogs/NCEDC/"
FIRST_YEAR = 1966
MAX_BYTES = 32_000_000
MAX_EVENTS = 200_000  # the largest real year has about 60,000
MAX_TYPES = 20
COLUMNS = ("time", "latitude", "longitude", "depth", "mag", "magType", "id", "type", "place")
_TOKEN = re.compile(r"^[A-Za-z0-9]{1,4}\Z")
_ID = re.compile(r"^\d{1,12}\Z")
_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z\Z")
_PLACE = re.compile(r"[^\w .,'()/-]")


def catalogue_url(year: int) -> str:
    if not FIRST_YEAR <= year <= last_year():
        raise CatalogueError(
            f"the Northern California catalogue has the years {FIRST_YEAR}–{last_year()}"
        )
    return f"{BASE_URL}{int(year)}.ehpcsv"


def _token(value: str) -> str:
    return value if _TOKEN.match(value) else "other"


def parse(body: bytes, year: int | None = None) -> dict[str, Any]:
    """Earthquakes of one catalogue file, sorted by time; ``year``: the year it is for."""
    try:
        text = body.decode("ascii")
    except UnicodeDecodeError as exc:
        raise CatalogueError("the catalogue is not ASCII text") from exc
    rows = csv.reader(io.StringIO(text))
    events: list[dict[str, Any]] = []
    skipped: Counter[str] = Counter()
    unreadable: list[dict[str, Any]] = []

    def skip(reason: str) -> None:
        known = reason in skipped or len(skipped) < MAX_SKIP_KEYS - 1
        skipped[reason if known else "other"] += 1

    try:
        head = next(rows, [])
        if any(c not in head for c in COLUMNS):
            raise CatalogueError("the catalogue's columns have changed")
        at = {c: head.index(c) for c in COLUMNS}
        for row in rows:
            if not row:
                continue
            if len(row) != len(head):
                skip("malformed")
                continue
            f = {c: row[i].strip(" ") for c, i in at.items()}
            if not _TIME.match(f["time"]) or not _ID.match(f["id"]):
                skip("malformed")
                continue
            if year is not None and int(f["time"][:4]) != year:
                skip("another year")
                continue
            odd = bool(f["type"]) and all(ord(c) < 32 for c in f["type"])
            if not odd and f["type"] != "eq":
                skip(f"event type {_token(f['type'])}")
                continue
            if f["magType"] in ("Unk", ""):
                skip("no magnitude")
                continue
            try:
                t = datetime.fromisoformat(f["time"][:-1]).replace(tzinfo=UTC)
                mag, lat, lon, depth = (
                    float(f[k]) for k in ("mag", "latitude", "longitude", "depth")
                )
            except ValueError:
                skip("malformed")
                continue
            if (
                not all(math.isfinite(v) for v in (mag, lat, lon, depth))
                or not -3 <= mag <= 10.5
                or not -90 <= lat <= 90
                or not -180 <= lon <= 180
                or not -10 <= depth <= 1000
                or (lat == 0 and lon == 0)
            ):
                skip("non-physical value")
                continue
            event = {
                "time_ms": round(t.timestamp() * 1000),
                "time": f["time"][:19] + "Z",
                "magnitude": mag,
                "magnitude_type": _token(f["magType"]),
                "latitude": lat,
                "longitude": lon,
                "depth_km": depth,
                "place": _PLACE.sub("", f["place"])[:80],
                "id": f["id"],
            }
            if len(events) >= MAX_EVENTS:
                raise CatalogueError(f"more than {MAX_EVENTS} earthquakes in one year")
            events.append(event)
            if odd:
                unreadable.append(event)
    except csv.Error as exc:
        raise CatalogueError("the catalogue is not a valid table") from exc
    if not events:
        raise CatalogueError("no earthquakes in the catalogue")
    events.sort(key=lambda e: e["time_ms"])
    out: dict[str, Any] = {
        "events": events,
        "skipped": dict(skipped),
        "magnitude_types": dict(
            Counter(e["magnitude_type"] for e in events).most_common(MAX_TYPES)
        ),
    }
    if unreadable:
        top = max(unreadable, key=lambda e: e["magnitude"])
        out["note"] = (
            f"{len(unreadable)} event(s) have an unreadable type code in the source and are kept "
            f"as earthquakes; the largest is M{top['magnitude']} on {top['time'][:10]}"
        )
    return out
