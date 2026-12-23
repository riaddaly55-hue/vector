"""Classical laminate theory: stiffness, ply stresses, failure (Jones 1999; Hashin 1980)."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Any

import numpy as np
from numpy.typing import NDArray

from vector.kernel import budget

type Arr = NDArray[np.float64]


@dataclass(frozen=True)
class Ply:
    """GPa, MPa, 1e-6/K, kg/m³, mm."""

    key: str
    name: str
    e1: float
    e2: float
    g12: float
    nu12: float
    xt: float
    xc: float
    yt: float
    yc: float
    s: float
    a1: float
    a2: float
    rho: float
    thick: float


#: usual values at 60 % fibre, typed from memory of textbooks and data sheets: to check
PLIES = [
    Ply("t300", "carbon T300 / epoxy 5208", 181, 10.3, 7.17, 0.28, 1500, 1500, 40, 246, 68,
        0.02, 22.5, 1600, 0.125),
    Ply("as4", "carbon AS4 / epoxy 3501-6", 147, 10.3, 7.0, 0.27, 2280, 1725, 57, 228, 76,
        -0.9, 27, 1600, 0.125),
    Ply("im7", "carbon IM7 / epoxy 8552", 171, 9.08, 5.29, 0.32, 2326, 1200, 62.3, 200, 92.3,
        -5.5, 25.8, 1580, 0.131),
    Ply("carbon_cloth", "carbon cloth / epoxy", 65, 65, 5.0, 0.05, 700, 600, 700, 600, 90,
        3, 3, 1550, 0.25),
    Ply("eglass", "E-glass / epoxy", 38.6, 8.27, 4.14, 0.26, 1062, 610, 31, 118, 72,
        8.6, 22.1, 1800, 0.15),
    Ply("glass_cloth", "glass cloth / epoxy", 24, 24, 4.5, 0.12, 380, 330, 380, 330, 60,
        14, 14, 1850, 0.25),
    Ply("kevlar", "aramid Kevlar 49 / epoxy", 76, 5.5, 2.3, 0.34, 1400, 235, 12, 53, 34,
        -4, 79, 1460, 0.13),
]  # fmt: skip
BY_KEY = {p.key: p for p in PLIES}


def stiffness(p: Ply) -> Arr:
    """Reduced stiffness Q in the fibre directions, Pa."""
    n21 = p.nu12 * p.e2 / p.e1
    d = 1 - p.nu12 * n21
    q = [[p.e1 / d, p.nu12 * p.e2 / d, 0], [p.nu12 * p.e2 / d, p.e2 / d, 0], [0, 0, p.g12]]
    return np.array(q) * 1e9


def turn(deg: float) -> Arr:
    """Stress transformation from the plate's axes to the fibre's."""
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return np.array([[c * c, s * s, 2 * c * s], [s * s, c * c, -2 * c * s],
                     [-c * s, c * s, c * c - s * s]])  # fmt: skip


R = np.diag([1.0, 1.0, 2.0])  # tensor to engineering shear strain


def q_bar(q: Arr, deg: float) -> Arr:
    t = turn(deg)
    return np.asarray(np.linalg.inv(t) @ q @ R @ t @ np.linalg.inv(R))


def abd(qs: list[Arr], angles: list[float], h: float) -> tuple[Arr, Arr]:
    """6×6 stiffness and the heights of the ply faces (z upwards through the stack)."""
    n = len(angles)
    z: Arr = np.asarray((np.arange(n + 1) - n / 2) * h, dtype=np.float64)
    k = np.zeros((6, 6))
    for i, a in enumerate(angles):
        q = q_bar(qs[i], a)
        k[:3, :3] += q * (z[i + 1] - z[i])
        b = q * (z[i + 1] ** 2 - z[i] ** 2) / 2
        k[:3, 3:] += b
        k[3:, :3] += b
        k[3:, 3:] += q * (z[i + 1] ** 3 - z[i] ** 3) / 3
    return k, z


def _reach(quad: float, lin: float, c: float = -1.0) -> float:
    """Smallest positive λ with quad·λ² + lin·λ + c = 0."""
    if quad <= 1e-30:
        return -c / lin if lin > 1e-30 else math.inf
    d = lin * lin - 4 * quad * c
    return (-lin + math.sqrt(d)) / (2 * quad) if d >= 0 else 0.0


def reserve(p: Ply, load: Arr, heat: Arr, rule: str) -> tuple[float, str]:
    """Factor on the load stress (fibre axes, Pa) until failure, with heat stress held; mode."""
    s, r = load / 1e6, heat / 1e6
    if rule == "tsai_wu":
        f1, f2 = 1 / p.xt - 1 / p.xc, 1 / p.yt - 1 / p.yc
        m = np.array([[1 / (p.xt * p.xc), -0.5 / math.sqrt(p.xt * p.xc * p.yt * p.yc), 0],
                      [0, 1 / (p.yt * p.yc), 0], [0, 0, 1 / p.s**2]])  # fmt: skip
        m[1, 0] = m[0, 1]
        v = np.array([f1, f2, 0.0])
        c = float(r @ m @ r + v @ r - 1)
        lam = _reach(float(s @ m @ s), float(2 * s @ m @ r + v @ s), c) if c < 0 else 0.0
        t = s * (lam if math.isfinite(lam) else 1) + r
        fibre = abs(t[0]) / (p.xt if t[0] > 0 else p.xc)
        across = max(abs(t[1]) / (p.yt if t[1] > 0 else p.yc), abs(t[2]) / p.s)
        return lam, "fibre" if fibre > across else "matrix"
    if rule == "max_stress":
        best, mode = math.inf, "none"
        for i, (up, down, name) in enumerate(
            [(p.xt, p.xc, "fibre"), (p.yt, p.yc, "matrix"), (p.s, p.s, "shear")]
        ):
            room = (up if s[i] > 0 else -down) - r[i]
            lam = room / s[i] if abs(s[i]) > 1e-12 else math.inf
            if max(lam, 0) < best:
                best, mode = max(float(lam), 0.0), name
        return best, mode
    # Hashin 1980, plane stress, transverse shear strength taken as yc/2
    st = p.yc / 2

    def index(lam: float) -> tuple[float, str]:
        a, b, t = (float(x) for x in s * lam + r)
        f = (a / p.xt) ** 2 + (t / p.s) ** 2 if a >= 0 else (a / p.xc) ** 2
        g = (
            (b / p.yt) ** 2 + (t / p.s) ** 2
            if b >= 0
            else (b / (2 * st)) ** 2 + ((p.yc / (2 * st)) ** 2 - 1) * b / p.yc + (t / p.s) ** 2
        )
        return max((f, "fibre"), (g, "matrix"))

    lo, hi = 0.0, 1.0
    if index(0.0)[0] >= 1:
        return 0.0, index(0.0)[1]
    while index(hi)[0] < 1:
        lo, hi = hi, hi * 2
        if hi > 1e12:
            return math.inf, "none"
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if index(mid)[0] < 1 else (lo, mid)
    return hi, index(hi)[1]


def solve(
    p: Ply, angles: list[float], load: Arr, dt: float, rule: str, weak: list[str] | None = None
) -> dict[str, Any]:
    """``load``: N/m and N·m/m (Nx, Ny, Nxy, Mx, My, Mxy). ``weak``: mode each ply failed in."""
    qs = []
    for i in range(len(angles)):
        w = weak[i] if weak else ""
        # a cracked matrix carries almost no transverse or shear load, broken fibres nothing
        lost = {"fibre": (1e-6, 1e-6), "matrix": (1.0, 1e-3), "shear": (1.0, 1e-3)}.get(w)
        qs.append(stiffness(p if not lost else replace(
            p, e1=p.e1 * lost[0], e2=p.e2 * lost[1], g12=p.g12 * lost[1],
            nu12=p.nu12 if lost[0] == 1.0 else 0.0)))  # fmt: skip
    h = p.thick / 1000
    k, z = abd(qs, angles, h)
    push, alphas = np.zeros(6), []
    for i, a in enumerate(angles):
        free = np.linalg.inv(R @ turn(a) @ np.linalg.inv(R)) @ np.array([p.a1, p.a2, 0]) * 1e-6
        alphas.append(free)
        n = q_bar(qs[i], a) @ free * dt
        push[:3] += n * (z[i + 1] - z[i])
        push[3:] += n * (z[i + 1] ** 2 - z[i] ** 2) / 2
    inv = np.linalg.inv(k)
    e_load, e_heat = inv @ load, inv @ push
    plies = []
    for i, a in enumerate(angles):
        faces = []
        for zz in (z[i], z[i + 1]):
            q, t = q_bar(qs[i], a), turn(a)
            sl = t @ q @ (e_load[:3] + zz * e_load[3:])
            sh = t @ q @ (e_heat[:3] + zz * e_heat[3:] - alphas[i] * dt)
            state = weak[i] if weak else ""
            if state == "fibre":
                lam, mode = math.inf, ""
            elif state:  # cracked across: its fibres still carry load
                room = (p.xt if sl[0] > 0 else -p.xc) * 1e6 - sh[0]
                lam = max(0.0, float(room / sl[0])) if abs(sl[0]) > 1 else math.inf
                mode = "fibre"
            else:
                lam, mode = reserve(p, sl, sh, rule)
            faces.append((lam, mode, sl + sh))
        lam, mode, _ = min(faces, key=lambda f: f[0])
        plies.append({"angle": a, "reserve": lam, "mode": mode,
                      "low": faces[0][2], "high": faces[1][2]})  # fmt: skip
    return {"k": k, "inv": inv, "strain": e_load + e_heat, "plies": plies, "z": z}


def engineering(k: Arr, thick: float) -> dict[str, float]:
    """In-plane constants of the plate, free to bend or not: from the membrane block, GPa."""
    a = np.linalg.inv(k[:3, :3]) * thick
    return {"ex": 1e-9 / a[0, 0], "ey": 1e-9 / a[1, 1], "gxy": 1e-9 / a[2, 2],
            "nuxy": -a[0, 1] / a[0, 0]}  # fmt: skip


def progressive(
    p: Ply, angles: list[float], load: Arr, dt: float, rule: str
) -> list[dict[str, Any]]:
    """Load factors at which plies fail one group after another until nothing carries more."""
    weak = [""] * len(angles)
    out: list[dict[str, Any]] = []
    whole = 0.0
    for _ in range(2 * len(angles)):
        budget.check()
        r = solve(p, angles, load, dt, rule, weak)
        give = float(load @ r["inv"] @ load)
        whole = whole or give
        if give > 30 * whole:  # nothing stiff is left in the direction of the load
            break
        lam = min(x["reserve"] for x in r["plies"])
        if not math.isfinite(lam):
            break
        if out and lam < out[-1]["factor"]:
            lam = out[-1]["factor"]  # falls with the load already on
        gone = [i for i, x in enumerate(r["plies"]) if x["reserve"] <= lam * 1.0001]
        for i in gone:
            weak[i] = str(r["plies"][i]["mode"])
        out.append({"factor": float(lam), "plies": [i + 1 for i in gone],
                    "mode": weak[gone[0]]})  # fmt: skip
        if weak.count("fibre") * 2 > len(angles):
            break
    return out
