"""Head-mounted display and audio tools (``vector.headset``; Directive #6 M6).

``headset.optics`` traces rays in the forge worker (``forge.compute``); the others are pure
computation (R0, ``headset.model``). No device is read or driven. Methods, checks and limits:
docs/headset.md.
"""

from __future__ import annotations

import base64
import math
from typing import Annotated, Any, Literal

from pydantic import Field

from vector.headset.optics_spec import OpticsSpec
from vector.tools.base import Args, Out, Tool, ToolContext, define
from vector.tools.forge import CAPABILITY, ForgeOut, _compute_scope, _run_cad
from vector.tools.forge import _sources as _forge_sources
from vector.tools.models import Limits
from vector.tools.sensing import Coord, Model, Num, SensorOut, _f, _health, _sources, handler

CAP = "headset.model"
NOTE = "Model, not a measurement: no device is connected."
Range = tuple[
    Annotated[float, Field(ge=0, le=1000, allow_inf_nan=False)],
    Annotated[float, Field(ge=0, le=1000, allow_inf_nan=False)],
]
Seed = Annotated[int, Field(ge=0, le=9999)]


def _ordered(r: tuple[float, float], what: str) -> tuple[float, float]:
    if r[0] > r[1]:
        raise ValueError(f"{what}: the first value must be the smaller one")
    return r


# ---- optics (forge worker)


class OpticsArgs(Args, OpticsSpec):
    """See ``OpticsSpec``."""


def _optics_text(r: dict[str, Any]) -> str:
    v, e, li = r["fov_deg"], r["eyebox"], r["light"]
    field, d = r["field"], r["distortion"]
    text = (
        f"{r['kind']}: {v['horizontal']:.1f}° × {v['vertical']:.1f}° field of view, "
        f"{r['pixels_per_degree']:.0f} pixels per degree; blur {field['blur_arcmin'][0]:.1f}′ in "
        f"the middle and {field['blur_arcmin'][6]:.1f}′ at three quarters of the way to the corner "
        f"(a pixel is {r['pixel_arcmin']:.1f}′); eyebox for the whole picture {e['wide_mm']:.1f} × "
        f"{e['high_mm']:.1f} mm{' or more' if e['wide_mm'] >= e['scanned_mm'] else ''}; "
        f"{li['to_eye_nits']:.0f} cd/m² reach the eye"
    )
    if d["corner_percent"] is not None:
        text += f"; distortion {d['largest_radial_percent']:+.1f} % at most"
        if abs(d["stretch_percent"]) > 1:
            text += f", the picture is {d['stretch_percent']:+.1f} % higher than wide"
        text += f", {d['after_correction_px']:.2f} pixels after software correction"
    if li["contrast_ratio"] is not None and li["outside_share"] > 0:
        text += f"; {li['contrast_ratio']:.1f}:1 against the scene behind"
    if r["display_not_filled"]:
        text += f"; the lens cuts the picture off ({', '.join(r['display_not_filled'])})"
    if r["eye_clearance_mm"] < 12:
        near = r["eye_clearance_mm"]
        text += f"; only {near:.0f} mm in front of the eye: no room for glasses, 12 mm is usual"
    return text


async def _optics(a: OpticsArgs, ctx: ToolContext) -> Out:
    return await _run_cad(
        ctx, "headset.optics", "optics.display", {"optics": a.model_dump()}, "quick", _optics_text
    )


# ---- display choice


class DisplayArgs(Args):
    fov_deg: Num = _f(5, 120, 40.0, "wanted horizontal field of view of one eye")
    pixels_per_degree: Num = _f(5, 120, 30.0, "wanted sharpness; 60 is normal eyesight")
    light_share: Num = _f(0.0001, 1, 0.125, "share of display light that reaches the eye")
    nits_at_eye: Num = _f(1, 1e6, 100.0)
    kind: Literal["any", "oled", "lcd", "microled", "dlp", "lcos"] = "any"


