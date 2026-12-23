"""Internal diagnostics: current, voltage and vibration measurement."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from numpy.typing import NDArray

from vector.kernel.budget import check

type Arr = NDArray[np.float64]


def shunt(
    current_a: float,
    full_a: float,
    ohm: float,
    gain: float,
    vref: float,
    bits: int,
    *,
    ohm_tol: float = 0.01,
    tcr_ppm: float = 50.0,
    offset_uv: float = 25.0,
    gain_err: float = 0.005,
    warm_k: float = 40.0,
    bidirectional: bool = False,
) -> dict[str, Any]:
    """Current from the voltage over a small resistor. Error budget: rectangular distributions,
    root sum of squares, coverage factor 2 (GUM)."""
    span = vref / 2 if bidirectional else vref
    top = span / (gain * ohm)
    lsb = vref / 2**bits / (gain * ohm)
    k = 1 / math.sqrt(3)
    parts = {
        "resistor tolerance": abs(current_a) * ohm_tol * k,
        "resistor temperature": abs(current_a) * tcr_ppm * 1e-6 * warm_k * k,
        "amplifier offset": offset_uv * 1e-6 / ohm * k,
        "amplifier gain": abs(current_a) * gain_err * k,
        "converter step": lsb / math.sqrt(12),
    }
    u = math.sqrt(sum(v * v for v in parts.values()))
    return {
        "range_a": top,
        "saturates": full_a > top,
        "step_a": lsb,
        "loss_w": full_a**2 * ohm,
        "drop_mv": full_a * ohm * 1000,
        "parts_a": parts,
        "expanded_a": 2 * u,
        "relative": 2 * u / abs(current_a) if current_a else None,
    }


def divider(
    v_max: float,
    vref: float,
    bits: int,
    r_top: float,
    r_bottom: float,
    tol: float = 0.01,
    cap_nf: float = 0.0,
) -> dict[str, float | bool | None]:
    """Voltage divider in front of a converter, worst case over the resistor tolerance."""
    k = r_bottom / (r_top + r_bottom)
    hi = r_bottom * (1 + tol) / (r_top * (1 - tol) + r_bottom * (1 + tol))
    lo = r_bottom * (1 - tol) / (r_top * (1 + tol) + r_bottom * (1 - tol))
    src = r_top * r_bottom / (r_top + r_bottom)
    return {
        "ratio": k,
        "at_pin_v": v_max * hi,
        "overloads": v_max * hi > vref,
        "range_v": vref / k,
        "step_v": vref / 2**bits / k,
        "worst_error": max(hi / k - 1, 1 - lo / k),
        "source_ohm": src,
        "loss_w": v_max**2 / (r_top + r_bottom),
        "corner_hz": 1 / (2 * math.pi * src * cap_nf * 1e-9) if cap_nf > 0 else None,
    }


def bearing_tones(
    balls: int, ball_mm: float, pitch_mm: float, contact_deg: float, rpm: float
) -> dict[str, float]:
    """Hertz at which a rolling bearing with a fixed outer ring shows each kind of damage."""
    f = rpm / 60
    r = ball_mm / pitch_mm * math.cos(math.radians(contact_deg))
    return {
        "shaft": f,
        "cage": f / 2 * (1 - r),
        "outer_race": balls * f / 2 * (1 - r),
        "inner_race": balls * f / 2 * (1 + r),
        "ball": pitch_mm / (2 * ball_mm) * f * (1 - r * r),
    }


#: ISO 20816-3 zone limits, mm/s RMS 10 to 1000 Hz, rigid / flexible support
ZONES = {
    "medium": {"rigid": (1.4, 2.8, 4.5), "flexible": (2.3, 4.5, 7.1)},
    "large": {"rigid": (2.3, 4.5, 7.1), "flexible": (3.5, 7.1, 11.0)},
}


def zone(rms_mm_s: float, size: str = "medium", support: str = "rigid") -> str:
    a, b, c = ZONES[size][support]
    return "A" if rms_mm_s <= a else "B" if rms_mm_s <= b else "C" if rms_mm_s <= c else "D"


def spectrum(acc: Arr, rate_hz: float) -> tuple[Arr, Arr]:
    """Amplitude spectrum (Hann window): a sine of amplitude A shows a peak of A."""
    x = np.asarray(acc, float) - np.mean(acc)
    w = np.hanning(len(x) + 1)[:-1]
    return np.fft.rfftfreq(len(x), 1 / rate_hz), 2 * np.abs(np.fft.rfft(x * w)) / w.sum()


def velocity_rms(acc: Arr, rate_hz: float, lo: float = 10.0, hi: float = 1000.0) -> float:
    """mm/s RMS from acceleration in m/s², band limited in the frequency domain."""
    x = np.asarray(acc, float) - np.mean(acc)
    w = np.hanning(len(x) + 1)[:-1]
    f = np.fft.rfftfreq(len(x), 1 / rate_hz)
    s = np.fft.rfft(x * w)
    band = (f >= lo) & (f <= hi)
    power = 2 * np.abs(s[band]) ** 2 / (len(x) * np.sum(w * w)) / (2 * math.pi * f[band]) ** 2
    return float(math.sqrt(power.sum()) * 1000)


def bearing_signal(
    tones: dict[str, float],
    fault: str | None,
    rate_hz: float,
    seconds: float,
    *,
    unbalance: float = 0.6,
    hit: float = 4.0,
    ring_hz: float = 2800.0,
    floor: float = 0.4,
    seed: int = 0,
) -> Arr:
    """Simulated casing acceleration, m/s²: unbalance, noise and the ringing of each impact."""
    rng = np.random.default_rng(seed)
    n = int(rate_hz * seconds)
    t = np.arange(n) / rate_hz
    x = unbalance * np.sin(2 * math.pi * tones["shaft"] * t) + rng.normal(0, floor, n)
    if fault:
        if tones[fault] > rate_hz / 2:
            raise ValueError(
                f"the damage would show at {tones[fault]:.0f} Hz, more than half the sampling rate "
                f"of {rate_hz:g} Hz: check the bearing's dimensions and speed"
            )
        at = np.cumsum(rng.normal(1, 0.005, int(tones[fault] * seconds) + 2)) / tones[fault]
        load = 1 + 0.6 * np.cos(2 * math.pi * tones["shaft"] * at) if fault == "inner_race" else 1.0
        for a, h in zip(at, np.broadcast_to(load, at.shape), strict=True):
            check()
            i = int(a * rate_hz)
            s = t[i : i + int(0.004 * rate_hz)] - a
            x[i : i + len(s)] += (
                hit * h * np.exp(-np.maximum(s, 0) * 1500) * np.sin(2 * math.pi * ring_hz * s)
            )
    return x


def envelope(acc: Arr, rate_hz: float, lo: float, hi: float) -> tuple[Arr, Arr]:
    """Spectrum of the envelope of a band: impacts show at their repetition rate."""
    x = np.asarray(acc, float) - np.mean(acc)
    f = np.fft.fftfreq(len(x), 1 / rate_hz)
    s = np.fft.fft(x)
    s = np.where((f >= lo) & (f <= hi), 2 * s, 0)
    return spectrum(np.abs(np.fft.ifft(s)), rate_hz)


def on_shaft(tone: float, shaft: float, step: float) -> bool:
    """Whether a tone falls on a multiple of the shaft's turning, within the lines left out."""
    return abs(tone - round(tone / shaft) * shaft) <= 3 * step + 0.001 * tone


