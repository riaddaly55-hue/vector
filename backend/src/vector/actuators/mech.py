"""Shafts, keys, couplings, rolling bearings, cable and Bowden drives, flexible joints, bellows."""

from __future__ import annotations

import math
from itertools import pairwise
from typing import Any, Literal

E_STEEL, RHO_STEEL = 2.06e5, 7850.0  # MPa, kg/m³

# ---- shaft fatigue (Shigley ch. 6 and 7, SI)

_KA = {"ground": (1.58, -0.085), "machined": (4.51, -0.265), "hot_rolled": (57.7, -0.718),
       "forged": (272.0, -0.995)}  # fmt: skip
_KE = {0.5: 1.0, 0.9: 0.897, 0.95: 0.868, 0.99: 0.814, 0.999: 0.753, 0.9999: 0.702}


def endurance_limit(sut: float, d_mm: float, finish: str = "machined", reliability: float = 0.5
                    ) -> dict[str, float]:  # fmt: skip
    a, b = _KA[finish]
    ka = min(1.0, a * sut**b)
    kb = 1.24 * d_mm**-0.107 if d_mm <= 51 else 1.51 * d_mm**-0.157
    ke = _KE[reliability]
    base = min(700.0, 0.5 * sut)
    return {"ka": ka, "kb": min(1.0, kb), "ke": ke, "Se": ka * min(1.0, kb) * ke * base}


def notch(kt: float, radius_mm: float, sut: float, shear: bool = False) -> float:
    """Kf from Kt with the Neuber constant of steel (fit in ksi and sqrt(in))."""
    s = sut / 6.894757
    if shear:
        root_a = 0.190 - 2.51e-3 * s + 1.35e-5 * s**2 - 2.67e-8 * s**3
    else:
        root_a = 0.246 - 3.08e-3 * s + 1.51e-5 * s**2 - 2.67e-8 * s**3
    q = 1 / (1 + max(0.0, root_a) / math.sqrt(radius_mm / 25.4))
    return 1 + q * (kt - 1)


def shoulder_kt(big: float, small: float, radius: float) -> tuple[float, float]:
    """Kt (bending) and Kts (torsion) of a round shoulder fillet, Peterson's curve fits by
    Pilkey: t/r between 0.1 and 20 (bending) and 0.25 and 4 (torsion)."""
    t = (big - small) / 2
    if t <= 0 or radius <= 0:
        raise ValueError("a shoulder needs the larger diameter and a fillet radius")
    a, x = t / radius, 2 * t / big
    ra = math.sqrt(a)
    if a <= 2:
        c = (0.947 + 1.206 * ra - 0.131 * a, 0.022 - 3.405 * ra + 0.915 * a,
             0.869 + 1.777 * ra - 0.555 * a, -0.810 + 0.422 * ra - 0.260 * a)  # fmt: skip
    else:
        c = (1.232 + 0.832 * ra - 0.008 * a, -3.813 + 0.968 * ra - 0.260 * a,
             7.423 - 4.868 * ra + 0.869 * a, -3.839 + 3.070 * ra - 0.600 * a)  # fmt: skip
    s = (0.905 + 0.783 * ra - 0.075 * a, -0.437 - 1.969 * ra + 0.553 * a,
         1.557 + 1.073 * ra - 0.578 * a, -1.061 + 0.171 * ra + 0.086 * a)  # fmt: skip
    return (max(1.0, sum(k * x**i for i, k in enumerate(c))),
            max(1.0, sum(k * x**i for i, k in enumerate(s))))  # fmt: skip


