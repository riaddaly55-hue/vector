"""Sensor engineering tools (``vector.sensors``; Directive #6 M4).

All R0, ``sensor.model``: pure computation on validated, bounded input. No device is read.
Methods, checks and limits: docs/sensors.md.
"""

from __future__ import annotations

import asyncio
import math
import threading
from collections.abc import Awaitable, Callable
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, Field, StringConstraints, model_validator

from vector.tools.base import Args, Out, Tool, ToolContext, define
from vector.tools.models import Limits, ToolError

CAP = "sensor.model"
Num = Annotated[float, Field(allow_inf_nan=False)]
Name = Annotated[str, StringConstraints(min_length=1, max_length=40, strip_whitespace=True)]
Key = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_]{2,24}$")]
NOTE = "Model, not a measurement: no sensor is connected."
# two at a time; each ends by itself before the service stops waiting for it (kernel.budget), so a
# slot is never held by a calculation nobody waits for
_BUSY = threading.BoundedSemaphore(2)


class SensorOut(Out):
    tool: str
    data: dict[str, Any]
    text: str


def _f(lo: float, hi: float, default: Any = ..., doc: str | None = None) -> Any:
    return Field(default, ge=lo, le=hi, description=doc)


Coord = Annotated[float, Field(ge=-1000, le=1000, allow_inf_nan=False)]
Xyz = tuple[Coord, Coord, Coord]
Size = Annotated[float, Field(gt=0, le=1000, allow_inf_nan=False)]
Reading = Annotated[float, Field(ge=-1e9, le=1e9, allow_inf_nan=False)]
Vec = tuple[Reading, Reading, Reading]


def _whole(x: float) -> str:
    """Three figures, written out with separators: 4,450,000."""
    return f"{float(f'{x:.3g}'):,.0f}" if x >= 1000 else f"{x:.3g}"


def _part(key: str | None, kind: str) -> dict[str, float]:
    """Library values of a part, after checking that it is of the right kind."""
    if key is None:
        return {}
    from vector.sensors.library import BY_KEY, search

    s = BY_KEY.get(key)
    if s is None or s.kind != kind:
        names = ", ".join(x.key for x in search(kind))
        raise ValueError(f"no {kind} sensor {key!r} in the library; there are: {names}")
    return dict(s.spec)


def _need(v: dict[str, float], a: Args, *names: str) -> dict[str, float]:
    """The caller's numbers over the library's; names what is still missing."""
    out = {n: getattr(a, n) if getattr(a, n, None) is not None else v.get(n) for n in names}
    gone = [n for n, x in out.items() if x is None]
    if gone:
        raise ValueError(f"give {', '.join(gone)} (or a part from the library that has them)")
    return out  # type: ignore[return-value]


