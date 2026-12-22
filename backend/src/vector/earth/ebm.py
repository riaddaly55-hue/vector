"""Zero-dimensional energy-balance climate model (global mean), verified against closed forms.

Physics (Hartmann 2016, ch. 2; any introductory climate text):

* absorbed solar per unit area ``ASR = S (1 - α) / 4``;
* effective (emission) temperature ``T_e = (ASR / σ)^(1/4)`` — about 255 K for
  ``S = 1361 W/m², α = 0.3``;
* single-layer greenhouse atmosphere with long-wave emissivity ``ε``: the outgoing long-wave
  radiation is ``OLR = (1 - ε/2) σ T_s⁴``, so ``T_s = T_e (2 / (2 - ε))^(1/4)``;
* radiative forcing ``ΔF`` (W/m²) adds to ASR; for CO₂, ``ΔF = 5.35 ln(C/C₀)``
  (Myhre et al. 1998, GRL 25(14), doi:10.1029/98GL01908);
* time dependence with a mixed-layer ocean of depth ``h``: ``C dT/dt = ASR + ΔF - OLR(T)``,
  ``C = ρ_w c_w h``; integrated here with classical fourth-order Runge–Kutta.

Checks reported with every run: the integrated temperature converges to the closed-form
equilibrium, and a small perturbation relaxes with the linearised e-folding time
``τ = C / (4 (1 - ε/2) σ T_eq³)``. No feedbacks (water vapour, ice albedo, clouds, lapse rate)
are modelled: the warming for a forcing is the Planck response only, and the result says so.
"""

from __future__ import annotations

import math
from typing import Any

SIGMA = 5.670374419e-8  # Stefan–Boltzmann constant, W m⁻² K⁻⁴ (CODATA 2018, exact)
RHO_W = 1025.0  # sea water density, kg/m³
C_W = 3990.0  # sea water specific heat, J/(kg K)
SECONDS_PER_YEAR = 365.25 * 86400.0
MAX_STEPS = 200_000
MAX_POINTS = 400


def absorbed(solar: float, albedo: float) -> float:
    return solar * (1.0 - albedo) / 4.0


def effective_temperature(solar: float, albedo: float) -> float:
    return float((absorbed(solar, albedo) / SIGMA) ** 0.25)


def surface_temperature(
    solar: float, albedo: float, emissivity: float, forcing: float = 0.0
) -> float:
    return float(((absorbed(solar, albedo) + forcing) / ((1.0 - emissivity / 2.0) * SIGMA)) ** 0.25)


def emissivity_for(solar: float, albedo: float, surface_k: float) -> float:
    """The single-layer emissivity that gives the surface temperature ``surface_k``."""
    eps = 2.0 * (1.0 - (effective_temperature(solar, albedo) / surface_k) ** 4)
    if not 0.0 <= eps <= 1.0:
        raise ValueError(
            f"no emissivity in [0, 1] gives {surface_k} K with this solar constant and albedo"
        )
    return eps


def co2_forcing(ratio: float) -> float:
    return 5.35 * math.log(ratio)