def shaft_fatigue(
    d_mm: float, ma: float, tm: float, sut: float, sy: float, *, mm: float = 0.0, ta: float = 0.0,
    kf: float = 1.0, kfs: float = 1.0, finish: str = "machined", reliability: float = 0.99,
    se: float | None = None,
) -> dict[str, float]:  # fmt: skip
    """Rotating shaft: alternating and mean von Mises stress (MPa) from N·m."""
    if se is None:
        se = endurance_limit(sut, d_mm, finish, reliability)["Se"]
    k = 16000 / (math.pi * d_mm**3)
    a = k * math.sqrt(4 * (kf * ma) ** 2 + 3 * (kfs * ta) ** 2)
    m = k * math.sqrt(4 * (kf * mm) ** 2 + 3 * (kfs * tm) ** 2)
    if a + m <= 0:
        raise ValueError("the section carries no load")
    top = k * math.sqrt(4 * (kf * (ma + mm)) ** 2 + 3 * (kfs * (ta + tm)) ** 2)
    if a == 0:
        gerber = sut / m
    elif m == 0:
        gerber = se / a
    else:
        gerber = 0.5 * (sut / m) ** 2 * a / se * (math.sqrt(1 + (2 * m * se / (sut * a)) ** 2) - 1)
    return {"alternating_mpa": a, "mean_mpa": m, "Se": se, "n_goodman": 1 / (a / se + m / sut),
            "n_gerber": gerber, "n_yield": sy / top}  # fmt: skip