def _display(a: DisplayArgs) -> tuple[dict[str, Any], str]:
    from vector.headset.panels import PANELS, centre_ppd, suits

    wanted = a.pixels_per_degree / centre_ppd(1.0, a.fov_deg)

    rows = []
    for p in PANELS:
        if a.kind not in ("any", p.kind):
            continue
        r = suits(p, a.fov_deg, a.pixels_per_degree, a.light_share, a.nits_at_eye)
        rows.append(
            {
                "key": p.key,
                "name": p.name,
                "maker": p.maker,
                "kind": p.kind,
                "pixels": [p.width, p.height],
                "size_mm": [p.w_mm, p.h_mm],
                "diagonal_in": p.diagonal_in,
                "pitch_um": p.pitch_um,
                "nits": p.nits,
                "contrast": p.contrast,
                "hz": p.hz,
                "power_mw": p.power_mw,
                "note": p.note,
                **r,
                "fits": bool(r["lens_ok"] and r["sharp_enough"] and r["bright_enough"]),
            }
        )
    rows.sort(key=lambda r: (not r["fits"], r["power_mw"]))
    good = [r for r in rows if r["fits"]]
    data = {
        "displays": rows,
        "fitting": len(good),
        "wanted_pixels": wanted,
        "to_check": True,
    }
    text = (
        f"{a.fov_deg:g}° at {a.pixels_per_degree:g} pixels per degree in the middle needs "
        f"{wanted:.0f} pixels across. "
    )
    if good:
        b = good[0]
        text += (
            f"{len(good)} of {len(rows)} displays fit; least power: {b['name']}, "
            f"{b['pixels_per_degree']:.0f} pixels per degree with a {b['focal_mm']:.0f} mm lens, "
            f"{b['nits_at_eye']:.0f} cd/m² at the eye."
        )
    else:
        why = [
            n
            for n, k in (
                ("sharpness", "sharp_enough"),
                ("brightness", "bright_enough"),
                ("a lens that can be made", "lens_ok"),
            )
            if not any(r[k] for r in rows)
        ]
        text += "No display of the library fits" + (f": none has {', '.join(why)}." if why else ".")
    return data, text + " Library values are typical and must be checked in the data sheets."


# ---- overlay


class OverlayArgs(Args):
    fov_h_deg: Num = _f(5, 120, 40.0)
    fov_v_deg: Num = _f(5, 120, 25.0)
    width: int = Field(1920, ge=64, le=8192)
    height: int = Field(1080, ge=64, le=8192)
    object_m: Num = _f(0.2, 1000, 1.0, "distance of the thing that is marked")
    image_m: Num = _f(0.2, 1000, 2.0, "distance of the virtual image")
    latency_ms: Num = _f(0, 300, 30.0, "head movement to light")
    prediction: bool = True
    head_dps: Num = _f(0, 500, 60.0, "speed of the head for the error budget")
    angle_sd_deg: Num = _f(0, 10, 0.1, "error of the tracked head angle")
    place_sd_mm: Num = _f(0, 200, 2.0, "error of the tracked head place")
    eye_sd_mm: Num = _f(0, 20, 1.0, "error of the assumed eye place")
    distortion_px: Num = _f(0, 100, 0.5)
    points: list[tuple[Coord, Coord, Coord, Coord, Coord]] = Field(
        default_factory=list,
        max_length=200,
        description="alignment: x ahead, y left, z up from the head in m, then the pixel u, v at "
        "which the wearer saw it; empty: simulated with aim_sd_px",
    )
    count: int = Field(20, ge=6, le=100, description="simulated alignment points")
    aim_sd_px: Num = _f(0, 50, 3.0)
    seed: Seed = 0


