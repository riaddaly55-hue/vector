"""Loudspeakers, microphone arrays and noise suppression."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from numpy.typing import NDArray

from vector.kernel.budget import check

type Arr = NDArray[np.float64]
type Cplx = NDArray[np.complex128]
C = 343.2  # m/s at 20 °C
RHO = 1.204

# ---- loudspeaker


def closed_box(
    fs: float, qts: float, qes: float, vas_l: float, box_l: float, sd_cm2: float, xmax_mm: float
) -> dict[str, float]:
    """Small's closed box: resonance, damping, −3 dB point, sensitivity for 1 W at 1 m."""
    a = math.sqrt(1 + vas_l / box_l)
    fc, qtc = fs * a, qts * a
    k = 1 / qtc**2 - 2
    f3 = fc * math.sqrt((k + math.sqrt(k * k + 4)) / 2)
    eta = 4 * math.pi**2 / C**3 * fs**3 * vas_l / 1000 / qes
    return {
        "resonance_hz": fc,
        "q": qtc,
        "f3_hz": f3,
        "efficiency": eta,
        "sensitivity_db": 112.1 + 10 * math.log10(eta),
        "volume_displacement_cm3": sd_cm2 * xmax_mm / 10,
    }


def box_response(f: Arr, fc: float, q: float) -> Arr:
    """dB relative to the level well above resonance (second-order high pass)."""
    x = f / fc
    return 10 * np.log10(x**4 / ((1 - x**2) ** 2 + (x / q) ** 2))


def excursion_level(f: Arr, sd_cm2: float, xmax_mm: float, r_m: float) -> Arr:
    """Loudest level the travel of the cone allows, dB SPL: a small source on a wall."""
    q = 2 * math.pi * f * sd_cm2 * 1e-4 * xmax_mm * 1e-3 / math.sqrt(2)
    return 20 * np.log10(RHO * f * q / r_m / 2e-5)


def safe_hours(level_db: float) -> float:
    """Daily time at this level (NIOSH: 85 dBA for 8 hours, 3 dB halves it)."""
    return min(24.0, 8 * 2 ** ((85 - level_db) / 3))


# ---- microphone array


def layout(kind: str, count: int, spacing_m: float) -> Arr:
    """Places in metres. x is ahead (the talker), y to the left, z up."""
    i = np.arange(count) - (count - 1) / 2
    p = np.zeros((count, 3))
    if kind == "endfire":
        p[:, 0] = i * spacing_m
    elif kind == "broadside":
        p[:, 1] = i * spacing_m
    else:  # circle with this distance between neighbours
        r = spacing_m / (2 * math.sin(math.pi / count))
        a = 2 * math.pi * np.arange(count) / count
        p[:, 0], p[:, 1] = r * np.cos(a), r * np.sin(a)
    return p


def steering(p: Arr, f: float | Arr, az: float | Arr, el: float = 0.0) -> Cplx:
    """Phase at every microphone of a plane wave from a direction; last axis: microphones."""
    a = np.asarray(az)
    flat = math.cos(el)
    d = np.stack([np.cos(a) * flat, np.sin(a) * flat, np.full(a.shape, math.sin(el))], -1)
    out: Cplx = np.exp(2j * math.pi * np.asarray(f)[..., None] / C * (d @ p.T))
    return out


def diffuse(p: Arr, f: float) -> Arr:
    """Coherence of noise from everywhere: sin(kr)/(kr)."""
    r = np.linalg.norm(p[:, None] - p[None], axis=-1)
    out: Arr = np.sinc(2 * f * r / C)
    return out


def weights(p: Arr, f: float, method: str, az: float = 0.0, self_noise_db: float = -10.0) -> Cplx:
    """``sum``: delay and sum. ``super``: least noise from everywhere with the talker unchanged;
    the array may amplify its own microphone noise by at most ``-self_noise_db``."""
    d = steering(p, f, az)
    m = len(p)
    if method == "sum":
        return d / m
    g = diffuse(p, f)
    lo, hi = -8.0, 4.0
    best: Cplx = d / m
    for _ in range(24):  # bisection on the loading
        mu = (lo + hi) / 2
        w = np.linalg.solve(g + 10**mu * np.eye(m), d)
        w = w / (d.conj() @ w)
        if 10 * math.log10(1 / float(np.sum(np.abs(w) ** 2))) >= self_noise_db:
            best, hi = w, mu
        else:
            lo = mu
    return best


def directivity(w: Cplx, p: Arr, f: float, az: float = 0.0) -> float:
    """dB: talker against noise from everywhere."""
    d = steering(p, f, az)
    return 10 * math.log10(
        float(abs(np.vdot(w, d)) ** 2) / max(float(np.real(np.vdot(w, diffuse(p, f) @ w))), 1e-15)
    )


def pattern(w: Cplx, p: Arr, f: float, az: Arr) -> Arr:
    """Response in dB over azimuth."""
    return 20 * np.log10(np.maximum(np.abs(steering(p, f, az) @ w.conj()), 1e-4))


# ---- noise suppression


