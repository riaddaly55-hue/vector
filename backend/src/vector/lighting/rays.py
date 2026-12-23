"""Monte Carlo light: a scattering slab (diffuser), an edge-lit plate and a bent light pipe."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from numpy.typing import NDArray

from vector.kernel.budget import check

type Arr = NDArray[np.float64]


def fresnel(cos_in: Arr, n1: float, n2: float) -> Arr:
    """Reflected share of unpolarised light going from index n1 to n2; 1 past the critical angle."""
    c1 = np.clip(np.abs(cos_in), 1e-9, 1.0)
    s2 = (n1 / n2) ** 2 * (1 - c1 * c1)
    c2 = np.sqrt(np.clip(1 - s2, 0, 1))
    rs = ((n1 * c1 - n2 * c2) / (n1 * c1 + n2 * c2)) ** 2
    rp = ((n1 * c2 - n2 * c1) / (n1 * c2 + n2 * c1)) ** 2
    out: Arr = np.where(s2 >= 1, 1.0, 0.5 * (rs + rp))
    return out


def lambert(rng: np.random.Generator, n: int) -> tuple[Arr, Arr]:
    """Cosine of the angle to the normal, and azimuth."""
    return np.sqrt(rng.random(n)), 2 * math.pi * rng.random(n)


def slab(
    tau: float, g: float, albedo: float, index: float, diffuse: bool, rays: int, seed: int
) -> dict[str, Any]:
    """Light through a slab of optical depth ``tau`` (scattering and absorption together) with
    Henyey-Greenstein scattering: share passed, returned and kept, and the angles it leaves at.
    ``diffuse``: the light comes from all sides (Lambertian), else straight on."""
    rng = np.random.default_rng(seed)
    mu = np.sqrt(rng.random(rays)) if diffuse else np.ones(rays)
    first = fresnel(mu, 1.0, index)
    back = float(first.mean())  # reflected at the first surface
    w = 1 - first
    mu = np.sqrt(1 - (1 - mu * mu) / index**2)
    # direction (ux along the slab, mu through it); the azimuth matters only for scattering
    phi = 2 * math.pi * rng.random(rays)
    s = np.sqrt(1 - mu * mu)
    ux, uy = s * np.cos(phi), s * np.sin(phi)
    z = np.zeros(rays)
    passed, straight, kept, spread = 0.0, 0.0, 0.0, 0.0
    narrow = math.cos(math.radians(2.5))  # haze: more than 2.5° off the straight way (ASTM D1003)
    hit = np.zeros(rays, bool)
    bins = np.linspace(0, 1, 46)  # cosine of the angle outside
    leave = np.zeros(45)
    for _ in range(20_000):
        check()
        step = -np.log(1 - rng.random(len(z)))  # in units of the free path
        z = z + mu * step
        # light that is always reflected inside bounces without loss: unfolded in one step
        held = fresnel(mu, index, 1.0) >= 1
        turn = np.mod(z, 2 * tau)
        other = held & (turn > tau)
        z = np.where(held, np.where(other, 2 * tau - turn, turn), z)
        mu = np.where(other, -mu, mu)
        while True:  # surfaces reached before the next scattering
            check()
            up, down = z > tau, z < 0
            out = up | down
            if not out.any():
                break
            r = fresnel(mu[out], index, 1.0)
            go = w[out] * (1 - r)
            outside = np.sqrt(np.clip(1 - index**2 * (1 - mu[out] ** 2), 0, 1))
            top = up[out]
            passed += float(go[top].sum()) / rays
            straight += float(go[top & ~hit[out]].sum()) / rays
            spread += float(go[top & (outside < narrow)].sum()) / rays
            back += float(go[~top].sum()) / rays
            leave += np.histogram(outside[top], bins, weights=go[top])[0] / rays
            w[out] *= r
            z[out] = np.where(top, 2 * tau - z[out], -z[out])
            mu[out] = -mu[out]
            live = w > 1e-7
            if not live.all():
                z, mu, ux, uy, w, hit = (a[live] for a in (z, mu, ux, uy, w, hit))
        kept += float(w.sum()) * (1 - albedo) / rays
        w = w * albedo
        # Russian roulette keeps the sum right while weak rays end
        weak = w < 1e-3
        if weak.any():
            keep = ~weak | (rng.random(len(w)) < 0.1)
            w = np.where(weak, w * 10, w)
            z, mu, ux, uy, w, hit = (a[keep] for a in (z, mu, ux, uy, w, hit))
        if not len(w):
            break
        q = rng.random(len(w))
        if abs(g) < 1e-6:
            c = 2 * q - 1
        else:
            c = (1 + g * g - ((1 - g * g) / (1 - g + 2 * g * q)) ** 2) / (2 * g)
        c = np.clip(c, -1, 1)
        sn, p = np.sqrt(1 - c * c), 2 * math.pi * rng.random(len(w))
        a, b = sn * np.cos(p), sn * np.sin(p)
        side = np.sqrt(np.clip(1 - mu * mu, 1e-12, 1))
        flat = side < 1e-5
        nx = np.where(flat, a, a * ux * mu / side - b * uy / side + ux * c)
        ny = np.where(flat, b, a * uy * mu / side + b * ux / side + uy * c)
        nz = np.where(flat, c * np.sign(mu), -a * side + mu * c)
        size = np.sqrt(nx * nx + ny * ny + nz * nz)
        ux, uy, mu = nx / size, ny / size, nz / size
        hit[:] = True
    mid = (bins[1:] + bins[:-1]) / 2
    per_sr = leave / (2 * math.pi * np.diff(bins))
    return {
        "passed": passed, "back": back, "kept": kept, "straight": straight,
        "haze": spread / max(passed, 1e-12),
        "cos": mid, "per_sr": per_sr,
    }  # fmt: skip


def led_grid(
    pitch: float, height: float, lumen: float, half_deg: float, scatter: dict[str, Any],
    diffuse: dict[str, Any], back_r: float, n: int = 41,
) -> dict[str, Any]:  # fmt: skip
    """Brightness of a diffuser over an endless square grid of LEDs, seen straight on.
    Light entering at an angle and leaving straight on equals the reverse (reciprocity), so the
    straight-on scattering of ``slab`` gives the hot spots; light sent back and reflected by the
    white floor adds an even part."""
    m = -math.log(2) / math.log(math.cos(math.radians(half_deg)))
    x = (np.arange(n) / (n - 1) - 0.5) * pitch
    reach = min(40, max(3, math.ceil(5 * height / pitch)))
    k = np.arange(-reach, reach + 1) * pitch
    dx2 = (x[:, None] - k[None]) ** 2
    e, lum = np.zeros((n, n)), np.zeros((n, n))
    f = scatter["per_sr"] / np.maximum(scatter["cos"], 1e-3)  # light per steradian to brightness
    for i in range(n):
        check()
        d2 = dx2[i][None, :, None] + dx2[:, None, :] + height * height
        c = height / np.sqrt(d2)
        part = lumen * (m + 1) / (2 * math.pi) * c ** (m + 1) / d2
        e[i] = part.sum((1, 2))
        lum[i] = (part * np.interp(c, scatter["cos"], f)).sum((1, 2))
    whole = lumen / pitch**2
    # LEDs further away than ``reach`` give an even rest
    rest = max(0.0, whole - float(e[:-1, :-1].mean()))
    e += rest
    lum += rest * diffuse["passed"] / math.pi
    again = back_r * diffuse["back"] / (1 - back_r * diffuse["back"])
    even = whole * again * diffuse["passed"] / math.pi
    share = diffuse["passed"] / (1 - back_r * diffuse["back"])
    total = (lum + even) * 1e6  # per mm² to per m²
    return {
        "map": total, "bare": e * 1e6, "x_mm": x, "efficiency": share,
        "uniformity": float(total.min() / total.max()),
        "uniformity_bare": float(e.min() / e.max()),
        "luminance": float(total[:-1, :-1].mean()),
    }  # fmt: skip


# ---- edge-lit plate


def plate(
    length: float, width: float, thick: float, index: float, per_m: float, dots: Arr,
    led_h: float, both: bool, back_r: float, edge_r: float, dot_r: float, rays: int, seed: int,
) -> dict[str, Any]:  # fmt: skip
    """Rays from LEDs at the edge x = 0 (and x = length) in a clear plate; white dots at the bottom
    cover the share ``dots`` (along x) and scatter the light so that it leaves at the top."""
    rng = np.random.default_rng(seed)
    n = rays
    c, phi = lambert(rng, n)
    r0 = fresnel(c, 1.0, index)
    into = min(1.0, thick / led_h)
    s = np.sqrt(1 - c * c) / index
    far = rng.random(n) < 0.5 if both else np.zeros(n, bool)
    d = np.stack([np.sqrt(1 - s * s) * np.where(far, -1, 1), s * np.cos(phi), s * np.sin(phi)])
    z0 = min(led_h, thick)
    p = np.stack([np.where(far, length, 0.0), width * rng.random(n),
                  (thick - z0) / 2 + z0 * rng.random(n)])  # fmt: skip
    w = into * (1 - r0)
    lost = {"entrance": 1 - float(w.mean()), "material": 0.0, "dots": 0.0, "edges": 0.0,
            "back": 0.0}  # fmt: skip
    nx = len(dots)
    ny = 24
    out = np.zeros((ny, nx))
    top_cos = np.zeros(18)
    size = np.array([length, width, thick])[:, None]
    absorb = per_m / 1000
    for _ in range(40_000):
        check()
        with np.errstate(divide="ignore", invalid="ignore"):
            t = np.where(d > 0, (size - p) / d, np.where(d < 0, -p / d, np.inf))
        t = np.maximum(t, 0.0)
        face = t.argmin(0)
        i = np.arange(p.shape[1])
        go = t[face, i]
        p = np.clip(p + d * go, 0, size)
        keep = np.exp(-absorb * go)
        lost["material"] += float((w * (1 - keep)).sum()) / n
        w = w * keep
        cos = np.abs(d[face, i])
        r = fresnel(cos, index, 1.0)
        side = face < 2
        # side faces: a white or mirror tape returns part of what gets out
        leak = side & (r < 1)
        gone = np.where(leak, (1 - r) * (1 - edge_r), 0.0)
        lost["edges"] += float((w * gone).sum()) / n
        w = w * (1 - gone)
        turn = np.ones(p.shape[1], bool)  # reflect like a mirror
        top = (face == 2) & (d[2] > 0)
        leave = top & (rng.random(len(w)) >= r)
        if leave.any():
            bx = np.minimum((p[0, leave] / length * nx).astype(int), nx - 1)
            by = np.minimum((p[1, leave] / width * ny).astype(int), ny - 1)
            np.add.at(out, (by, bx), w[leave] / n)
            co = np.sqrt(np.clip(1 - index**2 * (1 - cos[leave] ** 2), 0, 1))
            top_cos += np.histogram(co, np.linspace(0, 1, 19), weights=w[leave] / n)[0]
        low = (face == 2) & ~top
        where = np.minimum((p[0] / length * nx).astype(int), nx - 1)
        dot = low & (rng.random(len(w)) < dots[where])
        under = low & ~dot & (rng.random(len(w)) >= r)
        for hit, share, name in ((dot, dot_r, "dots"), (under, back_r, "back")):
            if not hit.any():
                continue
            lost[name] += float(w[hit].sum()) * (1 - share) / n
            w[hit] *= share
            cn, a = lambert(rng, int(hit.sum()))
            sn = np.sqrt(1 - cn * cn) / (1.0 if name == "dots" else index)
            d[:, hit] = np.stack([sn * np.cos(a), sn * np.sin(a), np.sqrt(1 - sn * sn)])
            turn[hit] = False
        flip = np.where(turn)[0]
        d[face[flip], flip] *= -1
        live = ~leave
        weak = live & (w < 1e-3)
        w = np.where(weak, w * 10, w)
        live &= ~weak | (rng.random(len(w)) < 0.1)
        p, d, w = p[:, live], d[:, live], w[live]
        if not len(w):
            break
    along = out.sum(0) * nx
    return {
        "map": out * nx * ny, "along": along, "lost": lost, "out": float(out.sum()),
        "cos_out": top_cos, "left": float(w.sum()) / n,
    }  # fmt: skip


def even_dots(rounds: int, bins: int, **k: Any) -> tuple[Arr, list[float]]:
    """Dot density along the plate that makes the light even: more dots where it is dark."""
    x = (np.arange(bins) + 0.5) / bins
    dots = np.full(bins, 0.05) if k["both"] else 0.02 + 0.15 * x
    seen = []
    rays = max(4000, k["rays"] // 4)
    for r in range(rounds):
        got = plate(**{**k, "dots": dots, "rays": rays, "seed": k["seed"] + 1 + r})["along"]
        # noise of the count is evened out along the plate
        smooth = np.convolve(np.pad(got, 1, "edge"), [0.25, 0.5, 0.25], "valid")
        seen.append(float(smooth.min() / smooth.max()))
        dots = np.clip(dots * (smooth.mean() / np.maximum(smooth, 1e-9)) ** 0.7, 0.002, 0.85)
    return dots, seen


# ---- bent light pipe


def pipe(
    width: float, before: float, radius: float, angle_deg: float, after: float, index: float,
    per_m: float, half_deg: float, rays: int, seed: int, show: int = 14,
) -> dict[str, Any]:  # fmt: skip
    """A flat light pipe with a bend, rays in three dimensions. ``radius`` is the inside radius.
    Light enters at the start from air within ``half_deg`` (Lambertian inside that cone). The faces
    above and below are flat and as far apart as the pipe is wide; they keep the slope of a ray, so
    its way in the plane of the bend is followed and the rest is multiplied in."""
    rng = np.random.default_rng(seed)
    top = math.sin(math.radians(half_deg))
    tilt, turn = top * np.sqrt(rng.random(rays)), 2 * math.pi * rng.random(rays)
    s, sz = tilt * np.cos(turn), tilt * np.sin(turn)
    x, y = np.zeros(rays), width * rng.random(rays)
    # a drawn fan of evenly spread rays goes first
    s[:show], sz[:show] = top * np.linspace(-0.95, 0.95, show), 0.0
    y[:show] = width * (0.5 + 0.35 * np.linspace(-1, 1, show))
    w = 1 - fresnel(np.sqrt(np.maximum(1 - s * s - sz * sz, 0)), 1.0, index)
    entrance = 1 - float(w.mean())
    up = np.abs(sz) / index  # slope to the plane of the bend, the same all the way
    flat = np.sqrt(1 - up * up)
    dy = s / index / flat
    dx = np.sqrt(1 - dy * dy)
    over = fresnel(up, index, 1.0)  # kept at each meeting with the face above or below
    bend = math.radians(angle_deg)
    ro = radius + width
    paths = [[[float(x[i]), float(y[i])]] for i in range(show)]
    ids = np.arange(rays)
    where = np.zeros(rays, int)  # 0 before, 1 bend, 2 after
    lost_side = lost_mat = through = 0.0
    # the bend turns towards +y: its centre is above the pipe; y = 0 is the outer wall
    cx, cy = before, ro
    ca, sa = math.cos(bend), math.sin(bend)
    for _ in range(4000):
        check()
        t = np.full(len(x), np.inf)
        wall = np.zeros(len(x), int)  # 1 side wall, 2 next section, 3 end
        nx_, ny_ = np.zeros(len(x)), np.zeros(len(x))
        for sec in (0, 2):
            q = where == sec
            if not q.any():
                continue
            if sec == 0:
                u, v, du, dv, end = x[q], y[q], dx[q], dy[q], before
            else:  # coordinates along the outgoing part
                rx, ry = x[q] - cx, y[q] - cy
                u, v = rx * ca + ry * sa, ro + (-rx * sa + ry * ca)
                du, dv = dx[q] * ca + dy[q] * sa, -dx[q] * sa + dy[q] * ca
                end = after
            with np.errstate(divide="ignore", invalid="ignore"):
                ts = np.where(dv > 0, (width - v) / dv, np.where(dv < 0, -v / dv, np.inf))
                te = np.where(du > 0, (end - u) / du, np.inf)
            tq = np.maximum(np.minimum(ts, te), 0)
            t[q] = tq
            wall[q] = np.where(te <= ts, 2 if sec == 0 else 3, 1)
            sg = np.where(dv > 0, 1.0, -1.0)
            nx_[q], ny_[q] = (0 * sg, sg) if sec == 0 else (-sa * sg, ca * sg)
        q = where == 1
        if q.any():
            rx, ry = x[q] - cx, y[q] - cy
            b = rx * dx[q] + ry * dy[q]
            r2 = rx * rx + ry * ry
            to = -b + np.sqrt(np.maximum(b * b - r2 + ro * ro, 0))
            disc = b * b - r2 + radius * radius
            ti = np.where((disc > 0) & (b < 0), -b - np.sqrt(np.maximum(disc, 0)), np.inf)
            ti = np.where(ti < 1e-9, np.inf, ti)
            # end plane of the bend: through the centre along (sa, -ca)
            den = dx[q] * ca + dy[q] * sa
            with np.errstate(divide="ignore", invalid="ignore"):
                te = np.where(den > 1e-12, -(rx * ca + ry * sa) / den, np.inf)
            te = np.where(te < -1e-9, np.inf, np.maximum(te, 0))
            ex, ey = rx + dx[q] * te, ry + dy[q] * te
            ahead = ex * sa - ey * ca > 0  # the half plane where the pipe is
            te = np.where(ahead, te, np.inf)
            tq = np.minimum(np.minimum(to, ti), te)
            t[q] = tq
            wall[q] = np.where(tq == te, 2, 1)
            hx, hy = rx + dx[q] * tq, ry + dy[q] * tq
            rr = np.hypot(hx, hy)
            sg = np.where(ti < to, -1.0, 1.0)
            nx_[q], ny_[q] = sg * hx / rr, sg * hy / rr
        good = np.isfinite(t)
        if not good.all():  # turned back towards the start
            lost_side += float(w[~good].sum()) / rays
        x, y = x + dx * np.where(good, t, 0), y + dy * np.where(good, t, 0)
        way = np.where(good, t, 0) / flat
        keep = np.exp(-per_m / 1000 * way)
        lost_mat += float((w * (1 - keep))[good].sum()) / rays
        w = w * keep
        kept = over ** (way * up / width)
        lost_side += float((w * (1 - kept)).sum()) / rays
        w = w * kept
        for j in np.where(ids < show)[0]:
            if good[j]:
                paths[ids[j]].append([float(x[j]), float(y[j])])
        side = good & (wall == 1)
        cos = dx * nx_ + dy * ny_
        r = np.where(side, fresnel(cos * flat, index, 1.0), 1.0)
        lost_side += float((w * (1 - r)).sum()) / rays
        w = w * r
        dx, dy = np.where(side, dx - 2 * cos * nx_, dx), np.where(side, dy - 2 * cos * ny_, dy)
        end = good & (wall == 3)
        if end.any():
            al = dx[end] * ca + dy[end] * sa
            rf = fresnel(al * flat[end], index, 1.0)
            through += float((w[end] * (1 - rf)).sum()) / rays
            lost_side += float((w[end] * rf).sum()) / rays
        where = where + (good & (wall == 2))
        live = good & ~end & (w > 1e-5)
        lost_side += float(w[good & ~end & ~live].sum()) / rays
        x, y, dx, dy, w, ids, where, up, flat, over = (
            v[live] for v in (x, y, dx, dy, w, ids, where, up, flat, over)
        )
        if not len(x):
            break
    return {
        "through": through, "entrance": entrance, "walls": lost_side, "material": lost_mat,
        "paths": paths, "centre": [cx, cy], "outer_mm": ro,
        # a ray along the pipe stays inside while index · inner / outer ≥ 1 (seen from outside)
        "safe_radius_mm": width / (index - 1),
    }  # fmt: skip