def _overlay(a: OverlayArgs) -> tuple[dict[str, Any], str]:
    import numpy as np

    from vector.headset import register as R

    k = R.view_matrix((a.fov_h_deg, a.fov_v_deg), (a.width, a.height))
    eye = np.array([0.07, 0.032, -0.03])  # generic: eye ahead of, beside and below the tracker
    rng = np.random.default_rng(a.seed)
    left = 0.1 if a.prediction else 1.0
    budget = R.error_budget(
        focal_px=float(k[0, 0]),
        object_m=a.object_m,
        image_m=a.image_m,
        angle_sd_deg=a.angle_sd_deg,
        place_sd_mm=a.place_sd_mm,
        eye_sd_mm=a.eye_sd_mm,
        latency_ms=a.latency_ms,
        head_dps=a.head_dps,
        predicted=1 - left,
        distortion_px=a.distortion_px,
    )
    simulated = not a.points
    if a.points:
        t = np.array(a.points)
        p3, uv = t[:, :3], t[:, 3:]
    else:
        far = rng.uniform(0.4, 3.0, a.count)
        w = far * math.tan(math.radians(a.fov_h_deg / 2)) * 0.85
        h = far * math.tan(math.radians(a.fov_v_deg / 2)) * 0.85
        n = a.count
        p3 = eye + np.column_stack([far, rng.uniform(-1, 1, n) * w, rng.uniform(-1, 1, n) * h])
        uv, _ = R.to_display(k, np.eye(4), eye, p3)
        uv = uv + rng.normal(0, a.aim_sd_px, uv.shape)
    m, e = R.align(p3, uv)
    fit = float(np.sqrt(np.mean(np.sum(e**2, 1))))
    align: dict[str, Any] = {
        "points": len(p3),
        "matrix": m,
        "seen": uv,
        "fitted": uv + e,
        "fit_rms_px": fit,
        "simulated": simulated,
    }
    if simulated:  # at places the wearer did not aim at, against the exact projection
        far = rng.uniform(0.4, 3.0, 400)
        w = far * math.tan(math.radians(a.fov_h_deg / 2)) * 0.8
        h = far * math.tan(math.radians(a.fov_v_deg / 2)) * 0.8
        q = eye + np.column_stack([far, rng.uniform(-1, 1, 400) * w, rng.uniform(-1, 1, 400) * h])
        true, _ = R.to_display(k, np.eye(4), eye, q)
        align["new_points_rms_px"] = float(np.sqrt(np.mean(np.sum((R.apply(m, q) - true) ** 2, 1))))
    # a box to mark, straight ahead, in world axes
    d, s = a.object_m, a.object_m * math.tan(math.radians(a.fov_v_deg / 2)) * 0.45
    corners = np.array(
        [[d + i * s, j * s, 1.57 + n * s] for i in (0, 1) for j in (-1, 1) for n in (-1, 1)]
    )
    # a grid on a wall behind shows how the world moves in the view
    back = max(2.5 * d, 3.0)
    side = back * math.tan(math.radians(a.fov_h_deg / 2)) / 3
    wall = np.array([[back, i * side, 1.57 + j * side] for j in range(-4, 5) for i in range(-6, 7)])
    view = R.overlay_view(
        latency_ms=a.latency_ms, predicted=a.prediction, seconds=4, swing_deg=12, k=k,
        points=np.vstack([corners, wall]), eye=eye, seed=a.seed, marked=8,
    )  # fmt: skip
    parts = budget["parts_px"]
    worst = max(parts, key=lambda x: parts[x])
    names = {
        "delay": "the delay",
        "head_angle": "the head angle",
        "head_place": "the head place",
        "eye_place": "the eye place",
        "distortion_left": "remaining distortion",
    }
    data = {
        "size": [a.width, a.height],
        "budget": budget,
        "alignment": align,
        "view": view,
        "prediction": a.prediction,
    }
    text = (
        f"A drawing at {a.object_m:g} m is off by {budget['total_px']:.1f} pixels "
        f"({budget['total_deg']:.2f}°, {budget['total_mm']:.1f} mm); most comes from "
        f"{names[worst]} ({parts[worst]:.1f} pixels"
        + (", taking prediction to remove 90 % of it). " if a.prediction else "). ")
        + f"In the simulated head movement it is off by {view['rms_px']:.1f} pixels rms "
        f"{'with' if a.prediction else 'without'} prediction. "
        f"Alignment from {len(p3)} {'simulated ' if simulated else ''}points: {fit:.1f} pixels "
        "left on them"
    )
    if simulated:
        text += f", {align['new_points_rms_px']:.1f} on new points"
    conflict = budget["depth_conflict_dioptres"]
    if conflict > 0.3:
        text += (
            f". The eyes focus at {a.image_m:g} m but point at {a.object_m:g} m "
            f"({conflict:.1f} dioptres apart; more than about 0.3 tires)"
        )
    return data, text + "."


# ---- head tracking


class TrackArgs(Args):
    seconds: Num = _f(3, 60, 20.0)
    rate_hz: Num = _f(50, 500, 200.0, "gyro and accelerometer")
    camera_hz: Num = _f(1, 60, 30.0)
    swing_deg: Num = _f(2, 60, 35.0, "how far the head turns")
    gyro_noise_dps: Num = _f(0.0005, 1, 0.01, "°/s/√Hz")
    gyro_bias_dps: Num = _f(0, 20, 0.5)
    pixel_sd: Num = _f(0.01, 10, 0.5, "error of a marker in the camera picture")
    camera_fov_deg: Num = _f(30, 140, 90.0)
    camera_px: int = Field(640, ge=64, le=4096)
    markers: int = Field(24, ge=4, le=80)
    blind_from_s: Num = _f(0, 60, 8.0)
    blind_for_s: Num = _f(0, 30, 3.0, "the camera sees nothing for this long")
    latency_ms: Num = _f(0, 200, 30.0)
    seed: Seed = 0