def voice(seconds: float, rate: int, seed: int) -> Arr:
    """A synthetic voice: a gliding buzz through three moving formants, with pauses."""
    from scipy.signal import lfilter

    rng = np.random.default_rng(seed)
    n = int(seconds * rate)
    t = np.arange(n) / rate
    pitch = 120 * (1 + 0.15 * np.sin(2 * math.pi * 0.6 * t) + 0.05 * np.sin(2 * math.pi * 2.3 * t))
    src = np.diff(np.floor(np.cumsum(pitch) / rate), prepend=0.0) + rng.normal(0, 0.01, n)
    vowels = [(730, 1090, 2440), (270, 2290, 3010), (300, 870, 2240), (530, 1840, 2480)]
    out = np.zeros(n)
    step = int(0.22 * rate)
    for i, a in enumerate(range(0, n, step)):
        if i % 6 == 5 or a < 0.3 * rate:
            continue  # a pause; the first 0.3 s hold noise only
        x = src[a : a + step]
        for fr, bw in zip(vowels[int(rng.integers(4))], (80, 100, 140), strict=True):
            r = math.exp(-math.pi * bw / rate)
            x = lfilter([1.0], [1, -2 * r * math.cos(2 * math.pi * fr / rate), r * r], x)
        x = x * np.hanning(len(x)) ** 0.5
        out[a : a + step] = x / (np.sqrt(np.mean(x**2)) + 1e-9)
    norm: Arr = out / np.sqrt(np.mean(out**2) + 1e-12)
    return norm


def _delayed(x: Arr, p: Arr, az: float, el: float, rate: int) -> Arr:
    """A plane wave at every microphone (exact delays by phase)."""
    f = np.fft.rfftfreq(2 * len(x), 1 / rate)
    s = np.fft.rfft(x, 2 * len(x))
    out: Arr = np.fft.irfft(s[:, None] * steering(p, f, np.full(f.shape, az), el), axis=0)[
        : len(x)
    ].T
    return out


def si_sdr(ref: Arr, got: Arr) -> float:
    """Scale-invariant signal to distortion ratio, dB (Le Roux et al. 2019)."""
    a = float(ref @ got) / float(ref @ ref)
    e = got - a * ref
    return 10 * math.log10(a * a * float(ref @ ref) / float(e @ e))


def suppress(
    p: Arr, *, snr_db: float, method: str, talker_deg: float, rate: int, seconds: float, seed: int,
    noise: str, own_noise_db: float = -40.0,
) -> dict[str, Any]:  # fmt: skip
    """Simulated talker in noise: one microphone, the array, and the array with a Wiener filter
    (decision-directed, Ephraim and Malah 1984; noise learnt from the first 0.3 s and pauses)."""
    from scipy.signal import istft, stft

    rng = np.random.default_rng(seed + 1)
    az = math.radians(talker_deg)
    clean = voice(seconds, rate, seed)
    n = len(clean)
    want = _delayed(clean, p, az, 0.0, rate)
    bad = np.zeros_like(want)
    if noise == "diffuse":
        for _ in range(32):  # plane waves from all over the sphere
            check()
            bad += _delayed(rng.normal(size=n), p, rng.uniform(0, 2 * math.pi),
                            math.asin(rng.uniform(-1, 1)), rate)  # fmt: skip
    else:  # one source from the side
        bad = _delayed(rng.normal(size=n), p, az + math.pi / 2, 0.0, rate)
    tilt = np.fft.rfftfreq(n, 1 / rate)
    bad = np.fft.irfft(np.fft.rfft(bad) / np.sqrt(1 + (tilt / 500) ** 2), n)  # duller, like fans
    bad *= 10 ** (-snr_db / 20) / np.sqrt(np.mean(bad**2))
    bad += rng.normal(0, 10 ** (own_noise_db / 20), bad.shape)
    x = want + bad
    size = 512
    f, _, z = stft(x, rate, nperseg=size, noverlap=size * 3 // 4)
    w = np.stack([weights(p, max(float(k), 50.0), method, az) for k in f])
    y = np.einsum("fm,mft->ft", w.conj(), z)
    # Wiener filter
    quiet = max(2, int(0.25 * rate / (size / 4)))
    level = np.mean(np.abs(y[:, 1:quiet]) ** 2, 1)
    gain, before = np.ones(len(f)), np.zeros(len(f))
    out = np.zeros_like(y)
    for i in range(y.shape[1]):
        power = np.abs(y[:, i]) ** 2
        post = power / np.maximum(level, 1e-15)
        prior = 0.95 * before / np.maximum(level, 1e-15) + 0.05 * np.maximum(post - 1, 0)
        gain = np.maximum(prior / (1 + prior), 0.1)
        out[:, i] = gain * y[:, i]
        before = np.abs(out[:, i]) ** 2
        # the loudest tenth of the bins gives a voice away (noise alone: about 3.3): keep learning
        if np.mean(np.sort(post)[-len(post) // 10 :]) < 4.5:
            level = 0.95 * level + 0.05 * power

    def back(a: Cplx) -> Arr:
        r: Arr = np.real(istft(a, rate, nperseg=size, noverlap=size * 3 // 4)[1])[:n]
        return r

    one, arr, both = x[0], back(y), back(out)
    ref = _delayed(clean, np.zeros((1, 3)), az, 0.0, rate)[0]
    first = _delayed(clean, p[:1], az, 0.0, rate)[0]
    m = min(n, len(arr))
    return {
        "rate": rate,
        "one_mic_db": si_sdr(first[:m], one[:m]),
        "array_db": si_sdr(ref[:m], arr[:m]),
        "both_db": si_sdr(ref[:m], both[:m]),
        "signals": {"before": one[:m], "after": both[:m]},
        "spectrograms": [
            10 * np.log10(np.abs(a[: size // 2 : 4, ::4]) ** 2 + 1e-9) for a in (z[0], y, out)
        ],
    }