def _clean(x: Any) -> Any:
    """Plain JSON numbers of six significant digits; no infinities."""
    if isinstance(x, dict):
        return {k: _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    if hasattr(x, "tolist"):
        return _clean(x.tolist())
    if isinstance(x, bool) or x is None or isinstance(x, (int, str)):
        return x
    if not math.isfinite(x):
        return None
    return float(f"{x:.6g}")


def _deg(v: float | None) -> str:
    return "–" if v is None else f"{v:.1f}°"


def _si(v: float | None, unit: str) -> str:
    if v is None:
        return "–"
    for s, k in (("k", 1e3), ("", 1.0), ("m", 1e-3), ("µ", 1e-6), ("n", 1e-9)):
        if abs(v) >= k:
            return f"{v / k:.3g} {s}{unit}"
    return f"{v:.3g} {unit}"


# ---- library


class LibraryArgs(Args):
    kind: (
        Literal[
            "camera",
            "thermal",
            "tof",
            "lidar",
            "ultrasonic",
            "radar",
            "temperature",
            "humidity",
            "pressure",
            "gas",
            "particles",
            "imu",
            "magnetometer",
            "current",
            "vibration",
        ]
        | None
    ) = None
    text: str = Field("", max_length=60, description="words in the name, maker or note")


def _library(a: LibraryArgs) -> tuple[dict[str, Any], str]:
    from vector.sensors.library import KINDS, SENSORS, STATUS, UNITS, search

    found = search(a.kind, a.text)
    rows = [
        {
            "key": s.key,
            "name": s.name,
            "maker": s.maker,
            "kind": s.kind,
            "note": s.note,
            "spec": [{"name": k, "value": v, "unit": UNITS[k]} for k, v in s.spec.items()],
        }
        for s in found
    ]
    names = ", ".join(s.name for s in found[:6]) + ("…" if len(found) > 6 else "")
    text = f"{len(found)} of {len(SENSORS)} sensors" + (f": {names}" if found else "")
    return {"parts": rows, "kinds": list(KINDS), "status": STATUS}, f"{text}. Values: {STATUS}."


# ---- camera


class CameraArgs(Args):
    part: Key | None = None
    width: int | None = Field(None, ge=1, le=20000)
    height: int | None = Field(None, ge=1, le=20000)
    pixel_um: Num | None = _f(0.3, 100, None)
    focal_mm: Num | None = _f(0.2, 5000, None)
    f_number: Num | None = _f(0.5, 64, None)
    distortion: tuple[Annotated[float, Field(ge=-5, le=5, allow_inf_nan=False)], ...] = Field(
        (), max_length=5, description="k1, k2, p1, p2, k3 (Brown-Conrady, OpenCV order)"
    )
    distance_m: Num = _f(0.01, 1e5, 2.0)
    target_m: Num = _f(1e-5, 1e4, 0.1, "size of the thing to be seen")
    lux: Num = _f(1e-4, 2e5, 300.0)
    exposure_ms: Num = _f(1e-4, 1e4, 10.0)
    speed_mps: Num = _f(0, 1e4, 0.0, "speed of the scene across the image")
    quantum_efficiency: Num = _f(0.01, 1, 0.6)
    read_noise_e: Num = _f(0, 1000, 3.0)
    full_well_e: Num = _f(100, 1e7, 8000.0)


def _camera(a: CameraArgs) -> tuple[dict[str, Any], str]:
    import numpy as np

    from vector.sensors import camera as cam

    v = _need(_part(a.part, "camera"), a, "width", "height", "pixel_um", "focal_mm", "f_number")
    c = cam.from_lens(int(v["width"]), int(v["height"]), v["focal_mm"], v["pixel_um"], a.distortion)
    fov = cam.field_of_view(c)
    if any(x is None for x in fov.values()):
        raise ValueError(
            "this distortion folds the image back before its corner is reached "
            f"(at {cam.monotonic_radius(c.dist):.2f} times the focal length); use smaller terms"
        )
    dof = cam.depth_of_field(v["focal_mm"], v["f_number"], v["pixel_um"], a.distance_m)
    gsd = a.distance_m * v["pixel_um"] / v["focal_mm"] / 1000
    signal = cam.exposure(
        v["pixel_um"], v["f_number"], a.lux, a.exposure_ms / 1000, a.quantum_efficiency
    )
    kept = min(signal, a.full_well_e)
    ratio = float(cam.snr(kept, a.read_noise_e))
    blur = a.speed_mps * a.exposure_ms / 1000 / gsd
    airy = 2.44 * 0.55 * v["f_number"] / v["pixel_um"]
    # the image of a square grid through the lens
    lim = [math.tan(math.radians(fov[k] or 0) / 2) for k in ("horizontal", "vertical")]
    s = np.linspace(-1, 1, 41)
    lines = []
    for k in np.linspace(-1, 1, 9):
        for p in ((np.full(41, k), s), (s, np.full(41, k))):
            xy = np.stack([p[0] * lim[0], p[1] * lim[1]], -1)
            uv = cam.distort(xy, c.dist) * [c.fx, c.fy] + [c.cx, c.cy]
            lines.append(uv.round(1).tolist())
    lux = np.geomspace(0.01, 1e5, 60)
    curve = [
        float(
            cam.snr(
                min(
                    cam.exposure(
                        v["pixel_um"],
                        v["f_number"],
                        float(x),
                        a.exposure_ms / 1000,
                        a.quantum_efficiency,
                    ),
                    a.full_well_e,
                ),
                a.read_noise_e,
            )
        )
        for x in lux
    ]
    data = {
        "fov_deg": fov,
        "intrinsics": {"fx": c.fx, "fy": c.fy, "cx": c.cx, "cy": c.cy},
        "width": c.width,
        "height": c.height,
        "footprint_m": [gsd * c.width, gsd * c.height],
        "gsd_mm": gsd * 1000,
        "pixels_on_target": a.target_m / gsd,
        "depth_of_field": dof,
        "electrons": signal,
        "saturated": signal > a.full_well_e,
        "snr_db": 20 * math.log10(max(ratio, 1e-9)),
        "motion_blur_px": blur,
        "airy_disc_px": airy,
        "grid": lines,
        "snr_curve": {"lux": lux, "snr_db": 20 * np.log10(np.maximum(curve, 1e-9))},
        "dynamic_range_db": 20 * math.log10(a.full_well_e / max(a.read_noise_e, 0.29)),
    }
    far = "infinity" if dof["far_m"] is None else _si(dof["far_m"], "m")
    text = (
        f"Field of view {_deg(fov['horizontal'])} × {_deg(fov['vertical'])}. At {a.distance_m:g} m "
        f"one pixel covers {gsd * 1000:.3g} mm, so {a.target_m:g} m spans "
        f"{a.target_m / gsd:.0f} pixels; sharp from {_si(dof['near_m'], 'm')} to {far}. "
        f"In {a.lux:g} lux with {a.exposure_ms:g} ms: "
        + (
            "overexposed."
            if signal > a.full_well_e
            else f"signal to noise {data['snr_db']:.0f} dB."
        )
    )
    if blur > 1:
        text += f" The motion smears {blur:.1f} pixels."
    return data, text


# ---- thermal


class ThermalArgs(Args):
    part: Key | None = None
    width: int | None = Field(None, ge=1, le=10000)
    height: int | None = Field(None, ge=1, le=10000)
    h_fov_deg: Num | None = _f(0.1, 170, None)
    netd_mk: Num | None = _f(0.1, 5000, None)
    f_number: Num | None = _f(0.5, 10, None, "aperture the NETD belongs to")
    lens_f_number: Num | None = _f(0.5, 10, None, "aperture actually used")
    band_um: tuple[
        Annotated[float, Field(ge=0.7, le=50)], Annotated[float, Field(ge=0.7, le=50)]
    ] = (8.0, 14.0)
    frames: int = Field(1, ge=1, le=100000, description="averaged frames")
    target_m: Num = _f(1e-4, 1000, 0.5)
    distance_m: Num = _f(0.01, 1e5, 10.0)
    target_c: Num = _f(-100, 2000, 37.0)
    around_c: Num = _f(-100, 2000, 20.0)
    emissivity: Num = _f(0.05, 1, 0.95)
    air: Num = _f(0.05, 1, 1.0, "transmission of the air over the distance")

    @model_validator(mode="after")
    def _band(self) -> ThermalArgs:
        if self.band_um[1] <= self.band_um[0]:
            raise ValueError("band_um is the shorter and then the longer wavelength")
        return self


def _thermal_library(target_m: float) -> list[dict[str, Any]]:
    """Johnson ranges of every thermal camera of the library for one target, farthest first."""
    from vector.sensors.library import search
    from vector.sensors.thermal import johnson_ranges

    rows: list[dict[str, Any]] = []
    for s in search("thermal"):
        ifov = 2000 * math.tan(math.radians(s.spec["h_fov_deg"]) / 2) / s.spec["width"]
        reach = {f"{k}_m": r for k, r in johnson_ranges(target_m, ifov).items()}
        rows.append({"part": s.key, "name": s.name, **reach})
    return sorted(rows, key=lambda r: -r["recognition_m"])


def _thermal(a: ThermalArgs) -> tuple[dict[str, Any], str]:
    import numpy as np

    from vector.sensors import thermal as th

    others = _thermal_library(a.target_m)
    own = (a.width, a.height, a.h_fov_deg, a.netd_mk, a.f_number)
    part = a.part or (str(others[0]["part"]) if own == (None,) * 5 else None)
    v = _need(_part(part, "thermal"), a, "width", "height", "h_fov_deg", "netd_mk", "f_number")
    ifov = 2000 * math.tan(math.radians(v["h_fov_deg"]) / 2) / v["width"]
    around = a.around_c + 273.15
    netd = th.netd_at(
        v["netd_mk"],
        f_ref=v["f_number"],
        f=a.lens_f_number or v["f_number"],
        t_k=around,
        band=a.band_um,
        frames=a.frames,
    )  # what the air takes is in ``apparent``
    px = th.pixels_on(a.target_m, a.distance_m, ifov)
    shown = th.apparent(a.target_c + 273.15, a.emissivity, around, a.band_um, a.air, around)
    fill = min(1.0, px) ** 2
    diff = (shown - around) * fill
    ratio = abs(diff) / (netd / 1000)
    ranges = th.johnson_ranges(a.target_m, ifov)
    d = np.geomspace(max(0.05, ranges["identification"] / 5), ranges["detection"] * 4, 80)
    chance = {k: [th.johnson_probability(a.target_m, float(x), ifov, k) for x in d] for k in ranges}
    t = np.linspace(-20, 120, 71) + 273.15
    data = {
        "ifov_mrad": ifov,
        "spot_mm": ifov * a.distance_m,
        "netd_mk": netd,
        "pixels_on_target": px,
        "apparent_c": shown - 273.15,
        "contrast_k": diff,
        "signal_to_noise": ratio,
        "ranges_m": ranges,
        "h_fov_deg": v["h_fov_deg"],
        "width": v["width"],
        "height": v["height"],
        "part": part,
        "library": others,
        "probability": {"distance_m": d, **chance},
        "netd_curve": {
            "scene_c": t - 273.15,
            "netd_mk": [
                th.netd_at(
                    v["netd_mk"],
                    f_ref=v["f_number"],
                    f=a.lens_f_number or v["f_number"],
                    t_k=float(x),
                    band=a.band_um,
                    frames=a.frames,
                )
                for x in t
            ],
        },
    }
    text = (
        f"One pixel covers {ifov * a.distance_m:.3g} mm at {a.distance_m:g} m; the target spans "
        f"{px:.2g} pixels. It appears as {shown - 273.15:.1f} °C, {ratio:.0f} times the noise "
        f"({netd:.0f} mK). Half-chance ranges (Johnson): detect {ranges['detection']:.3g} m, "
        f"recognise {ranges['recognition']:.3g} m, identify {ranges['identification']:.3g} m."
    )
    if px < 3:
        text += " Fewer than 3 pixels: the temperature reading is not reliable."
    if ratio < 3:
        text += " It does not stand out from its surroundings: no camera sees it by its heat."
        return data, text
    able = [r for r in others if r["recognition_m"] >= a.distance_m]
    text += (
        f" In the library {len(able)} of {len(others)} thermal cameras can recognise it there: "
        f"{', '.join(r['name'] for r in able)}."
        if able
        else f" No thermal camera of the library can recognise it there; {others[0]['name']} "
        f"reaches farthest, {others[0]['recognition_m']:.3g} m."
    )
    return data, text


# ---- ranging


class RangeArgs(Args):
    method: Literal["tof", "lidar", "ultrasonic", "radar"]
    part: Key | None = Field(None, description="sensor of the library, for its stated reach")
    distance_m: Num = _f(0.02, 1e5, 3.0)
    reflectance: Num = _f(0.005, 1, 0.5, "of the target, tof and lidar")
    # tof
    freq_mhz: Num = _f(0.1, 1000, 20.0, "modulation frequency")
    second_freq_mhz: Num | None = _f(0.1, 1000, None)
    signal_e: Num = _f(10, 1e8, 20000.0, "electrons collected at 1 m from a white target")
    ambient_e: Num = _f(0, 1e9, 5000.0)
    demodulation: Num = _f(0.05, 1, 0.7)
    # lidar
    peak_w: Num = _f(0.01, 1e6, 75.0)
    pulse_ns: Num = _f(0.05, 1000, 5.0)
    aperture_mm: Num = _f(0.5, 1000, 25.0)
    wavelength_nm: Num = _f(400, 2000, 905.0)
    sun_klux: Num = _f(0, 130, 0.0)
    extinction_per_km: Num = _f(0, 100, 0.1, "about 0.1 clear, 4 haze, 20 and more fog")
    limit_snr: Num = _f(1, 100, 5.0)
    h_step_deg: Num = _f(0.001, 10, 0.2)
    v_step_deg: Num = _f(0.001, 30, 2.0)
    # ultrasonic
    freq_khz: Num = _f(15, 1000, 40.0)
    source_db: Num = _f(40, 200, 117.0, "sound pressure level at 0.3 m")
    floor_db: Num = _f(-20, 150, 45.0, "smallest usable echo")
    target_db: Num = _f(-80, 0, 0.0, "target strength; 0 is a flat wall")
    air_c: Num = _f(-40, 80, 20.0)
    humidity: Num = _f(1, 100, 50.0)
    face_mm: Num = _f(1, 500, 13.0, "diameter of the transducer")
    # radar
    freq_ghz: Num = _f(0.5, 300, 77.0)
    bandwidth_mhz: Num = _f(0.1, 20000, 1000.0)
    power_dbm: Num = _f(-30, 80, 12.0)
    gain_tx_db: Num = _f(-10, 60, 10.0)
    gain_rx_db: Num = _f(-10, 60, 10.0)
    rcs_m2: Num = _f(1e-6, 1e5, 1.0, "about 1 person, 10 car")
    chirp_us: Num = _f(1, 1e5, 40.0)
    chirp_period_us: Num = _f(1, 1e5, 60.0)
    chirps: int = Field(128, ge=1, le=8192)
    antennas: int = Field(
        8, ge=2, le=1000, description="virtual receive antennas at half a wavelength"
    )
    sample_mhz: Num = _f(0.1, 1000, 10.0)
    noise_figure_db: Num = _f(0, 40, 14.0)
    limit_db: Num = _f(0, 40, 14.0)

    @model_validator(mode="after")
    def _chirp(self) -> RangeArgs:
        if self.chirp_period_us < self.chirp_us:
            raise ValueError("chirp_period_us includes the chirp, so it is not shorter")
        return self


def _range(a: RangeArgs) -> tuple[dict[str, Any], str]:
    """The model, held against what the library states for the chosen part."""
    spec = _part(a.part, a.method)
    known = {
        "freq_khz": "freq_khz", "freq_ghz": "freq_ghz", "bandwidth_mhz": "bandwidth_mhz",
        "power_dbm": "power_dbm", "noise_figure_db": "noise_figure_db",
        "wavelength_nm": "wavelength_nm", "h_step_deg": "h_step_deg", "v_step_deg": "v_step_deg",
    }  # fmt: skip
    use = {k: spec[v] for k, v in known.items() if v in spec and k not in a.model_fields_set}
    if "tx" in spec and "antennas" not in a.model_fields_set:
        use["antennas"] = int(spec["tx"] * spec["rx"])
    data, text = _reach(a.model_copy(update=use))
    if a.part:
        data |= {"part": a.part, "stated": spec, "taken_from_part": sorted(use)}
        top = spec.get("max_m")
        if top:
            data["stated_max_m"] = top
            data["max_range_m"] = min(top, data.get("max_range_m", top))
            text += (
                f" The data sheet of this part states {spec.get('min_m', 0):g} to {top:g} m"
                + (f" ± {_si(spec['accuracy_m'], 'm')}" if "accuracy_m" in spec else "")
                + (", so this distance is out of its reach." if a.distance_m > top else ".")
            )
    return data, text


def _reach(a: RangeArgs) -> tuple[dict[str, Any], str]:
    import numpy as np

    from vector.sensors import ranging as r

    if a.method == "tof":

        def at(x: float) -> dict[str, float]:
            return r.cw_tof(
                a.freq_mhz, a.signal_e * a.reflectance / x**2, a.ambient_e, a.demodulation
            )

        here = at(a.distance_m)
        reach = here["ambiguity_m"]
        if a.second_freq_mhz:
            reach = r.unwrap_range([a.freq_mhz, a.second_freq_mhz])
        shown = a.distance_m % reach
        d = np.geomspace(0.1, max(1.0, reach), 80)
        data = {
            "ambiguity_m": reach,
            "sd_m": here["sd_m"],
            "reads_m": shown,
            "curve": {
                "distance_m": d,
                "value": [at(float(x))["sd_m"] * 1000 for x in d],
                "name": "error_mm",
            },
        }
        text = (
            f"Range error {_si(here['sd_m'], 'm')} (1σ) at {a.distance_m:g} m; unambiguous to "
            f"{reach:.3g} m."
        )
        if here["sd_m"] > reach / 4:
            text = f"No usable signal at {a.distance_m:g} m; unambiguous to {reach:.3g} m."
        if a.distance_m > reach:
            text += f" Beyond that: the target at {a.distance_m:g} m would read {shown:.3g} m."
        return data, text
    if a.method == "lidar":
        k: dict[str, Any] = {
            "peak_w": a.peak_w,
            "pulse_ns": a.pulse_ns,
            "aperture_mm": a.aperture_mm,
            "reflectance": a.reflectance,
            "wavelength_nm": a.wavelength_nm,
            "sun_klux": a.sun_klux,
            "extinction_per_km": a.extinction_per_km,
        }
        out = r.lidar(range_m=a.distance_m, **k)
        far = r.lidar_range(a.limit_snr, **k)
        gap = r.scan_spacing(a.distance_m, a.h_step_deg, a.v_step_deg)
        d = np.geomspace(1, max(10.0, far * 1.6), 80)
        data = {
            **out,
            "max_range_m": far,
            "spacing_m": gap,
            "curve": {
                "distance_m": d,
                "value": [r.lidar(range_m=float(x), **k)["snr"] for x in d],
                "name": "snr",
            },
        }
        text = (
            f"{_whole(out['photoelectrons'])} photoelectrons from {a.distance_m:g} m, signal "
            f"to noise {_whole(out['snr'])}, error {_si(out['sd_m'], 'm')} (1σ, noise only). "
            f"A single pulse reaches {far:.3g} m on a {a.reflectance:.0%} target; two surfaces "
            f"closer than {_si(out['resolution_m'], 'm')} merge. Points at {a.distance_m:g} m lie "
            f"{_si(gap['across_m'], 'm')} × {_si(gap['down_m'], 'm')} apart. Eye safety "
            "is not checked."
        )
        if out["snr"] < 1:
            text = (
                f"No usable signal from {a.distance_m:g} m. A single pulse reaches {far:.3g} m on "
                f"a {a.reflectance:.0%} target. Eye safety is not checked."
            )
        return data, text
    if a.method == "ultrasonic":

        def echo(x: float) -> dict[str, float]:
            return r.ultrasonic(
                a.freq_khz, a.source_db, a.floor_db, x, a.target_db, a.air_c, a.humidity, a.face_mm
            )

        here = echo(a.distance_m)
        d = np.geomspace(0.05, 100, 400)
        margin = np.array([echo(float(x))["margin_db"] for x in d])
        far = float(d[margin >= 0].max()) if (margin >= 0).any() else 0.0
        near = d <= max(far * 1.5, 1)
        data = {
            **here,
            "max_range_m": far,
            "curve": {"distance_m": d[near], "value": margin[near], "name": "margin_db"},
        }
        text = (
            f"Echo {here['echo_db']:.0f} dB at {a.distance_m:g} m, "
            f"{here['margin_db']:+.0f} dB to the "
            f"threshold; reaches {far:.3g} m{' or more' if far > 99 else ''}. Air takes "
            f"{here['absorption_db_m']:.2f} "
            "dB/m, the beam is "
            f"{here['beam_deg']:.0f}° wide (−6 dB, both ways). Every kelvin of wrong air "
            "temperature "
            f"shifts the reading {_si(here['error_per_k'], 'm')}."
        )
        return data, text
    k2: dict[str, Any] = {
        "power_dbm": a.power_dbm,
        "gain_tx_db": a.gain_tx_db,
        "gain_rx_db": a.gain_rx_db,
        "freq_ghz": a.freq_ghz,
        "rcs_m2": a.rcs_m2,
        "chirp_us": a.chirp_us,
        "chirps": a.chirps,
        "noise_figure_db": a.noise_figure_db,
    }
    out = r.radar(range_m=a.distance_m, **k2)
    res = r.radar_resolution(
        a.freq_ghz,
        a.bandwidth_mhz,
        a.chirp_period_us,
        a.chirps,
        a.antennas,
        a.sample_mhz,
        a.chirp_us,
    )
    far = r.radar_range(a.limit_db, **k2)
    d = np.geomspace(max(0.2, far / 100), far * 2, 80)
    data = {
        **out,
        "max_range_m": min(far, res["max_range_m"]),
        "noise_range_m": far,
        "resolution": res,
        "curve": {
            "distance_m": d,
            "value": [r.radar(range_m=float(x), **k2)["snr_db"] for x in d],
            "name": "snr_db",
        },
    }
    limit = "sampling" if res["max_range_m"] < far else "noise"
    text = (
        f"Signal to noise {out['snr_db']:.0f} dB at {a.distance_m:g} m; a target of "
        f"{a.rcs_m2:g} m² is "
        f"seen to {data['max_range_m']:.3g} m (limited by {limit}). Resolution "
        f"{_si(res['range_m'], 'm')}, "
        f"{res['speed_mps']:.2g} m/s and {res['angle_deg']:.0f}°; speeds beyond "
        f"±{res['max_speed_mps']:.3g} m/s alias."
    )
    return data, text


# ---- environment


class EnvironmentArgs(Args):
    quantity: Literal[
        "rtd", "thermocouple", "thermistor", "humidity", "pressure", "gas", "particles"
    ]
    temperature_c: Num = _f(-200, 1800, 25.0)
    ohm: Num | None = _f(
        0.01, 1e8, None, "resistance read; gives the temperature (rtd, thermistor)"
    )
    mv: Num | None = _f(-10, 60, None, "thermocouple voltage")
    cold_junction_c: Num = _f(0, 100, 25.0)
    r0: Num | None = _f(1, 1e6, None, "rtd at 0 °C (none: 100), thermistor at 25 °C, ohm")
    grade: Literal["AA", "A", "B", "C"] = "B"
    lead_ohm: Num = _f(0, 1000, 0.0, "resistance of the wires (two-wire rtd)")
    beta: Num = _f(1000, 6000, 3950.0)
    current_ma: Num = _f(0, 100, 1.0, "measuring current")
    dissipation_mw_k: Num = _f(0.01, 1000, 2.0)
    humidity: Num = _f(0.5, 100, 50.0)
    board_warmer_k: Num = _f(0, 40, 0.0, "how much warmer the sensor is than the air")
    hpa: Num = _f(200, 1300, 1013.25)
    sea_hpa: Num = _f(850, 1090, 1013.25)
    noise_pa: Num = _f(0, 1000, 0.2)
    ppm: Num = _f(0.001, 1e6, 1000.0)
    path_mm: Num = _f(1, 10000, 50.0)
    absorbance_per_ppm_m: Num = _f(1e-7, 1, 0.0018, "effective, of the filter band")
    molar_g: Num = _f(1, 500, 44.01)
    counts_cm3: tuple[Annotated[float, Field(ge=0, le=1e7)], ...] = Field(
        (30.0, 8.0, 1.5, 0.05), min_length=1, max_length=32
    )
    edges_um: tuple[Annotated[float, Field(gt=0, le=1000)], ...] = Field(
        (0.3, 0.5, 1.0, 2.5, 10.0), min_length=2, max_length=33
    )
    density: Num = _f(0.1, 25, 1.65, "g/cm³ of the particles")
    flow_l_min: Num = _f(0.01, 100, 0.1)
    seconds: Num = _f(0.1, 86400, 10.0)

    @model_validator(mode="after")
    def _known(self) -> EnvironmentArgs:
        if self.quantity == "thermistor" and self.r0 is None:
            raise ValueError("give r0, the thermistor's resistance at 25 °C (often 10000)")
        return self


def _environment(a: EnvironmentArgs) -> tuple[dict[str, Any], str]:
    import numpy as np

    from vector.sensors import environment as e

    t, r0 = a.temperature_c, a.r0 or 100.0
    if a.quantity == "rtd":
        if not -200 <= t <= 850:
            raise ValueError("platinum resistors are defined from −200 to 850 °C")
        if a.ohm is not None:
            if not e.rtd_ohm(-200, r0) <= a.ohm - a.lead_ohm <= e.rtd_ohm(850, r0):
                raise ValueError("this resistance is outside −200 to 850 °C")
            t = e.rtd_celsius(a.ohm - a.lead_ohm, r0)
        ohm = e.rtd_ohm(t, r0)
        # IEC 60751, wire-wound; class C is stated without limits of its own here
        least, most = {"AA": (-50, 250), "A": (-100, 450), "B": (-196, 600), "C": (-196, 600)}[
            a.grade
        ]
        tol = e.rtd_tolerance(t, a.grade) if least <= t <= most else None
        lead = e.rtd_celsius(ohm + a.lead_ohm, r0) - t if a.ohm is None else 0.0
        heat = (a.current_ma / 1000) ** 2 * ohm * 1000 / a.dissipation_mw_k
        x = np.linspace(-200, 850, 106)
        data = {
            "celsius": t,
            "ohm": ohm,
            "tolerance_k": tol,
            "lead_error_k": lead,
            "self_heating_k": heat,
            "curve": {
                "x": x,
                "y": [e.rtd_ohm(float(v), r0) for v in x],
                "x_name": "celsius",
                "y_name": "ohm",
            },
        }
        text = (
            f"{t:.2f} °C is {ohm:.3f} Ω (IEC 60751); "
            + (
                f"class {a.grade} allows ±{tol:.2f} K. "
                if tol is not None
                else f"class {a.grade} is only defined from {least} to {most} °C. "
            )
            + f""
            f"Self-heating {heat:.2g} K"
        )
        return data, text + (f", wires add {lead:.2g} K." if abs(lead) > 1e-6 else ".")
    if a.quantity == "thermocouple":
        cold = e.type_k_mv(a.cold_junction_c)
        if a.mv is not None:
            t = e.type_k_celsius(a.mv + cold)
        full = e.type_k_mv(t)
        slope = (e.type_k_mv(min(1372, t + 1)) - e.type_k_mv(max(0, t - 1))) / (
            min(1372, t + 1) - max(0, t - 1)
        )
        x = np.linspace(0, 1372, 138)
        tol = max(2.5, 0.0075 * abs(t))
        data = {
            "celsius": t,
            "mv": full - cold,
            "uv_per_k": slope * 1000,
            "tolerance_k": tol,
            "curve": {
                "x": x,
                "y": [e.type_k_mv(float(v)) for v in x],
                "x_name": "celsius",
                "y_name": "mv",
            },
        }
        return data, (
            f"Type K at {t:.1f} °C gives {full - cold:.3f} mV against a cold junction at "
            f"{a.cold_junction_c:g} °C ({slope * 1000:.1f} µV/K, ITS-90). Class 2 allows "
            f"±{tol:.1f} K; "
            "an error of the cold junction adds in full."
        )
    if a.quantity == "thermistor":
        if a.ohm is not None:
            t = 1 / (math.log(a.ohm / r0) / a.beta + 1 / 298.15) - 273.15
        if not -80 <= t <= 300:
            raise ValueError("the beta formula is meant for −80 to 300 °C")
        ohm = e.beta_ohm(t, r0, a.beta)
        slope = -100 * a.beta / (t + 273.15) ** 2
        heat = (a.current_ma / 1000) ** 2 * ohm * 1000 / a.dissipation_mw_k
        x = np.linspace(-40, 125, 100)
        data = {
            "celsius": t,
            "ohm": ohm,
            "percent_per_k": slope,
            "self_heating_k": heat,
            "curve": {
                "x": x,
                "y": [e.beta_ohm(float(v), r0, a.beta) for v in x],
                "x_name": "celsius",
                "y_name": "ohm",
            },
        }
        return (
            data,
            f"{t:.2f} °C is {_si(ohm, 'Ω')} ({slope:.2f} %/K); the measuring current "
            f"heats it by {_si(heat, 'K')}. The beta formula is off by about 1 K at 100 K "
            "from 25 °C.",
        )
    if a.quantity == "humidity":
        if not -45 <= t <= 60:
            raise ValueError("the Magnus formula is meant for −45 to 60 °C")
        dew, mass = e.dew_point(t, a.humidity), e.absolute_humidity(t, a.humidity)
        seen = e.rh_shift(t, a.humidity, a.board_warmer_k)
        x = np.linspace(5, 100, 96)
        data = {
            "dew_point_c": dew,
            "g_m3": mass,
            "reads_rh": seen,
            "curve": {
                "x": x,
                "y": [e.dew_point(t, float(v)) for v in x],
                "x_name": "rh",
                "y_name": "dew_point_c",
            },
        }
        text = f"{t:g} °C at {a.humidity:g} %RH: dew point {dew:.1f} °C, {mass:.1f} g/m³ of water."
        if a.board_warmer_k:
            text += f" A sensor {a.board_warmer_k:g} K warmer than the air reads {seen:.1f} %RH."
        return data, text
    if a.quantity == "pressure":
        alt, sd = e.altitude(a.hpa, a.sea_hpa), e.altitude_noise(a.noise_pa, a.hpa)
        x = np.linspace(300, 1100, 81)
        data = {
            "altitude_m": alt,
            "noise_m": sd,
            "m_per_hpa": e.altitude_noise(100, a.hpa),
            "curve": {
                "x": x,
                "y": [e.altitude(float(v), a.sea_hpa) for v in x],
                "x_name": "hpa",
                "y_name": "altitude_m",
            },
        }
        return (
            data,
            f"{a.hpa:g} hPa is {alt:.0f} m in the standard atmosphere; {a.noise_pa:g} Pa "
            f"of noise is {_si(sd, 'm')}. One hPa of weather shifts it {data['m_per_hpa']:.1f} m.",
        )
    if a.quantity == "gas":
        share = e.ndir_signal(a.ppm, a.path_mm, a.absorbance_per_ppm_m)
        slope = (e.ndir_signal(a.ppm * 1.001, a.path_mm, a.absorbance_per_ppm_m) - share) / (
            a.ppm * 0.001
        )
        mg = a.ppm / e.ppm_from_mg(1.0, a.molar_g, t, a.hpa)
        x = np.linspace(0, a.ppm * 4, 100)
        data = {
            "absorbed": share,
            "per_ppm": slope,
            "mg_m3": mg,
            "curve": {
                "x": x,
                "y": [100 * e.ndir_signal(float(v), a.path_mm, a.absorbance_per_ppm_m) for v in x],
                "x_name": "ppm",
                "y_name": "absorbed_percent",
            },
        }
        return (
            data,
            f"Infrared cell of {a.path_mm:g} mm: {a.ppm:g} ppm ({mg:.3g} mg/m³) absorbs "
            f"{share:.2%} of the light; one ppm changes it by {slope * 1e6:.3g} "
            "millionths. The absorbance is an effective value for the filter.",
        )
    mass_list = e.particle_mass(list(a.counts_cm3), list(a.edges_um), a.density)
    names, total = [], 0.0
    small: dict[str, float] = {"pm1": 0.0, "pm2_5": 0.0, "pm10": 0.0}
    for m, lo, hi in zip(mass_list, a.edges_um[:-1], a.edges_um[1:], strict=True):
        names.append(f"{lo:g}–{hi:g}")
        total += m
        for key, cut in (("pm1", 1.0), ("pm2_5", 2.5), ("pm10", 10.0)):
            # a bin across the limit gives its share on the logarithmic size scale
            small[key] += m * min(1.0, max(0.0, math.log(cut / lo) / math.log(hi / lo)))
    err = [e.count_error(n, a.flow_l_min, a.seconds) for n in a.counts_cm3]
    lost = e.coincidence(sum(a.counts_cm3), a.flow_l_min, 20.0)
    bins: Any = [
        {"range_um": n, "ug_m3": m, "count_error": x}
        for n, m, x in zip(names, mass_list, err, strict=True)
    ]
    data = {
        **small,
        "total": total,
        "bins": bins,
        "coincidence": lost,
    }
    return data, (
        f"PM1 {small['pm1']:.1f}, PM2.5 {small['pm2_5']:.1f}, PM10 {small['pm10']:.1f} "
        "µg/m³ for round "
        f"particles of {a.density:g} g/cm³. The largest size counts to ±{err[-1]:.0%} in "
        f"{a.seconds:g} s; "
        f"{lost:.1%} of the particles hide behind another."
    )


# ---- inertial


class ImuArgs(Args):
    part: Key | None = None
    gyro_noise_dps: Num | None = _f(0, 1, None, "°/s/√Hz")
    acc_noise_ug: Num | None = _f(0, 1e5, None, "µg/√Hz")
    gyro_bias_dps: Num = _f(0, 10, 0.3, "constant offset at switch-on, standard deviation")
    gyro_drift_dph: Num | None = _f(
        0, 5000, None, "bias that wanders, °/h; none: the part's bias instability, else 10"
    )
    magnetometer: bool = True
    magnetic_error_deg: Num = _f(0, 30, 1.0, "noise of the heading reading")
    seconds: Num = _f(5, 120, 60.0)
    rate_hz: Num = _f(20, 200, 100.0)
    acceleration: Num = _f(0, 20, 0.5, "m/s² of the simulated movement")
    seed: int = Field(0, ge=0, le=10**6)


def _imu(a: ImuArgs) -> tuple[dict[str, Any], str]:
    import numpy as np

    from vector.sensors import inertial as im

    v = _need(_part(a.part, "imu"), a, "gyro_noise_dps", "acc_noise_ug")
    gw = math.radians(max(v["gyro_noise_dps"], 1e-6))
    aw = max(v["acc_noise_ug"], 0.01) * 1e-6 * im.G0
    stated = _part(a.part, "imu").get("gyro_bias_dph")
    wander = a.gyro_drift_dph if a.gyro_drift_dph is not None else stated or 10.0
    drift = math.radians(wander / 3600)
    origin = "assumed" if not stated else "from the library"
    if a.gyro_drift_dph is not None:
        origin = "given"
    m = im.motion(a.seconds, a.rate_hz, seed=a.seed, push=a.acceleration)
    n, rng = len(m["t"]), np.random.default_rng(a.seed + 1000)
    offset = np.radians(rng.normal(0, a.gyro_bias_dps, 3))
    gyro = m["gyro"] + offset + im.noise(n, a.rate_hz, gw, drift, seed=a.seed + 1, axes=3)
    acc = m["acc"] + im.noise(n, a.rate_hz, aw, seed=a.seed + 2, axes=3)
    ms = math.radians(max(a.magnetic_error_deg, 0.01)) * math.cos(math.radians(60))
    mag = m["mag"] + rng.normal(0, ms, (n, 3)) if a.magnetometer else None
    walk = max(drift * math.sqrt(2 / 300), 1e-7)
    ekf = im.attitude_filter(
        gyro,
        acc,
        mag,
        a.rate_hz,
        gyro_white=gw,
        gyro_walk=walk,
        acc_sd=aw * math.sqrt(a.rate_hz),
        mag_sd=ms,
        move_sd=a.acceleration / math.sqrt(2),
        bias_sd=max(math.radians(a.gyro_bias_dps), 1e-4),
    )
    comp = im.complementary(gyro, acc, mag, a.rate_hz)
    q0 = im.triad(acc[0], None if mag is None else mag[0])
    alone = np.zeros((n, 4))
    q = q0
    for i in range(n):
        q = im.qmul(q, im.qexp(gyro[i] / a.rate_hz))
        alone[i] = q = q / np.linalg.norm(q)

    def tilt(x: Any) -> Any:
        up = np.array([0, 0, 1.0])
        c = np.sum(
            (np.swapaxes(im.matrix(x), 1, 2) @ up) * (np.swapaxes(im.matrix(m["q"]), 1, 2) @ up), 1
        )
        return np.degrees(np.arccos(np.clip(c, -1, 1)))

    late = slice(n // 3, None)
    err, series = {}, {}
    step = max(1, n // 400)
    for name, x in (("kalman", ekf["q"]), ("complementary", comp), ("gyro_only", alone)):
        full = im.angle_between(x, m["q"]) if a.magnetometer else tilt(x)
        err[name] = float(np.sqrt(np.mean(full[late] ** 2)))
        series[name] = full[::step]
    # two hours of a still sensor for the noise analysis
    still = im.noise(7200 * 10, 10.0, gw, drift, seed=a.seed + 3)[:, 0]
    al = im.allan(still, 10.0)
    fit = im.read_allan(al["tau_s"], al["dev"], al["error"])
    left = np.degrees(np.linalg.norm(ekf["bias"][-1] - offset))
    # the flat part of the Allan curve exists only where it stands above the white noise
    low = int(np.argmin(al["dev"]))
    white = fit["white"] / math.sqrt(al["tau_s"][low])
    floor = (
        float(np.degrees(al["dev"][low]) * 3600 / 0.664) if al["dev"][low] > 1.15 * white else None
    )
    what = "attitude" if a.magnetometer else "tilt"
    data = {
        "t": m["t"][::step],
        "error_deg": series,
        "rms_deg": err,
        "what": what,
        "sd_deg": np.degrees(np.linalg.norm(ekf["sd"], axis=1))[::step],
        "q_true": m["q"][::step],
        "q_kalman": ekf["q"][::step],
        "q_gyro": alone[::step],
        "bias_true_dps": np.degrees(offset),
        "bias_found_dps": np.degrees(ekf["bias"][-1]),
        "bias_left_dps": left,
        "allan": {"tau_s": al["tau_s"], "dev_dph": np.degrees(al["dev"]) * 3600},
        "angle_random_walk_deg_rt_h": math.degrees(fit["white"]) * 60,
        "bias_instability_dph": floor,
        "drift_dph": wander,
    }
    text = (
        f"{a.seconds:g} s of movement: the gyro alone ends {series['gyro_only'][-1]:.1f}° off, "
        f"the Kalman filter keeps {what} to {err['kalman']:.2f}° and the simple "
        "complementary filter "
        f"to {err['complementary']:.2f}° (RMS). Gyro offset found to {left:.3f} °/s. "
        f"Angle random walk {data['angle_random_walk_deg_rt_h']:.2f} °/√h; the wandering of the "
        f"offset is taken as {wander:g} °/h ({origin})."
    )
    if not a.magnetometer:
        text += " Without a magnetometer the heading drifts; only the tilt is corrected."
    return data, text


# ---- range fusion


class RangeSensor(Args):
    name: Name
    sd_m: Num = _f(1e-5, 100)
    reading_m: Num | None = _f(0, 1e5, None)
    rate_hz: Num = _f(0.1, 1000, 20.0)
    near_m: Num = _f(0, 1e4, 0.05)
    far_m: Num = _f(0.01, 1e5, 10.0)
    false_share: Num = _f(0, 0.5, 0.0, "share of readings that are false")


def _three() -> list[RangeSensor]:
    return [
        RangeSensor(
            name="ultrasonic", sd_m=0.03, rate_hz=15, near_m=0.05, far_m=4, false_share=0.05
        ),
        RangeSensor(
            name="time of flight", sd_m=0.015, rate_hz=30, near_m=0.05, far_m=3.5, false_share=0.01
        ),
        RangeSensor(name="radar", sd_m=0.06, rate_hz=20, near_m=0.3, far_m=20),
    ]


class FuseArgs(Args):
    sensors: list[RangeSensor] = Field(default_factory=_three, min_length=1, max_length=8)
    near_m: Num = _f(0.05, 1e4, 0.6, "closest point of the simulated movement")
    far_m: Num = _f(0.05, 1e4, 5.0)
    period_s: Num = _f(1, 100, 10.0)
    seconds: Num = _f(1, 60, 20.0)
    seed: int = Field(0, ge=0, le=10**6)

    @model_validator(mode="after")
    def _order(self) -> FuseArgs:
        if self.far_m < self.near_m:
            raise ValueError("far_m is not below near_m")
        n = sum(s.reading_m is not None for s in self.sensors)
        if n not in (0, len(self.sensors)):
            raise ValueError("give reading_m for every sensor or for none")
        if len({s.name for s in self.sensors}) < len(self.sensors):
            raise ValueError("sensor names must differ")
        return self


def _fuse(a: FuseArgs) -> tuple[dict[str, Any], str]:
    import numpy as np

    from vector.sensors.fusion import combine, track

    names = [s.name for s in a.sensors]
    if a.sensors[0].reading_m is not None:
        out = combine([s.reading_m or 0.0 for s in a.sensors], [s.sd_m for s in a.sensors])
        gone = [names[i] for i in out["left_out"]]
        data = {
            "kind": "readings",
            "value_m": out["value"],
            "sd_m": out["sd"],
            "p": out["p"],
            "agree": out["agree"],
            "left_out": gone,
            "sensors": [
                {
                    "name": s.name,
                    "reading_m": s.reading_m,
                    "sd_m": s.sd_m,
                    "weight": out["weights"].get(i, 0.0),
                }
                for i, s in enumerate(a.sensors)
            ],
        }
        text = (
            f"Fused distance {out['value']:.4g} m ± {_si(out['sd'], 'm')} (1σ) from "
            f"{len(names) - len(gone)} readings."
        )
        if gone:
            text += f" Left out as contradictory: {', '.join(gone)}."
        if not out["agree"]:
            text += " The readings still contradict each other: do not trust this value."
        return data, text
    mid, half = (a.near_m + a.far_m) / 2, (a.far_m - a.near_m) / 2
    turn = 2 * math.pi / a.period_s

    def way(t: Any) -> Any:
        return mid - half * np.cos(turn * t)

    accel = max(half * turn**2 / math.sqrt(2), 0.02)
    spec = [
        {"sd": s.sd_m, "rate": s.rate_hz, "near": s.near_m, "far": s.far_m, "wrong": s.false_share}
        for s in a.sensors
    ]
    out = track(way, a.seconds, spec, accel, 1 / turn, a.seed)
    t, truth = out["t"], out["truth"]
    err = out["estimate"] - truth
    settled = (t >= min(1.0, a.seconds / 4)) & np.isfinite(err)
    rms = float(np.sqrt(np.mean(err[settled] ** 2))) if settled.any() else None
    peak = float(np.max(np.abs(err[settled]))) if settled.any() else None
    step = max(1, len(t) // 400)
    rows: list[dict[str, Any]] = []
    for s, r in zip(a.sensors, out["readings"], strict=True):
        z = np.array(r) if r else np.zeros((0, 2))
        e = z[:, 1] - way(z[:, 0]) if len(z) else np.zeros(0)
        thin = max(1, len(z) // 300)
        rows.append(
            {
                "name": s.name,
                "readings": z[::thin],
                "count": len(z),
                "rms_m": float(np.sqrt(np.mean(e**2))) if len(z) else None,
            }
        )
    share = out["refused"] / out["taken"] if out["taken"] else 0.0
    # share of the time in which at least one sensor can reach the target
    near = [(truth >= s.near_m) & (truth <= s.far_m) for s in a.sensors]
    reach = float(np.mean(np.any(near, axis=0)))
    data = {
        "kind": "track",
        "t": t[::step],
        "truth_m": truth[::step],
        "estimate_m": out["estimate"][::step],
        "sd_m": out["sd"][::step],
        "sensors": rows,
        "rms_m": rms,
        "peak_m": peak,
        "refused": out["refused"],
        "refused_share": share,
        "restarts": out["restarts"],
        "seen_share": reach,
        "nis": out["nis"],
    }
    if rms is None:
        return data, (
            f"Simulated target moving between {a.near_m:g} and {a.far_m:g} m: the sensors never "
            "gave three readings that agree, so there is no track."
        )
    best = [f"{r['name']} {_si(r['rms_m'], 'm')}" if r["count"] else f"{r['name']} never"
            for r in rows]  # fmt: skip
    text = (
        f"Simulated target moving between {a.near_m:g} and {a.far_m:g} m: the fused track "
        f"is off by {_si(rms, 'm')} (RMS), {_si(peak, 'm')} at worst; alone, while in reach: "
        f"{', '.join(best)}. {out['refused']} readings ({share:.0%}) refused as false."
    )
    if out["restarts"]:
        text += f" The track was lost and started again {out['restarts']} times."
    if share > 0.15:
        text += " So many refusals mean the track or the stated errors are wrong: do not trust it."
    if reach < 0.995:
        text += (
            f" Only {reach:.0%} of the time is the target within reach of any sensor: in between "
            "the track is a guess."
        )
    return data, text


# ---- calibration


class CalibrateArgs(Args):
    kind: Literal["camera", "accelerometer", "magnetometer"] = "camera"
    # measured data; without it a simulated set shows the method
    target_m: list[tuple[Coord, Coord]] | None = Field(
        None, min_length=6, max_length=200, description="flat target points"
    )
    views_px: list[list[tuple[Reading, Reading]]] | None = Field(
        None, min_length=3, max_length=20, description="image points per view, same order"
    )
    readings: list[Vec] | None = Field(
        None,
        min_length=9,
        max_length=5000,
        description="still accelerometer readings (m/s²) or magnetometer readings",
    )
    field: Num | None = _f(
        1e-3, 1e6, None, "length the calibrated magnetometer reading should have"
    )
    width: int = Field(1280, ge=16, le=20000)
    height: int = Field(960, ge=16, le=20000)
    focal_px: Num = _f(10, 1e5, 1000.0, "of the simulated camera")
    distortion: tuple[Annotated[float, Field(ge=-1, le=1, allow_inf_nan=False)], ...] = Field(
        (-0.25, 0.08), max_length=5
    )
    views: int = Field(10, ge=3, le=20)
    noise: Num | None = _f(
        0, 100, None, "of the simulated readings; none: 0.2 pixels, 0.01 m/s², 0.2 field units"
    )
    radial_terms: int = Field(2, ge=0, le=3)
    seed: int = Field(0, ge=0, le=10**6)

    @model_validator(mode="after")
    def _match(self) -> CalibrateArgs:
        if (self.target_m is None) != (self.views_px is None):
            raise ValueError("a camera calibration needs both target_m and views_px")
        if self.views_px and any(len(v) != len(self.target_m or []) for v in self.views_px):
            raise ValueError("every view must show all target points")
        return self


def _calibrate(a: CalibrateArgs) -> tuple[dict[str, Any], str]:
    import numpy as np

    from vector.sensors import camera as cam
    from vector.sensors import inertial as im

    rng = np.random.default_rng(a.seed)
    noise = a.noise if a.noise is not None else 0.01 if a.kind == "accelerometer" else 0.2
    if a.kind == "camera":
        real = a.views_px is not None
        if real:
            target, views, truth = (
                np.array(a.target_m),
                [np.array(v) for v in a.views_px or []],
                None,
            )
        else:
            d = (*a.distortion, 0.0, 0.0, 0.0, 0.0, 0.0)[:5]
            truth = cam.Camera(
                a.width,
                a.height,
                a.focal_px,
                a.focal_px,
                a.width / 2 - 0.5 + 12,
                a.height / 2 - 0.5 - 8,
                d,
            )
            target, views = cam.target_views(truth, 9, 6, 0.025, a.views, noise, a.seed)
        out = cam.calibrate(target, views, a.width, a.height, a.radial_terms)
        c = out["camera"]
        if not out["converged"] or not (0 < c.fx < 1e7 and 0 < c.fy < 1e7):
            raise ValueError("the calibration did not converge; add views with different tilts")
        fov = cam.field_of_view(c)
        data = {
            "kind": "camera",
            "simulated": not real,
            "rms_px": out["rms_px"],
            "view_rms_px": out["view_rms_px"],
            "found": {"fx": c.fx, "fy": c.fy, "cx": c.cx, "cy": c.cy},
            "sd": out["sd"],
            "dist": c.dist,
            "truth": None
            if truth is None
            else {
                "fx": truth.fx,
                "fy": truth.fy,
                "cx": truth.cx,
                "cy": truth.cy,
                "dist": truth.dist,
            },
            "fov_deg": fov,
            "views_px": views,
            "width": a.width,
            "height": a.height,
            "poses": out["poses"],
            "target_m": target,
        }
        text = (
            f"Camera from {len(views)} {'measured' if real else 'simulated'} views: focal length "
            f"{c.fx:.1f} × {c.fy:.1f} px (±{2 * out['sd']['fx']:.1f}), centre "
            f"({c.cx:.1f}, {c.cy:.1f}), "
            f"distortion {c.dist[0]:.4f}, {c.dist[1]:.4f}; remaining error {out['rms_px']:.3f} px."
        )
        if out["rms_px"] > 1:
            text += " More than one pixel: check the target and the point order."
        return data, text
    real = a.readings is not None
    acc = a.kind == "accelerometer"
    if real:
        raw = np.array(a.readings, float)
    else:
        way = rng.normal(size=(24 if acc else 200, 3))
        way /= np.linalg.norm(way, axis=1, keepdims=True)
        size = im.G0 if acc else 50.0
        m = np.eye(3) + rng.normal(0, 0.02 if acc else 0.1, (3, 3))
        off = rng.normal(0, 0.3 if acc else 20, 3)
        raw = size * way @ m.T + off + rng.normal(0, noise, way.shape)
    size = im.G0 if acc else (a.field or 50.0)
    fit = im.calibrate_accelerometer(raw) if acc else im.calibrate_magnetometer(raw, size)
    fixed = (raw - fit["offset"]) @ fit["matrix"].T
    thin = max(1, len(raw) // 400)
    data = {
        "kind": a.kind,
        "simulated": not real,
        "offset": fit["offset"],
        "matrix": fit["matrix"],
        "rms_before": fit["rms_before"],
        "rms_after": fit["rms_after"],
        "length": size,
        "raw": raw[::thin],
        "fixed": fixed[::thin],
        "unit": "m/s²" if acc else "",
    }
    o = fit["offset"]
    text = (
        f"{a.kind.capitalize()} from {len(raw)} {'measured' if real else 'simulated'} "
        "readings: offset "
        f"({o[0]:.3g}, {o[1]:.3g}, {o[2]:.3g}); error of the length "
        f"{fit['rms_before']:.3g} before, "
        f"{fit['rms_after']:.3g} after."
    )
    if acc:
        data |= {"spare": fit["spare"], "offset_sd": fit["offset_sd"]}
        text += (
            f" Offset known to ±{2 * float(fit['offset_sd'].max()):.2g} m/s² (95 %)."
            if fit["spare"] > 0
            else " Nine readings only just fix the nine unknowns: the remaining error says nothing "
            "about the quality. Take 15 or more."
        )
    if not acc and real and a.field is None:
        text += " No field strength was given, so the result is scaled to 50."
    return data, text


# ---- diagnostics


class DiagnosticsArgs(Args):
    kind: Literal["current", "voltage", "bearing", "vibration"] = "current"
    # current
    current_a: Num = _f(0, 1e4, 5.0)
    full_a: Num = _f(1e-6, 1e4, 10.0)
    shunt_mohm: Num = _f(1e-3, 1e6, 5.0)
    gain: Num = _f(0.1, 1e4, 50.0)
    vref: Num = _f(0.1, 100, 3.3)
    bits: int = Field(12, ge=6, le=24)
    tolerance: Num = _f(0, 0.2, 0.01, "of the resistor")
    offset_uv: Num = _f(0, 1e5, 25.0)
    both_ways: bool = False
    # voltage
    max_v: Num = _f(0.01, 1e5, 30.0)
    top_kohm: Num = _f(1e-3, 1e6, 100.0)
    bottom_kohm: Num = _f(1e-3, 1e6, 10.0)
    cap_nf: Num = _f(0, 1e6, 100.0)
    # bearing and vibration
    rpm: Num = _f(30, 6e4, 1800.0)
    balls: int = Field(9, ge=3, le=100)
    ball_mm: Num = _f(0.3, 500, 7.94)
    pitch_mm: Num = _f(1, 5000, 39.04)
    contact_deg: Num = _f(0, 60, 0.0)
    fault: Literal["none", "outer_race", "inner_race", "ball", "cage"] = "outer_race"
    acceleration: list[Reading] | None = Field(
        None, min_length=256, max_length=100_000, description="measured, m/s²"
    )
    rate_hz: Num = _f(100, 1e6, 12000.0)
    band_hz: tuple[Annotated[float, Field(ge=1, le=5e5)], Annotated[float, Field(ge=1, le=5e5)]] = (
        2000.0,
        4000.0,
    )
    machine: Literal["medium", "large"] = "medium"
    support: Literal["rigid", "flexible"] = "rigid"
    seed: int = Field(0, ge=0, le=10**6)

    @model_validator(mode="after")
    def _shape(self) -> DiagnosticsArgs:
        if self.pitch_mm <= self.ball_mm * 1.2:
            raise ValueError("the pitch diameter is larger than the ball diameter")
        if not self.band_hz[0] < self.band_hz[1] <= self.rate_hz / 2:
            raise ValueError("band_hz must rise and stay below half the sampling rate")
        return self


FAULTS = {"outer_race": "outer race", "inner_race": "inner race", "ball": "ball", "cage": "cage"}


def _diagnostics(a: DiagnosticsArgs) -> tuple[dict[str, Any], str]:
    import numpy as np

    from vector.sensors import diagnostics as dg

    if a.kind == "current":
        k: dict[str, Any] = {
            "ohm": a.shunt_mohm / 1000,
            "gain": a.gain,
            "vref": a.vref,
            "bits": a.bits,
            "ohm_tol": a.tolerance,
            "offset_uv": a.offset_uv,
            "bidirectional": a.both_ways,
        }
        out = dg.shunt(a.current_a, a.full_a, **k)
        x = np.geomspace(a.full_a / 1000, a.full_a, 60)
        y = [100 * dg.shunt(float(i), a.full_a, **k)["relative"] for i in x]
        data = {
            "kind": "current",
            **out,
            "curve": {"x": x, "y": y, "x_name": "current_a", "y_name": "error_percent"},
        }
        text = (
            f"Shunt of {a.shunt_mohm:g} mΩ: measures up to {_si(out['range_a'], 'A')} in steps of "
            f"{_si(out['step_a'], 'A')}, loses {_si(out['loss_w'], 'W')} at {a.full_a:g} A. At "
            f"{a.current_a:g} A the error is ±{_si(out['expanded_a'], 'A')} (95 %)"
            + (f", mostly {max(out['parts_a'], key=out['parts_a'].get)}." if a.current_a else ".")
        )
        if out["saturates"]:
            text += f" It saturates before {a.full_a:g} A: use a smaller resistor or gain."
        return data, text
    if a.kind == "voltage":
        div: dict[str, Any] = dg.divider(
            a.max_v, a.vref, a.bits, a.top_kohm * 1000, a.bottom_kohm * 1000, a.tolerance, a.cap_nf
        )
        text = (
            f"Divider 1:{1 / div['ratio']:.3g}: {a.max_v:g} V gives up to "
            f"{div['at_pin_v']:.3g} V at the "
            f"converter, steps of {_si(div['step_v'], 'V')}, worst error {div['worst_error']:.2%}, "
            f"source resistance {_si(div['source_ohm'], 'Ω')}."
        )
        if div["overloads"]:
            text += f" That is above {a.vref:g} V: the input would be overloaded."
        return {"kind": "voltage", **div}, text
    tones = dg.bearing_tones(a.balls, a.ball_mm, a.pitch_mm, a.contact_deg, a.rpm)
    if a.acceleration is not None:
        acc = np.array(a.acceleration, float)
        if np.ptp(acc) == 0:
            raise ValueError("the signal does not change")
    else:
        fault = None if a.fault == "none" or a.kind == "vibration" else a.fault
        acc = dg.bearing_signal(
            tones,
            fault,
            a.rate_hz,
            # enough turns of the cage for its line to stand out, at most a million values
            min(max(min(4.0, 1e5 / a.rate_hz), 30 / tones["cage"]), 1e6 / a.rate_hz),
            seed=a.seed,
            ring_hz=min(sum(a.band_hz) / 2, a.rate_hz * 0.4),
        )
    rms = dg.velocity_rms(acc, a.rate_hz)
    zone = dg.zone(rms, a.machine, a.support)
    f, s = dg.spectrum(acc, a.rate_hz)

    def thin(fx: Any, sx: Any, top: float) -> dict[str, Any]:
        keep = fx <= top
        fx, sx = fx[keep], sx[keep]
        n = max(1, len(fx) // 600)  # peak of each group, so no line is lost
        m = len(fx) // n * n
        return {"hz": fx[:m].reshape(-1, n)[:, n // 2], "amplitude": sx[:m].reshape(-1, n).max(1)}

    zones = dg.ZONES[a.machine][a.support]
    data = {
        "kind": a.kind,
        "simulated": a.acceleration is None,
        "velocity_rms_mm_s": rms,
        "zone": zone,
        "zones": zones,
        "spectrum": thin(f, s, a.rate_hz / 2),
        "tones": tones,
        "wave": {"t": np.arange(min(1200, len(acc))) / a.rate_hz, "acc": acc[:1200]},
    }
    src = "simulated" if a.acceleration is None else "measured"
    limit = "" if a.rate_hz >= 2000 else " (only up to half the sampling rate)"
    level = f"Vibration {rms:.2f} mm/s RMS from 10 to 1000 Hz{limit}: zone {zone} of ISO 20816-3"
    if a.kind == "vibration":
        return data, f"{level} ({a.machine} machine, {a.support} support; {src} signal)."
    if len(acc) / a.rate_hz * tones["cage"] < 8:
        raise ValueError("the signal is too short: at least 8 turns of the cage are needed")
    score = dg.diagnose(acc, a.rate_hz, tones, *a.band_hz)
    fe, se = dg.envelope(acc, a.rate_hz, *a.band_hz)
    able = {k: v for k, v in score.items() if v is not None}
    if not able:
        raise ValueError("the band is too narrow for every damage tone: widen band_hz")
    best = max(able, key=lambda k: able[k])
    # knocks faster than the band can follow leave traces at other rates: then nothing is named
    blind = [FAULTS[k] for k, v in score.items() if v is None]
    found = best if able[best] >= 6 and not blind else None
    data |= {
        "score": score,
        "found": found,
        "envelope": thin(fe[1:], se[1:], min(a.rate_hz / 2, 5 * tones["inner_race"])),
    }
    # a tone on a line of the shaft cannot be told from a loose or bent shaft
    turn = [k for k in able if k != found and dg.on_shaft(tones[k], tones["shaft"], float(fe[1]))]
    data["on_shaft_line"] = turn
    verdict = (
        f"damage of the {FAULTS[found]} ({tones[found]:.1f} Hz stands {able[found]:.0f} "
        "times above the background; another source knocking at this rate would look the same)"
        if found
        else "no damage pattern"
    )
    if turn:
        verdict = (
            f"{verdict + '; ' if found else 'no verdict: '}{', '.join(FAULTS[k] for k in turn)} "
            "cannot be judged, the rate falls on a line of the shaft"
            + ("" if found else "; no sign of other damage")
        )
    if blind:
        verdict = f"no verdict, band_hz is too narrow for the rate of: {', '.join(blind)}"
    return data, (
        f"Bearing at {a.rpm:g} rpm, {src} signal: {verdict}. Tones: outer "
        f"{tones['outer_race']:.1f}, inner "
        f"{tones['inner_race']:.1f}, ball {tones['ball']:.1f}, cage {tones['cage']:.1f} "
        f"Hz. {level}."
    )


# ---- placement and coverage


class Box(Args):
    centre: Xyz
    size: tuple[Size, Size, Size]
    yaw_deg: Num = _f(-360, 360, 0.0)


class Mount(Args):
    name: Name
    part: Key | None = Field(None, description="library sensor that gives the angles and range")
    at: Xyz
    yaw_deg: Num = _f(-360, 360, 0.0)
    pitch_deg: Num = _f(-90, 90, 0.0)
    h_fov_deg: Num | None = _f(0.1, 360, None)
    v_fov_deg: Num | None = _f(0.1, 180, None)
    far_m: Num | None = _f(0.01, 1000, None)
    near_m: Num | None = _f(0, 1000, None)
    shape: Literal["pyramid", "cone", "scan"] | None = None


def _shelves() -> list[Box]:
    return [
        Box(centre=(3.0, 2.0, 0.9), size=(2.0, 0.6, 1.8)),
        Box(centre=(5.6, 4.0, 0.9), size=(0.6, 2.0, 1.8)),
    ]


class CoverageArgs(Args):
    area_m: tuple[Size, Size] = Field((8.0, 6.0), description="length along x and width along y")
    height_m: Num = _f(0, 100, 0.0, "height of the surface to be seen")
    step_m: Num = _f(0.02, 50, 0.1)
    boxes: list[Box] = Field(default_factory=_shelves, max_length=20)
    sensors: list[Mount] | None = Field(
        None, min_length=1, max_length=16, description="without it, places are chosen"
    )
    part: Key | None = "ov5647"
    h_fov_deg: Num | None = _f(1, 360, None)
    v_fov_deg: Num | None = _f(1, 180, None)
    far_m: Num | None = _f(0.05, 1000, None)
    count: int = Field(3, ge=1, le=8, description="how many sensors to place")
    mount_height_m: Num = _f(0, 100, 2.6)
    overlap: int = Field(1, ge=1, le=4, description="how many sensors must see each point")

    @model_validator(mode="after")
    def _cells(self) -> CoverageArgs:
        if self.area_m[0] * self.area_m[1] / self.step_m**2 > 40_000:
            raise ValueError("too many cells: use a larger step_m (up to 40 000 cells)")
        if self.sensors and len({s.name for s in self.sensors}) < len(self.sensors):
            raise ValueError("sensor names must differ")
        return self


def _angles(
    part: str | None,
    h: float | None,
    v: float | None,
    far: float | None,
    near: float | None,
    shape: str | None,
) -> tuple[float, float, float, float, str]:
    """Angles, range and shape of a sensor from the library, the caller's numbers first."""
    from vector.sensors.library import BY_KEY

    s = BY_KEY.get(part) if part else None
    if part and s is None:
        raise ValueError(f"no sensor {part!r} in the library")
    spec = s.spec if s else {}
    h = h if h is not None else spec.get("h_fov_deg")
    if h is None:
        raise ValueError("give h_fov_deg (or a part from the library that has it)")
    v = v if v is not None else spec.get("v_fov_deg", h)
    kind = s.kind if s else ""
    if shape is None:
        shape = (
            "scan" if kind == "lidar" or h >= 170 else "cone" if kind == "ultrasonic" else "pyramid"
        )
    if shape == "pyramid" and max(h, v) >= 175:
        raise ValueError("a camera-like field of view stays below 175°; use shape scan")
    if shape == "cone" and h > 180:
        raise ValueError("a cone stays within 180°")
    return (
        h,
        v,
        far if far is not None else spec.get("max_m", 15.0),
        near if near is not None else spec.get("min_m", 0.0),
        shape,
    )


def _coverage(a: CoverageArgs) -> tuple[dict[str, Any], str]:
    import numpy as np

    from vector.sensors import placement as pl

    blocks = [pl.Block(b.centre, b.size, b.yaw_deg) for b in a.boxes]
    lx, ly = a.area_m
    pts, shape, free = pl.grid((0, 0), (lx, ly), a.height_m, a.step_m, blocks)
    look = pts[free]
    if not len(look):
        raise ValueError("the boxes cover the whole area")
    if a.sensors:
        eyes = []
        for s in a.sensors:
            h, v, far, near, form = _angles(
                s.part, s.h_fov_deg, s.v_fov_deg, s.far_m, s.near_m, s.shape
            )
            eyes.append(pl.Eye(s.name, s.at, s.yaw_deg, s.pitch_deg, h, v, far, near, form))
        chosen = list(range(len(eyes)))
        tried = 0
        seen = np.array([pl.sees(e, look, blocks) for e in eyes])
    else:
        h, v, far, near, form = _angles(a.part, a.h_fov_deg, a.v_fov_deg, a.far_m, None, None)
        z = a.mount_height_m
        if z <= a.height_m:
            raise ValueError("mount the sensors above the surface to be seen")
        # corners and points along the walls, each looking inwards and down at several angles
        spots = [(float(x), y) for x in np.linspace(0, lx, 5) for y in (0.0, ly)]
        spots += [(x, float(y)) for y in np.linspace(0, ly, 5)[1:-1] for x in (0.0, lx)]
        eyes = []
        for x, y in spots:
            at = (min(max(x, 0.05), lx - 0.05), min(max(y, 0.05), ly - 0.05), z)
            if any(not ok for ok in pl.grid((at[0], at[1]), (at[0], at[1]), z, 1, blocks)[2]):
                continue
            mid = math.degrees(math.atan2(ly / 2 - y, lx / 2 - x))
            for turn in (-40, -20, 0, 20, 40):
                for pitch in (-20, -35, -50):
                    eyes.append(
                        pl.Eye(
                            "",
                            at,
                            mid + turn,
                            0 if form == "scan" else pitch,
                            h,
                            v,
                            far,
                            near,
                            form,
                        )
                    )
                if form == "scan":
                    eyes.pop()
                    eyes.pop()
        tried = len(eyes)
        if not eyes:
            raise ValueError("no free place along the walls at this height")
        # choose on at most 4000 points, then judge on all of them
        some = look[:: max(1, len(look) // 4000)]
        rough = np.array([pl.sees(e, some, blocks) for e in eyes])
        chosen = pl.choose(rough, np.ones(len(eyes)), a.count, a.overlap)
        if not chosen:
            raise ValueError("no sensor place sees any of the area")
        eyes = [
            pl.Eye(
                f"sensor {i + 1}",
                *(
                    getattr(eyes[k], f)
                    for f in (
                        "at",
                        "yaw_deg",
                        "pitch_deg",
                        "h_fov_deg",
                        "v_fov_deg",
                        "far_m",
                        "near_m",
                        "shape",
                    )
                ),
            )
            for i, k in enumerate(chosen)
        ]
        seen = np.array([pl.sees(e, look, blocks) for e in eyes])
    times = seen.sum(0)
    full = np.full(len(pts), -1)
    full[free] = times
    share = float(np.mean(times >= a.overlap))
    rows: list[dict[str, Any]] = []
    for i, e in enumerate(eyes):
        others = np.delete(seen, i, 0).any(0)
        rows.append(
            {
                "name": e.name,
                "at": e.at,
                "yaw_deg": (e.yaw_deg + 180) % 360 - 180,
                "pitch_deg": e.pitch_deg,
                "h_fov_deg": e.h_fov_deg,
                "v_fov_deg": e.v_fov_deg,
                "far_m": e.far_m,
                "near_m": e.near_m,
                "shape": e.shape,
                "share": float(seen[i].mean()),
                "only_this": float((seen[i] & ~others).mean()),
            }
        )
    cell = lx / shape[1] * ly / shape[0]
    data = {
        "area_m": a.area_m,
        "height_m": a.height_m,
        "grid": shape,
        "seen_by": full,
        "sensors": rows,
        "boxes": [{"centre": b.centre, "size": b.size, "yaw_deg": b.yaw_deg} for b in blocks],
        "share": share,
        "share_once": float(np.mean(times >= 1)),
        "overlap": a.overlap,
        "tried": tried,
        "blind_m2": float((times < a.overlap).sum() * cell),
        "free_m2": len(look) * cell,
        "mean_times": float(times.mean()),
        "chosen": tried > 0,
    }
    need = "" if a.overlap == 1 else f" by at least {a.overlap} sensors"
    text = (
        f"{len(eyes)} sensor{'s cover' if len(eyes) > 1 else ' covers'} {share:.0%} of the free "
        f"area{need}; {data['blind_m2']:.1f} m² stay blind."
    )
    if tried:
        text += (
            f" Places chosen step by step from {tried} along the walls (not proven to be the best)."
        )
        e0 = eyes[0]
        text += (
            f" Taken: {a.part or 'sensors'} with {e0.h_fov_deg:.0f}° × {e0.v_fov_deg:.0f}°, seeing "
            f"up to {e0.far_m:g} m, mounted {z:g} m high."
        )
    idle = [r["name"] for r in rows if r["only_this"] < 0.005 and len(rows) > 1 and a.overlap == 1]
    if idle:
        text += f" Adds almost nothing: {', '.join(idle)}."
    return data, text


# ---- choice of a sensor


#: quantity: kinds of sensor, unit, names in the library of its largest and smallest value and of
#: its error (over that range); a second error name is a share of the reading and adds to it
QUANTITIES: dict[str, tuple[tuple[str, ...], str, str, str, tuple[str, ...]]] = {
    "distance": (("tof", "lidar", "ultrasonic", "radar"), "m", "max_m", "min_m", ("accuracy_m",)),
    "temperature": (
        ("temperature", "humidity", "pressure"),
        "°C",
        "max_c",
        "min_c",
        ("t_accuracy_k",),
    ),
    "humidity": (("humidity", "pressure"), "%RH", "max_rh", "min_rh", ("rh_accuracy",)),
    "pressure": (("pressure",), "hPa", "max_hpa", "min_hpa", ("p_accuracy_hpa",)),
    "gas": (("gas",), "ppm", "max_ppm", "min_ppm", ("ppm_accuracy", "relative_accuracy")),
    "particles": (("particles",), "µg/m³", "max_ug", "", ("mass_accuracy",)),
    "rotation": (("imu",), "°/s", "gyro_range_dps", "", ()),
    "acceleration": (("imu", "vibration"), "g", "acc_range_g", "", ()),
    "magnetic": (("magnetometer", "imu"), "µT", "mag_range_ut", "", ()),
    "current": (("current",), "A", "max_a", "", ("", "relative_accuracy")),
}
#: noise density and what turns it into the unit of the quantity
_DENSITY = {"rotation": ("gyro_noise_dps", 1.0), "acceleration": ("acc_noise_ug", 1e-6)}


class ChooseArgs(Args):
    quantity: Literal[
        "distance", "temperature", "humidity", "pressure", "gas", "particles", "rotation",
        "acceleration", "magnetic", "current",
    ]  # fmt: skip
    value: Num | None = _f(
        -300, 1e6, None, "largest value to measure: m, °C, %RH, hPa, ppm, °/s, g, µT, A"
    )
    least: Num | None = _f(-300, 1e6, None, "smallest value to measure")
    error: Num | None = _f(1e-9, 1e6, None, "largest error allowed, same unit")
    rate_hz: Num | None = _f(1e-3, 1e6, None, "readings per second needed")
    view_deg: Num | None = _f(0.1, 360, None, "horizontal view needed")

    @model_validator(mode="after")
    def _some(self) -> ChooseArgs:
        if self.value is not None and self.least is not None and self.least > self.value:
            raise ValueError("least is above value")
        ends = [x for x in (self.value, self.least) if x is not None]
        if self.quantity != "temperature" and any(x < 0 for x in ends):
            raise ValueError("only temperatures can be below zero here")
        if self.quantity == "humidity" and any(x > 100 for x in ends):
            raise ValueError("relative humidity ends at 100 %")
        return self


def _choose(a: ChooseArgs) -> tuple[dict[str, Any], str]:
    from vector.sensors.library import SENSORS, STATUS

    kinds, unit, top, low, errors = QUANTITIES[a.quantity]
    rows: list[dict[str, Any]] = []
    for s in SENSORS:
        v = dict(s.spec)
        # a pressure sensor counts only when it also states this quantity
        if s.kind not in kinds or (a.quantity in ("temperature", "humidity")
                                   and errors[0] not in v):  # fmt: skip
            continue
        if top and top not in v and a.quantity in ("rotation", "acceleration", "magnetic"):
            continue
        most = v.get(top)
        error, how = None, ""
        if errors:
            parts = [v.get(errors[0]) if errors[0] else 0.0]
            if len(errors) > 1:
                parts.append(v[errors[1]] * (a.value or 0) if errors[1] in v else None)
            known = [x for x in parts if x is not None]
            error = sum(known) if len(known) == len(parts) and any(known) else None
            how = "stated"
        elif a.quantity in _DENSITY:
            name, k = _DENSITY[a.quantity]
            # noise of single readings, three standard deviations, in half the reading rate
            error = 3 * v[name] * k * math.sqrt((a.rate_hz or 100) / 2) if name in v else None
            how = "noise only"
        elif "mag_noise_ut" in v:
            error, how = 3 * v["mag_noise_ut"], "noise only"
        if s.kind == "radar":
            error, how = 149.896 / v["bandwidth_mhz"], "range resolution"
            most = _reach(
                RangeArgs(method="radar", distance_m=1, **{
                    k: v[k] for k in ("freq_ghz", "bandwidth_mhz", "power_dbm", "noise_figure_db")
                })
            )[0]["noise_range_m"]  # fmt: skip
        wrong: list[str] = []
        open_: list[str] = []

        def test(
            name: str,
            need: float | None,
            has: float | None,
            ok: bool,
            wrong: list[str] = wrong,
            open_: list[str] = open_,
        ) -> None:
            if need is not None:
                if has is None:
                    open_.append(name)
                elif not ok:
                    wrong.append(name)

        if top:
            test("reach", a.value, most, most is not None and most >= (a.value or 0))
        if low:
            has = v.get(low)
            need = a.least
            if need is None and a.value is not None:
                # the largest value itself must not lie below the sensor's start; an unstated
                # start matters near zero only
                near = has is None and most is not None and a.value < 0.05 * most
                need = a.value if near or (has is not None and has > a.value) else None
            test("least", need, has, has is not None and need is not None and has <= need)
        test("error", a.error, error, error is not None and error <= (a.error or 0) * (1 + 1e-9))
        # noise is only a part of the error: offset and scale are not in the library
        if a.error is not None and how == "noise only" and "error" not in wrong + open_:
            open_.append("offset")
        rate = v.get("rate_hz") or v.get("bandwidth_hz")
        if a.quantity == "distance" or "bandwidth_hz" in v:
            test("rate", a.rate_hz, rate, rate is not None and rate >= (a.rate_hz or 0))
        else:
            test("rate", a.rate_hz, None, False)
        view = v.get("h_fov_deg")
        test("view", a.view_deg, view, view is not None and view >= (a.view_deg or 0))
        rows.append(
            {
                "key": s.key, "name": s.name, "maker": s.maker, "kind": s.kind, "note": s.note,
                "most": most, "least": v.get(low) if low else None, "error": error,
                "error_is": how, "rate_hz": rate, "view_deg": view, "wrong": wrong,
                "not_stated": open_, "fits": not wrong and not open_, "may_fit": not wrong,
            }
        )  # fmt: skip

    def best(r: dict[str, Any]) -> tuple[Any, ...]:
        left = len(r["wrong"]), len(r["not_stated"])
        return not r["fits"], not r["may_fit"], *left, r["error"] is None, r["error"] or 0

    rows.sort(key=best)
    good = [r for r in rows if r["fits"]]
    maybe = [r for r in rows if r["may_fit"] and not r["fits"]]

    def say(r: dict[str, Any]) -> str:
        out = [] if r["most"] is None else [f"to {r['most']:.3g} {unit}"]
        if r["error"] is not None:
            out.append(f"±{_si(r['error'], unit)}" if unit in ("m", "A") else
                       f"±{r['error']:.2g} {'K' if unit == '°C' else unit}")  # fmt: skip
            if r["error_is"] == "noise only":
                out[-1] += " noise alone"
        return str(r["name"]) + (f" ({', '.join(out)})" if out else "")

    text = (
        f"{len(good)} of {len(rows)} sensors of the library fit: {'; '.join(map(say, good[:4]))}."
        if good
        else f"None of the {len(rows)} sensors of the library is known to fit."
    )
    if maybe:
        text += (
            " May fit, but the library does not state everything asked for: "
            f"{', '.join(r['name'] for r in maybe[:4])}."
        )
    data = {"quantity": a.quantity, "unit": unit, "sensors": rows, "fitting": len(good),
            "maybe": len(maybe), "status": STATUS}  # fmt: skip
    return data, f"{text} Values: {STATUS}."


# ---- error budget


def _printable(s: str) -> str:
    """No line breaks, control or direction signs: the text is repeated in the answer."""
    return "".join(c for c in s if c.isprintable())


class ErrorPart(Args):
    name: Annotated[Name, AfterValidator(_printable)]
    size: Num = _f(0, 1e12, ..., "size of the error, see per and shape")
    per: Literal["value", "reading", "kelvin"] = Field(
        "value", description="size in the unit, as a share of the reading, or per kelvin"
    )
    shape: Literal["limits", "sd", "two_sd", "step"] = Field(
        "limits", description="limits ±size; one or two standard deviations; full step of a scale"
    )
    averages: bool = Field(False, description="random from reading to reading")


class BudgetArgs(Args):
    reading: Num = _f(-1e12, 1e12, 25.0)
    unit: Annotated[str, AfterValidator(_printable)] = Field("°C", max_length=12)
    parts: list[ErrorPart] = Field(
        default_factory=lambda: [
            ErrorPart(name="accuracy", size=0.1),
            ErrorPart(name="drift with temperature", size=0.005, per="kelvin"),
            ErrorPart(name="noise", size=0.05, shape="sd", averages=True),
            ErrorPart(name="scale step", size=0.0625, shape="step"),
        ],
        min_length=1,
        max_length=20,
    )
    kelvin: Num = _f(0, 500, 10.0, "how far the temperature may be from calibration")
    samples: int = Field(1, ge=1, le=10**6, description="readings averaged")
    allowed: Num | None = _f(0, 1e12, None, "largest error allowed, 95 %")


def _budget(a: BudgetArgs) -> tuple[dict[str, Any], str]:
    from vector.sensors.budget import combine_errors

    size = [
        p.size * (abs(a.reading) if p.per == "reading" else a.kelvin if p.per == "kelvin" else 1)
        for p in a.parts
    ]
    out = combine_errors(size, [p.shape for p in a.parts], [p.averages for p in a.parts], a.samples)
    rows = [
        {"name": p.name, "sd": sd, "share": share, "averages": p.averages}
        for p, sd, share in zip(a.parts, out["sd"], out["share"], strict=True)
    ]
    rows.sort(key=lambda r: -float(r["share"]))
    data = {
        "reading": a.reading, "unit": a.unit, "parts": rows, "combined_sd": out["combined"],
        "expanded": out["expanded"], "worst": out["worst"], "samples": a.samples,
        "enough": None if a.allowed is None else out["expanded"] <= a.allowed,
        "by_samples": {"n": out["n"], "expanded": out["by_n"]}, "floor": out["floor"],
    }  # fmt: skip
    text = (
        f"{a.reading:g} {a.unit} ± {out['expanded']:.3g} {a.unit} (95 %); most of it from "
        f"{rows[0]['name']} ({rows[0]['share']:.0%} of the variance). All errors at their worst "
        f"together: ± {out['worst']:.3g} {a.unit}. Averaging can bring it to "
        f"± {out['floor']:.3g} {a.unit} at best."
    )
    if a.allowed is not None:
        text += f" {'Within' if data['enough'] else 'Above'} the allowed ± {a.allowed:g} {a.unit}."
    return data, text


# ---- filters


class FilterArgs(Args):
    kind: Literal["lowpass", "highpass", "bandpass", "notch"] = "lowpass"
    rate_hz: Num = _f(0.01, 1e6, 1000.0)
    cut_hz: Num = _f(1e-4, 5e5, 20.0, "corner, lower corner of a band, or centre of the notch")
    top_hz: Num | None = _f(1e-4, 5e5, None, "upper corner of the band")
    order: int = Field(4, ge=1, le=8)
    quality: Num = _f(0.5, 200, 30.0, "centre over width of the notch")
    both_ways: bool = Field(False, description="forward and backward: no delay, not in real time")
    values: list[Reading] | None = Field(
        None, min_length=32, max_length=100_000, description="measured; without it a simulated set"
    )
    signal_hz: Num = _f(1e-4, 5e5, 5.0, "wanted part, for the delay and the simulated set")
    hum_hz: Num = _f(1e-4, 5e5, 50.0, "disturbance in the simulated set")
    seed: int = Field(0, ge=0, le=10**6)

    @model_validator(mode="after")
    def _band(self) -> FilterArgs:
        if self.kind == "bandpass" and self.top_hz is None:
            raise ValueError("a band needs top_hz")
        top = self.top_hz if self.kind == "bandpass" and self.top_hz else self.cut_hz
        if not self.cut_hz <= top < 0.499 * self.rate_hz or (
            self.kind == "bandpass" and top <= self.cut_hz
        ):
            raise ValueError("the corners must rise and lie below half the sampling rate")
        if self.signal_hz >= self.rate_hz / 2:
            raise ValueError("signal_hz must lie below half the sampling rate")
        return self


def _filter(a: FilterArgs) -> tuple[dict[str, Any], str]:
    import numpy as np

    from vector.sensors import filters as fl

    sos = fl.design(a.kind, a.rate_hz, a.cut_hz, a.top_hz, a.order, a.quality)
    n = 2000
    t = np.arange(len(a.values) if a.values else n) / a.rate_hz
    clean = None
    if a.values:
        raw = np.array(a.values, float)
    else:
        rng = np.random.default_rng(a.seed)
        clean = np.sin(2 * math.pi * a.signal_hz * t)
        raw = clean + 0.4 * np.sin(2 * math.pi * a.hum_hz * t) + rng.normal(0, 0.25, len(t))
    out = fl.run(sos, raw, a.both_ways)
    f, db, delay = fl.response(sos, a.rate_hz, a.both_ways)
    # where the filter shifts nothing: steady signals, or the middle of the band, or the fastest
    calm = {"highpass": a.rate_hz / 2, "bandpass": math.sqrt(a.cut_hz * (a.top_hz or a.cut_hz))}
    at = fl.at(sos, a.rate_hz, a.signal_hz, a.both_ways, calm.get(a.kind, 0.0))
    late = np.sin(2 * math.pi * a.signal_hz * (t - at["delay"]))
    white = fl.noise_left(sos, a.both_ways)
    # what a plain RC filter in front of the converter must do: fold-over into the used band
    band = a.top_hz if a.kind == "bandpass" and a.top_hz else a.cut_hz
    fold = a.rate_hz - band if a.kind in ("lowpass", "bandpass") else None
    thin = max(1, len(t) // 800)
    data = {
        "kind": a.kind, "simulated": a.values is None,
        "t": t[::thin], "raw": raw[::thin], "filtered": out[::thin],
        "clean": None if clean is None else clean[::thin],
        "response": {"hz": f, "db": db, "delay_ms": 1000 * delay},
        "signal_gain": at["gain"], "signal_delay_ms": 1000 * at["delay"],
        "noise_left": white, "raw_sd": float(np.std(raw)), "filtered_sd": float(np.std(out)),
        "fold_hz": fold,
        "rms_error": None if clean is None else {
            "before": float(np.sqrt(np.mean((raw - clean) ** 2))),
            # against the wanted part at the time it left the filter, once settled
            "after": float(np.sqrt(np.mean((out - late)[len(t) // 4 :] ** 2))),
        },
    }  # fmt: skip
    text = (
        f"{a.kind.capitalize()} of order {a.order if a.kind != 'notch' else 2} at {a.cut_hz:g} Hz"
        f"{f' to {a.top_hz:g} Hz' if a.kind == 'bandpass' else ''}: {at['gain']:.0%} of a "
        f"{a.signal_hz:g} Hz signal is left, {abs(1000 * at['delay']):.3g} ms "
        f"{'early' if at['delay'] < 0 else 'late'}; white noise "
        f"falls to {white:.0%}."
    )
    if fold is not None:
        text += (
            f" Whatever comes in above {fold:g} Hz folds into the band: it must be removed before "
            "the converter, no calculation can do it afterwards."
        )
    if at["gain"] < 0.7:
        text += " Careful: the filter takes away much of the signal itself."
    return data, text


Model = Callable[[Any], tuple[dict[str, Any], str]]


def handler(
    tid: str, fn: Model, seconds: float, note: str = NOTE
) -> Callable[[Any, ToolContext], Awaitable[Any]]:
    def work(a: Any, stopped: Callable[[], bool]) -> tuple[dict[str, Any], str]:
        from vector.kernel import budget

        if fn is _library:  # a table: nothing to calculate, nothing to wait for
            data, text = fn(a)
            return _clean(data), text
        if not _BUSY.acquire(timeout=5):
            raise ToolError("busy", "two calculations are already running; try again")
        try:
            with budget.limit(seconds - 7, stopped):
                data, text = fn(a)
            return _clean(data), text
        finally:
            _BUSY.release()

    async def handle(a: Any, ctx: ToolContext) -> SensorOut:
        try:
            data, text = await asyncio.to_thread(work, a, ctx.cancel.is_set)
        except ImportError as exc:
            raise ToolError("unavailable", "these models need the scientific packages") from exc
        except MemoryError as exc:
            raise ToolError("invalid_params", "this needs too much memory") from exc
        except (ValueError, OverflowError, ZeroDivisionError, ArithmeticError, IndexError) as exc:
            raise ToolError("invalid_params", str(exc) or "outside the model") from exc
        return SensorOut(tool=tid, data=data, text=f"{text} {note}")

    return handle


_TOOLS: list[tuple[str, str, str, type[Args], Model, float]] = [
    (
        "library",
        "Sensor library",
        "Typical data of common cameras, thermal, time-of-flight, lidar, ultrasonic, radar, "
        "temperature, humidity, pressure, gas, particle, inertial, magnetic, current and vibration "
        "sensors.",
        LibraryArgs,
        _library,
        10.0,
    ),
    (
        "camera",
        "Camera model",
        "Field of view, distortion, resolution on the target, depth of field, exposure, noise and "
        "motion blur of a camera and lens.",
        CameraArgs,
        _camera,
        20.0,
    ),
    (
        "thermal",
        "Thermal camera model",
        "Infrared camera: NETD, apparent temperature with emissivity, pixels on the "
        "target and ranges "
        "for detection, recognition and identification.",
        ThermalArgs,
        _thermal,
        30.0,
    ),
    (
        "range",
        "Distance sensor model",
        "Reach, accuracy and resolution of a time-of-flight, lidar, ultrasonic or radar sensor.",
        RangeArgs,
        _range,
        20.0,
    ),
    (
        "environment",
        "Environmental sensor model",
        "Temperature (Pt100, type K, thermistor), humidity and dew point, pressure and "
        "altitude, gas "
        "absorption and particulate mass from sensor readings.",
        EnvironmentArgs,
        _environment,
        20.0,
    ),
    (
        "imu",
        "Inertial sensor and attitude fusion",
        "Simulate gyro, accelerometer and magnetometer noise, Allan deviation, and attitude from a "
        "Kalman and a complementary filter.",
        ImuArgs,
        _imu,
        60.0,
    ),
    (
        "fuse",
        "Distance sensor fusion",
        "Combine distance readings of several sensors, leaving out contradictory ones, "
        "or simulate a "
        "Kalman track.",
        FuseArgs,
        _fuse,
        30.0,
    ),
    (
        "calibrate",
        "Sensor calibration",
        "Calibrate a camera from views of a flat target, or an accelerometer or magnetometer from "
        "readings in many orientations; without data a simulated set.",
        CalibrateArgs,
        _calibrate,
        60.0,
    ),
    (
        "diagnostics",
        "Machine diagnostics sensing",
        "Current shunt and voltage divider error budgets, bearing damage frequencies and envelope "
        "analysis, vibration severity (ISO 20816).",
        DiagnosticsArgs,
        _diagnostics,
        30.0,
    ),
    (
        "coverage",
        "Sensor placement and coverage",
        "What sensors see of an area with obstacles in 3D, blind spots, and choice of places for a "
        "given number of sensors.",
        CoverageArgs,
        _coverage,
        60.0,
    ),
    (
        "choose",
        "Choice of a sensor",
        "Which sensors of the library meet a need: quantity, largest and smallest value, allowed "
        "error, readings per second, view.",
        ChooseArgs,
        _choose,
        15.0,
    ),
    (
        "budget",
        "Error budget",
        "Combine offset, drift, noise and step errors of any sensor to a 95 % uncertainty; what "
        "averaging can bring.",
        BudgetArgs,
        _budget,
        15.0,
    ),
    (
        "filter",
        "Signal filter",
        "Low, high, band pass or notch filter on measured or simulated readings: response, delay, "
        "noise left, fold-over.",
        FilterArgs,
        _filter,
        20.0,
    ),
]


def _scope(_a: Any, _ctx: ToolContext) -> list[tuple[str, str | None]]:
    return [(CAP, None)]


def _sources(_a: Any, out: Any) -> tuple[str, str, str | None, list[str]]:
    return "tool", out.tool.replace(".", ":"), None, [out.text]


def _health(_ctx: ToolContext) -> tuple[str, list[str]]:
    from importlib.util import find_spec

    gone = [m for m in ("numpy", "scipy") if find_spec(m) is None]
    return ("unavailable", [f"{m} is not installed" for m in gone]) if gone else ("available", [])


ARGS: dict[str, type[Args]] = {key: args for key, _, _, args, _, _ in _TOOLS}


def sensor_tools() -> list[Tool]:
    return [
        Tool(
            define(
                id=f"sensor.{key}",
                name=name,
                category="engineering",
                description=description,
                input_model=args,
                output_model=SensorOut,
                capabilities=(CAP,),
                risk=0,
                side_effect="none",
                status="implemented",
                timeout_s=limit,
                version={"fuse": "0.3.0", "diagnostics": "0.3.0", "environment": "0.3.0"}.get(
                    key, "0.1.0" if key in ("library", "budget") else "0.2.0"
                ),
                limits=Limits(max_output_bytes=4_000_000),
                documentation="Pure computation; methods, checks and limits in docs/sensors.md.",
            ),
            args,
            SensorOut,
            handler(f"sensor.{key}", fn, limit),
            _scope,
            _sources,
            _health,
        )
        for key, name, description, args, fn, limit in _TOOLS
    ]