def _track(a: TrackArgs) -> tuple[dict[str, Any], str]:
    from vector.headset.register import head_tracking

    if a.seconds * a.rate_hz > 12000:
        raise ValueError("at most 12 000 steps: shorten the time or lower the rate")
    kw = a.model_dump(exclude={"blind_from_s", "blind_for_s"})
    blind = (a.blind_from_s, a.blind_from_s + a.blind_for_s) if a.blind_for_s else None
    d = head_tracking(**kw, blind_s=blind)
    r, late, place = d["rms_deg"], d["late_deg"], d["place_rms_mm"]
    d["blind_s"] = blind
    text = (
        f"Head angle error over {a.seconds:g} s: gyro alone {r['gyro_only']:.2f}° rms "
        f"({d['gyro_only_end_deg']:.1f}° at the end), "
    )
    if r["camera_only"] is not None:
        text += f"camera alone {r['camera_only']:.3f}°, "
    text += (
        f"both together {r['fused']:.3f}° and {place['fused']:.1f} mm. After {a.latency_ms:g} ms "
        f"delay the picture is {late['as_is']:.2f}° behind, {late['predicted']:.2f}° with "
        f"prediction. Simulated movement and sensors, {d['markers_seen']:.0f} markers in view."
    )
    return d, text


# ---- audio


class SpeakerArgs(Args):
    fs_hz: Num = _f(10, 5000, 180.0, "resonance of the driver in free air")
    qts: Num = _f(0.1, 5, 0.7)
    qes: Num = _f(0.1, 10, 0.8)
    vas_l: Num = _f(0.0001, 1000, 0.05, "air volume as stiff as the suspension")
    box_l: Num = _f(0.0001, 1000, 0.03)
    area_cm2: Num = _f(0.1, 5000, 8.0, "moving area")
    xmax_mm: Num = _f(0.05, 100, 1.0)
    power_w: Num = _f(0.001, 5000, 1.0)
    distance_m: Num = _f(0.01, 100, 0.05)


def _speaker(a: SpeakerArgs) -> tuple[dict[str, Any], str]:
    import numpy as np

    from vector.headset import audio as A

    if a.qts > a.qes:
        raise ValueError("qts cannot be larger than qes: the total Q includes the electrical one")
    b = A.closed_box(a.fs_hz, a.qts, a.qes, a.vas_l, a.box_l, a.area_cm2, a.xmax_mm)
    f = np.logspace(math.log10(20), math.log10(20000), 160)
    rel = A.box_response(f, b["resonance_hz"], b["q"])
    level = b["sensitivity_db"] + 10 * math.log10(a.power_w) - 20 * math.log10(a.distance_m) + rel
    cap = A.excursion_level(f, a.area_cm2, a.xmax_mm, a.distance_m)
    out = np.minimum(level, cap)
    band = out[(f >= 300) & (f <= 3400)]
    loud = float(np.min(band))
    limited = f[cap < level]
    data: dict[str, Any] = {
        "box": b,
        "f_hz": f,
        "level_db": out,
        "power_level_db": level,
        "travel_level_db": cap,
        "speech_level_db": loud,
        "travel_limited_below_hz": float(limited[-1]) if len(limited) else None,
        "safe_hours": A.safe_hours(float(np.max(band))),
    }
    text = (
        f"Closed box: resonance {b['resonance_hz']:.0f} Hz, Q {b['q']:.2f}, −3 dB at "
        f"{b['f3_hz']:.0f} Hz, {b['sensitivity_db']:.1f} dB for 1 W at 1 m. With "
        f"{a.power_w:g} W at {a.distance_m:g} m at least {loud:.0f} dB over the "
        "speech band (300 to 3400 Hz)"
    )
    if data["travel_limited_below_hz"]:
        text += f"; below {data['travel_limited_below_hz']:.0f} Hz the cone travel limits it"
    if data["safe_hours"] < 8:
        text += f". Above {data['safe_hours'] * 60:.0f} minutes a day this harms hearing (NIOSH)"
    return data, text + "."


class MicrophonesArgs(Args):
    layout: Literal["endfire", "broadside", "circle"] = "endfire"
    count: int = Field(4, ge=2, le=16)
    spacing_mm: Num = _f(3, 500, 20.0)
    method: Literal["sum", "super"] = "super"
    talker_deg: Num = _f(-180, 180, 0.0)
    snr_db: Num = _f(-20, 40, 0.0, "talker over noise at one microphone")
    noise: Literal["diffuse", "point"] = "diffuse"
    seconds: Num = _f(1, 8, 4.0)
    listen: bool = Field(False, description="return the sound before and after (16-bit WAV)")
    seed: Seed = 0


