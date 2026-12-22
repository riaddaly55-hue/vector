"""Gutenberg–Richter frequency–magnitude relation: the b-value by maximum likelihood.

``log10 N(≥M) = a − b M`` (Gutenberg & Richter 1944). Method, stated in every result:

1. Magnitudes are binned to the bin width ``Δm`` (0.1 by default, the precision most catalogues
   report).
2. The **completeness magnitude** ``Mc`` (the smallest magnitude above which the catalogue is
   taken to hold every event) is chosen explicitly: either given by the caller, or the
   maximum-curvature estimate (the most populated bin of the non-cumulative distribution,
   Wiemer & Wyss 2000) plus a +0.2 correction (Woessner & Wiemer 2005, who found that maximum
   curvature underestimates Mc by about 0.2). The result says which.
3. **b** by Aki (1965) maximum likelihood with Utsu's (1966) correction for binned magnitudes:
   ``b = log10(e) / (M̄ − (Mc − Δm/2))`` over the events with ``M ≥ Mc``.
4. **Uncertainty** by Shi & Bolt (1982): ``σ_b = ln(10) · b² · √(Σ(Mᵢ − M̄)² / (n(n − 1)))``.
   Aki's ``b/√n`` is given alongside.
5. ``a = log10(n) + b · Mc`` (so that ``N(≥Mc) = n``).
6. A cross-check: the exact maximum-likelihood estimate for a binned exponential distribution
   (Tinti & Mulargia 1987), ``b = ln(1 + Δm / (M̄ − Mc)) / (ln(10) · Δm)``.

:func:`synthetic_catalogue` draws a catalogue with a known b (a labelled FIXTURE for
verification; never presented as observed data).
"""

from __future__ import annotations

import math
import random
from collections import Counter
from typing import Any

LOG10_E = math.log10(math.e)
LN10 = math.log(10.0)
MC_CORRECTION = 0.2  # Woessner & Wiemer (2005)
MIN_EVENTS = 50  # below this the estimate is reported with a warning
GLOBAL_B = 1.0  # global average, e.g. Frohlich & Davis (1993); Kagan (1999)
GLOBAL_B_RANGE = (0.8, 1.2)
MIN_EVENTS_FOR_GLOBAL_CHECK = 100
METHOD = (
    "Aki (1965) maximum-likelihood b with Utsu's (1966) binning correction, "
    "b = log10(e) / (mean(M) − (Mc − Δm/2)) over M ≥ Mc; uncertainty by Shi & Bolt (1982); "
    "completeness magnitude Mc chosen explicitly (given, or maximum curvature + 0.2 after "
    "Woessner & Wiemer 2005)"
)
CITATIONS = [
    "Gutenberg, B. & Richter, C.F. (1944) BSSA 34(4), 185–188",
    "Aki, K. (1965) Bull. Earthq. Res. Inst. 43, 237–239",
    "Utsu, T. (1966) J. Fac. Sci. Hokkaido Univ. Ser. VII 2, 129–195",
    "Shi, Y. & Bolt, B.A. (1982) BSSA 72(5), 1677–1687",
    "Tinti, S. & Mulargia, F. (1987) BSSA 77(6), 2125–2134",
    "Wiemer, S. & Wyss, M. (2000) BSSA 90(4), 859–869",
    "Woessner, J. & Wiemer, S. (2005) BSSA 95(2), 684–698",
    "Cao, A. & Gao, S.S. (2002) GRL 29(9), doi:10.1029/2001GL013775",
]


MAX_BINS = 2000
MBS_WINDOW = 0.5  # Woessner & Wiemer (2005)


class SeismicError(ValueError):
    pass


def bin_magnitudes(mags: list[float], dm: float) -> list[float]:
    """Each magnitude rounded to the nearest multiple of ``dm`` (round half up)."""
    if not 0 < dm <= 1:
        raise SeismicError("the bin width must be in (0, 1]")
    try:
        return [round(math.floor(m / dm + 0.5 + 1e-9) * dm, 6) for m in mags]
    except (OverflowError, ValueError) as exc:
        raise SeismicError("a magnitude is not a finite, physical value") from exc


def frequency_magnitude(binned: list[float], dm: float) -> list[dict[str, Any]]:
    """Non-cumulative and cumulative counts per bin, from the smallest to the largest bin."""
    if not binned:
        return []
    counts = Counter(binned)
    lo, hi = min(binned), max(binned)
    nbins = round((hi - lo) / dm) + 1
    if nbins > MAX_BINS:
        raise SeismicError(f"the magnitudes span {nbins} bins (at most {MAX_BINS})")
    rows: list[dict[str, Any]] = []
    for i in range(nbins):
        m = round(lo + i * dm, 6)
        rows.append({"magnitude": m, "count": counts.get(m, 0)})
    cum = 0
    for row in reversed(rows):
        cum += row["count"]
        row["cumulative"] = cum
    return rows


