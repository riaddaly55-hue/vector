"""Statistics on the Python standard library (works without the optional packages).

Descriptive statistics summarise the data given; inference (confidence intervals, p-values,
tests) makes claims beyond it under stated assumptions, and is reported separately and only
when SciPy is installed. Missing values (``None``) are counted and removed, never imputed.
Correlation is reported as association only.
"""

from __future__ import annotations

import itertools
import math
import statistics as st
from typing import Any

from vector.scientific.availability import installed
from vector.scientific.errors import ComputeError
from vector.scientific.limits import ComputeLimits
from vector.scientific.ops import OpResult, load
from vector.scientific.specs import StatisticsSpec
from vector.scientific.verify import Check, close

CAUSATION = "Correlation and regression describe association only; they do not establish causation."
NO_SCIPY = "not computed: requires SciPy (install the numerical extra)"


def _clean(xs: list[float | None]) -> tuple[list[float], int]:
    kept = [float(v) for v in xs if v is not None]
    return kept, len(xs) - len(kept)


def _pairs(xs: list[float | None], ys: list[float | None]) -> tuple[list[float], list[float], int]:
    px, py = [], []
    for a, b in zip(xs, ys, strict=True):
        if a is not None and b is not None:
            px.append(float(a))
            py.append(float(b))
    return px, py, len(xs) - len(px)


def _need(n: int, k: int, what: str) -> None:
    if n < k:
        raise ComputeError("invalid_request", f"{what} needs at least {k} non-missing values")


def percentile(sorted_xs: list[float], q: float) -> float:
    """Linear interpolation between closest ranks (Hyndman-Fan type 7; NumPy's default)."""
    n = len(sorted_xs)
    h = (n - 1) * q / 100
    lo = math.floor(h)
    hi = min(lo + 1, n - 1)
    return sorted_xs[lo] + (h - lo) * (sorted_xs[hi] - sorted_xs[lo])


def _missing_note(missing: int, pairwise: bool = False) -> list[str]:
    if not missing:
        return []
    how = "pairs with a missing value were removed" if pairwise else "missing values removed"
    return [f"{missing} {how} (not imputed)"]


def describe(spec: StatisticsSpec, limits: ComputeLimits) -> OpResult:
    xs, missing = _clean(spec.x)
    _need(len(xs), 2 if spec.sample else 1, "describe")
    n = len(xs)
    s = sorted(xs)
    mean = st.fmean(xs)
    var = st.variance(xs) if spec.sample else st.pvariance(xs)
    sd = math.sqrt(var)
    modes = st.multimode(xs)
    desc: dict[str, Any] = {
        "n": n,
        "missing": missing,
        "mean": mean,
        "median": st.median(xs),
        "mode": modes if len(modes) < n else None,
        "variance": var,
        "std_dev": sd,
        "variance_kind": "sample (n-1)" if spec.sample else "population (n)",
        "min": s[0],
        "max": s[-1],
        "range": s[-1] - s[0],
        "sum": math.fsum(xs),
        "quartiles": {"q1": percentile(s, 25), "q3": percentile(s, 75)},
    }
    warnings = _missing_note(missing)
    if desc["mode"] is None:
        warnings.append("no mode: every value occurs once")
    inference: dict[str, Any] | str
    assumptions = []
    if n >= 2 and installed("scipy"):
        stats = load("scipy.stats")
        sem = st.stdev(xs) / math.sqrt(n)
        t = float(stats.t.ppf((1 + spec.confidence) / 2, n - 1))
        inference = {
            "standard_error_of_mean": sem,
            "confidence": spec.confidence,
            "mean_confidence_interval": [mean - t * sem, mean + t * sem],
            "method": "Student t interval",
        }
        assumptions.append(
            "the confidence interval assumes independent observations from an approximately "
            "normal population (or a large sample)"
        )
    else:
        inference = NO_SCIPY if n >= 2 else "not computed: needs at least 2 values"
    # verification: independent two-pass computation with compensated sums, and invariants
    m2 = math.fsum(xs) / n
    ss = math.fsum((v - m2) ** 2 for v in xs)
    var2 = ss / (n - 1 if spec.sample else n)
    checks = [
        Check(
            method="independent_method",
            kind="numerical",
            outcome="passed" if close(mean, m2, 1e-12) and close(var, var2, 1e-9) else "failed",
            detail="two-pass compensated (math.fsum) mean and variance agree",
            tolerance=1e-9,
        ),
        Check(
            method="invariant",
            kind="numerical",
            outcome="passed"
            if s[0] <= mean <= s[-1] and s[0] <= desc["median"] <= s[-1] and var >= 0
            else "failed",
            coverage="partial",
            detail="min <= mean, median <= max; variance >= 0",
        ),
    ]
    return OpResult(
        output={"descriptive": desc, "inference": inference},
        method="Python statistics module (exact rational arithmetic for variance)",
        checks=checks,
        warnings=warnings,
        assumptions=assumptions,
        limitations=["descriptive statistics summarise these values only"],
        precision="double precision",
    )