def _wav(x: Any, rate: int, peak: float) -> str:
    import io
    import wave

    import numpy as np

    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.clip(x / peak, -1, 1) * 32000).astype("<i2").tobytes())
    return base64.b64encode(buf.getvalue()).decode()


def _microphones(a: MicrophonesArgs) -> tuple[dict[str, Any], str]:
    import numpy as np

    from vector.headset import audio as A

    p = A.layout(a.layout, a.count, a.spacing_mm / 1000)
    az = math.radians(a.talker_deg)
    r = A.suppress(
        p, snr_db=a.snr_db, method=a.method, talker_deg=a.talker_deg, rate=16000,
        seconds=a.seconds, seed=a.seed, noise=a.noise,
    )  # fmt: skip
    ang = np.radians(np.arange(-180, 181, 3))
    pats = [
        {"hz": f, "db": np.maximum(A.pattern(A.weights(p, f, a.method, az), p, f, ang), -40)}
        for f in (500.0, 1000.0, 2000.0, 4000.0)
    ]
    f = np.logspace(2, math.log10(8000), 40)
    gain = [A.directivity(A.weights(p, float(x), a.method, az), p, float(x), az) for x in f]
    alias = A.C / (2 * a.spacing_mm / 1000)
    signals = r.pop("signals")
    spec = r.pop("spectrograms")
    lo, hi = float(np.percentile(spec[0], 5)), float(np.max(spec[0]))
    data: dict[str, Any] = {
        **r,
        "places_mm": p * 1000,
        "angle_deg": np.degrees(ang),
        "patterns": pats,
        "f_hz": f,
        "directivity_db": gain,
        "alias_free_hz": alias,
        "gain_db": r["array_db"] - r["one_mic_db"],
        "total_gain_db": r["both_db"] - r["one_mic_db"],
        "spectrograms": {
            "seconds": a.seconds,
            "top_hz": 8000,
            # 0 to 99 of the range of the first picture, one text row per frequency
            "rows": [
                [
                    "".join(f"{int(v):02d}" for v in line)
                    for line in np.clip((s - lo) / (hi - lo) * 99, 0, 99)
                ]
                for s in spec
            ],
        },
        "simulated": True,
    }
    if a.listen:
        peak = float(np.max(np.abs(signals["before"])))
        data["wav"] = {
            k: _wav(v, r["rate"], peak if k == "before" else float(np.max(np.abs(v))) * 1.05)
            for k, v in signals.items()
        }
    text = (
        f"{a.count} microphones, {a.spacing_mm:g} mm apart: signal to distortion from "
        f"{r['one_mic_db']:.1f} dB at one microphone to {r['array_db']:.1f} dB with the array and "
        f"{r['both_db']:.1f} dB with noise suppression too (synthetic voice, "
        f"{'noise from all around' if a.noise == 'diffuse' else 'one noise source at the side'}). "
        f"Side lobes as strong as the talker are possible above {alias:.0f} Hz."
    )
    return data, text


# ---- radio


class RadioArgs(Args):
    link: Literal["ble", "wifi", "lora"] = "ble"
    distance_m: Num = _f(0.1, 100_000, 10.0)
    place: Literal["free", "outdoor", "indoor_open", "office", "building"] = "office"
    tx_dbm: Num | None = _f(-30, 36, None, "0 for BLE, 15 for Wi-Fi, 14 for LoRa if left out")
    tx_dbi: Num = _f(-20, 30, 0.0)
    rx_dbi: Num = _f(-20, 30, 0.0)
    body_db: Num = _f(0, 40, 5.0, "loss from the head and body")
    wall_db: Num = _f(0, 100, 0.0)
    fade_db: Num = _f(0, 40, 10.0, "reserve kept for fading")
    tx_h_m: Num = _f(0.1, 500, 1.7, "outdoors: height of the sending antenna")
    rx_h_m: Num = _f(0.1, 500, 1.7, "outdoors: height of the receiving antenna")
    band_ghz: Literal["2.4", "5"] = "2.4"
    bandwidth_mhz: Literal[20, 40, 80] = 20
    lora_mhz: Literal[433, 868, 915] = 868
    lora_khz: Literal[125, 250, 500] = 125
    payload: int = Field(20, ge=1, le=222, description="LoRa: bytes per message")
    interval_s: Num = _f(0.1, 86400, 60.0, "LoRa: one message every")