def shaft(
    segments: list[tuple[float, float]],
    bearings: tuple[float, float],
    loads: list[tuple[float, float, float]],
    torque_nm: float = 0.0,
    torque_span: tuple[float, float] | None = None,
    fillet_mm: float = 1.0,
    sut: float = 700.0,
    sy: float = 500.0,
    finish: str = "machined",
    reliability: float = 0.99,
    points: int = 2001,
) -> dict[str, Any]:
    """Stepped shaft on two bearings: moments, deflection, critical speed and fatigue.

    ``segments``: (length, diameter) in mm from the left end; ``loads``: (x mm, Fy N, Fz N).
    """
    length = sum(s[0] for s in segments)
    a, b = bearings
    if not 0 <= a < b <= length:
        raise ValueError("the bearings must lie on the shaft, the left one first")
    if any(not 0 <= x <= length for x, _, _ in loads):
        raise ValueError("a load lies outside the shaft")
    h = length / (points - 1)
    xs = [i * h for i in range(points)]
    ends, pos = [], 0.0
    for seg, d in segments:
        pos += seg
        ends.append((pos, d))

    def dia(x: float) -> float:
        return next((d for e, d in ends if x <= e + 1e-9), ends[-1][1])

    ds = [dia(x) for x in xs]
    ei = [E_STEEL * math.pi * d**4 / 64 for d in ds]
    react, moment, defl, slope = [], [], [], []
    for axis in (1, 2):
        rb = -sum(p[axis] * (p[0] - a) for p in loads) / (b - a)
        ra = -sum(p[axis] for p in loads) - rb
        react.append((ra, rb))
        forces = [(p[0], p[axis]) for p in loads] + [(a, ra), (b, rb)]
        m = [sum(f * (x - xf) for xf, f in forces if xf < x) for x in xs]
        y, th = _bend(xs, m, ei, a, b)
        moment.append(m)
        defl.append(y)
        slope.append(th)
    mt = [math.hypot(p, q) for p, q in zip(*moment, strict=True)]
    dt = [math.hypot(p, q) for p, q in zip(*defl, strict=True)]
    st = [math.hypot(p, q) for p, q in zip(*slope, strict=True)]
    t0, t1 = torque_span or (0.0, length)
    # masses: the loads as weights, and the shaft itself
    own = [RHO_STEEL * 1e-9 * math.pi * d * d / 4 * h * 9.80665 for d in ds]
    weights = own[:]
    for x, fy, fz in loads:
        weights[round(x / h)] += math.hypot(fy, fz)
    crit = _critical_rpm(xs, weights, ei, round(a / h), round(b / h))
    sections: list[dict[str, Any]] = []
    pos = 0.0
    steps = []
    for (l1, d1), (_, d2) in pairwise(segments):
        pos += l1
        if d1 != d2:
            steps.append((pos, max(d1, d2), min(d1, d2)))

    def torque_at(x: float) -> float:
        return torque_nm if t0 - h <= x <= t1 + h else 0.0

    def rate(i: int, d: float, kf: float = 1.0, kfs: float = 1.0) -> dict[str, float] | None:
        tq = torque_at(xs[i])
        if mt[i] < 1e-9 and tq == 0:
            return None
        return shaft_fatigue(d, mt[i] / 1000, tq, sut, sy, kf=kf, kfs=kfs, finish=finish,
                             reliability=reliability)  # fmt: skip

    for x, big, small in steps:
        i = round(x / h)
        kt, kts = shoulder_kt(big, small, fillet_mm)
        kf, kfs = notch(kt, fillet_mm, sut), notch(kts, fillet_mm, sut, True)
        if f := rate(i, small, kf, kfs):
            sections.append({"x_mm": x, "d_mm": small, "moment_nm": mt[i] / 1000, "Kf": kf,
                             "Kfs": kfs, "kind": "shoulder", **f})  # fmt: skip
    # the plain shaft at every station: bending and torque need not peak at the same place
    plain = [(i, f) for i, d in enumerate(ds) if (f := rate(i, d))]
    if plain:
        worst = [
            min(plain, key=lambda p: p[1]["n_yield"])[0],
            min(plain, key=lambda p: p[1]["n_goodman"])[0],
        ]
        for i in dict.fromkeys(worst):
            sections.append({"x_mm": xs[i], "d_mm": ds[i], "moment_nm": mt[i] / 1000, "Kf": 1.0,
                             "Kfs": 1.0, "kind": "highest stress", **dict(plain)[i]})  # fmt: skip
    twist = sum(
        torque_nm * 1000 * h / (E_STEEL / 2.6 * math.pi * d**4 / 32)
        for x, d in zip(xs, ds, strict=True)
        if t0 <= x < t1
    )
    ia, ib = round(a / h), round(b / h)
    keep = slice(None, None, max(1, points // 200))
    return {
        "reactions_n": [math.hypot(react[0][i], react[1][i]) for i in (0, 1)],
        "max_moment_nm": max(mt) / 1000, "max_deflection_mm": max(dt),
        "bearing_slope_rad": [st[ia], st[ib]], "twist_deg": math.degrees(twist),
        "critical_speed_rpm": crit, "sections": sections,
        "min_goodman": min((s["n_goodman"] for s in sections), default=None),
        "min_yield": min((s["n_yield"] for s in sections), default=None),
        "plot": {"x_mm": xs[keep], "moment_nm": [m / 1000 for m in mt[keep]],
                 "deflection_mm": dt[keep], "diameter_mm": ds[keep]},
    }  # fmt: skip


def _critical_rpm(
    xs: list[float], weights: list[float], ei: list[float], ia: int, ib: int
) -> float | None:
    """First bending speed by inverse iteration (Stodola): inertia loads of a trial shape bend the
    shaft into a better one, until Rayleigh's quotient settles. Weights in N, result in rpm."""
    a, b, h = xs[ia], xs[ib], xs[1] - xs[0]
    # masses outside the bearings swing against those between them
    y = [(x - a) * (b - x) + 1e-3 * (b - a) * (x - a) for x in xs]
    last = 0.0
    for _ in range(200):
        load = [w * v for w, v in zip(weights, y, strict=True)]
        rb = -sum(f * (x - a) for f, x in zip(load, xs, strict=True)) / (b - a)
        ra = -sum(load) - rb
        load[ia] += ra
        load[ib] += rb
        shear = run = 0.0
        m = []
        for f in load:
            run += shear * h
            m.append(run)
            shear += f
        new, _ = _bend(xs, m, ei, a, b)
        num = sum(w * p * q for w, p, q in zip(weights, y, new, strict=True))
        den = sum(w * q * q for w, q in zip(weights, new, strict=True))
        if den <= 0 or num <= 0:
            return None
        lam = num / den
        top = max(map(abs, new))
        y = [v / top for v in new]
        if abs(lam - last) <= 1e-7 * lam:
            break
        last = lam
    return 60 / (2 * math.pi) * math.sqrt(9806.65 * lam)


def _bend(xs: list[float], m: list[float], ei: list[float], a: float, b: float
          ) -> tuple[list[float], list[float]]:  # fmt: skip
    """Double trapezoidal integration of M/EI with zero deflection at both bearings."""
    th, y = [0.0], [0.0]
    for i in range(1, len(xs)):
        h = xs[i] - xs[i - 1]
        k0, k1 = m[i - 1] / ei[i - 1], m[i] / ei[i]
        th.append(th[-1] + h * (k0 + k1) / 2)
        y.append(y[-1] + h * th[i - 1] + h * h * (2 * k0 + k1) / 6)
    h = xs[1] - xs[0]
    ia, ib = round(a / h), round(b / h)
    c = -(y[ib] - y[ia]) / (xs[ib] - xs[ia])
    y0 = y[ia]
    return ([v - y0 + c * (x - xs[ia]) for v, x in zip(y, xs, strict=True)], [t + c for t in th])


# ---- keys (DIN 6885-1 form A) and couplings

_KEYS = [(8, 2, 2), (10, 3, 3), (12, 4, 4), (17, 5, 5), (22, 6, 6), (30, 8, 7), (38, 10, 8),
         (44, 12, 8), (50, 14, 9), (58, 16, 10), (65, 18, 11), (75, 20, 12), (85, 22, 14),
         (95, 25, 14), (110, 28, 16)]  # fmt: skip


def key(d_mm: float, torque_nm: float, length_mm: float, sy_mpa: float = 235.0,
        size: tuple[float, float] | None = None, keys: int = 1) -> dict[str, float]:  # fmt: skip
    """Parallel key: shear at the shaft surface and bearing on half the height, uniform load."""
    if size is None:
        if not 6 < d_mm <= 110:
            raise ValueError("the key table covers shafts above 6 mm up to 110 mm")
        size = next((float(w), float(h)) for top, w, h in _KEYS if d_mm <= top)
    w, h = size
    eff = length_mm - w  # round ends carry nothing
    if eff <= 0:
        raise ValueError("the key is shorter than its width")
    force = 2000 * torque_nm / d_mm / (1 if keys == 1 else 1.5)
    shear, press = force / (w * eff), force / (h / 2 * eff)
    return {"width_mm": w, "height_mm": h, "force_n": force, "shear_mpa": shear,
            "pressure_mpa": press, "n_shear": 0.577 * sy_mpa / shear, "n_bearing": sy_mpa / press,
            }  # fmt: skip


def coupling(
    torque_nm: float, rated_nm: float, service_factor: float = 1.5,
    stiffness_nm_rad: float | None = None, j1: float | None = None, j2: float | None = None,
    parallel_mm: float = 0.0, allowed_parallel_mm: float | None = None,
    angular_deg: float = 0.0, allowed_angular_deg: float | None = None,
) -> dict[str, Any]:  # fmt: skip
    """Selection check. Misalignment uses the makers' rule: the used shares must add up to 1.
    An offset without a stated limit is not checked (None)."""
    pairs = ((parallel_mm, allowed_parallel_mm), (angular_deg, allowed_angular_deg))
    known = all(lim for x, lim in pairs if x)
    used = sum(x / lim for x, lim in pairs if lim) if known else None
    out: dict[str, Any] = {
        "design_torque_nm": torque_nm * service_factor,
        "utilisation": torque_nm * service_factor / rated_nm,
        "torque_ok": torque_nm * service_factor <= rated_nm,
        "misalignment_used": used, "misalignment_ok": None if used is None else used <= 1,
    }  # fmt: skip
    if stiffness_nm_rad:
        out["windup_deg"] = math.degrees(torque_nm / stiffness_nm_rad)
        if j1 and j2:
            out["resonance_hz"] = math.sqrt(stiffness_nm_rad * (1 / j1 + 1 / j2)) / (2 * math.pi)
    return out


def universal_joint(angle_deg: float, rpm: float = 1000.0) -> dict[str, Any]:
    """Cardan joint: output speed ω2/ω1 = cos β / (1 − sin²β cos²θ)."""
    b = math.radians(angle_deg)
    th = [i * math.pi / 60 for i in range(121)]
    r = [math.cos(b) / (1 - math.sin(b) ** 2 * math.cos(t) ** 2) for t in th]
    return {"max_ratio": 1 / math.cos(b), "min_ratio": math.cos(b),
            "ripple": 1 / math.cos(b) - math.cos(b), "output_rpm": [x * rpm for x in r],
            "angle_deg": [math.degrees(t) for t in th],
            "max_angle_error_deg": math.degrees(
                math.atan((1 - math.cos(b)) / (2 * math.sqrt(math.cos(b)))))}  # fmt: skip


# ---- rolling bearings (ISO 281:2007, ISO 76)

_XY = [(0.172, 0.19, 2.30), (0.345, 0.22, 1.99), (0.689, 0.26, 1.71), (1.03, 0.28, 1.55),
       (1.38, 0.30, 1.45), (2.07, 0.34, 1.31), (3.45, 0.38, 1.15), (5.17, 0.42, 1.04),
       (6.89, 0.44, 1.00)]  # fmt: skip
_A1 = {90: 1.0, 95: 0.64, 96: 0.55, 97: 0.47, 98: 0.37, 99: 0.25}


def _interp(x: float, k: int) -> float:
    rows = _XY
    if x <= rows[0][0]:
        return rows[0][k]
    for p, q in pairwise(rows):
        if x <= q[0]:
            return p[k] + (q[k] - p[k]) * (x - p[0]) / (q[0] - p[0])
    return rows[-1][k]


def a_iso(kappa: float, ec_cu_p: float, roller: bool = False) -> float:
    """Life modification factor of ISO 281, clause 9.3.3, radial bearings."""
    if kappa < 0.1:
        raise ValueError("below κ = 0.1 the ISO 281 life modification does not apply")
    k = min(4.0, kappa)
    if roller:
        c, ex, top = (1.5859, 0.4, -9.185)
        s = 1.3993 / k**0.054381 if k < 0.4 else 1.2348 / k ** (0.19087 if k < 1 else 0.071739)
        inner = (c - s) * ec_cu_p**ex
    else:
        s = 2.2649 / k**0.054381 if k < 0.4 else 1.9987 / k ** (0.19087 if k < 1 else 0.071739)
        inner = (2.5671 - s) ** 0.83 * ec_cu_p ** (1 / 3)
        top = -9.3
    return 50.0 if inner >= 1 else min(50.0, 0.1 * (1 - inner) ** top)


def bearing(
    c_n: float, c0_n: float, fr_n: float, fa_n: float = 0.0, rpm: float = 1000.0, *,
    kind: Literal["ball", "roller"] = "ball", f0: float = 14.0, reliability: int = 90,
    mean_diameter_mm: float | None = None, visc_mm2_s: float | None = None, ec: float = 0.5,
    fatigue_limit_n: float | None = None, target_h: float | None = None,
) -> dict[str, Any]:  # fmt: skip
    if kind == "roller" and fa_n > 0:
        raise ValueError("a cylindrical roller bearing is rated here for radial load only")
    if fr_n <= 0 and fa_n <= 0:
        raise ValueError("the bearing carries no load")
    e = x = y = None
    p = fr_n
    if kind == "ball" and fa_n > 0:
        rel = f0 * fa_n / c0_n
        e, y1 = _interp(rel, 1), _interp(rel, 2)
        x, y = (1.0, 0.0) if fa_n <= e * fr_n else (0.56, y1)
        p = max(fr_n, x * fr_n + y * fa_n)
    p0 = max(fr_n, 0.6 * fr_n + 0.5 * fa_n)
    ex = 3 if kind == "ball" else 10 / 3
    l10 = (c_n / p) ** ex
    hours = l10 * 1e6 / (60 * rpm)
    a1 = _A1[reliability]
    out: dict[str, Any] = {
        "equivalent_load_n": p, "static_load_n": p0, "e": e, "X": x, "Y": y, "L10_mrev": l10,
        "L10_h": hours, "a1": a1, "static_safety": c0_n / p0, "aISO": None,
        "life_h": a1 * hours,
    }  # fmt: skip
    if mean_diameter_mm and visc_mm2_s:
        nu1 = (45000 * rpm**-0.83 if rpm < 1000 else 4500 * rpm**-0.5) * mean_diameter_mm**-0.5
        kappa = visc_mm2_s / nu1
        # ISO 281 annex B: above 100 mm mean diameter the fatigue limit falls with size
        size = min(1.0, 100 / mean_diameter_mm) ** (0.5 if kind == "ball" else 0.3)
        cu = fatigue_limit_n or c0_n / (22 if kind == "ball" else 8.2) * size
        a = a_iso(kappa, ec * cu / p, kind == "roller")
        out |= {"nu1": nu1, "kappa": kappa, "aISO": a, "life_h": a1 * a * hours}
    if p > 0.5 * c_n:
        out["warning"] = "P is above 0.5 C: outside the range of ISO 281"
    if target_h:
        out["needed_C_n"] = p * (target_h * 60 * rpm / 1e6 / a1 / (out["aISO"] or 1)) ** (1 / ex)
        out["target_ok"] = out["life_h"] >= target_h
    return out


# ---- cables


def cable_drive(
    diameter_mm: float, tension_n: float, length_mm: float, wrap_deg: float, friction: float,
    pulley_mm: float | None = None, wire_mm: float | None = None, e_mpa: float = 70000.0,
    fill: float = 0.55, breaking_n: float | None = None, bowden: bool = True,
    pretension_n: float = 0.0,
) -> dict[str, Any]:  # fmt: skip
    """Cable over guides or in a Bowden sheath: T_out = T_in exp(−μθ), stretch and lost motion."""
    th = math.radians(wrap_deg)
    eff = math.exp(-friction * th)
    area = fill * math.pi * diameter_mm**2 / 4
    mean = tension_n if th * friction < 1e-9 else tension_n * (1 - eff) / (friction * th)
    out: dict[str, Any] = {
        "output_tension_n": tension_n * eff, "efficiency": eff,
        "stretch_mm": mean * length_mm / (e_mpa * area), "area_mm2": area,
        "tensile_mpa": tension_n / area,
        "reversal_dead_band_n": pretension_n * (1 / eff - eff) if bowden else 0.0,
    }  # fmt: skip
    if breaking_n:
        out["safety"] = breaking_n / tension_n
    if pulley_mm:
        out["pulley_to_cable"] = pulley_mm / diameter_mm
        if wire_mm:
            out["wire_bending_mpa"] = 2.0e5 * wire_mm / (pulley_mm + diameter_mm)
    return out


# ---- bellows and folding covers


def bellows(
    inner_mm: float, outer_mm: float, stroke_mm: float, wall_mm: float = 1.0,
    max_fold_angle_deg: float = 70.0, compressed_length_mm: float | None = None,
) -> dict[str, Any]:  # fmt: skip
    """Protective folding bellows: number of folds for a stroke, from flat walls of a fold.

    A fold of wall length w (half the diameter difference, slanted when open) takes 2 t when
    closed and ``2 w sin(φ/2)`` when open at the angle φ. Geometry only: no spring rate or life.
    """
    w = (outer_mm - inner_mm) / 2
    if w <= 2 * wall_mm:
        raise ValueError("the fold is too shallow for its wall thickness")
    closed = 2 * wall_mm
    opened = 2 * w * math.sin(math.radians(max_fold_angle_deg / 2))
    if opened <= closed:
        raise ValueError("the fold does not open beyond its closed thickness")
    n = math.ceil(stroke_mm / (opened - closed) - 1e-9)
    short = n * closed
    # frustum pair per fold: the outer edge moves in as the fold opens
    lean = w * math.cos(math.radians(max_fold_angle_deg / 2))

    def volume(fold: float, depth: float) -> float:
        r1, r2 = inner_mm / 2, inner_mm / 2 + depth
        return math.pi * fold / 3 * (r1 * r1 + r1 * r2 + r2 * r2)

    return {
        "folds": n, "closed_length_mm": short, "open_length_mm": n * opened,
        "stroke_available_mm": n * (opened - closed), "extension_ratio": opened / closed,
        "open_outer_mm": inner_mm + 2 * lean,
        "air_moved_l": n * (volume(opened, lean) - volume(closed, w)) / 1e6,
        "fits": None if compressed_length_mm is None else short <= compressed_length_mm,
    }  # fmt: skip
