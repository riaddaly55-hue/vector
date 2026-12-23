"""Digital filters for sensor readings (Butterworth and notch, ``scipy.signal``)."""

from __future__ import annotations

import math

import numpy as np
from numpy.typing import NDArray

type Arr = NDArray[np.float64]


def design(
    kind: str, rate: float, cut: float, top: float | None, order: int, quality: float
) -> Arr:
    from scipy import signal

    if kind == "notch":
        b, a = signal.iirnotch(cut, quality, fs=rate)
        return np.asarray(signal.tf2sos(b, a), float)
    corner = [cut, top] if kind == "bandpass" else cut
    return np.asarray(signal.butter(order, corner, kind, fs=rate, output="sos"), float)


def run(sos: Arr, x: Arr, both_ways: bool) -> Arr:
    """Starts from the steady state of the first value, so there is no jump at the beginning."""
    from scipy import signal

    if both_ways:
        return np.asarray(signal.sosfiltfilt(sos, x), float)
    y, _ = signal.sosfilt(sos, x, zi=signal.sosfilt_zi(sos) * x[0])
    return np.asarray(y, float)


def _h(sos: Arr, rate: float, f: Arr) -> Arr:
    from scipy import signal

    return np.asarray(signal.sosfreqz(sos, f, fs=rate)[1])


def at(sos: Arr, rate: float, f: float, both_ways: bool) -> dict[str, float]:
    """Gain and delay of a sine: phase over angular frequency, followed up from the lowest one."""
    grid = np.linspace(f / 400, f, 400)
    h = _h(sos, rate, grid)
    gain = float(np.abs(h[-1]))
    if both_ways:
        return {"gain": gain * gain, "delay": 0.0}
    step = f / 400
    group = -np.gradient(np.unwrap(np.angle(h)), 2 * math.pi * step)
    return {"gain": gain, "delay": float(group[-1])}


def response(sos: Arr, rate: float, both_ways: bool) -> tuple[Arr, Arr, Arr]:
    f = np.geomspace(rate / 2e4, rate / 2 * 0.999, 300)
    h = _h(sos, rate, f)
    fine = np.linspace(0, rate / 2, 20001)
    group = -np.gradient(np.unwrap(np.angle(_h(sos, rate, fine))), 2 * math.pi * fine[1])
    db = 20 * np.log10(np.maximum(np.abs(h), 1e-8)) * (2 if both_ways else 1)
    return f, db, np.zeros(len(f)) if both_ways else np.interp(f, fine, group)


def noise_left(sos: Arr, both_ways: bool) -> float:
    """Share of the standard deviation of white noise that passes: mean of the squared gain."""
    w = np.linspace(0, 0.5, 40001)
    g = np.abs(_h(sos, 1.0, w)) ** (4 if both_ways else 2)
    return float(math.sqrt(np.mean((g[1:] + g[:-1]) / 2)))
