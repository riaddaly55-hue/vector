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