def _radio(a: RadioArgs) -> tuple[dict[str, Any], str]:
    from vector.headset import radio as W

    tx = a.tx_dbm if a.tx_dbm is not None else {"ble": 0.0, "wifi": 15.0, "lora": 14.0}[a.link]
    if a.link == "ble":
        mhz = 2440.0
        rates: list[dict[str, Any]] = [
            {"name": k, "kbps": r, "sens": s} for k, (s, r) in W.BLE.items()
        ]
    elif a.link == "wifi":
        mhz = 2437.0 if a.band_ghz == "2.4" else 5500.0
        if a.band_ghz == "2.4" and a.bandwidth_mhz == 80:
            raise ValueError("80 MHz channels exist only at 5 GHz")
        wide = a.bandwidth_mhz / 20
        # 40 and 80 MHz carry 108 and 234 data tones instead of 52
        tones = {20: 1.0, 40: 108 / 52, 80: 234 / 52}[a.bandwidth_mhz]
        rates = [
            {"name": k, "kbps": r * 1000 * tones, "sens": s + 10 * math.log10(wide)}
            for k, (s, r) in W.WIFI.items()
        ]
    else:
        mhz = float(a.lora_mhz)
        rates = []
        for sf in range(7, 13):
            air = W.lora_airtime(a.payload, sf, a.lora_khz)
            rates.append(
                {
                    "name": f"sf{sf}",
                    "kbps": air["bit_rate_bps"] / 1000,
                    "sens": W.lora_sensitivity(sf, a.lora_khz),
                    "airtime_ms": air["airtime_ms"],
                    "duty": air["airtime_ms"] / 1000 / a.interval_s,
                }
            )
    rows, end = [], W.MEASURED_TO[a.place]
    for r in rates:
        ln = W.link(
            mhz=mhz, tx_dbm=tx, tx_dbi=a.tx_dbi, rx_dbi=a.rx_dbi, body_db=a.body_db,
            wall_db=a.wall_db, sensitivity=r.pop("sens"), distance_m=a.distance_m, place=a.place,
            fade_db=a.fade_db, tx_m=a.tx_h_m, rx_m=a.rx_h_m,
        )  # fmt: skip
        ln["range_m"], ln["beyond"] = min(ln["range_m"], end), ln["range_m"] > end
        rows.append({**r, **ln, "works": ln["margin_db"] >= a.fade_db})
    good = [r for r in rows if r["works"]]
    best = max(good, key=lambda r: r["kbps"]) if good else None
    # the most sensitive setting reaches furthest, also where the reach is cut off
    far = min(rows, key=lambda r: r["sensitivity_dbm"])
    top = max(4 * a.distance_m, 1.3 * far["range_m"])
    d = [top * 10 ** (-3 * (1 - i / 60)) for i in range(61)]
    got = rows[0]["received_dbm"] + rows[0]["path_db"]

    def loss(x: float) -> float:
        return W.path_db(x, mhz, a.place, a.tx_h_m, a.rx_h_m)

    data = {
        "link": a.link,
        "mhz": mhz,
        "distance_m": a.distance_m,
        "rates": rows,
        "best": best["name"] if best else None,
        "received_dbm": rows[0]["received_dbm"],
        "eirp_dbm": rows[0]["eirp_dbm"],
        "path_db": rows[0]["path_db"],
        "longest_m": far["range_m"],
        "beyond": far["beyond"],
        "best_kbps": best["kbps"] if best else None,
        "reliable": (best or far)["reliable"],
        "curve": {
            "d_m": d,
            "dbm": [got - loss(x) for x in d],
        },
    }
    where = {"free": "free space", "outdoor": "outdoors", "indoor_open": "an open room",
             "office": "an office", "building": "a building"}[a.place]  # fmt: skip
    text = (
        f"{a.distance_m:g} m through {where}: {rows[0]['received_dbm']:.0f} dBm arrive after "
        f"{rows[0]['path_db']:.0f} dB path loss. "
    )
    if best:
        rate = f"{best['kbps'] / 1000:.3g} Mbit/s" if best["kbps"] >= 1000 else ""
        text += (
            f"Fastest setting that keeps {a.fade_db:g} dB in reserve: {best['name'].upper()}, "
            f"{rate or format(best['kbps'], '.3g') + ' kbit/s'} on air. "
        )
    else:
        text += f"No setting keeps {a.fade_db:g} dB in reserve. "
    more = "more than " if far["beyond"] else ""
    text += (
        f"Longest reach with that reserve: {more}{far['range_m']:.0f} m ({far['name'].upper()})."
    )
    if far["beyond"]:
        text += " The loss figures hold no further, so the reach is not calculated beyond that."
    if a.distance_m > end:
        text += f" At {a.distance_m:g} m they are a guess."
    if a.link == "lora" and a.lora_mhz == 868:
        over = [r["name"].upper() for r in rows if r["duty"] > 0.01]
        if over:
            text += f" Over the 1 % air time usual at 868 MHz in Europe: {', '.join(over)}."
    if a.place == "outdoor":
        text += f" Antennas {a.tx_h_m:g} and {a.rx_h_m:g} m above flat ground, free line of sight."
    region = "US" if a.link == "lora" and a.lora_mhz == 915 else "European"
    # 10 mW and 25 mW of effective power are 12.15 and 16.15 dBm against an isotropic antenna
    lora = {433: 12.15, 868: 16.15, 915: 36.0}[a.lora_mhz]
    limit = {"ble": 20.0, "wifi": 20.0 if a.band_ghz == "2.4" else 30.0, "lora": lora}[a.link]
    if data["eirp_dbm"] > limit:
        text += f" {data['eirp_dbm']:.0f} dBm radiated is above the usual {region} {limit:g} dBm."
    return data, text