def max_curvature(binned: list[float]) -> float:
    """The most populated magnitude bin (the smallest one on a tie)."""
    if not binned:
        raise SeismicError("no magnitudes")
    counts = Counter(binned)
    top = max(counts.values())
    return min(m for m, c in counts.items() if c == top)


def b_value(binned: list[float], mc: float, dm: float) -> dict[str, Any]:
    """Aki–Utsu b-value with the Shi & Bolt uncertainty over the binned magnitudes ≥ ``mc``."""
    used = [m for m in binned if m >= mc - 1e-9]
    n = len(used)
    if n < 2:
        raise SeismicError(f"only {n} events at or above Mc = {mc}; at least 2 are needed")
    mean = sum(used) / n
    spread = mean - (mc - dm / 2.0)
    if spread <= 0 or max(used) - min(used) < dm / 2.0:
        raise SeismicError("every event at or above Mc sits in one bin: b is not defined")
    b = LOG10_E / spread
    var = sum((m - mean) ** 2 for m in used) / (n * (n - 1))
    sigma = LN10 * b * b * math.sqrt(var)
    above = mean - mc
    b_tm = math.log1p(dm / above) / (LN10 * dm) if above > 0 else None
    return {
        "b": b,
        "sigma_shi_bolt": sigma,
        "sigma_aki": b / math.sqrt(n),
        "a": math.log10(n) + b * mc,
        "n": n,
        "mean_magnitude": mean,
        "b_tinti_mulargia": b_tm,
    }


def mc_stability(
    binned: list[float],
    dm: float,
    *,
    window: float = MBS_WINDOW,
    min_events: int = MIN_EVENTS,
) -> dict[str, Any]:
    """Completeness magnitude by b-value stability (Cao & Gao 2002; Woessner & Wiemer 2005).

    For each trial ``Mc`` from the smallest bin upward: ``b(Mc)`` and its Shi & Bolt ``σ``;
    ``b_ave`` = the mean of ``b`` over the trial values ``Mc, Mc + Δm, …, Mc + window``
    (5 bins for ``window`` 0.5 and ``Δm`` 0.1); ``Mc`` is the first trial with
    ``|b_ave − b(Mc)| ≤ σ(Mc)``. Every trial needs ``min_events`` events at or above it.
    """
    if not binned:
        raise SeismicError("no magnitudes")
    nwin = round(window / dm)
    lo, hi = min(binned), max(binned)
    trials = [round(lo + k * dm, 6) for k in range(round((hi - lo) / dm) + 1)]
    if len(trials) > MAX_BINS:
        raise SeismicError(f"the magnitudes span {len(trials)} bins (at most {MAX_BINS})")
    est: dict[float, dict[str, Any]] = {}
    for m in trials:
        n = sum(1 for x in binned if x >= m - 1e-9)
        if n < min_events:
            break
        try:
            est[m] = b_value(binned, m, dm)
        except SeismicError:
            break
    table = []
    found: float | None = None
    for k, m in enumerate(trials):
        if m not in est:
            break
        nxt = [trials[k + j] for j in range(nwin + 1) if k + j < len(trials)]
        if len(nxt) < nwin + 1 or any(x not in est for x in nxt):
            break
        b_ave = sum(est[x]["b"] for x in nxt) / len(nxt)
        b, sig = est[m]["b"], est[m]["sigma_shi_bolt"]
        stable = abs(b_ave - b) <= sig
        table.append(
            {
                "mc": m,
                "b": round(b, 4),
                "sigma": round(sig, 4),
                "b_ave": round(b_ave, 4),
                "n": est[m]["n"],
                "stable": stable,
            }
        )
        if stable and found is None:
            found = m
    return {"mc": found, "table": table, "window": window}


