"""Earth twin, round 3 (docs/earth-twin.md): global temperature, the forced two-layer hindcast,
ERA5 monthly anomaly maps, the SCEDC regional catalogue, b-value stability and Omori–Utsu.

Every provider answer here is a FIXTURE built in this file (a monthly CSV, an IGCC forcing table,
Blosc/Zarr chunks, an SCEDC catalogue) in the providers' documented formats, except two RECORDED
vectors: the 169-byte latitude and 192-byte longitude coordinate chunks of the WeatherBench 2
ERA5 Zarr store (public data, captured 2026-12-22), kept to prove the decoder reads real c-blosc
output. The live checks at the end run only with ``EARTH_LIVE=1`` and contact the real hosts.
"""

from __future__ import annotations

import array
import base64
import json
import math
import random
import struct
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from tests.test_earth import LIVE, EarthEnv, FakeFetcher, earth_env, live_service  # noqa: F401
from vector.earth import (
    EARTH_HOSTS,
    LAYERS,
    EarthError,
    EarthService,
    blosc,
    ebm,
    era5,
    omori,
    scedc,
    seismic,
)
from vector.earth import globaltemp as gt
from vector.tools import builtin_tools

# ---- Blosc / LZ4 --------------------------------------------------------------------------

LAT_CHUNK = base64.b64decode(  # RECORDED: WeatherBench 2 ERA5 64x32 latitude/0 (public data)
    "AgExCAABAAAAAQAAqQAAABQAAACRAAAA8BECAQD/AQAAAAAA/wH/+/4HBwUC/wED/gAAAAIBAAD+AhkAEQABAFL/"
    "AP///wkABBMAAggAEf8fAA8gAET3Nsxk/JMsiLjoGEjvUK8f34CA4CCvUPBHGOi4iCyU/GPMVVRSUVBNSkdFQj45"
    "MywgBgYgLDM5PkJFR0pNUFFSVFXAwMDAwAUAFkABAFBAQEBAQA=="
)
LON_CHUNK = base64.b64decode(  # RECORDED: WeatherBench 2 ERA5 64x32 longitude/0 (public data)
    "AgExCAACAAAAAgAAwAAAABQAAACoAAAAFgABAB//CwACBAIAEf8DAA8CAAkPQADj/3aAgOCAIOCwgFAg7+BIsBiA"
    "6FC4IIjvLOCUSPywZBjMgDTonFAEuGwg04g876QshuA6lO5IovxWsApkvhhyzCYAFiYwNjxAQ0ZJTE5QUlNVVldZ"
    "WlxdXmBgYWJiY2RlZWZnZ2hpamprbGxtbm5vcHBwcXFxcnJyc3N0dHR1dXV2AEBAQEBABQAiUEBAQEBA"
)


