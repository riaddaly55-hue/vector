"""Light in a room: lamps in a ceiling grid, direct light and reflections (radiosity)."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from numpy.typing import NDArray

from vector.kernel.budget import check

type Arr = NDArray[np.float64]

#: maintained light on the task, lx, and evenness Emin/Emean (EN 12464-1, typical entries)
NEEDS = {
    "corridor": (100, 0.4), "stairs": (100, 0.4), "storage": (100, 0.4), "canteen": (200, 0.4),
    "reception": (300, 0.6), "classroom": (500, 0.6), "office": (500, 0.6),
    "workshop": (300, 0.6), "fine_assembly": (750, 0.7), "drawing": (750, 0.7),
}  # fmt: skip


def order(half_deg: float) -> float:
    """Exponent m of the lamp's cos^m distribution from the half angle of its beam."""
    return -math.log(2) / math.log(math.cos(math.radians(half_deg)))


def candela(lumen: float, m: float, cos: Arr) -> Arr:
    out: Arr = lumen * (m + 1) / (2 * math.pi) * np.maximum(cos, 0) ** m
    return out


def grid(size: float, count: int) -> Arr:
    """Places in a row: half a step from the walls."""
    return (np.arange(count) + 0.5) * size / count


def _patches(a: float, b: float, h: float, n: tuple[int, int, int]) -> tuple[Arr, Arr, Arr, Arr]:
    """Centres, inward normals, areas and surface number (0 floor, 1 ceiling, 2-5 walls)."""
    pos, nor, area, sur = [], [], [], []

    def add(o: list[float], u: list[float], v: list[float], nu: int, nv: int, nrm: list[float],
            k: int) -> None:  # fmt: skip
        i, j = np.meshgrid((np.arange(nu) + 0.5) / nu, (np.arange(nv) + 0.5) / nv, indexing="ij")
        ua, va = np.array(u), np.array(v)
        pos.append(np.array(o) + i.reshape(-1, 1) * ua + j.reshape(-1, 1) * va)
        nor.append(np.tile(nrm, (nu * nv, 1)))
        area.append(np.full(nu * nv, np.linalg.norm(ua) * np.linalg.norm(va) / (nu * nv)))
        sur.append(np.full(nu * nv, float(k)))

    na, nb, nh = n
    add([0, 0, 0], [a, 0, 0], [0, b, 0], na, nb, [0, 0, 1], 0)
    add([0, 0, h], [a, 0, 0], [0, b, 0], na, nb, [0, 0, -1], 1)
    add([0, 0, 0], [a, 0, 0], [0, 0, h], na, nh, [0, 1, 0], 2)
    add([0, b, 0], [a, 0, 0], [0, 0, h], na, nh, [0, -1, 0], 3)
    add([0, 0, 0], [0, b, 0], [0, 0, h], nb, nh, [1, 0, 0], 4)
    add([a, 0, 0], [0, b, 0], [0, 0, h], nb, nh, [-1, 0, 0], 5)
    return np.concatenate(pos), np.concatenate(nor), np.concatenate(area), np.concatenate(sur)


def _view(p: Arr, n: Arr, q: Arr, m: Arr, area: Arr) -> Arr:
    """Share of the light around p that patch q fills. The patch is taken as a disk of its area:
    exact far away and still right on average close by."""
    d = q[None] - p[:, None]
    r2 = (d * d).sum(-1)
    c1 = np.maximum((d * n[:, None]).sum(-1), 0)
    c2 = np.maximum(-(d * m[None]).sum(-1), 0)
    with np.errstate(divide="ignore", invalid="ignore"):
        f = np.where(r2 > 0, c1 * c2 / (r2 * (math.pi * r2 + area[None])), 0.0) * area[None]
    out: Arr = f
    return out


