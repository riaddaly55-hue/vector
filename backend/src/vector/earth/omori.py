"""Omori–Utsu aftershock decay ``n(t) = K / (t + c)^p``, fitted by maximum likelihood.

Method (Ogata 1983, J. Phys. Earth 31, 115–124; Utsu, Ogata & Matsu'ura 1995, J. Phys. Earth 43,
1–33): for aftershock times ``tᵢ`` (days after the mainshock) inside ``[S, T]``, the
log-likelihood of the non-stationary Poisson process is

    ln L = n ln K − p Σ ln(tᵢ + c) − K A(c, p),
    A(c, p) = ∫_S^T (t + c)^(−p) dt.

``K`` has the closed-form maximum ``K̂ = n / A``, so the fit maximises the profile likelihood in
``(c, p)`` (Nelder–Mead on ``(ln c, p)``). Standard errors come from the inverse of the numerical
Hessian of ``−ln L`` in ``(K, c, p)`` at the optimum. Goodness of fit: the Kolmogorov–Smirnov
distance between the observed cumulative count and the fitted one, with the 5 % critical value
``1.36 / √n`` (informational: the parameters were estimated from the same events).

:func:`synthetic_sequence` draws a sequence with known ``(c, p)`` (a labelled FIXTURE for
verification; never presented as observed data).
"""

from __future__ import annotations

import math
import random
from typing import Any

C_BOUNDS = (1e-5, 10.0)  # days
P_BOUNDS = (0.2, 3.0)
P_TYPICAL = (0.9, 1.5)  # Utsu, Ogata & Matsu'ura (1995)
MIN_EVENTS = 50
CITATIONS = [
    "Omori, F. (1894) J. Coll. Sci. Imp. Univ. Tokyo 7, 111–200",
    "Utsu, T. (1961) Geophys. Mag. 30, 521–605",
    "Ogata, Y. (1983) J. Phys. Earth 31, 115–124",
    "Utsu, T., Ogata, Y. & Matsu'ura, R.S. (1995) J. Phys. Earth 43, 1–33",
]


class OmoriError(ValueError):
    pass


def _integral(c: float, p: float, s: float, t: float) -> float:
    if abs(p - 1.0) < 1e-9:
        return math.log((t + c) / (s + c))
    return float(((t + c) ** (1.0 - p) - (s + c) ** (1.0 - p)) / (1.0 - p))


def neg_log_likelihood(
    k: float, c: float, p: float, times: list[float], s: float, t: float
) -> float:
    if k <= 0 or c <= 0:
        return math.inf
    n = len(times)
    return -(n * math.log(k) - p * sum(math.log(x + c) for x in times) - k * _integral(c, p, s, t))


def _profile(c: float, p: float, times: list[float], s: float, t: float) -> float:
    a = _integral(c, p, s, t)
    if a <= 0 or not math.isfinite(a):
        return math.inf
    n = len(times)
    return neg_log_likelihood(n / a, c, p, times, s, t)


def _nelder_mead(fn: Any, x0: list[float], step: list[float], iters: int = 800) -> list[float]:
    pts = [list(x0)] + [[x0[j] + (step[j] if j == i else 0.0) for j in range(2)] for i in range(2)]
    vals = [fn(x) for x in pts]
    for _ in range(iters):
        order = sorted(range(3), key=lambda i: vals[i])
        pts = [pts[i] for i in order]
        vals = [vals[i] for i in order]
        if (
            abs(vals[2] - vals[0]) < 1e-10
            and max(abs(pts[2][j] - pts[0][j]) for j in range(2)) < 1e-8
        ):
            break
        cen = [(pts[0][j] + pts[1][j]) / 2.0 for j in range(2)]
        xr = [cen[j] + (cen[j] - pts[2][j]) for j in range(2)]
        fr = fn(xr)
        if fr < vals[0]:
            xe = [cen[j] + 2.0 * (cen[j] - pts[2][j]) for j in range(2)]
            fe = fn(xe)
            pts[2], vals[2] = (xe, fe) if fe < fr else (xr, fr)
        elif fr < vals[1]:
            pts[2], vals[2] = xr, fr
        else:
            xc = [cen[j] + 0.5 * (pts[2][j] - cen[j]) for j in range(2)]
            fc = fn(xc)
            if fc < vals[2]:
                pts[2], vals[2] = xc, fc
            else:
                for i in (1, 2):
                    pts[i] = [pts[0][j] + 0.5 * (pts[i][j] - pts[0][j]) for j in range(2)]
                    vals[i] = fn(pts[i])
    return pts[min(range(3), key=lambda i: vals[i])]


