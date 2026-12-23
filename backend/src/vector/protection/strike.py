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


def _patch(radius: float, thick: float) -> float:
    """Radius a thin plate feels for a load on a spot of ``radius`` (Westergaard 1926)."""
    if radius > 1.724 * thick:
        return radius
    return math.sqrt(1.6 * radius**2 + thick**2) - 0.675 * thick


def _tail(x: float) -> float:
    """∫ 2·J1(s)/s² ds from ``x`` to infinity: the share of short waves in the bending moment."""
    from scipy.special import j1

    s = np.geomspace(x, max(200.0, 20 * x), 4000)
    y = 2 * j1(s) / s**2
    return float(np.sum((y[1:] + y[:-1]) / 2 * np.diff(s)))


def _force(kh: float, free: float, give: float, before: float) -> float:
    """Contact force at the end of a step: f = kh·(free − give·(before + 2f)/3)^1.5, one root."""
    top = free - give * before / 3
    if top <= 0:
        return 0.0
    lo, hi = 0.0, min(kh * top**1.5, 1.5 * top / give)
    f = hi / 2
    for _ in range(60):
        press = max(top - give * f * 2 / 3, 0.0)
        miss = f - kh * press**1.5
        lo, hi = (f, hi) if miss < 0 else (lo, f)
        step = f - miss / (1 + kh * 1.5 * math.sqrt(press) * give * 2 / 3)
        new = step if lo < step < hi else (lo + hi) / 2
        if abs(new - f) <= 1e-12 * hi:
            break
        f = new
    return float(f)


