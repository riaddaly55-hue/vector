"""Station trend hindcast and scenario (E4): a linear trend in annual means, tested out of sample.

Method (stated in every result):

1. Annual means of a station's daily values (GHCN-Daily, quality-flagged values already
   excluded); a year counts only when every month passes the completeness rule of
   :data:`vector.earth.ghcn.COMPLETENESS_RULE` (WMO 11/5 rule), and the annual mean is the
   mean of the 12 monthly means.
2. Ordinary least squares ``y = a + b (year - x̄)`` on the *fit* years, with the standard
   errors of ``a`` and ``b`` and the residual standard deviation ``s``.
3. **Hindcast** on later *test* years the fit never saw: bias, RMSE, the RMSE of the
   fit-period climatology (the mean of the fit years, a no-trend reference), the skill score
   ``1 - MSE_trend / MSE_climatology``, and how many observed years fall inside the 95 %
   prediction interval ``ŷ ± t₀.₉₇₅,ₙ₋₂ · s · √(1 + 1/n + (x - x̄)² / Sxx)``.
4. **Scenario**: the same line extrapolated to a chosen year with its 95 % prediction
   interval. It assumes the observed linear trend simply continues: a statistical
   extrapolation, not a climate projection, and it is labelled so.

Student-t quantiles come from :func:`t_quantile` (Hill 1970, Algorithm 396), checked in the
tests against published table values.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from statistics import NormalDist
from typing import Any


def t_quantile(p: float, df: int) -> float:
    """Upper quantile of Student's t (two-sided use: ``p = 0.975``), Hill (1970) CACM 13(10),
    Algorithm 396; accurate to about 1e-4 for df ≥ 3."""
    if df < 1:
        raise ValueError("degrees of freedom must be at least 1")
    if not 0.5 < p < 1.0:
        raise ValueError("p must be in (0.5, 1)")
    if df == 1:
        return math.tan(math.pi * (p - 0.5))
    if df == 2:
        a = 2.0 * p - 1.0
        return a * math.sqrt(2.0 / (1.0 - a * a))
    pp = 2.0 * (1.0 - p)  # two-tailed probability
    n = float(df)
    a = 1.0 / (n - 0.5)
    b = 48.0 / (a * a)
    c = ((20700.0 * a / b - 98.0) * a - 16.0) * a + 96.36
    d = ((94.5 / (b + c) - 3.0) / b + 1.0) * math.sqrt(a * math.pi / 2.0) * n
    x = d * pp
    y = x ** (2.0 / n)
    if y > 0.05 + a:
        x = NormalDist().inv_cdf(pp * 0.5)
        y = x * x
        if df < 5:
            c += 0.3 * (n - 4.5) * (x + 0.6)
        c = (((0.05 * d * x - 5.0) * x - 7.0) * x - 2.0) * x + b + c
        y = (((((0.4 * y + 6.3) * y + 36.0) * y + 94.5) / c - y - 3.0) / b + 1.0) * x
        y = a * y * y
        y = math.expm1(y)
    else:
        y = (
            (1.0 / (((n + 6.0) / (n * y) - 0.089 * d - 0.822) * (n + 2.0) * 3.0) + 0.5 / (n + 4.0))
            * y
            - 1.0
        ) * (n + 1.0) / (n + 2.0) + 1.0 / y
    return math.sqrt(n * y)


def ols(xs: list[float], ys: list[float]) -> dict[str, float]:
    n = len(xs)
    if n < 3:
        raise ValueError("at least three points are needed for a trend with an uncertainty")
    xm = sum(xs) / n
    ym = sum(ys) / n
    sxx = sum((x - xm) ** 2 for x in xs)
    if sxx == 0:
        raise ValueError("the fit years must differ")
    b = sum((x - xm) * (y - ym) for x, y in zip(xs, ys, strict=True)) / sxx
    a = ym
    resid = [y - (a + b * (x - xm)) for x, y in zip(xs, ys, strict=True)]
    s = math.sqrt(sum(r * r for r in resid) / (n - 2))
    return {
        "n": n,
        "x_mean": xm,
        "intercept_at_mean": a,
        "slope": b,
        "slope_se": s / math.sqrt(sxx),
        "intercept_se": s / math.sqrt(n),
        "residual_sd": s,
        "sxx": sxx,
    }


def predict(fit: Mapping[str, float], x: float) -> tuple[float, float]:
    """(prediction, half-width of the 95 % prediction interval) at ``x``."""
    n = int(fit["n"])
    y = fit["intercept_at_mean"] + fit["slope"] * (x - fit["x_mean"])
    half = (
        t_quantile(0.975, n - 2)
        * fit["residual_sd"]
        * math.sqrt(1.0 + 1.0 / n + (x - fit["x_mean"]) ** 2 / fit["sxx"])
    )
    return y, half


def hindcast(
    annual: Mapping[int, float],
    *,
    fit_years: tuple[int, int],
    test_years: tuple[int, int],
    scenario_year: int | None = None,
) -> dict[str, Any]:
    f0, f1 = fit_years
    t0, t1 = test_years
    if not f0 < f1 < t0 <= t1:
        raise ValueError("need fit_start < fit_end < test_start <= test_end")
    fit_x = [y for y in sorted(annual) if f0 <= y <= f1]
    test_x = [y for y in sorted(annual) if t0 <= y <= t1]
    if len(fit_x) < 10:
        raise ValueError(f"only {len(fit_x)} complete years in the fit period (at least 10)")
    if len(test_x) < 3:
        raise ValueError(f"only {len(test_x)} complete years in the test period (at least 3)")
    fit = ols([float(x) for x in fit_x], [annual[x] for x in fit_x])
    clim = fit["intercept_at_mean"]
    rows = []
    err_t: list[float] = []
    err_c: list[float] = []
    inside = 0
    for x in test_x:
        yhat, half = predict(fit, float(x))
        obs = annual[x]
        hit = abs(obs - yhat) <= half
        inside += hit
        err_t.append(obs - yhat)
        err_c.append(obs - clim)
        rows.append(
            {
                "year": x,
                "observed": round(obs, 3),
                "predicted": round(yhat, 3),
                "interval_95": [round(yhat - half, 3), round(yhat + half, 3)],
                "inside": hit,
            }
        )
    mse_t = sum(e * e for e in err_t) / len(err_t)
    mse_c = sum(e * e for e in err_c) / len(err_c)
    out: dict[str, Any] = {
        "fit": {
            "years": [fit_x[0], fit_x[-1]],
            "n_years": len(fit_x),
            "slope_per_decade": round(10 * fit["slope"], 4),
            "slope_per_decade_95": [
                round(10 * (fit["slope"] - t_quantile(0.975, len(fit_x) - 2) * fit["slope_se"]), 4),
                round(10 * (fit["slope"] + t_quantile(0.975, len(fit_x) - 2) * fit["slope_se"]), 4),
            ],
            "mean": round(clim, 3),
            "residual_sd": round(fit["residual_sd"], 4),
        },
        "hindcast": {
            "years": [test_x[0], test_x[-1]],
            "n_years": len(test_x),
            "bias": round(sum(err_t) / len(err_t), 4),
            "rmse": round(math.sqrt(mse_t), 4),
            "rmse_climatology": round(math.sqrt(mse_c), 4),
            "skill_vs_climatology": round(1.0 - mse_t / mse_c, 4) if mse_c > 0 else None,
            "inside_95": inside,
            "coverage_95": round(inside / len(test_x), 3),
            "rows": rows,
        },
        "fit_series": [{"year": x, "observed": round(annual[x], 3)} for x in fit_x],
        "method": "OLS linear trend of annual means on the fit years; tested on later years "
        "the fit never saw; 95 % prediction intervals with Student-t (Hill 1970)",
    }
    if scenario_year is not None:
        if scenario_year <= t1:
            raise ValueError("the scenario year must come after the test period")
        y, half = predict(fit, float(scenario_year))
        out["scenario"] = {
            "kind": "scenario",
            "year": scenario_year,
            "value": round(y, 3),
            "interval_95": [round(y - half, 3), round(y + half, 3)],
            "assumption": "the observed linear trend of the fit years simply continues; a "
            "statistical extrapolation, not a climate projection (no forcing, no physics)",
        }
    return out