def diagnose(
    acc: Arr, rate_hz: float, tones: dict[str, float], lo: float, hi: float
) -> dict[str, float | None]:
    """Height of each damage tone and its first two harmonics over the median of the envelope
    spectrum nearby (geometric mean). Lines of the shaft are left out: looseness and a bent shaft
    knock once per turn. The tone itself must stand out, not only its harmonics, and lines below a
    ten-thousandth of the signal count as nothing. None: the band is too narrow to show the tone."""
    f, a = envelope(acc, rate_hz, lo, hi)
    least = 1e-4 * float(np.std(acc))
    shaft = tones["shaft"]
    # distance of every line from the nearest multiple of the shaft's turning
    turn = np.abs(f - np.round(f / shaft) * shaft)
    own = turn <= 3 * f[1] + 0.001 * f
    out: dict[str, float | None] = {}
    for name in ("cage", "outer_race", "inner_race", "ball"):
        if tones[name] > 0.9 * (hi - lo):
            out[name] = None
            continue
        found = []
        for h in (1, 2, 3):
            c = tones[name] * h
            if c > 0.9 * (hi - lo):
                break
            near = (np.abs(f - c) <= max(0.02 * c, 2 * f[1])) & ~own
            around = np.abs(f - c) <= max(0.25 * c, 20 * f[1])
            # nothing left beside the shaft's own line: no evidence
            top = float(a[near].max()) if near.any() else 0.0
            found.append(max(1.0, top / max(float(np.median(a[around])), least)))
        mean = float(np.exp(np.mean(np.log(found))))
        out[name] = mean if found[0] >= 4 else min(mean, found[0])
    return out