def strike(
    target: Metal, ball: Metal, radius: float, speed: float, shape: str, length: float,
    width: float, thick: float, fine: float = 1.0,
) -> dict[str, Any]:  # fmt: skip
    """Ball on the middle of a simply supported beam or plate, elastic: modes of the target and
    Hertz's contact, exact step of every mode under a force constant over the step. The modes go up
    to the frequencies a blow of this length excites (``fine``: more of them); shorter waves follow
    the force at once and are added to the stress in closed form."""
    ei = target.e * 1e9 * thick**3 / 12  # per width
    mass = ball.rho * 4 / 3 * math.pi * radius**3
    kh = hertz(ball, target, radius)
    # contact time of the ball on a solid block (Hertz): sets the step
    solid = 2.9432 * (1.25 * mass / kh) ** 0.4 * speed**-0.2
    solid_f = kh * (1.25 * mass * speed**2 / kh) ** 0.6
    d = ei / (1 - target.nu**2)
    heavy = target.rho * thick
    stiff = ei if shape == "beam" else d
    short = length if shape == "beam" else min(length, width)
    top = fine * max(math.sqrt(32 / solid * math.sqrt(heavy / stiff)), 50 * math.pi / short)
    whole = heavy * width * length
    if shape == "beam":
        n = min(max(60, math.ceil(top * length / 2 / math.pi)), 20000)
        k = np.arange(1, 2 * n, 2) * math.pi / length
        w = k**2 * math.sqrt(ei / heavy)
        gen = np.full(n, whole / 2)  # generalised mass
        bend = target.e * 1e9 * thick / 2 * k**2  # stress per deflection
        extra = 0.0
    else:
        a = (np.arange(1, top * length / math.pi + 1, 2) * math.pi / length) ** 2
        b = (np.arange(1, top * width / math.pi + 1, 2) * math.pi / width) ** 2
        aa, bb = np.meshgrid(a, b)
        keep_modes = aa + bb <= top**2
        aa, bb = aa[keep_modes], bb[keep_modes]
        if aa.size > 120_000:
            raise ValueError("the plate is too large and thin for this short blow: take a smaller "
                             "piece of it, the waves do not come back in time")  # fmt: skip
        w = (aa + bb) * math.sqrt(d / heavy)
        gen = np.full(w.size, whole / 4)
        from scipy.special import j1

        spot = _patch((0.75 * solid_f * radius / (kh * 0.75 / math.sqrt(radius))) ** (1 / 3), thick)
        x = np.sqrt(aa + bb) * spot
        blur = 2 * j1(x) / x
        # bending over the shorter span is the larger one
        across = aa + target.nu * bb if length <= width else bb + target.nu * aa
        bend = 6 * d / thick**2 * across * blur
        # stress per force of the waves left out: M = F(1+ν)/4π · tail
        extra = 6 / thick**2 * (1 + target.nu) / (4 * math.pi) * _tail(top * spot)
    still = float((bend / gen / w**2).sum()) + extra  # stress per slow force
    soft = float((1 / gen / w**2).sum())  # movement per slow force
    dt = solid / 100
    period = 2 * math.pi / float(w.min())
    # a swing of the empty part, and the half swing with the ball riding on it
    until = max(1.1 * period, 0.9 * math.pi * math.sqrt(mass * soft))
    c, s = np.cos(w * dt), np.sin(w * dt)
    lift, push = (1 - c) / gen / w**2, s / gen / w
    give = float(lift.sum()) + dt**2 / 2 / mass
    u, du = np.zeros_like(w), np.zeros_like(w)
    x0, v, f, impulse, t = 0.0, speed, 0.0, 0.0, 0.0
    T, F, W, S = [0.0], [0.0], [0.0], [0.0]
    peak = most_w = most_s = last = 0.0
    budget_steps = int(min(40_000, 3e8 / w.size))
    done, hits, on = False, 0, False

    def note(force: float, mid: float, stress: float, keep: bool) -> None:
        nonlocal peak, most_w, most_s
        peak, most_w, most_s = max(peak, force), max(most_w, mid), max(most_s, stress)
        if keep:
            for column, value in zip((T, F, W, S), (t, force, mid, stress), strict=True):
                column.append(value)

    step = 0
    while step < budget_steps and not done:
        step += 1
        if step % 128 == 0:
            budget.check()
        # without a force in this step; every newton of it takes ``give`` off the pressing
        u1, du1 = u * c + du / w * s, -u * w * s + du * c
        free, x1 = x0 + v * dt - float(u1.sum()), x0 + v * dt
        f1 = _force(kh, free, give, f)
        fm = (f + 2 * f1) / 3  # a little past the middle: no ringing when the contact is stiff
        u, du = u1 + fm * lift, du1 + fm * push
        x0, v, f, t = x1 - fm / mass * dt**2 / 2, v - fm / mass * dt, f1, t + dt
        impulse += fm * dt
        if f1 > 0:
            hits += not on
            on, last = True, t
        else:
            on = False
        note(f1, float(u.sum()), float((u * bend).sum()) + extra * f1, step % 4 == 0)
        if not on and t > until and v <= 0:
            done = True  # the part has swung back and the ball is on its way
            continue
        if on or t - last < 2 * solid:
            continue
        # free flight: the rest of the first swing at once, until the part meets the ball again
        rest = np.linspace(0, max(until - t, 0.5 * period), 500)[1:]
        gap, t0 = rest[0], t
        for i, r in enumerate(rest):
            if i % 32 == 0:
                budget.check()
            un = u * np.cos(w * r) + du / w * np.sin(w * r)
            mid = float(un.sum())
            if x0 + v * r > mid:
                r = max(r - gap, 0.0)  # back to before they meet
                u, du = (u * np.cos(w * r) + du / w * np.sin(w * r),
                         -u * w * np.sin(w * r) + du * np.cos(w * r))  # fmt: skip
                x0, t, last = x0 + v * r, t0 + r, t0 + r
                break
            t = t0 + r
            note(0.0, mid, float((un * bend).sum()), True)
        else:
            x0 += v * float(rest[-1])
            u, du = (u * np.cos(w * rest[-1]) + du / w * np.sin(w * rest[-1]),
                     -u * w * np.sin(w * rest[-1]) + du * np.cos(w * rest[-1]))  # fmt: skip
            done = v <= 0
    energy = mass * speed**2 / 2
    p0 = (6 * peak / math.pi**3 / radius**2) ** (1 / 3) * (kh * 0.75 / math.sqrt(radius)) ** (2 / 3)
    slow = math.sqrt(2 * energy / soft)
    if not done:
        # the ball rides on the part longer than was followed: slow figures when they are larger
        peak, most_w = max(peak, slow), max(most_w, slow * soft)
        most_s = max(most_s, slow * still)
    thin = max(1, len(T) // 700)
    return {
        "force_n": peak, "deflection": most_w, "stress": most_s, "contact_s": last,
        "impulse": impulse, "rebound": -v if done else speed, "energy_j": energy, "ball_kg": mass,
        "target_kg": whole, "contact_mpa": p0 / 1e6, "solid_contact_s": solid,
        "solid_force_n": solid_f, "slow_force_n": slow, "slow_stress": still, "followed": done,
        "hits": hits, "modes": int(w.size),
        "t": T[::thin], "f": F[::thin], "w": W[::thin], "s": S[::thin],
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
    supported). Rate effect after Cowper and Symonds with ε̇ = h·v/L² ×6 (beam)."""
    rate = 6 * thick * speed / length**2
    up = 1 + (rate / target.d) ** (1 / target.q) if target.d else 1.0
    y = target.yield_mpa * 1e6 * up
    if shape == "beam":
        load = 4 * y * width * thick**2 / 4 / length  # collapse load of one hinge, 4 Mp / L
    else:
        load = 2 * math.pi * y * thick**2 / 4  # point load on a plate held at its edge: 2π Mp
    return {"load_n": load, "deflection": energy / load, "rate": rate, "factor": up}


# ---- tubes crushed end-on


def crush(
    m: Metal, shape: str, size: float, wall: float, length: float, mass: float, speed: float
) -> dict[str, Any]:
    """Folding of a round (``size``: mean diameter) or square (mean side) tube under a falling mass,
    whose weight goes on pushing: Abramowicz and Jones 1984 and 1986 (after Alexander 1960),
    Wierzbicki and Abramowicz 1983 for the square one."""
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
    weight = mass * 9.80665
    net = mean - weight  # what is left to stop it
    used = energy / net if net > 0 else math.inf
    grams = m.rho * area * length
    return {
        "mean_n": mean, "static_n": static, "mode": mode, "first_n": max(first, mean),
        "column_n": column, "crush": min(used, most), "most": most, "enough": used <= most,
        "energy_j": energy, "holds_j": max(net, 0.0) * most, "weight_n": weight, "tube_kg": grams,
        "per_kg_j": mean * most / grams, "g": mean / mass / 9.80665, "factor": up, "rate": rate,
        "stop_s": 2 * min(used, most) / speed,
        "left_speed": math.sqrt(max(0.0, 2 * (energy - net * most) / mass)),
    }  # fmt: skip
