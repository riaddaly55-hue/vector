"""A ball striking a beam or a plate, and tubes crushed end-on."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from vector.kernel import budget


@dataclass(frozen=True)
class Metal:
    key: str
    name: str
    e: float  # GPa
    nu: float
    rho: float
    yield_mpa: float
    strength: float
    d: float = 0.0  # Cowper-Symonds 1/s, 0: no rate effect
    q: float = 1.0


#: usual textbook values, typed from memory: to check
METALS = [
    Metal("steel", "mild steel S235", 206, 0.3, 7850, 235, 360, 40.4, 5),
    Metal("steel355", "structural steel S355", 206, 0.3, 7850, 355, 490, 40.4, 5),
    Metal("steel_hard", "hardened steel", 206, 0.3, 7850, 1500, 1900),
    Metal("stainless", "stainless steel 304", 193, 0.29, 7900, 215, 520, 100, 10),
    Metal("al6061", "aluminium 6061-T6", 69, 0.33, 2700, 276, 310),
    Metal("al6063", "aluminium 6063-T5", 69, 0.33, 2700, 145, 186),
    Metal("ti64", "titanium Ti-6Al-4V", 114, 0.34, 4430, 880, 950),
    Metal("pc", "polycarbonate", 2.35, 0.37, 1200, 62, 66),
    Metal("glass", "soda-lime glass", 70, 0.22, 2500, 40, 40),
]
BY_KEY = {m.key: m for m in METALS}


def hertz(a: Metal, b: Metal, radius: float) -> float:
    """Stiffness k of F = k·δ^1.5 for a ball of ``a`` on a flat face of ``b``; N/m^1.5."""
    e = 1 / ((1 - a.nu**2) / (a.e * 1e9) + (1 - b.nu**2) / (b.e * 1e9))
    return 4 / 3 * e * math.sqrt(radius)


def strike(
    target: Metal, ball: Metal, radius: float, speed: float, shape: str, length: float,
    width: float, thick: float, duration: float | None = None, modes: int = 0,
) -> dict[str, Any]:  # fmt: skip
    """Ball on the middle of a simply supported beam or plate, elastic: modes of the target and
    Hertz's contact, exact step of every mode under a force constant over the step."""
    ei = target.e * 1e9 * thick**3 / 12  # per width
    if shape == "beam":
        n = modes or 60
        k = np.arange(1, 2 * n, 2)
        w = (k * math.pi / length) ** 2 * math.sqrt(ei / (target.rho * thick))
        gen = np.full(n, target.rho * thick * width * length / 2)  # generalised mass
        bend = target.e * 1e9 * thick / 2 * (k * math.pi / length) ** 2  # stress per deflection
        whole = target.rho * thick * width * length
    else:
        d = ei / (1 - target.nu**2)
        n = modes or 40
        ii, j = np.meshgrid(np.arange(1, 2 * n, 2), np.arange(1, 2 * n, 2))
        a, b = (ii * math.pi / length) ** 2, (j * math.pi / width) ** 2
        w = ((a + b) * math.sqrt(d / (target.rho * thick))).ravel()
        gen = np.full(w.size, target.rho * thick * length * width / 4)
        bend = (6 * d / thick**2 * np.maximum(a + target.nu * b, b + target.nu * a)).ravel()
        whole = target.rho * thick * length * width
    mass = ball.rho * 4 / 3 * math.pi * radius**3
    kh = hertz(ball, target, radius)
    # contact time of the ball on a solid block (Hertz): sets the step
    solid = 2.9432 * (1.25 * mass / kh) ** 0.4 * speed**-0.2
    total = duration or min(max(6 * solid, 2.2 * 2 * math.pi / float(w.min())), 400 * solid)
    steps = int(min(24000, max(3000, 150 * total / solid)))
    dt = total / steps
    keep = max(1, steps // 500)
    c, s = np.cos(w * dt), np.sin(w * dt)
    u, du = np.zeros_like(w), np.zeros_like(w)
    x, v, f, impulse = 0.0, speed, 0.0, 0.0
    T, F, W, X, S = [0.0], [0.0], [0.0], [0.0], [0.0]
    peak = most_w = most_s = 0.0
    last = 0.0
    for i in range(1, steps + 1):
        if i % 256 == 0:
            budget.check()
        fm, f1 = f, f
        for _ in range(3):  # the fm force of the step, found by repetition
            st = fm / gen / w**2
            u1 = st + (u - st) * c + du / w * s
            du1 = -(u - st) * w * s + du * c
            x1 = x + v * dt - fm / mass * dt**2 / 2
            press = x1 - float(u1.sum())
            f1 = kh * press**1.5 if press > 0 else 0.0
            fm = (f + f1) / 2
        u, du, x, v, f = u1, du1, x1, v - fm / mass * dt, f1
        impulse += fm * dt
        if f1 > 0:
            last = i * dt
        mid, stress = float(u.sum()), float((u * bend).sum())
        peak, most_w, most_s = max(peak, f1), max(most_w, mid), max(most_s, stress)
        if i % keep == 0:
            for column, value in zip((T, F, W, X, S), (i * dt, f1, mid, x, stress), strict=True):
                column.append(value)
    energy = mass * speed**2 / 2
    p0 = (6 * peak / math.pi**3 / radius**2) ** (1 / 3) * (kh * 0.75 / math.sqrt(radius)) ** (2 / 3)
    return {
        "force_n": peak, "deflection": most_w, "stress": most_s, "contact_s": last,
        "impulse": impulse, "rebound": -v, "energy_j": energy, "ball_kg": mass,
        "target_kg": whole, "contact_mpa": p0 / 1e6, "solid_contact_s": solid,
        "solid_force_n": kh * (1.25 * mass * speed**2 / kh) ** 0.6,
        "t": T, "f": F, "w": W, "x": X, "s": S,
    }  # fmt: skip


def static_stiffness(target: Metal, shape: str, length: float, width: float, thick: float) -> float:
    """Force per deflection of a load in the middle, simply supported; N/m."""
    ei = target.e * 1e9 * thick**3 / 12
    if shape == "beam":
        return 48 * ei * width / length**3
    d = ei / (1 - target.nu**2)
    i, j = np.meshgrid(np.arange(1, 400, 2), np.arange(1, 400, 2))
    return float(
        d * math.pi**4 * length * width / 4
        / np.sum(1 / ((i / length) ** 2 + (j / width) ** 2) ** 2)
    )  # fmt: skip


def dent(target: Metal, shape: str, energy: float, length: float, width: float, thick: float,
         speed: float) -> dict[str, float]:  # fmt: skip
    """Lasting deflection when bending hinges take ``energy`` (rigid, ideally plastic; simply
    supported; upper bound). Rate effect after Cowper and Symonds with ε̇ = h·v/L² ×6 (beam)."""
    rate = 6 * thick * speed / length**2
    up = 1 + (rate / target.d) ** (1 / target.q) if target.d else 1.0
    y = target.yield_mpa * 1e6 * up
    if shape == "beam":
        load = 4 * y * width * thick**2 / 4 / length  # collapse load of one hinge, 4 Mp / L
    else:
        load = 8 * y * thick**2 / 4  # square or rectangular plate, yield lines along diagonals
        load *= (length / width + width / length) / 2
    return {"load_n": load, "deflection": energy / load, "rate": rate, "factor": up}


# ---- tubes crushed end-on


def crush(
    m: Metal, shape: str, size: float, wall: float, length: float, mass: float, speed: float
) -> dict[str, Any]:
    """Folding of a round (``size``: mean diameter) or square (mean side) tube under a falling or
    rolling mass: Alexander 1960, Abramowicz and Jones 1984 and 1986, Wierzbicki and Abramowicz
    1983 for the square one."""
    y = (m.yield_mpa + m.strength) / 2 * 1e6
    if shape == "round":
        m0 = 2 / math.sqrt(3) * y * wall**2 / 4
        rings = m0 * (20.79 * math.sqrt(size / wall) + 11.90)
        diamonds = m0 * 86.14 * (size / wall) ** (1 / 3)
        static, mode = min((rings, "rings"), (diamonds, "diamonds"))
        area, second = math.pi * size * wall, math.pi * size**3 * wall / 8
        part = 0.86 - 0.568 * math.sqrt(wall / size)
        rate = 0.25 * speed / (size / 2 * part)
        buckle = 2 * m.e * 1e9 * wall / size / math.sqrt(3 * (1 - m.nu**2))
    else:
        static, mode = 13.06 * y * wall ** (5 / 3) * size ** (1 / 3), "folds"
        area, second = 4 * size * wall, 2 / 3 * size**3 * wall
        part = 0.73
        rate = 0.33 * speed / size
        buckle = 4 * math.pi**2 * m.e * 1e9 / (12 * (1 - m.nu**2)) * (wall / size) ** 2
    up = 1 + (rate / m.d) ** (1 / m.q) if m.d else 1.0
    mean = static * up
    first = area * min(buckle, m.yield_mpa * 1e6) * up
    column = math.pi**2 * m.e * 1e9 * second / (2 * length) ** 2  # one end free: worst case
    energy = mass * speed**2 / 2
    most = part * length
    used = energy / mean
    grams = m.rho * area * length
    return {
        "mean_n": mean, "static_n": static, "mode": mode, "first_n": max(first, mean),
        "column_n": column, "crush": min(used, most), "most": most, "enough": used <= most,
        "energy_j": energy, "holds_j": mean * most, "tube_kg": grams,
        "per_kg_j": mean * most / grams, "g": mean / mass / 9.80665, "factor": up, "rate": rate,
        "stop_s": 2 * min(used, most) / speed,
        "left_speed": math.sqrt(max(0.0, 2 * (energy - mean * most) / mass)),
    }  # fmt: skip