def light(
    a: float, b: float, h: float, plane: float, lamps: Arr, lumen: float, m: float,
    reflect: tuple[float, float, float], keep: float, n: int = 0,
) -> dict[str, Any]:  # fmt: skip
    """``lamps``: x, y, z of each; light downwards with cos^m. ``reflect``: ceiling, walls, floor.
    ``keep``: maintenance factor (dust and ageing)."""
    step = max(a, b, h) / (n or 14)
    cells = (max(3, round(a / step)), max(3, round(b / step)), max(3, round(h / step)))
    p, nr, area, sur = _patches(a, b, h, cells)
    rho = np.where(sur == 1, reflect[0], np.where(sur == 0, reflect[2], reflect[1]))

    def direct(q: Arr, normal: Arr) -> Arr:
        d = q[:, None] - lamps[None]
        r2 = np.maximum((d * d).sum(-1), 1e-9)
        r = np.sqrt(r2)
        down = -d[..., 2] / r
        c = np.maximum(-(d * normal[:, None]).sum(-1) / r, 0)
        out: Arr = (candela(lumen * keep, m, down) * c / r2).sum(1)
        return out

    if float(lamps[:, 2].min()) * _tan(m) < 1.5 * step:
        # spots narrower than the patches: rays are counted where they land
        e0 = _land(lamps, a, b, h, cells, m) * lumen * keep / area
    else:
        e0 = direct(p, nr)
        # what the coarse patches catch is scaled to the light the lamps really give
        e0 *= len(lamps) * lumen * keep / float((e0 * area).sum())
    f = _view(p, nr, p, nr, area)
    f /= f.sum(1, keepdims=True)  # a closed room: every direction ends on a wall
    e = e0.copy()
    for _ in range(400):
        check()
        new = e0 + f @ (rho * e)
        done = float(np.abs(new - e).max()) < 1e-6 * float(new.max())
        e = new
        if done:
            break
    # the task plane
    nx = max(9, min(41, round(a / max(a, b) * 41)))
    ny = max(9, min(41, round(b / max(a, b) * 41)))
    gx, gy = np.meshgrid((np.arange(nx) + 0.5) * a / nx, (np.arange(ny) + 0.5) * b / ny)
    q = np.stack([gx.ravel(), gy.ravel(), np.full(gx.size, plane)], -1)
    up = np.tile([0.0, 0.0, 1.0], (len(q), 1))
    above = p[:, 2] > plane
    g = _view(q, up, p[above], nr[above], area[above])
    g /= g.sum(1, keepdims=True)
    own = direct(q, up)
    # a spot narrower than the points are apart: its light is laid out on the cells instead
    cell = max(a / nx, b / ny)
    spots = float(lamps[:, 2].min() - plane) * _tan(m) < 1.5 * cell
    if spots:
        own = _lay(lamps, plane, a, b, nx, ny, m) * lumen * keep / (a / nx * b / ny)
    # EN 12464-1 leaves out a strip along the walls: 0.5 m, at most 15 % of the shorter side
    strip = min(0.5, 0.15 * min(a, b))
    inner = (np.abs(q[:, 0] - a / 2) <= a / 2 - strip) & (np.abs(q[:, 1] - b / 2) <= b / 2 - strip)
    total = own + g @ (rho[above] * e[above])
    task = total[inner]

    def share(centre: Arr, size: float, cell: float) -> Arr:
        """How much of each square lies inside the strip."""
        lo, hi = np.maximum(centre - cell / 2, strip), np.minimum(centre + cell / 2, size - strip)
        out: Arr = np.maximum(hi - lo, 0) / cell
        return out

    part = share(q[:, 0], a, a / nx) * share(q[:, 1], b, b / ny)
    mean = float((total * part).sum() / part.sum())
    return {
        "lux": total.reshape(ny, nx), "direct": own.reshape(ny, nx), "mean": mean,
        "min": float(task.min()), "max": float(total.max()), "strip_m": strip,
        "cell_m": cell if spots else None,
        "evenness": float(task.min()) / mean,
        "balance": float(((1 - rho) * e * area).sum() / (len(lamps) * lumen * keep)),
        "surfaces": {k: float(e[sur == i].mean()) for i, k in enumerate(("floor", "ceiling"))}
        | {"walls": float((e * area)[sur > 1].sum() / area[sur > 1].sum())},
    }  # fmt: skip


def _tan(m: float) -> float:
    """Tangent of the half angle of a cos^m beam."""
    return math.tan(math.acos(0.5 ** (1 / m))) if m > 0 else math.inf