def gutenberg_richter(
    mags: list[float],
    *,
    mc: float | None = None,
    dm: float = 0.1,
    mc_correction: float = MC_CORRECTION,
    mc_rule: str = "maxc",
) -> dict[str, Any]:
    """The frequency–magnitude distribution and the b-value of a catalogue (see module doc).

    Without a given ``mc``, ``mc_rule`` picks the completeness magnitude: ``"maxc"`` (maximum
    curvature + 0.2) or ``"mbs"`` (b-value stability; falls back to maximum curvature + 0.2,
    with a warning, when no trial is stable)."""
    vals = [float(m) for m in mags if isinstance(m, (int, float)) and math.isfinite(m)]
    if len(vals) < 2:
        raise SeismicError(f"only {len(vals)} magnitudes; at least 2 are needed")
    if mc_rule not in ("maxc", "mbs"):
        raise SeismicError("mc_rule must be 'maxc' or 'mbs'")
    binned = bin_magnitudes(vals, dm)
    pre_warnings: list[str] = []
    stability: dict[str, Any] | None = None
    if mc is None and mc_rule == "mbs":
        stability = mc_stability(binned, dm)
        if stability["mc"] is None:
            pre_warnings.append(
                "b-value stability found no stable completeness magnitude; maximum curvature "
                "+ 0.2 is used instead"
            )
    if mc is None and stability is not None and stability["mc"] is not None:
        mc_used = stability["mc"]
        mc_method = (
            f"b-value stability (Cao & Gao 2002; Woessner & Wiemer 2005): first Mc with "
            f"|b_ave − b| ≤ σ over a {stability['window']:g} window"
        )
    elif mc is None:
        maxc = max_curvature(binned)
        mc_used = round(maxc + mc_correction, 6)
        mc_method = (
            f"maximum curvature (most populated bin M{maxc:g}) + {mc_correction:g} "
            "(Woessner & Wiemer 2005)"
        )
    else:
        mc_used = round(math.floor(mc / dm + 0.5 + 1e-9) * dm, 6)
        mc_method = "given by the caller" + (
            f" (rounded to the bin grid: {mc_used:g})" if abs(mc_used - mc) > 1e-9 else ""
        )
    est = b_value(binned, mc_used, dm)
    b, sig = est["b"], est["sigma_shi_bolt"]
    warnings: list[str] = list(pre_warnings)
    if est["n"] < MIN_EVENTS:
        warnings.append(
            f"only {est['n']} events at or above Mc: the estimate is unstable "
            f"(at least {MIN_EVENTS} are advised; Shi & Bolt 1982, Woessner & Wiemer 2005)"
        )
    fmd = frequency_magnitude(binned, dm)
    fit = [
        {"magnitude": r["magnitude"], "cumulative": round(10 ** (est["a"] - b * r["magnitude"]), 3)}
        for r in fmd
        if r["magnitude"] >= mc_used - 1e-9
    ]
    return {
        "b": round(b, 4),
        "b_sigma": round(sig, 4),
        "b_95": [round(b - 1.96 * sig, 4), round(b + 1.96 * sig, 4)],
        "b_sigma_aki": round(est["sigma_aki"], 4),
        "b_tinti_mulargia": None
        if est["b_tinti_mulargia"] is None
        else round(est["b_tinti_mulargia"], 4),
        "a": round(est["a"], 4),
        "completeness_magnitude": mc_used,
        "mc_method": mc_method,
        "bin_width": dm,
        "n_total": len(vals),
        "n_used": est["n"],
        "mean_magnitude": round(est["mean_magnitude"], 4),
        "max_magnitude": max(vals),
        "fmd": fmd,
        "fit": fit,
        "method": METHOD,
        "citations": CITATIONS,
        "warnings": warnings,
        **({"mc_stability": stability} if stability is not None else {}),
    }


def global_check(gr: dict[str, Any]) -> dict[str, Any]:
    """The published global average b ≈ 1.0, as a check on a worldwide catalogue."""
    lo, hi = GLOBAL_B_RANGE
    enough = gr["n_used"] >= MIN_EVENTS_FOR_GLOBAL_CHECK
    return {
        "name": "b-value against the published global average",
        "value": gr["b"],
        "reference": GLOBAL_B,
        "tolerance": f"{lo}–{hi}",
        "passed": (lo <= gr["b"] <= hi) if enough else None,
        "source": "Frohlich & Davis (1993) JGR 98(B1), 631–644; Kagan (1999) PAGEOPH 155, "
        "537–573: worldwide b close to 1",
        "note": "informational only: fewer than "
        f"{MIN_EVENTS_FOR_GLOBAL_CHECK} events at or above Mc"
        if not enough
        else "a short worldwide window with mixed magnitude types (mb, Mww, ML); regional and "
        "short-window values scatter around 1",
    }


def synthetic_catalogue(
    *, b: float, n: int, mc: float, dm: float = 0.1, seed: int = 0
) -> list[float]:
    """FIXTURE: ``n`` magnitudes drawn from the Gutenberg–Richter law with slope ``b`` above
    ``Mc − Δm/2`` (continuous exponential, ``β = b ln 10``), then binned to ``Δm``."""
    if not 0.2 <= b <= 3.0:
        raise SeismicError("b must be in [0.2, 3]")
    if not 2 <= n <= 100_000:
        raise SeismicError("n must be in [2, 100000]")
    rng = random.Random(seed)  # noqa: S311 - a reproducible test catalogue, not a secret
    beta = b * LN10
    m0 = mc - dm / 2.0
    return bin_magnitudes([m0 + rng.expovariate(beta) for _ in range(n)], dm)
