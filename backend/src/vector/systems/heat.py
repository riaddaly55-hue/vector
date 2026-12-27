"""Heat in a machine: a network of parts that store heat and pass it on.

Links are given as W/K, or as a surface to the air: natural or forced convection from the usual
plate formulas and radiation, both at the temperatures reached."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from vector.kernel import budget

if TYPE_CHECKING:  # the robot arm sizes its drives with ``convection`` in an install without it
    import numpy as np

SIGMA = 5.670374e-8


@dataclass
class Part:
    name: str
    watts: float = 0.0
    j_per_k: float = 0.0
    limit_c: float | None = None
    share: float = 1.0  # of the time the heat is on
    period_s: float = 0.0  # length of one on-off cycle, 0: the mean


@dataclass
class Link:
    a: str
    b: str
    w_per_k: float = 0.0
    #: surface to the air
    area_m2: float = 0.0
    height_m: float = 0.1
    emissivity: float = 0.0
    air_m_s: float = 0.0


@dataclass
class Net:
    parts: list[Part]
    links: list[Link]
    air_c: float = 25.0
    names: dict[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.names = {p.name: i for i, p in enumerate(self.parts)}
        if len(self.names) != len(self.parts) or "air" in self.names:
            raise ValueError("every part needs its own name; 'air' is the surroundings")
        for k in self.links:
            for end in (k.a, k.b):
                if end != "air" and end not in self.names:
                    raise ValueError(f"{end!r} is no part; there are {', '.join(self.names)}, air")
            if k.a == k.b:
                raise ValueError(f"a link from {k.a} to itself does nothing")
            if k.area_m2 and "air" not in (k.a, k.b):
                raise ValueError("a surface gives its heat to the air: one end must be 'air'")
            if not k.w_per_k > 0 and not k.area_m2 > 0:
                raise ValueError(f"the link {k.a} – {k.b} needs W/K or a surface")
        seen, todo = {"air"}, ["air"]
        while todo:
            x = todo.pop()
            for k in self.links:
                for u, v in ((k.a, k.b), (k.b, k.a)):
                    if u == x and v not in seen:
                        seen.add(v)
                        todo.append(v)
        lost = [p.name for p in self.parts if p.name not in seen]
        if lost:
            raise ValueError(f"{lost[0]} has no way to the air: it would heat up without end")


def air(film_k: float) -> tuple[float, float, float]:
    """Conductivity, kinematic viscosity and Prandtl number of dry air at 1 bar (power laws that
    follow the tables within about 2 % from 250 to 450 K)."""
    x = film_k / 300
    return 0.0263 * x**0.85, 1.589e-5 * x**1.72, 0.707


def convection(surface_c: float, air_c: float, height_m: float, speed: float) -> float:
    """W/m²K: a standing plate after Churchill and Chu; a plate in the wind (laminar, or turbulent
    from Re 5·10⁵ on); both together by the third power."""
    film = (surface_c + air_c) / 2 + 273.15
    k, nu, pr = air(film)
    dt = abs(surface_c - air_c)
    ra = 9.81 / film * dt * height_m**3 / nu**2 * pr
    natural = (0.825 + 0.387 * ra ** (1 / 6) / (1 + (0.492 / pr) ** (9 / 16)) ** (8 / 27)) ** 2
    re = speed * height_m / nu
    if re <= 0:
        return float(natural * k / height_m)
    forced = (0.664 * re**0.5 if re < 5e5 else 0.037 * re**0.8 - 871) * pr ** (1 / 3)
    return float((natural**3 + forced**3) ** (1 / 3) * k / height_m)


def _conduct(net: Net, temp: np.ndarray) -> list[float]:
    out = []
    for k in net.links:
        g = k.w_per_k
        if k.area_m2:
            t = temp[net.names[k.b if k.a == "air" else k.a]]
            g += k.area_m2 * convection(t, net.air_c, k.height_m, k.air_m_s)
            a, b = t + 273.15, net.air_c + 273.15
            g += k.area_m2 * k.emissivity * SIGMA * (a * a + b * b) * (a + b)
        out.append(g)
    return out


def _matrix(net: Net, g: list[float]) -> tuple[np.ndarray, np.ndarray]:
    import numpy as np

    n = len(net.parts)
    m, r = np.zeros((n, n)), np.zeros(n)
    for k, w in zip(net.links, g, strict=True):
        i, j = net.names.get(k.a, -1), net.names.get(k.b, -1)
        for x, y in ((i, j), (j, i)):
            if x >= 0:
                m[x, x] += w
                if y >= 0:
                    m[x, y] -= w
                else:
                    r[x] += w * net.air_c
    return m, r


def steady(net: Net, heat: np.ndarray | None = None) -> dict[str, Any]:
    import numpy as np

    q = np.array([p.watts * p.share for p in net.parts]) if heat is None else heat
    temp = np.full(len(q), net.air_c + 10.0)
    for _ in range(300):
        budget.check()
        g = _conduct(net, temp)
        m, r = _matrix(net, g)
        new = np.linalg.solve(m, r + q)
        if np.abs(new).max() > 5000:
            raise ValueError("a part gets hotter than any of these formulas hold for")
        done = float(np.abs(new - temp).max()) < 1e-9
        temp = 0.5 * temp + 0.5 * new
        if done:
            break
    flows = [
        {"a": k.a, "b": k.b, "w_per_k": w, "watts": w * (_t(net, temp, k.a) - _t(net, temp, k.b))}
        for k, w in zip(net.links, g, strict=True)
    ]
    return {"temps": temp, "flows": flows, "watts": float(q.sum())}


def _t(net: Net, temp: np.ndarray, name: str) -> float:
    return net.air_c if name == "air" else float(temp[net.names[name]])


def course(net: Net, end_s: float, points: int = 240) -> dict[str, Any]:
    """Heating up from the air temperature, implicit steps, heat switched on and off when parts
    say so. Parts without a heat capacity follow at once."""
    import numpy as np

    cap = np.array([p.j_per_k for p in net.parts])
    if not (cap > 0).any():
        raise ValueError("for a course in time at least one part needs a heat capacity (J/K)")
    pulses = [p.period_s for p in net.parts if p.period_s and p.share < 1]
    dt = end_s / 2400
    if pulses:
        dt = min(dt, min(pulses) / 20)
    n = math.ceil(end_s / dt)
    if n > 60_000:
        raise ValueError(
            "too many on-off cycles for this time: leave the period out to use the mean"
        )
    dt = end_s / n
    temp = np.full(len(cap), net.air_c)
    t, rows = [0.0], [temp.tolist()]
    most = temp.copy()
    every = max(1, n // points)
    for i in range(n):
        budget.check()
        now = (i + 0.5) * dt
        q = np.array(
            [
                p.watts * p.share
                if not p.period_s or p.share >= 1
                else p.watts * float((now % p.period_s) < p.share * p.period_s)
                for p in net.parts
            ]
        )
        m, r = _matrix(net, _conduct(net, temp))
        temp = np.linalg.solve(np.diag(cap / dt) + m, r + q + cap / dt * temp)
        most = np.maximum(most, temp)
        if (i + 1) % every == 0 or i == n - 1:
            t.append((i + 1) * dt)
            rows.append(temp.tolist())
    return {"t": t, "temps": rows, "most": most}