def _rays(m: float, n: int = 6000) -> tuple[Arr, Arr]:
    """Slopes along x and y (per metre down) of rays that carry equal light, on a spiral."""
    cos = (1 - (np.arange(n) + 0.5) / n) ** (1 / (m + 1))
    turn = math.pi * (3 - math.sqrt(5)) * np.arange(n)
    tan = np.sqrt(np.maximum(1 - cos * cos, 0)) / cos
    return tan * np.cos(turn), tan * np.sin(turn)


def _land(lamps: Arr, a: float, b: float, h: float, cells: tuple[int, int, int], m: float) -> Arr:
    """Lumens per lumen of each lamp on every patch, in the order of ``_patches``."""
    na, nb, nh = cells
    sx, sy = _rays(m)
    start = np.cumsum([0, na * nb, na * nb, na * nh, na * nh, nb * nh, nb * nh])
    out = np.zeros(int(start[-1]))
    with np.errstate(divide="ignore", invalid="ignore"):
        for x, y, z in lamps:
            check()
            # metres of fall until the ray meets a wall along x, along y, and the floor
            tx = np.where(sx > 0, (a - x) / sx, np.where(sx < 0, -x / sx, np.inf))
            ty = np.where(sy > 0, (b - y) / sy, np.where(sy < 0, -y / sy, np.inf))
            fall = np.minimum(np.minimum(tx, ty), z)
            i = np.clip(((x + sx * fall) / a * na).astype(int), 0, na - 1)
            j = np.clip(((y + sy * fall) / b * nb).astype(int), 0, nb - 1)
            k = np.clip(((z - fall) / h * nh).astype(int), 0, nh - 1)
            wall_y = np.where(sy > 0, start[3], start[2]) + i * nh + k
            wall_x = np.where(sx > 0, start[5], start[4]) + j * nh + k
            at = np.where(fall >= z, i * nb + j, np.where(ty <= tx, wall_y, wall_x))
            out += np.bincount(at, minlength=len(out)) / len(sx)
    return out


def _lay(lamps: Arr, plane: float, a: float, b: float, nx: int, ny: int, m: float) -> Arr:
    """Lumens per lumen of each lamp that arrive on every cell of the plane: rays of equal light,
    evenly spread over a spiral, counted where they land."""
    sx, sy = _rays(m)
    out = np.zeros(nx * ny)
    for x, y, z in lamps:
        check()
        gx = np.floor((x + (z - plane) * sx) / a * nx)
        gy = np.floor((y + (z - plane) * sy) / b * ny)
        ok = (gx >= 0) & (gx < nx) & (gy >= 0) & (gy < ny)
        out += np.bincount((gy[ok] * nx + gx[ok]).astype(int), minlength=nx * ny) / len(sx)
    return out


def ies(name: str, lumen: float, watt: float, m: float, size_m: float) -> str:
    """Photometric file (IES LM-63-2002, type C) of a lamp with a cos^m distribution."""
    peak = lumen * (m + 1) / (2 * math.pi)
    # fine steps where the beam is: half a tenth of its half angle, then 2.5° to 90°
    fine = max(0.1, round(math.degrees(math.acos(0.5 ** (1 / m))) / 10, 1)) if m > 0 else 2.5
    ang = [round(fine * i, 2) for i in range(31) if fine * i < 90] if fine < 2.5 else [0.0]
    ang += [2.5 * i for i in range(1, 37) if 2.5 * i > ang[-1]]
    cd = [peak * max(0.0, math.cos(math.radians(x))) ** m if x < 90 else 0.0 for x in ang]

    def rows(v: list[float], digits: int) -> str:
        t = [f"{x:.{digits}f}" for x in v]
        return "\r\n".join(" ".join(t[i : i + 10]) for i in range(0, len(t), 10))

    head = [
        "IESNA:LM-63-2002", "[TEST] calculated model, not a measurement", "[TESTLAB] VECTOR",
        "[ISSUEDATE] none", "[MANUFAC] none", f"[LUMCAT] {name}", "TILT=NONE",
        f"1 {lumen:.1f} 1 {len(ang)} 1 1 2 {size_m:.3f} {size_m:.3f} 0", f"1 1 {watt:.2f}",
    ]  # fmt: skip
    return "\r\n".join([*head, rows(ang, 2), "0.0", rows(cd, 2)]) + "\r\n"