def _hessian_sigmas(
    k: float, c: float, p: float, times: list[float], s: float, t: float
) -> dict[str, float | None]:
    x = [k, c, p]
    h = [max(abs(v) * 1e-4, 1e-7) for v in x]

    def f(v: list[float]) -> float:
        return neg_log_likelihood(v[0], v[1], v[2], times, s, t)

    hess = [[0.0] * 3 for _ in range(3)]
    for i in range(3):
        for j in range(3):

            def at(di: float, dj: float, i: int = i, j: int = j) -> float:
                v = list(x)
                v[i] += di
                v[j] += dj
                return f(v)

            hess[i][j] = (at(h[i], h[j]) - at(h[i], -h[j]) - at(-h[i], h[j]) + at(-h[i], -h[j])) / (
                4 * h[i] * h[j]
            )
    inv = _inverse3(hess)
    names = ("K", "c", "p")
    if inv is None:
        return dict.fromkeys(names)
    return {n: (math.sqrt(inv[i][i]) if inv[i][i] > 0 else None) for i, n in enumerate(names)}


def _inverse3(m: list[list[float]]) -> list[list[float]] | None:
    a, b, c = m[0]
    d, e, f = m[1]
    g, h, i = m[2]
    det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
    if not math.isfinite(det) or abs(det) < 1e-300:
        return None
    return [
        [(e * i - f * h) / det, (c * h - b * i) / det, (b * f - c * e) / det],
        [(f * g - d * i) / det, (a * i - c * g) / det, (c * d - a * f) / det],
        [(d * h - e * g) / det, (b * g - a * h) / det, (a * e - b * d) / det],
    ]


def fit(times: list[float], start: float, end: float) -> dict[str, Any]:
    """Maximum-likelihood ``K, c, p`` for aftershock times (days) inside ``[start, end]``."""
    if not 0 <= start < end:
        raise OmoriError("need 0 <= start < end (days after the mainshock)")
    ts = sorted(x for x in times if start <= x <= end and math.isfinite(x))
    n = len(ts)
    if n < 10:
        raise OmoriError(f"only {n} aftershocks in the window; at least 10 are needed")
    lc0, lc1 = math.log(C_BOUNDS[0]), math.log(C_BOUNDS[1])

    def obj(v: list[float]) -> float:
        lc, p = v
        if not (lc0 <= lc <= lc1 and P_BOUNDS[0] <= p <= P_BOUNDS[1]):
            return math.inf
        return _profile(math.exp(lc), p, ts, start, end)

    best: list[float] | None = None
    for lc_start in (math.log(0.01), math.log(0.1), math.log(1.0)):
        cand = _nelder_mead(obj, [lc_start, 1.1], [0.7, 0.15])
        if best is None or obj(cand) < obj(best):
            best = cand
    assert best is not None
    c, p = math.exp(best[0]), best[1]
    k = n / _integral(c, p, start, end)
    sig = _hessian_sigmas(k, c, p, ts, start, end)
    # KS distance between the observed and the fitted cumulative counts
    a_tot = _integral(c, p, start, end)
    ks = 0.0
    for i, x in enumerate(ts):
        model = _integral(c, p, start, x) / a_tot
        ks = max(ks, abs(model - (i + 1) / n), abs(model - i / n))
    at_bound = (
        min(best[0] - lc0, lc1 - best[0]) < 1e-3 or min(p - P_BOUNDS[0], P_BOUNDS[1] - p) < 1e-3
    )
    warnings = []
    if n < MIN_EVENTS:
        warnings.append(
            f"only {n} aftershocks: the fit is unstable (at least {MIN_EVENTS} advised)"
        )
    if at_bound:
        warnings.append("a parameter sits at its search bound: the fit is not reliable")
    ks_crit = 1.36 / math.sqrt(n)
    if ks > ks_crit:
        warnings.append(
            f"the Kolmogorov–Smirnov test rejects the fitted rate at the 5 % level (D = {ks:.4f} "
            f"> {ks_crit:.4f}): one Omori–Utsu law does not describe the whole window "
            "(secondary sequences or early incompleteness)"
        )
    return {
        "K": round(k, 4),
        "c_days": round(c, 5),
        "p": round(p, 4),
        "sigma": {key: None if v is None else round(v, 5) for key, v in sig.items()},
        "n": n,
        "window_days": [start, end],
        "ks_distance": round(ks, 4),
        "ks_critical_5pct": round(ks_crit, 4),
        "neg_log_likelihood": round(neg_log_likelihood(k, c, p, ts, start, end), 4),
        "warnings": warnings,
        "method": "Omori–Utsu n(t) = K/(t+c)^p by maximum likelihood (Ogata 1983): K in closed "
        "form, (c, p) by Nelder–Mead on the profile likelihood; σ from the inverse Hessian",
        "citations": CITATIONS,
    }