def run(
    *,
    solar: float = 1361.0,
    albedo: float = 0.30,
    emissivity: float | None = None,
    surface_target_k: float | None = 288.0,
    forcing_w_m2: float = 0.0,
    co2_ratio: float | None = None,
    initial_k: float | None = None,
    mixed_layer_m: float = 70.0,
    years: float = 50.0,
    dt_days: float = 1.0,
) -> dict[str, Any]:
    if emissivity is None:
        if surface_target_k is None:
            raise ValueError("give an emissivity or a surface temperature to calibrate it")
        emissivity = emissivity_for(solar, albedo, surface_target_k)
        calibrated = True
    else:
        calibrated = False
    forcing = forcing_w_m2 + (co2_forcing(co2_ratio) if co2_ratio else 0.0)
    te = effective_temperature(solar, albedo)
    ts0 = surface_temperature(solar, albedo, emissivity)
    ts = surface_temperature(solar, albedo, emissivity, forcing)
    heat_cap = RHO_W * C_W * mixed_layer_m
    k = 1.0 - emissivity / 2.0
    asr = absorbed(solar, albedo)
    t0 = ts0 if initial_k is None else initial_k

    def f(t: float) -> float:
        return (asr + forcing - k * SIGMA * t**4) / heat_cap

    dt = dt_days * 86400.0
    steps = min(MAX_STEPS, max(1, int(years * SECONDS_PER_YEAR / dt)))
    every = max(1, steps // MAX_POINTS)
    t = t0
    series: list[tuple[float, float]] = [(0.0, round(t, 4))]
    for n in range(1, steps + 1):
        k1 = f(t)
        k2 = f(t + 0.5 * dt * k1)
        k3 = f(t + 0.5 * dt * k2)
        k4 = f(t + dt * k3)
        t += dt * (k1 + 2 * k2 + 2 * k3 + k4) / 6.0
        if n % every == 0 or n == steps:
            series.append((round(n * dt / SECONDS_PER_YEAR, 4), round(t, 4)))
    tau_s = heat_cap / (4.0 * k * SIGMA * ts**3)
    tau_years = tau_s / SECONDS_PER_YEAR

    # relaxation check: a 1 K perturbation integrated for one e-folding time
    p, n_tau = ts + 1.0, max(10, int(tau_s / dt))
    h = tau_s / n_tau
    for _ in range(n_tau):
        a1 = f(p)
        a2 = f(p + 0.5 * h * a1)
        a3 = f(p + 0.5 * h * a2)
        a4 = f(p + h * a3)
        p += h * (a1 + 2 * a2 + 2 * a3 + a4) / 6.0
    relax = p - ts
    expected = math.exp(-1.0)
    planck = forcing / (4.0 * k * SIGMA * ts0**3) if forcing else 0.0

    final = series[-1][1]
    settled = years > 6 * tau_years
    checks = [
        {
            "name": "effective temperature (closed form)",
            "value": round(te, 3),
            "reference": "T_e = (S(1-α)/(4σ))^(1/4); ≈ 254.6 K for S = 1361 W/m², α = 0.3",
            "passed": None,
            "note": "closed-form value, reported for information (not a test)",
        },
        {
            "name": "numerical run reaches the closed-form equilibrium",
            "value": final,
            "reference": round(ts, 4),
            "tolerance": "0.01 K (when the run lasts more than six e-folding times)",
            "passed": abs(final - ts) <= 0.01 if settled else None,
            "note": "" if settled else "run shorter than six e-folding times: not settled",
        },
        {
            "name": "relaxation after one e-folding time",
            "value": round(relax, 4),
            "reference": round(expected, 4),
            "tolerance": "0.01 K (linearised theory, 1 K perturbation)",
            "passed": abs(relax - expected) <= 0.01,
        },
    ]
    kind = "scenario" if forcing else "model"
    return {
        "kind": kind,
        "inputs": {
            "solar_w_m2": solar,
            "albedo": albedo,
            "emissivity": round(emissivity, 6),
            "emissivity_calibrated_to_k": surface_target_k if calibrated else None,
            "forcing_w_m2": round(forcing, 4),
            "co2_ratio": co2_ratio,
            "mixed_layer_m": mixed_layer_m,
            "initial_k": round(t0, 4),
            "years": years,
            "dt_days": dt_days,
        },
        "absorbed_solar_w_m2": round(asr, 4),
        "effective_temperature_k": round(te, 4),
        "surface_temperature_unforced_k": round(ts0, 4),
        "surface_temperature_equilibrium_k": round(ts, 4),
        "warming_k": round(ts - ts0, 4),
        "planck_response_linear_k": round(planck, 4),
        "heat_capacity_j_m2_k": round(heat_cap, 1),
        "e_folding_years": round(tau_years, 4),
        "series": {"years": [s[0] for s in series], "temperature_k": [s[1] for s in series]},
        "checks": checks,
        "assumptions": [
            "global mean, zero-dimensional; no geography, seasons or circulation",
            "single grey atmospheric layer of emissivity ε, transparent to sunlight",
            "no feedbacks (water vapour, ice albedo, clouds, lapse rate): warming is the "
            "Planck response only and is lower than climate-model estimates",
            "mixed-layer ocean heat capacity only (no deep-ocean uptake)",
        ],
        "method": "closed-form equilibria; RK4 time integration",
    }


# ---- two-layer model forced by historical forcing (hindcast) --------------------------------
#
# Held et al. (2010) J. Climate 23, 2418; Geoffroy et al. (2013) J. Climate 26, 1841:
#   C   dT/dt   = F − λ T − γ (T − T_d)
#   C_d dT_d/dt = γ (T − T_d)
# T: surface (mixed layer + atmosphere) anomaly, T_d: deep-ocean anomaly; C, C_d in W yr m⁻² K⁻¹.
# Default C, C_d, γ are the CMIP5 multi-model means of Geoffroy et al. (2013, table 3):
# C = 7.3, C_d = 106, γ = 0.73; their mean λ = 1.13 W m⁻² K⁻¹ is the uncalibrated reference.

GEOFFROY_C = 7.3
GEOFFROY_CD = 106.0
GEOFFROY_GAMMA = 0.73
GEOFFROY_LAMBDA = 1.13
F2X_AR6 = 3.93  # W/m², ERF of doubled CO2, IPCC AR6 WG1 ch. 7 (Forster et al. 2021)
ECS_AR6_VERY_LIKELY = (2.0, 5.0)
LAMBDA_BOUNDS = (0.3, 4.0)
SUBSTEPS = 12


def two_layer(
    forcing: list[float],
    *,
    lam: float,
    c: float = GEOFFROY_C,
    cd: float = GEOFFROY_CD,
    gamma: float = GEOFFROY_GAMMA,
    substeps: int = SUBSTEPS,
) -> tuple[list[float], list[float]]:
    """Annual means and end-of-year values of T for annual forcing held constant within each
    year (RK4, ``substeps`` per year), starting from rest (T = T_d = 0)."""
    t, td = 0.0, 0.0
    h = 1.0 / substeps
    means: list[float] = []
    ends: list[float] = []

    def rhs(f: float, a: float, b: float) -> tuple[float, float]:
        return (f - lam * a - gamma * (a - b)) / c, gamma * (a - b) / cd

    for f in forcing:
        acc = 0.0
        for _ in range(substeps):
            k1 = rhs(f, t, td)
            k2 = rhs(f, t + 0.5 * h * k1[0], td + 0.5 * h * k1[1])
            k3 = rhs(f, t + 0.5 * h * k2[0], td + 0.5 * h * k2[1])
            k4 = rhs(f, t + h * k3[0], td + h * k3[1])
            t_new = t + h * (k1[0] + 2 * k2[0] + 2 * k3[0] + k4[0]) / 6.0
            td += h * (k1[1] + 2 * k2[1] + 2 * k3[1] + k4[1]) / 6.0
            acc += 0.5 * (t + t_new) * h  # trapezoidal annual mean
            t = t_new
        means.append(acc)
        ends.append(t)
    return means, ends


def two_layer_step_response(
    f: float,
    years: float,
    *,
    lam: float,
    c: float = GEOFFROY_C,
    cd: float = GEOFFROY_CD,
    gamma: float = GEOFFROY_GAMMA,
) -> dict[str, float]:
    """Closed-form response to a step forcing (Geoffroy et al. 2013, part I, eqs. 9-12)."""
    b = (lam + gamma) / c + gamma / cd
    bs = (lam + gamma) / c - gamma / cd
    delta = b * b - 4.0 * lam * gamma / (c * cd)
    root = math.sqrt(delta)
    tau_f = c * cd / (2.0 * lam * gamma) * (b - root)
    tau_s = c * cd / (2.0 * lam * gamma) * (b + root)
    phi_f = c / (2.0 * gamma) * (bs - root)
    phi_s = c / (2.0 * gamma) * (bs + root)
    a_f = phi_s * tau_f * lam / (c * (phi_s - phi_f))
    a_s = -phi_f * tau_s * lam / (c * (phi_s - phi_f))
    temp = f / lam * (1.0 - a_f * math.exp(-years / tau_f) - a_s * math.exp(-years / tau_s))
    return {"T": temp, "tau_f": tau_f, "tau_s": tau_s, "a_f": a_f, "a_s": a_s}


def _rmse(a: list[float], b: list[float]) -> float:
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b, strict=True)) / len(a))