def lz4_literals(data: bytes) -> bytes:
    """FIXTURE encoder: one LZ4 sequence holding only literals (a valid LZ4 block)."""
    n = len(data)
    if n < 15:
        return bytes([n << 4]) + data
    rest = n - 15
    ext = b"\xff" * (rest // 255) + bytes([rest % 255])
    return b"\xf0" + ext + data


def shuffle(block: bytes, typesize: int) -> bytes:
    nelem = len(block) // typesize
    body = nelem * typesize
    out = bytearray()
    for j in range(typesize):
        out += block[j:body:typesize]
    return bytes(out + block[body:])


def blosc_frame(raw: bytes, typesize: int, blocksize: int, *, do_shuffle: bool = True) -> bytes:
    """FIXTURE: a Blosc 1 frame (LZ4 codec), split streams except the leftover block; even
    streams stored raw, odd ones as literal-only LZ4."""
    nbytes = len(raw)
    nblocks = -(-nbytes // blocksize)
    flags = (1 << 5) | (1 if do_shuffle else 0)
    blocks = []
    for k in range(nblocks):
        block = raw[k * blocksize : (k + 1) * blocksize]
        leftover = len(block) < blocksize
        if do_shuffle:
            block = shuffle(block, typesize)
        nstreams = 1 if leftover else typesize
        ssize = len(block) // nstreams
        out = bytearray()
        for j in range(nstreams):
            s = block[j * ssize : (j + 1) * ssize]
            enc = s if j % 2 == 0 and not leftover else lz4_literals(s)
            out += struct.pack("<i", len(enc)) + enc
        blocks.append(bytes(out))
    start = 16 + 4 * nblocks
    starts, pos = [], start
    for b in blocks:
        starts.append(pos)
        pos += len(b)
    header = bytes([2, 1, flags, typesize]) + struct.pack("<III", nbytes, blocksize, pos)
    return header + struct.pack(f"<{nblocks}i", *starts) + b"".join(blocks)


def stored_frame(raw: bytes, typesize: int) -> bytes:
    """FIXTURE: a Blosc 1 frame stored without compression (the memcpy flag)."""
    return (
        bytes([2, 1, 0x02, typesize]) + struct.pack("<III", len(raw), len(raw), 16 + len(raw)) + raw
    )


def test_lz4_block_literals_and_overlapping_match() -> None:
    # literals "abc", then a match of length 7 at offset 3 (overlapping), then literals "xy"
    block = bytes([0x33]) + b"abc" + struct.pack("<H", 3) + bytes([0x20]) + b"xy"
    assert blosc.lz4_block(block, 12) == b"abcabcabcaxy"
    assert blosc.lz4_block(lz4_literals(b"q" * 300), 300) == b"q" * 300
    with pytest.raises(blosc.BloscError):
        blosc.lz4_block(bytes([0x13]) + b"a" + struct.pack("<H", 5), 10)  # offset past the start
    with pytest.raises(blosc.BloscError):
        blosc.lz4_block(lz4_literals(b"abcd"), 5)  # size mismatch


def test_blosc_frames_split_shuffle_leftover_and_refusals() -> None:
    values = array.array("f", [math.sin(i / 7.0) * 100 + 250 for i in range(1000)])
    raw = values.tobytes()
    # 4000 bytes in blocks of 1536: two split blocks and a short leftover block
    frame = blosc_frame(raw, 4, 1536)
    assert blosc.decompress(frame) == raw
    assert blosc.decompress(blosc_frame(raw, 4, 4096, do_shuffle=False)) == raw
    assert blosc.decompress(stored_frame(raw, 4)) == raw
    bad = bytearray(frame)
    bad[2] |= 0x04  # bit shuffle
    with pytest.raises(blosc.BloscError, match="bit shuffle"):
        blosc.decompress(bytes(bad))
    bad = bytearray(frame)
    bad[2] = (bad[2] & 0x1F) | (4 << 5)  # zstd codec
    with pytest.raises(blosc.BloscError, match="codec"):
        blosc.decompress(bytes(bad))
    with pytest.raises(blosc.BloscError, match="header says"):
        blosc.decompress(frame[:-1])
    with pytest.raises(blosc.BloscError, match="exceeds"):
        blosc.decompress(frame, max_bytes=100)


def test_blosc_decodes_recorded_provider_chunks() -> None:
    lat = array.array("d", blosc.decompress(LAT_CHUNK))
    lon = array.array("d", blosc.decompress(LON_CHUNK))
    assert len(lat) == 32 and len(lon) == 64
    assert all(abs(a - b) < 1e-9 for a, b in zip(lat, era5.latitudes(), strict=True))
    assert all(abs(a - b) < 1e-9 for a, b in zip(lon, era5.longitudes(), strict=True))


# ---- ERA5 layout ---------------------------------------------------------------------------


def zmetadata(which: str, **override: Any) -> bytes:
    """FIXTURE: the parts of a WeatherBench 2 ``.zmetadata`` that the code checks."""
    exp = era5.EXPECTED_SERIES if which == "series" else era5.EXPECTED_CLIM
    dims = (
        ["time", "longitude", "latitude"]
        if which == "series"
        else ["hour", "dayofyear", "longitude", "latitude"]
    )
    arr = {
        "chunks": exp["chunks"],
        "shape": exp["shape"],
        "compressor": {"id": "blosc", "cname": "lz4", "clevel": 5, "shuffle": 1, "blocksize": 0},
        "dtype": "<f4",
        "order": "C",
        "filters": None,
        "zarr_format": 2,
        **override,
    }
    meta: dict[str, Any] = {
        "2m_temperature/.zarray": arr,
        "2m_temperature/.zattrs": {"_ARRAY_DIMENSIONS": dims, "units": "K"},
    }
    if which == "series":
        meta["time/.zattrs"] = {"units": "hours since 1959-01-01"}
    return json.dumps({"metadata": meta}).encode()


def test_era5_steps_calendar_layout_and_metadata() -> None:
    assert era5.month_steps(1959, 1) == (0, 124)
    assert era5.month_steps(1959, 2) == (124, 236)
    i0, i1 = era5.month_steps(2022, 12)
    assert i1 <= era5.SERIES_LEN and i1 - i0 == 124
    with pytest.raises(era5.Era5Error):
        era5.month_steps(2023, 1)
    assert era5.days_of_year(2016, 3)[0] == 61 and era5.days_of_year(2015, 3)[0] == 60
    assert len(era5.days_of_year(2016, 2)) == 29
    # display layout: row 0 north, column 0 centred on 180°
    field = [float(i * 1000 + j) for i in range(era5.NLON) for j in range(era5.NLAT)]
    disp = era5.to_display(field)
    assert disp[0] == 32 * 1000 + 31  # lon index 32 (180°), lat index 31 (north)
    assert disp[-1] == 31 * 1000 + 0  # lon index 31 (174.375°), lat index 0 (south)
    assert era5.global_mean([288.0] * (era5.NLON * era5.NLAT)) == pytest.approx(288.0)
    # a field equal to cos(lat) has the area mean ≈ π/4 (exact for a continuous sphere)
    cosf = [math.cos(math.radians(la)) for _ in range(era5.NLON) for la in era5.latitudes()]
    assert era5.global_mean(cosf) == pytest.approx(math.pi / 4, abs=2e-3)
    era5.check_metadata(zmetadata("series"), "series")
    era5.check_metadata(zmetadata("climatology"), "climatology")
    with pytest.raises(era5.Era5Error, match="shape"):
        era5.check_metadata(zmetadata("series", shape=[10, 64, 32]), "series")
    with pytest.raises(era5.Era5Error, match="compressor"):
        era5.check_metadata(zmetadata("series", compressor={"id": "zstd"}), "series")
    times = array.array("q", [i * 6 for i in range(200)])
    era5.check_times(times, 0, 0, 124)
    times[50] = 999
    with pytest.raises(era5.Era5Error, match="time coordinate"):
        era5.check_times(times, 0, 0, 101)


def monthly_csv(rows: dict[str, dict[tuple[int, int], float]]) -> bytes:
    """FIXTURE: the datasets/global-temp monthly.csv format."""
    out = ["Source,Year,Mean"]
    for code, series in rows.items():
        for (y, m), v in sorted(series.items()):
            out.append(f"{code},{y}-{m:02d},{v:.4f}")
    return ("\n".join(out) + "\n").encode()


def era5_routes(series_k: float, clim_k: float, hadcrut: dict[tuple[int, int], float]) -> dict:
    cell = era5.NLON * era5.NLAT
    lat_raw = array.array("d", era5.latitudes()).tobytes()
    chunk = array.array("f", [series_k] * (era5.TIME_CHUNK * cell)).tobytes()
    clim = array.array("f", [clim_k] * (4 * 366 * cell)).tobytes()
    times = array.array("q", [6 * i for i in range(era5.TIME_COORD_CHUNK)]).tobytes()
    b = "application/octet-stream"
    return {
        era5.SERIES + ".zmetadata": (zmetadata("series"), b),
        era5.CLIMATOLOGY + ".zmetadata": (zmetadata("climatology"), b),
        era5.SERIES + "latitude/0": (blosc_frame(lat_raw, 8, 256), b),
        era5.SERIES + "time/0": (stored_frame(times, 8), b),
        era5.SERIES + "2m_temperature/0.0.0": (blosc_frame(chunk, 4, 262144), b),
        era5.SERIES + "2m_temperature/1.0.0": (stored_frame(chunk, 4), b),
        era5.CLIMATOLOGY + "2m_temperature/0.0.0.0": (stored_frame(clim, 4), b),
        gt.MONTHLY_URL: (monthly_csv({"GCAG": hadcrut}), "text/plain"),
    }


def test_era5_anomaly_from_fixture_chunks(tmp_path: Path) -> None:
    hadcrut = {(y, m): 0.0 for y in range(1990, 2020) for m in range(1, 13)}
    hadcrut[(1959, 1)] = 0.95
    fetch = FakeFetcher(era5_routes(288.0, 287.0, hadcrut))
    out = EarthService(tmp_path, fetch).era5_anomaly(year=1959, months=[1])
    (f,) = out["frames"]
    assert f["month"] == "1959-01" and f["steps"] == 124
    assert f["global_mean_k"] == pytest.approx(288.0)
    assert f["global_anomaly_k"] == pytest.approx(1.0)
    assert f["hadcrut5_anomaly_k"] == pytest.approx(0.95)
    assert len(f["anomaly_k"]) == era5.NLON * era5.NLAT and set(f["anomaly_k"]) == {1.0}
    names = {c["name"]: c["passed"] for c in out["checks"]}
    assert all(names.values()), out["checks"]
    assert out["provenance"]["kind"] == "reanalysis"
    assert out["grid"]["lon0"] == -180.0
    # a month outside the copy is refused before any request
    with pytest.raises(EarthError) as exc:
        EarthService(tmp_path, fetch).era5_anomaly(year=2023, months=[1])
    assert exc.value.code == "invalid"
    # a damaged chunk is reported as malformed and dropped from the cache
    routes = era5_routes(288.0, 287.0, hadcrut)
    good = routes[era5.SERIES + "2m_temperature/0.0.0"][0]
    routes[era5.SERIES + "2m_temperature/0.0.0"] = (good[:-10], "application/octet-stream")
    with pytest.raises(EarthError) as exc:
        EarthService(tmp_path / "other", FakeFetcher(routes)).era5_anomaly(year=1959, months=[1])
    assert exc.value.code == "malformed"


# ---- global temperature and forcing -------------------------------------------------------


def forcing_csv(total: dict[int, float]) -> bytes:
    """FIXTURE: the IGCC ERF_best_aggregates table (first column the mid-year)."""
    lines = [",CO2,anthro,total,aerosol,volcanic,solar"]
    for y, v in sorted(total.items()):
        lines.append(f"{y}.5,{v * 0.8},{v},{v},0.0,0.0,0.0")
    return ("\n".join(lines) + "\n").encode()


def test_globaltemp_parsers_completeness_and_refusals() -> None:
    body = monthly_csv(
        {
            "GCAG": {(2000, m): 0.5 for m in range(1, 13)} | {(2001, 1): 0.7},
            "GISTEMP": {(2000, m): 0.6 for m in range(1, 13)},
        }
    )
    had = gt.parse_monthly(body, "hadcrut5")
    assert had[(2001, 1)] == pytest.approx(0.7)
    ann = gt.annual(had)
    assert ann["years"] == {2000: pytest.approx(0.5)} and ann["incomplete"] == {2001: 1}
    assert gt.annual(gt.parse_monthly(body, "gistemp"))["years"][2000] == pytest.approx(0.6)
    series, off = gt.rebaseline({2000: 1.0, 2001: 2.0, 2002: 3.0}, (2000, 2001))
    assert off == pytest.approx(1.5) and series[2002] == pytest.approx(1.5)
    with pytest.raises(gt.SeriesError, match="lacks"):
        gt.rebaseline({2000: 1.0}, (2000, 2001))
    with pytest.raises(gt.SeriesError, match="header"):
        gt.parse_monthly(b"a,b,c\n", "hadcrut5")
    with pytest.raises(gt.SeriesError, match="not physical"):
        gt.parse_monthly(b"Source,Year,Mean\nGCAG,2000-01,55\n", "hadcrut5")
    with pytest.raises(gt.SeriesError, match="malformed"):
        gt.parse_monthly(b"Source,Year,Mean\nGCAG,2000-13,0.1\n", "hadcrut5")
    f = gt.parse_forcing(forcing_csv({1750: 0.0, 1751: 0.1}))
    assert f["total"] == {1750: 0.0, 1751: 0.1} and f["anthro"][1751] == pytest.approx(0.1)
    with pytest.raises(gt.SeriesError, match="contiguous"):
        gt.parse_forcing(forcing_csv({1750: 0.0, 1752: 0.1}))
    with pytest.raises(gt.SeriesError, match="column"):
        gt.parse_forcing(b",CO2\n1750.5,0.0\n")


def synthetic_world(lam: float) -> tuple[dict[int, float], dict[tuple[int, int], float]]:
    """FIXTURE: a forcing ramp and 'observations' produced by the two-layer model itself with a
    known λ (no noise), so the fit must recover λ."""
    forcing = {y: 0.0 if y < 1850 else 3.0 * (y - 1850) / 174 for y in range(1750, 2025)}
    means, _ = ebm.two_layer([forcing[y] for y in range(1750, 2025)], lam=lam)
    monthly = {(y, m): means[y - 1750] + 0.3 for y in range(1850, 2025) for m in range(1, 13)}
    return forcing, monthly


def test_two_layer_model_closed_form_and_recovers_known_lambda(tmp_path: Path) -> None:
    for lam in (0.8, 1.13, 2.0):
        _, ends = ebm.two_layer([3.7] * 200, lam=lam, substeps=48)
        for t in (1, 10, 100, 200):
            cf = ebm.two_layer_step_response(3.7, t, lam=lam)
            assert ends[t - 1] == pytest.approx(cf["T"], abs=1e-4)
            assert cf["a_f"] + cf["a_s"] == pytest.approx(1.0)
    # the CMIP5-mean parameters give fast/slow times near Geoffroy et al. (2013): ~4 and ~250 yr
    cf = ebm.two_layer_step_response(1.0, 1.0, lam=ebm.GEOFFROY_LAMBDA)
    assert 3 < cf["tau_f"] < 5 and 200 < cf["tau_s"] < 300
    forcing, monthly = synthetic_world(1.3)
    obs = gt.annual(monthly)["years"]
    out = ebm.hindcast_forced(forcing, obs, fit_years=(1850, 1990), test_years=(1991, 2024))
    assert out["lambda_w_m2_k"] == pytest.approx(1.3, abs=2e-3)
    assert out["hindcast"]["rmse"] < 1e-3 and out["fit"]["rmse"] < 1e-3
    assert out["implied_ecs_k"] == pytest.approx(3.93 / 1.3, abs=0.01)
    with pytest.raises(ValueError, match="forcing covers"):
        ebm.hindcast_forced(forcing, obs, fit_years=(1850, 1990), test_years=(1991, 2030))
    # the service runs the same fit from the two FIXTURE tables
    fetch = FakeFetcher(
        {
            gt.MONTHLY_URL: (monthly_csv({"GCAG": monthly}), "text/plain"),
            gt.FORCING_URL: (forcing_csv(forcing), "text/plain"),
        }
    )
    d = EarthService(tmp_path, fetch).climate_hindcast()
    assert d["lambda_w_m2_k"] == pytest.approx(1.3, abs=2e-3)
    checks = {c["name"].split(" (")[0]: c["passed"] for c in d["checks"]}
    assert checks["two-layer integration reproduces the closed-form step response"] is True
    assert checks["IGCC anthropogenic ERF in 2024"] is False  # the fixture is not the real table
    assert d["provenance"]["kind"] == "model" and d["provenance"]["requests"] == 2


def test_global_temperature_service_from_fixture(tmp_path: Path) -> None:
    had = {(y, m): 0.01 * (y - 1900) for y in range(1850, 2025) for m in range(1, 13)}
    gis = {(y, m): 0.01 * (y - 1900) + 0.1 for y in range(1880, 2025) for m in range(1, 13)}
    gis[(2025, 1)] = 1.2  # an incomplete current year is listed, never filled
    fetch = FakeFetcher(
        {gt.MONTHLY_URL: (monthly_csv({"GCAG": had, "GISTEMP": gis}), "text/plain")}
    )
    d = EarthService(tmp_path, fetch).global_temperature(dataset="gistemp", baseline=(1951, 1980))
    assert d["incomplete_years"] == [{"year": 2025, "months": 1}]
    assert d["annual"]["years"][-1] == 2024
    assert d["annual"]["anomaly"][-1] == pytest.approx(0.01 * (2024 - 1965.5))
    names = {c["name"].split(" (")[0]: c for c in d["checks"]}
    agree = next(c for n, c in names.items() if n.startswith("HadCRUT5 and GISTEMP agree"))
    assert agree["value"] == pytest.approx(0.0, abs=1e-6) and agree["passed"] is True
    assert d["provenance"]["kind"] == "observation"
    with pytest.raises(EarthError):
        EarthService(tmp_path, fetch).global_temperature(dataset="nope")


# ---- SCEDC, b-value stability, Omori–Utsu --------------------------------------------------


def scedc_line(
    t: datetime, mag: float, lat: float, lon: float, et: str = "eq", gt_: str = "l", eid: int = 0
) -> str:
    return (
        f"{t:%Y/%m/%d %H:%M:%S}.{t.microsecond // 10000:02d} {et}  {gt_} {mag:4.2f} l "
        f"{lat:9.3f} {lon:9.3f}  10.0 A {30000000 + eid}   30 1000"
    )


def scedc_fixture(seed: int = 3) -> tuple[bytes, datetime]:
    """FIXTURE: a synthetic year in the SCEDC format: background events far from the mainshock,
    an M6.5 mainshock on day 100 and an Omori sequence (c = 0.05 d, p = 1.1) with GR magnitudes."""
    rng = random.Random(seed)  # noqa: S311 - a reproducible fixture, not a secret
    lines = [
        "###########################################",
        "#YYY/MM/DD HH:mm:SS.ss ET GT MAG  M    LAT     LON     DEPTH Q  EVID     NPH NGRM",
    ]
    t0 = datetime(2010, 1, 1, tzinfo=UTC)
    main = t0 + timedelta(days=100, hours=3)
    events = []
    bg = seismic.synthetic_catalogue(b=1.0, n=600, mc=1.5, seed=seed)
    for m in bg:
        t = t0 + timedelta(seconds=rng.uniform(0, 364 * 86400))
        events.append((t, m, 33.0 + rng.uniform(0, 0.5), -116.0 + rng.uniform(0, 0.5)))
    times = omori.synthetic_sequence(c=0.05, p=1.1, n=1500, start=0.0, end=200.0, seed=seed)
    mags = seismic.synthetic_catalogue(b=1.0, n=1500, mc=1.5, seed=seed + 1)
    for dt, m in zip(times, mags, strict=True):
        t = main + timedelta(days=max(dt, 1e-6))
        events.append(
            (t, min(m, 6.0), 35.7 + rng.uniform(-0.1, 0.1), -117.6 + rng.uniform(-0.1, 0.1))
        )
    events.append((main, 6.5, 35.7, -117.6))
    events.sort()
    lines += [scedc_line(*e, eid=k) for k, e in enumerate(events)]
    lines.append(scedc_line(t0 + timedelta(days=5), 2.0, 34.0, -117.0, et="qb"))
    lines.append(scedc_line(t0 + timedelta(days=6), 4.0, 31.0, -119.0, gt_="r"))
    lines.append("2010/13/40 garbage line")
    lines.append("### Number of rows returned: n")
    return ("\n".join(lines) + "\n").encode(), main


def test_scedc_parser_counts_what_it_skips() -> None:
    body, main = scedc_fixture()
    d = scedc.parse(body)
    assert len(d["events"]) == 600 + 1500 + 1
    assert d["skipped"] == {"event type qb": 1, "geographic type r": 1, "malformed": 1}
    top = max(d["events"], key=lambda e: e["magnitude"])
    assert top["magnitude"] == 6.5 and abs(top["time_ms"] - main.timestamp() * 1000) < 20
    assert d["events"] == sorted(d["events"], key=lambda e: e["time_ms"])
    assert scedc.distance_km(0, 0, 0, 1) == pytest.approx(111.19, abs=0.01)
    with pytest.raises(scedc.CatalogueError):
        scedc.parse(b"# only comments\n")
    with pytest.raises(scedc.CatalogueError):
        scedc.catalogue_url(1900)


def test_mc_by_b_value_stability_on_an_incomplete_fixture() -> None:
    """FIXTURE: complete above M3.0 (b = 1), thinned below; MBS must land at or just above 3.0."""
    mags = seismic.synthetic_catalogue(b=1.0, n=5000, mc=3.0, seed=7)
    mags += [2.5] * 60 + [2.6] * 110 + [2.7] * 190 + [2.8] * 330 + [2.9] * 500
    gr = seismic.gutenberg_richter(mags, mc_rule="mbs")
    assert 3.0 <= gr["completeness_magnitude"] <= 3.3, gr["mc_stability"]["table"][:8]
    assert gr["mc_method"].startswith("b-value stability")
    assert abs(gr["b"] - 1.0) <= 3 * gr["b_sigma"]
    rows = gr["mc_stability"]["table"]
    assert rows[0]["mc"] == 2.5 and rows[0]["stable"] is False
    # a catalogue too small for any stable trial falls back to maximum curvature, with a warning
    small = seismic.gutenberg_richter(mags[:40], mc_rule="mbs")
    assert small["mc_method"].startswith("maximum curvature")
    assert any("stability found no" in w for w in small["warnings"])
    with pytest.raises(seismic.SeismicError):
        seismic.gutenberg_richter(mags, mc_rule="other")


def test_omori_utsu_recovers_known_parameters() -> None:
    """FIXTURE sequences with known (c, p): the MLE recovers p within 3σ."""
    for c, p, seed in ((0.05, 1.1, 1), (0.5, 0.9, 2), (0.01, 1.3, 3), (0.1, 1.0, 4)):
        ts = omori.synthetic_sequence(c=c, p=p, n=3000, start=0.0, end=100.0, seed=seed)
        r = omori.fit(ts, 0.0, 100.0)
        assert abs(r["p"] - p) <= 3 * r["sigma"]["p"], (p, r)
        assert r["ks_distance"] < r["ks_critical_5pct"]
        # K is the closed-form maximum n / A(c, p) (from the rounded c and p: rel 1e-3)
        k_hat = 3000 / omori._integral(r["c_days"], r["p"], 0.0, 100.0)
        assert r["K"] == pytest.approx(k_hat, rel=1e-3)

    with pytest.raises(omori.OmoriError, match="at least 10"):
        omori.fit([0.5, 1.0], 0.0, 10.0)
    with pytest.raises(omori.OmoriError):
        omori.fit([1.0] * 20, 5.0, 1.0)
    # the p = 1 integral is the logarithm (continuity with p → 1)
    assert omori._integral(0.1, 1.0, 0.0, 10.0) == pytest.approx(
        omori._integral(0.1, 1.0 + 1e-7, 0.0, 10.0), rel=1e-5
    )


def test_regional_catalogue_with_aftershocks_from_fixture(tmp_path: Path) -> None:
    body, _ = scedc_fixture()
    url = scedc.catalogue_url(2010)
    fetch = FakeFetcher({url: (body, "binary/octet-stream")})
    d = EarthService(tmp_path, fetch).regional_catalogue(
        year=2010, aftershocks=True, omori_start_days=0.0, omori_min_magnitude=1.5
    )
    assert d["count"] == 2101 and d["max_magnitude"] == 6.5
    gr = d["gutenberg_richter"]
    assert abs(gr["b"] - 1.0) <= 3 * gr["b_sigma"]
    a = d["aftershocks"]
    assert a["mainshock"]["magnitude"] == 6.5 and a["count"] == 1500
    o = a["omori"]
    assert abs(o["p"] - 1.1) <= 3 * o["sigma"]["p"], o
    assert o["kind"] == "model" and o["min_magnitude_rule"] == "given by the caller"
    assert len(a["observed_rate"]) == 20 and len(a["fitted_rate"]) == 40
    checks = {c["name"]: c["passed"] for c in d["checks"]}
    assert checks["Omori–Utsu p of the aftershock sequence"] is True
    assert d["provenance"]["kind"] == "observation" and d["returned"] <= 2000
    # a box keeps only the events inside it
    boxed = EarthService(tmp_path, fetch).regional_catalogue(
        year=2010, box=(32.9, 33.6, -116.1, -115.4)
    )
    assert boxed["count"] == 600


# ---- registry, tools, Guardian ------------------------------------------------------------


def test_round3_registry_tools_and_scopes(earth_env: EarthEnv) -> None:  # noqa: F811
    assert {
        "raw.githubusercontent.com",
        "storage.googleapis.com",
        "scedc-pds.s3.amazonaws.com",
    } <= EARTH_HOSTS
    assert LAYERS["era5_monthly"].kind == "reanalysis"
    assert LAYERS["global_temperature"].kind == "observation"
    tools = {t.definition.id: t for t in builtin_tools() if t.definition.category == "earth"}
    assert len(tools) == 13
    for tid in (
        "earth.global_temperature",
        "earth.climate_hindcast",
        "earth.reanalysis_anomaly",
        "earth.regional_catalogue",
    ):
        d = tools[tid].definition
        assert d.risk == 2 and d.required_capabilities == ("net.fetch",)
    era = tools["earth.reanalysis_anomaly"]
    from vector.tools.base import ToolContext
    from vector.tools.earth import Era5Args

    hosts = [h for _, h in era.scopes(Era5Args(), ToolContext())]
    assert hosts == ["storage.googleapis.com", "raw.githubusercontent.com"]
    assert [h for _, h in era.scopes(Era5Args(compare_hadcrut5=False), ToolContext())] == [
        "storage.googleapis.com"
    ]
    # an agent waits for the owner's approval; invalid arguments are refused before anything runs
    rec = earth_env.run("earth.regional_catalogue", {"year": 2019}, actor="agent:test")
    assert rec.status == "awaiting_approval"
    bad = earth_env.run("earth.reanalysis_anomaly", {"year": 2023})
    assert bad.status == "refused"
    bad = earth_env.run("earth.regional_catalogue", {"year": 2019, "south": 33})
    assert bad.status == "refused"


def test_round3_api_routes(client: Any, auth: dict[str, str]) -> None:
    for route in ("global-temperature", "climate-hindcast", "era5-anomaly", "regional-catalogue"):
        assert client.post(f"/api/v1/earth/{route}", json={}).status_code == 401
    r = client.post("/api/v1/earth/climate-hindcast", headers=auth, json={"fit_end_year": 2030})
    assert r.status_code == 422
    r = client.post("/api/v1/earth/era5-anomaly", headers=auth, json={"year": 1950})
    assert r.status_code == 422


def test_gutenberg_tool_accepts_the_stability_rule(earth_env: EarthEnv) -> None:  # noqa: F811
    rec = earth_env.run(
        "earth.gutenberg_richter",
        {"synthetic": {"b": 1.0, "n": 3000, "mc": 3.0, "seed": 2}, "mc_rule": "mbs"},
    )
    assert rec.status == "completed", rec.error
    out = rec.result["output"]
    assert out["data"]["mc_method"].startswith("b-value stability")
    assert out["kind"] == "model on FIXTURE input"


# ---- live checks (real hosts; run with EARTH_LIVE=1) ----------------------------------------


@pytest.mark.skipif(not LIVE, reason="live network check; set EARTH_LIVE=1")
def test_live_global_temperature_matches_published_values(tmp_path: Path) -> None:
    d = live_service(tmp_path).global_temperature()
    assert all(c["passed"] for c in d["checks"]), d["checks"]
    assert d["provenance"]["origin"] == "network"


@pytest.mark.skipif(not LIVE, reason="live network check; set EARTH_LIVE=1")
def test_live_climate_hindcast_with_igcc_forcing(tmp_path: Path) -> None:
    d = live_service(tmp_path).climate_hindcast()
    passed = {c["name"].split(" (")[0]: c["passed"] for c in d["checks"]}
    assert all(v is not False for v in passed.values()), d["checks"]
    assert 0.5 < d["lambda_w_m2_k"] < 2.5 and not d["lambda_at_search_bound"]
    assert d["hindcast"]["rmse"] < d["hindcast"]["rmse_linear_trend"]


@pytest.mark.skipif(not LIVE, reason="live network check; set EARTH_LIVE=1")
def test_live_era5_anomaly_agrees_with_hadcrut5(tmp_path: Path) -> None:
    d = live_service(tmp_path).era5_anomaly(year=2016)
    assert len(d["frames"]) == 12
    assert all(c["passed"] for c in d["checks"]), d["checks"]


@pytest.mark.skipif(not LIVE, reason="live network check; set EARTH_LIVE=1")
def test_live_scedc_ridgecrest_aftershocks(tmp_path: Path) -> None:
    d = live_service(tmp_path).regional_catalogue(year=2019, aftershocks=True)
    a = d["aftershocks"]
    assert a["mainshock"]["magnitude"] == pytest.approx(7.1)
    assert a["mainshock"]["time"].startswith("2019-07-06T03:19")
    assert 0.9 <= a["omori"]["p"] <= 1.5 and a["omori"]["n"] >= 100
    assert 0.8 <= d["gutenberg_richter"]["b"] <= 1.2