def percentiles(spec: StatisticsSpec, limits: ComputeLimits) -> OpResult:
    xs, missing = _clean(spec.x)
    _need(len(xs), 1, "percentiles")
    s = sorted(xs)
    out = {f"p{q:g}": percentile(s, q) for q in spec.percentiles}
    vals = [out[f"p{q:g}"] for q in sorted(spec.percentiles)]
    checks = [
        Check(
            method="invariant",
            kind="numerical",
            outcome="passed"
            if all(a <= b for a, b in itertools.pairwise(vals))
            and all(s[0] <= v <= s[-1] for v in vals)
            else "failed",
            coverage="partial",
            detail="percentiles are non-decreasing and within [min, max]",
        )
    ]
    if installed("numpy"):
        np = load("numpy")
        ref = [float(np.percentile(s, q)) for q in sorted(spec.percentiles)]
        checks.append(
            Check(
                method="independent_method",
                kind="numerical",
                outcome="passed"
                if all(close(a, b, 1e-12) for a, b in zip(vals, ref, strict=True))
                else "failed",
                detail="numpy.percentile (linear method) agrees",
            )
        )
    return OpResult(
        output={"percentiles": out, "n": len(xs), "missing": missing},
        method="linear interpolation between closest ranks (Hyndman-Fan type 7)",
        checks=checks,
        warnings=_missing_note(missing),
        precision="double precision",
    )


def _pearson(x: list[float], y: list[float]) -> float:
    mx, my = math.fsum(x) / len(x), math.fsum(y) / len(y)
    sxy = math.fsum((a - mx) * (b - my) for a, b in zip(x, y, strict=True))
    sxx = math.fsum((a - mx) ** 2 for a in x)
    syy = math.fsum((b - my) ** 2 for b in y)
    return sxy / math.sqrt(sxx * syy)


def correlation(spec: StatisticsSpec, limits: ComputeLimits) -> OpResult:
    assert spec.y is not None
    x, y, missing = _pairs(spec.x, spec.y)
    _need(len(x), 3, "correlation")
    try:
        r = st.correlation(x, y)
        rho = st.correlation(x, y, method="ranked")
    except st.StatisticsError as exc:
        raise ComputeError("numerical_error", f"correlation undefined: {exc}") from exc
    out: dict[str, Any] = {
        "descriptive": {
            "pearson_r": r,
            "spearman_rho": rho,
            "n_pairs": len(x),
            "missing_pairs": missing,
        },
    }
    assumptions = []
    if installed("scipy"):
        stats = load("scipy.stats")
        res = stats.pearsonr(x, y)
        out["inference"] = {
            "pearson_p_value": float(res.pvalue),
            "null_hypothesis": "no linear association (r = 0)",
            "method": "t test for Pearson's r",
        }
        assumptions.append(
            "the p-value assumes independent pairs and approximately bivariate-normal data"
        )
    else:
        out["inference"] = NO_SCIPY
    r2 = _pearson(x, y)
    checks = [
        Check(
            method="independent_method",
            kind="numerical",
            outcome="passed" if close(r, r2, 1e-9) else "failed",
            detail="compensated-sum Pearson formula agrees",
        ),
        Check(
            method="invariant",
            kind="numerical",
            outcome="passed"
            if -1 - 1e-12 <= r <= 1 + 1e-12 and -1 - 1e-12 <= rho <= 1 + 1e-12
            else "failed",
            coverage="partial",
            detail="coefficients lie in [-1, 1]",
        ),
    ]
    return OpResult(
        output=out,
        method="Pearson product-moment and Spearman rank correlation (statistics module)",
        checks=checks,
        warnings=_missing_note(missing, pairwise=True),
        assumptions=assumptions,
        limitations=[CAUSATION, "Pearson's r measures linear association only"],
        precision="double precision",
    )