def rate_curve(
    k: float, c: float, p: float, start: float, end: float, n: int = 40
) -> list[dict[str, float]]:
    """The fitted rate (events/day) at log-spaced times, for plotting."""
    lo = math.log10(max(start, 1e-4))
    hi = math.log10(end)
    out = []
    for i in range(n):
        t = 10 ** (lo + (hi - lo) * i / (n - 1))
        out.append({"t_days": round(t, 5), "rate_per_day": round(k / (t + c) ** p, 4)})
    return out


def binned_rates(
    times: list[float], start: float, end: float, nbins: int = 20
) -> list[dict[str, float]]:
    """Observed rate in log-spaced time bins (events/day)."""
    lo = math.log10(max(start, 1e-4))
    hi = math.log10(end)
    edges = [10 ** (lo + (hi - lo) * i / nbins) for i in range(nbins + 1)]
    counts = [0] * nbins
    for x in times:
        if edges[0] <= x <= edges[-1]:
            j = min(nbins - 1, int((math.log10(x) - lo) / (hi - lo) * nbins))
            counts[j] += 1
    return [
        {
            "t_days": round(math.sqrt(edges[j] * edges[j + 1]), 5),
            "rate_per_day": round(counts[j] / (edges[j + 1] - edges[j]), 4),
            "count": counts[j],
        }
        for j in range(nbins)
    ]


def synthetic_sequence(
    *, c: float, p: float, n: int, start: float, end: float, seed: int = 0
) -> list[float]:
    """FIXTURE: ``n`` aftershock times drawn from ``(t + c)^(−p)`` on ``[start, end]`` by the
    inverse of its cumulative integral."""
    if not (C_BOUNDS[0] <= c <= C_BOUNDS[1] and P_BOUNDS[0] <= p <= P_BOUNDS[1]):
        raise OmoriError("c or p outside the supported range")
    if not 10 <= n <= 200_000:
        raise OmoriError("n must be in [10, 200000]")
    rng = random.Random(seed)  # noqa: S311 - a reproducible test sequence, not a secret
    a_tot = _integral(c, p, start, end)
    out = []
    for _ in range(n):
        u = rng.random() * a_tot
        if abs(p - 1.0) < 1e-9:
            x = (start + c) * math.exp(u) - c
        else:
            x = ((start + c) ** (1.0 - p) + u * (1.0 - p)) ** (1.0 / (1.0 - p)) - c
        out.append(x)
    return sorted(out)
