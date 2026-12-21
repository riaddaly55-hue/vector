"""USGS real-time earthquake feeds (GeoJSON summary format).

Feed URL: ``https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/<feed>.geojson``, where
``<feed>`` is a magnitude class (``significant``, ``4.5``, ``2.5``, ``1.0``, ``all``) and a
period (``hour``, ``day``, ``week``, ``month``). Each feature carries ``properties.mag``,
``properties.time`` (epoch milliseconds, UTC), ``properties.place``, ``properties.url`` and
``geometry.coordinates = [longitude, latitude, depth_km]``. Values are copied as reported;
events without a valid magnitude or position are skipped and counted, never filled in.
"""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from typing import Any, Literal

BASE_URL = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary"
Magnitude = Literal["significant", "4.5", "2.5", "1.0", "all"]
Period = Literal["hour", "day", "week", "month"]
MAX_EVENTS = 2000


class FeedError(ValueError):
    pass


# 2100-01-01T00:00:00Z: rejects absurd timestamps before datetime conversion overflows
MAX_TIME_MS = 4_102_444_800_000


def feed_url(magnitude: str, period: str) -> str:
    return f"{BASE_URL}/{magnitude}_{period}.geojson"


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    f = float(v)
    return f if math.isfinite(f) else None


# physically possible magnitudes; anything else in a feed is refused (it would also drive the
# frequency-magnitude binning loop)
MAG_MIN, MAG_MAX = -3.0, 10.5


def parse(body: bytes, *, limit: int = MAX_EVENTS) -> dict[str, Any]:
    try:
        doc = json.loads(body)
    except ValueError as exc:
        raise FeedError("the USGS feed is not valid JSON") from exc
    if not isinstance(doc, dict) or doc.get("type") != "FeatureCollection":
        raise FeedError("the USGS feed is not a GeoJSON FeatureCollection")
    features = doc.get("features")
    if not isinstance(features, list):
        raise FeedError("the USGS feed has no feature list")
    raw_meta = doc.get("metadata")
    meta: dict[str, Any] = raw_meta if isinstance(raw_meta, dict) else {}
    events: list[dict[str, Any]] = []
    skipped = 0
    for f in features:
        props = f.get("properties") if isinstance(f, dict) else None
        geom = f.get("geometry") if isinstance(f, dict) else None
        coords = geom.get("coordinates") if isinstance(geom, dict) else None
        if not isinstance(props, dict) or not isinstance(coords, list) or len(coords) < 2:
            skipped += 1
            continue
        lon, lat = _num(coords[0]), _num(coords[1])
        depth = _num(coords[2]) if len(coords) > 2 else None
        mag, t = _num(props.get("mag")), _num(props.get("time"))
        if (
            lon is None
            or lat is None
            or mag is None
            or t is None
            or not (0 <= t <= MAX_TIME_MS)
            or not (MAG_MIN <= mag <= MAG_MAX)
            or not (-180 <= lon <= 180 and -90 <= lat <= 90)
        ):
            skipped += 1
            continue
        url = props.get("url")
        events.append(
            {
                "id": str(f.get("id") or "")[:40],
                "time": datetime.fromtimestamp(t / 1000.0, UTC).isoformat().replace("+00:00", "Z"),
                "time_ms": int(t),
                "magnitude": mag,
                "magnitude_type": str(props.get("magType") or "")[:8] or None,
                "place": str(props.get("place") or "")[:200],
                "latitude": lat,
                "longitude": lon,
                "depth_km": depth,
                "status": str(props.get("status") or "")[:20] or None,
                "tsunami_flag": bool(props.get("tsunami")),
                "url": url[:300]
                if isinstance(url, str) and url.startswith("https://earthquake.usgs.gov/")
                else None,
            }
        )
    events.sort(key=lambda e: e["time_ms"])
    total = len(events)
    all_mags = [e["magnitude"] for e in events]
    types: dict[str, int] = {}
    for e in events:
        k = e["magnitude_type"] or "unknown"
        types[k] = types.get(k, 0) + 1
    events = events[-limit:]
    generated = _num(meta.get("generated"))
    return {
        "title": str(meta.get("title") or "")[:200],
        "generated": datetime.fromtimestamp(generated / 1000.0, UTC)
        .isoformat()
        .replace("+00:00", "Z")
        if generated is not None
        else None,
        "count": total,
        "returned": len(events),
        "skipped": skipped,
        "max_magnitude": max(all_mags) if all_mags else None,
        "magnitude_types": dict(sorted(types.items(), key=lambda kv: -kv[1])[:12]),
        "events": events,
        "_magnitudes": all_mags,  # every valid event, for the b-value; removed by the service
    }