def covariance(spec: StatisticsSpec, limits: ComputeLimits) -> OpResult:
    assert spec.y is not None
    x, y, missing = _pairs(spec.x, spec.y)
    _need(len(x), 2, "covariance")
    n = len(x)
    c = st.covariance(x, y) if spec.sample else st.covariance(x, y) * (n - 1) / n
    mx, my = math.fsum(x) / n, math.fsum(y) / n
    c2 = math.fsum((a - mx) * (b - my) for a, b in zip(x, y, strict=True)) / (
        n - 1 if spec.sample else n
    )
    checks = [
        Check(
            method="independent_method",
            kind="numerical",
            outcome="passed" if close(c, c2, 1e-9) else "failed",
            detail="compensated-sum formula agrees",
        )
    ]
    return OpResult(
        output={
            "descriptive": {
                "covariance": c,
                "kind": "sample (n-1)" if spec.sample else "population (n)",
                "n_pairs": n,
                "missing_pairs": missing,
            }
        },
        method="statistics.covariance",
        checks=checks,
        warnings=_missing_note(missing, pairwise=True),
        limitations=[CAUSATION, "covariance depends on the units of both variables"],
        precision="double precision",
    )


def regression(spec: StatisticsSpec, limits: ComputeLimits) -> OpResult:
    assert spec.y is not None
    x, y, missing = _pairs(spec.x, spec.y)
    _need(len(x), 3, "regression")
    n = len(x)
    try:
        slope, intercept = st.linear_regression(x, y)
    except st.StatisticsError as exc:
        raise ComputeError("numerical_error", f"regression undefined: {exc}") from exc
    fitted = [intercept + slope * a for a in x]
    resid = [b - f for b, f in zip(y, fitted, strict=True)]
    my = math.fsum(y) / n
    ss_res = math.fsum(r * r for r in resid)
    ss_tot = math.fsum((b - my) ** 2 for b in y)
    r2 = 1 - ss_res / ss_tot if ss_tot > 0 else None
    se_resid = math.sqrt(ss_res / (n - 2)) if n > 2 else None
    out: dict[str, Any] = {
        "descriptive": {
            "slope": slope,
            "intercept": intercept,
            "r_squared": r2,
            "residual_std_error": se_resid,
            "n": n,
            "missing_pairs": missing,
            "model": "y = intercept + slope * x (ordinary least squares)",
        }
    }
    assumptions = ["a straight-line relationship between x and y"]
    if installed("scipy"):
        stats = load("scipy.stats")
        res = stats.linregress(x, y)
        t = float(stats.t.ppf((1 + spec.confidence) / 2, n - 2))
        out["inference"] = {
            "slope_std_error": float(res.stderr),
            "intercept_std_error": float(res.intercept_stderr),
            "slope_p_value": float(res.pvalue),
            "null_hypothesis": "slope = 0",
            "confidence": spec.confidence,
            "slope_confidence_interval": [
                slope - t * float(res.stderr),
                slope + t * float(res.stderr),
            ],
        }
        assumptions.append(
            "inference assumes independent observations and normally distributed residuals "
            "with constant variance"
        )
    else:
        out["inference"] = NO_SCIPY
    # independent least squares by the closed-form normal equations (compensated sums)
    mx = math.fsum(x) / n
    sxx = math.fsum((a - mx) ** 2 for a in x)
    sxy = math.fsum((a - mx) * (b - my) for a, b in zip(x, y, strict=True))
    slope2 = sxy / sxx
    intercept2 = my - slope2 * mx
    checks = [
        Check(
            method="independent_method",
            kind="numerical",
            outcome="passed"
            if close(slope, slope2, 1e-9) and close(intercept, intercept2, 1e-9)
            else "failed",
            detail="closed-form normal equations agree",
        ),
        Check(
            method="invariant",
            kind="numerical",
            outcome="passed"
            if abs(math.fsum(resid)) <= 1e-8 * max(1.0, math.fsum(abs(b) for b in y))
            else "failed",
            coverage="partial",
            detail="residuals sum to zero",
        ),
    ]
    return OpResult(
        output=out,
        method="ordinary least squares (statistics.linear_regression)",
        checks=checks,
        warnings=_missing_note(missing, pairwise=True),
        assumptions=assumptions,
        limitations=[
            CAUSATION,
            "the fit describes the observed range of x; extrapolation is not supported by it",
            "outliers can dominate a least-squares fit",
        ],
        precision="double precision",
    )