# ---- fit and surroundings


class FitArgs(Args):
    ipd_mm: Range = Field((58.0, 70.0), description="eye distances the lenses can be set to")
    eyebox_mm: Num = _f(0, 50, 5.0)
    circumference_mm: Range = Field((520.0, 620.0), description="range of the head band")
    mass_g: Num = _f(1, 5000, 350.0)
    forward_mm: Num = _f(
        -200, 300, 60.0, "centre of mass of the device ahead of the top neck joint (ear canal)"
    )
    head_kg: Num = _f(2, 8, 4.5)
    body_kg: Num | None = _f(
        30, 250, None, "head and neck mass from the body model instead of head_kg (Winter: 8.1 %)"
    )


def _fit(a: FitArgs) -> tuple[dict[str, Any], str]:
    from vector.headset import fit as F

    head = a.head_kg
    if a.body_kg is not None:
        from vector.forge.body import SEGMENTS

        head = SEGMENTS["head_neck"].mass * a.body_kg
    d = F.check_fit(
        ipd_mm=_ordered(a.ipd_mm, "ipd_mm"),
        eyebox_mm=a.eyebox_mm,
        circumference_mm=_ordered(a.circumference_mm, "circumference_mm"),
        mass_g=a.mass_g,
        forward_mm=a.forward_mm,
        head_kg=head,
    )
    d["head_kg"] = head
    p = d["people"]
    text = (
        f"Fits {p['men']['both']:.0%} of men and {p['women']['both']:.0%} of women (lenses "
        f"{p['men']['eyes']:.0%} / {p['women']['eyes']:.0%}, band {p['men']['band']:.0%} / "
        f"{p['women']['band']:.0%}). {a.mass_g:g} g at {a.forward_mm:g} mm ahead: "
        f"{d['torque_nm']:.2f} N·m on the neck, {d['neck_load_ratio']:.2f} times the head alone"
    )
    if d["counterweight_g_at_100mm"] > 0:
        text += f"; {d['counterweight_g_at_100mm']:.0f} g worn 100 mm behind would balance it"
    return d, text + ". Body data from memory of the ANSUR surveys: check before production."


class SurroundingsArgs(Args):
    temperature_c: Num | None = _f(-40, 60, None)
    humidity: Num | None = _f(0, 100, None)
    noise_dba: Num | None = _f(0, 160, None)
    co_ppm: Num | None = _f(0, 10000, None)
    co2_ppm: Num | None = _f(0, 200000, None)
    h2s_ppm: Num | None = _f(0, 1000, None)
    oxygen_percent: Num | None = _f(0, 30, None)
    pm25_ug_m3: Num | None = _f(0, 5000, None)


def _surroundings(a: SurroundingsArgs) -> tuple[dict[str, Any], str]:
    from vector.headset import fit as F
    from vector.headset.audio import safe_hours

    given = a.model_dump(exclude={"temperature_c", "humidity"}, exclude_none=True)
    if (a.temperature_c is None) != (a.humidity is None):
        raise ValueError("the heat index needs both temperature_c and humidity")
    if a.temperature_c is not None and a.humidity is not None:
        given["heat_index_c"] = F.heat_index(a.temperature_c, a.humidity)
    if not given:
        raise ValueError("give at least one reading")
    rows = F.monitor(given)
    data: dict[str, Any] = {"readings": rows}
    names = {"heat_index_c": "heat index", "noise_dba": "noise", "co_ppm": "CO", "co2_ppm": "CO₂",
             "h2s_ppm": "H₂S", "oxygen_percent": "oxygen", "pm25_ug_m3": "fine dust"}  # fmt: skip
    text = "; ".join(
        f"{names[r['key']]} {r['value']:.4g} {r['unit']}: {r['state']}"
        + ("" if r["state"] == "ok" else f" ({r['source']})")
        for r in rows
    )
    if a.noise_dba is not None:
        data["safe_hours"] = safe_hours(a.noise_dba)
        if data["safe_hours"] < 8:
            text += f"; at most {data['safe_hours'] * 60:.3g} minutes a day without ear protection"
    return data, text[0].upper() + text[1:] + ". Not a certified safety device."