def _golden(fn: Any, lo: float, hi: float, tol: float = 1e-5) -> float:
    g = (math.sqrt(5.0) - 1.0) / 2.0
    a, b = lo, hi
    x1, x2 = b - g * (b - a), a + g * (b - a)
    f1, f2 = fn(x1), fn(x2)
    while b - a > tol:
        if f1 <= f2:
            b, x2, f2 = x2, x1, f1
            x1 = b - g * (b - a)
            f1 = fn(x1)
        else:
            a, x1, f1 = x1, x2, f2
            x2 = a + g * (b - a)
            f2 = fn(x2)
    return 0.5 * (a + b)


def hindcast_forced(
    forcing: dict[int, float],
    observed: dict[int, float],
    *,
    fit_years: tuple[int, int],
    test_years: tuple[int, int],
    baseline: tuple[int, int] = (1850, 1900),
) -> dict[str, Any]:
    """Fit λ of the two-layer model on ``fit_years`` and test it on ``test_years``.

    Both the model and the observations are expressed as anomalies against ``baseline``. The
    model starts from rest in the first forcing year. Only λ is fitted (golden-section search on
    the fit-period RMSE); C, C_d and γ stay at the CMIP5 means of Geoffroy et al. (2013).
    """
    f0, f1 = fit_years
    t0, t1 = test_years
    b0, b1 = baseline
    if not f0 < f1 < t0 <= t1:
        raise ValueError("need fit_start < fit_end < test_start <= test_end")
    years = sorted(forcing)
    y_first, y_last = years[0], years[-1]
    if b0 < y_first or t1 > y_last or f0 < y_first:
        raise ValueError(f"the forcing covers {y_first}-{y_last} only")
    need = set(range(b0, b1 + 1)) | set(range(f0, f1 + 1)) | set(range(t0, t1 + 1))
    missing = sorted(y for y in need if y not in observed)
    if missing:
        raise ValueError(f"no complete observed year for {missing[:10]}")
    series = [forcing[y] for y in range(y_first, y_last + 1)]

    def model(lam: float) -> dict[int, float]:
        means, _ = two_layer(series, lam=lam)
        by_year = dict(zip(range(y_first, y_last + 1), means, strict=True))
        off = sum(by_year[y] for y in range(b0, b1 + 1)) / (b1 - b0 + 1)
        return {y: v - off for y, v in by_year.items()}

    obs_off = sum(observed[y] for y in range(b0, b1 + 1)) / (b1 - b0 + 1)
    obs = {y: v - obs_off for y, v in observed.items()}
    fit_y = list(range(f0, f1 + 1))
    test_y = list(range(t0, t1 + 1))

    def fit_rmse(lam: float) -> float:
        m = model(lam)
        return _rmse([m[y] for y in fit_y], [obs[y] for y in fit_y])

    lam = _golden(fit_rmse, *LAMBDA_BOUNDS)
    at_bound = min(lam - LAMBDA_BOUNDS[0], LAMBDA_BOUNDS[1] - lam) < 1e-3
    best = model(lam)
    ref = model(GEOFFROY_LAMBDA)

    def score(m: dict[int, float]) -> dict[str, float]:
        pred = [m[y] for y in test_y]
        o = [obs[y] for y in test_y]
        return {
            "rmse": round(_rmse(pred, o), 4),
            "bias": round(sum(p - q for p, q in zip(pred, o, strict=True)) / len(o), 4),
        }

    # competitors on the same test years: the fit-period climatology and its linear trend
    clim = sum(obs[y] for y in fit_y) / len(fit_y)
    n = len(fit_y)
    xm = sum(fit_y) / n
    slope = sum((x - xm) * (obs[x] - clim) for x in fit_y) / sum((x - xm) ** 2 for x in fit_y)
    o_test = [obs[y] for y in test_y]
    rmse_clim = _rmse([clim] * len(test_y), o_test)
    rmse_lin = _rmse([clim + slope * (y - xm) for y in test_y], o_test)
    s_best = score(best)
    s_ref = score(ref)
    ecs = F2X_AR6 / lam
    out_years = list(range(b0, t1 + 1))
    return {
        "lambda_w_m2_k": round(lam, 4),
        "lambda_at_search_bound": at_bound,
        "implied_ecs_k": round(ecs, 3),
        "parameters": {
            "C_w_yr_m2_k": GEOFFROY_C,
            "C_deep_w_yr_m2_k": GEOFFROY_CD,
            "gamma_w_m2_k": GEOFFROY_GAMMA,
            "fitted": "lambda only",
            "lambda_search": list(LAMBDA_BOUNDS),
            "start": f"from rest in {y_first} (first forcing year)",
        },
        "fit": {
            "years": [f0, f1],
            "n_years": len(fit_y),
            "rmse": round(fit_rmse(lam), 4),
        },
        "hindcast": {
            "years": [t0, t1],
            "n_years": len(test_y),
            **s_best,
            "rmse_climatology": round(rmse_clim, 4),
            "rmse_linear_trend": round(rmse_lin, 4),
            "skill_vs_climatology": round(1.0 - (s_best["rmse"] / rmse_clim) ** 2, 4)
            if rmse_clim > 0
            else None,
            "skill_vs_linear_trend": round(1.0 - (s_best["rmse"] / rmse_lin) ** 2, 4)
            if rmse_lin > 0
            else None,
        },
        "uncalibrated_cmip5_mean": {"lambda_w_m2_k": GEOFFROY_LAMBDA, **s_ref},
        "series": {
            "years": out_years,
            "observed": [round(obs[y], 4) if y in obs else None for y in out_years],
            "model": [round(best[y], 4) for y in out_years],
            "model_cmip5_mean_lambda": [round(ref[y], 4) for y in out_years],
            "forcing_total": [round(forcing[y], 4) for y in out_years],
        },
        "baseline": [b0, b1],
    }