def distribution(spec: StatisticsSpec, limits: ComputeLimits) -> OpResult:
    xs, missing = _clean(spec.x)
    _need(len(xs), 3, "distribution")
    n = len(xs)
    m = math.fsum(xs) / n
    m2 = math.fsum((v - m) ** 2 for v in xs) / n
    m3 = math.fsum((v - m) ** 3 for v in xs) / n
    m4 = math.fsum((v - m) ** 4 for v in xs) / n
    if m2 == 0:
        raise ComputeError("numerical_error", "all values are equal: the shape is undefined")
    g1 = m3 / m2**1.5
    skew = g1 * math.sqrt(n * (n - 1)) / (n - 2)
    kurt = m4 / m2**2 - 3
    bins = max(1, min(50, math.ceil(math.sqrt(n))))
    lo, hi = min(xs), max(xs)
    width = (hi - lo) / bins or 1.0
    counts = [0] * bins
    for v in xs:
        counts[min(bins - 1, int((v - lo) / width))] += 1
    out: dict[str, Any] = {
        "descriptive": {
            "n": n,
            "missing": missing,
            "skewness": skew,
            "excess_kurtosis": kurt,
            "histogram": {
                "bins": bins,
                "edges": [lo + i * width for i in range(bins + 1)],
                "counts": counts,
            },
        }
    }
    assumptions = []
    if installed("scipy") and 3 <= n <= 5000:
        stats = load("scipy.stats")
        w, pval = stats.shapiro(xs)
        out["inference"] = {
            "test": "Shapiro-Wilk",
            "statistic": float(w),
            "p_value": float(pval),
            "null_hypothesis": "the data come from a normal distribution",
            "reading": "a small p-value is evidence against normality; a large one does not "
            "prove normality",
        }
        assumptions.append("the test assumes independent observations")
    else:
        out["inference"] = NO_SCIPY if not installed("scipy") else "not computed: n > 5000"
    checks = [
        Check(
            method="invariant",
            kind="numerical",
            outcome="passed" if sum(counts) == n and kurt >= -2 - 1e-9 else "failed",
            coverage="partial",
            detail="histogram counts sum to n; excess kurtosis >= -2",
        )
    ]
    return OpResult(
        output=out,
        method="sample moments (adjusted Fisher-Pearson skewness), square-root-rule histogram",
        checks=checks,
        warnings=_missing_note(missing),
        assumptions=assumptions,
        precision="double precision",
    )


def outliers(spec: StatisticsSpec, limits: ComputeLimits) -> OpResult:
    xs, missing = _clean(spec.x)
    _need(len(xs), 4, "outliers")
    s = sorted(xs)
    q1, q3 = percentile(s, 25), percentile(s, 75)
    iqr = q3 - q1
    lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
    tukey = [(i, v) for i, v in enumerate(spec.x) if v is not None and not lo <= v <= hi]
    mean, sd = st.fmean(xs), st.stdev(xs)
    z = [
        (i, v) for i, v in enumerate(spec.x) if v is not None and sd > 0 and abs(v - mean) / sd > 3
    ]
    checks = [
        Check(
            method="invariant",
            kind="numerical",
            outcome="passed" if all(v < lo or v > hi for _, v in tukey) and lo <= hi else "failed",
            coverage="partial",
            detail="every flagged value lies outside the Tukey fences",
        )
    ]
    return OpResult(
        output={
            "descriptive": {
                "tukey_fences": {"lower": lo, "upper": hi, "q1": q1, "q3": q3, "iqr": iqr},
                "tukey_outliers": [{"index": i, "value": v} for i, v in tukey],
                "z_score_outliers": [{"index": i, "value": v, "z": (v - mean) / sd} for i, v in z],
                "n": len(xs),
                "missing": missing,
            }
        },
        method="Tukey fences (1.5 IQR, type-7 quartiles) and |z| > 3",
        checks=checks,
        warnings=_missing_note(missing),
        limitations=[
            "flagged values are not removed; an outlier is not necessarily an error",
            "|z| > 3 is unreliable for small samples",
        ],
        precision="double precision",
    )


def run(spec: StatisticsSpec, limits: ComputeLimits) -> OpResult:
    if len(spec.x) > limits.max_array_items:
        raise ComputeError("limit_exceeded", f"samples are limited to {limits.max_array_items}")
    return {
        "describe": describe,
        "percentiles": percentiles,
        "correlation": correlation,
        "covariance": covariance,
        "regression": regression,
        "distribution": distribution,
        "outliers": outliers,
    }[spec.analysis](spec, limits)