_TOOLS: list[tuple[str, str, str, type[Args], Model, float]] = [
    ("display", "Display choice for a headset",
     "Compare small displays (OLED, LCD, micro-LED, DLP, LCoS) for a field of view, sharpness and "
     "brightness at the eye.", DisplayArgs, _display, 10.0),
    ("overlay", "Augmented reality registration",
     "How far a drawing lies beside the real thing: error budget (delay, tracking, eye place), "
     "display alignment from sighted points, simulated head movement.", OverlayArgs, _overlay,
     30.0),
    ("track", "Head tracking",
     "Simulate head tracking with gyro and accelerometer, camera and markers, and a Kalman filter "
     "with both; delay and prediction.", TrackArgs, _track, 60.0),
    ("speaker", "Loudspeaker in a closed box",
     "Resonance, frequency response, loudness at the ear, cone travel limit and safe listening "
     "time.", SpeakerArgs, _speaker, 15.0),
    ("microphones", "Microphone array and noise suppression",
     "Directivity and beam pattern of a microphone array, and simulated speech before and after "
     "beamforming and noise suppression.", MicrophonesArgs, _microphones, 45.0),
    ("radio", "Wireless link budget",
     "BLE, Wi-Fi or LoRa: received power, reserve, fastest setting, reach, LoRa air time.",
     RadioArgs, _radio, 10.0),
    ("fit", "Headset fit",
     "Share of people whose eye distance and head size a headset fits, and its load on the neck.",
     FitArgs, _fit, 10.0),
    ("surroundings", "Surroundings monitor",
     "Heat index, noise, gas and dust readings against published limits.", SurroundingsArgs,
     _surroundings, 10.0),
]  # fmt: skip
ARGS: dict[str, type[Args]] = {
    "optics": OpticsArgs,
    **{key: args for key, _, _, args, _, _ in _TOOLS},
}


def _scope(_a: Any, _ctx: ToolContext) -> list[tuple[str, str | None]]:
    return [(CAP, None)]


def _optics_health(ctx: ToolContext) -> tuple[str, list[str]]:
    from importlib.util import find_spec

    if ctx.forge is None or ctx.forge.runner is None:
        return "unavailable", ["the forge worker is not configured"]
    if find_spec("optiland") is None:
        return "unavailable", ["Optiland not installed (backend 'forge' extra)"]
    return "available", []


def headset_tools() -> list[Tool]:
    optics = Tool(
        define(
            id="headset.optics",
            name="Headset display optics",
            category="engineering",
            description="Trace rays through near-eye optics (single lens, aspheric lens shaped "
            "for sharpness, Erfle eyepiece, birdbath, tilted combiner): field of view, sharpness, "
            "colour, distortion and its correction, eyebox, brightness and see-through.",
            input_model=OpticsArgs,
            output_model=ForgeOut,
            capabilities=(CAPABILITY,),
            risk=0,
            side_effect="compute",
            status="implemented",
            timeout_s=60.0,
            version="0.2.0",
            limits=Limits(max_output_bytes=4_000_000),
            documentation="Runs Optiland in the isolated forge worker; methods, checks and limits "
            "in docs/headset.md.",
        ),
        OpticsArgs,
        ForgeOut,
        _optics,
        _compute_scope("headset.optics"),
        _forge_sources,
        _optics_health,
    )
    return [optics] + [
        Tool(
            define(
                id=f"headset.{key}",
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
                version="0.2.0" if key in ("radio", "fit") else "0.1.0",
                limits=Limits(max_output_bytes=4_000_000),
                documentation="Pure computation; methods, checks and limits in docs/headset.md.",
            ),
            args,
            SensorOut,
            handler(f"headset.{key}", fn, limit, NOTE),
            _scope,
            _sources,
            _health,
        )
        for key, name, description, args, fn, limit in _TOOLS
    ]
