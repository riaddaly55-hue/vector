"""Trajectories and collision-aware motion planning."""

from __future__ import annotations

import math
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

import numpy as np
from scipy.interpolate import CubicSpline

from vector.robotics.arm import Arr, Robot, fk, ik, pose, rot, rotvec
from vector.robotics.budget import count
from vector.robotics.collide import Scene


@dataclass(frozen=True)
class Move:
    """A timed joint motion."""

    t: Arr
    q: Arr

    @property
    def duration(self) -> float:
        return float(self.t[-1])

    def at(self, times: Arr) -> Arr:
        return np.stack(
            [np.interp(times, self.t, self.q[:, i]) for i in range(self.q.shape[1])], -1
        )


def quintic(q0: Arr, q1: Arr, duration: float, steps: int = 101) -> dict[str, Arr]:
    """Fifth-order joint motion at rest at both ends."""
    t = np.linspace(0, duration, steps)
    s = t / duration
    d = (q1 - q0)[None]
    pos = q0 + d * (10 * s**3 - 15 * s**4 + 6 * s**5)[:, None]
    vel = d * ((30 * s**2 - 60 * s**3 + 30 * s**4) / duration)[:, None]
    acc = d * ((60 * s - 180 * s**2 + 120 * s**3) / duration**2)[:, None]
    return {"t": t, "q": pos, "qd": vel, "qdd": acc}


def quintic_time(q0: Arr, q1: Arr, vmax: Arr, amax: Arr) -> float:
    """Shortest quintic: peak speed 15/8 · d/T, peak acceleration 10/√3 · d/T²."""
    d = np.abs(q1 - q0)
    return max(
        1e-3, float(np.max(np.maximum(1.875 * d / vmax, np.sqrt(10 / math.sqrt(3) * d / amax))))
    )


def trapezoid(q0: Arr, q1: Arr, vmax: Arr, amax: Arr, steps: int = 101) -> dict[str, Arr]:
    """Synchronised trapezoidal speed: all joints share the profile of the slowest."""
    d = q1 - q0
    dist = np.maximum(np.abs(d), 1e-12)
    v, a = float(np.min(vmax / dist)), float(np.min(amax / dist))  # of the common 0..1 motion
    ramp = min(v / a, math.sqrt(1 / a))
    v = min(v, a * ramp)
    total = 1 / v + ramp
    t = np.linspace(0, total, steps)
    s = np.where(t < ramp, a * t * t / 2,
                 np.where(t > total - ramp, 1 - a * (total - t) ** 2 / 2,
                          v * (t - ramp / 2)))  # fmt: skip
    sd = np.where(t < ramp, a * t, np.where(t > total - ramp, a * (total - t), v))
    sdd = np.where(t < ramp, a, np.where(t > total - ramp, -a, 0.0))
    return {"t": t, "q": q0 + s[:, None] * d, "qd": sd[:, None] * d, "qdd": sdd[:, None] * d}


def straight(
    rb: Robot, q0: Arr, target: Arr, step_m: float = 0.01, step_rad: float = 0.05
) -> Arr | None:
    """Joint path that moves the tool on a straight line with a steady turn, or None when the arm
    leaves its limits or would have to jump to another posture."""
    start = fk(rb, q0)
    dp, w = target[:3, 3] - start[:3, 3], rotvec(target[:3, :3] @ start[:3, :3].T)
    ang = float(np.linalg.norm(w))
    n = max(2, math.ceil(max(float(np.linalg.norm(dp)) / step_m, ang / step_rad)) + 1)
    if n > 3000:
        raise ValueError(f"a straight line of {np.linalg.norm(dp):.3g} m is longer than 30 m")
    axis = w / ang if ang > 1e-9 else np.array([0, 0, 1.0])
    out, q = [np.asarray(q0, float)], np.asarray(q0, float)
    for s in np.linspace(0, 1, n)[1:]:
        want = pose(start[:3, 3] + s * dp, rot(axis, s * ang) @ start[:3, :3])
        r = ik(rb, want, q, tries=1, steps=25)
        if not r["solutions"]:
            return None
        nxt = r["solutions"][0]
        if np.max(np.abs(nxt - q)) > 0.35:
            return None
        q = nxt
        out.append(q)
    return np.array(out)


def _dense(path: Arr, step: float) -> Arr:
    """Points along a polyline no further apart than ``step`` in any joint."""
    parts = [path[:1]]
    for p, q in pairwise(path):
        k = max(1, count(math.ceil(float(np.max(np.abs(q - p))) / step), "this motion"))
        parts.append(p + np.arange(1, k + 1)[:, None] / k * (q - p))
    return np.vstack(parts)


STEP = 0.04


def clear(scene: Scene, path: Arr, margin: float) -> bool:
    return bool(np.all(scene.clearance(_dense(path, STEP), margin) >= margin))


def rrt_connect(
    scene: Scene, q0: Arr, q1: Arr, margin: float = 0.01, seed: int = 0, limit: int = 4000
) -> tuple[Arr | None, int]:
    """Two trees that grow towards each other (Kuffner & LaValle 2000), then random shortcuts.
    Returns the corner points and the number of samples."""
    rb = scene.rb
    if clear(scene, np.array([q0, q1]), margin):
        return np.array([q0, q1]), 0
    rng = np.random.default_rng(seed)
    lo, hi = rb.lower, rb.upper
    scale = np.where([j.kind == "prismatic" for j in rb.joints], 3.0, 1.0)  # 1 m ~ 3 rad
    reach = 0.5
    nodes = [[q0], [q1]]
    up: list[list[int]] = [[-1], [-1]]

    def extend(k: int, goal: Arr) -> tuple[int, bool]:
        """Grow tree k towards the goal until something is in the way."""
        tree = np.array(nodes[k])
        near = int(np.argmin(np.max(np.abs((tree - goal) * scale), -1)))
        here = tree[near]
        far = float(np.max(np.abs((goal - here) * scale)))
        if far < 1e-9:
            return near, True
        n = max(1, count(math.ceil(far / STEP), "this motion"))
        pts = here + np.arange(1, n + 1)[:, None] / n * (goal - here)
        bad = np.flatnonzero(scene.clearance(pts, margin) < margin)
        ok = int(bad[0]) if len(bad) else n
        jump = max(1, math.ceil(reach / STEP))
        last = near
        for i in [*range(jump, ok, jump), ok]:
            if i < 1:
                break
            nodes[k].append(pts[i - 1])
            up[k].append(last)
            last = len(nodes[k]) - 1
        return last, ok == n

    def trace(k: int, i: int) -> list[Arr]:
        out = []
        while i >= 0:
            out.append(nodes[k][i])
            i = up[k][i]
        return out

    for it in range(1, limit + 1):
        k = it % 2
        goal = nodes[1 - k][0] if rng.random() < 0.08 else rng.uniform(lo, hi)
        i, _ = extend(k, goal)
        j, met = extend(1 - k, nodes[k][i])
        if met:
            a, b = trace(k, i)[::-1], trace(1 - k, j)
            path = np.array(a + b)
            if k == 1:
                path = path[::-1]
            return _shorten(scene, path, margin, rng), it
        if len(nodes[0]) + len(nodes[1]) > 6000:
            break
    return None, it


def _shorten(scene: Scene, path: Arr, margin: float, rng: np.random.Generator) -> Arr:
    p = _dense(path, 0.25)
    for _ in range(120):
        if len(p) < 3:
            break
        i, j = np.sort(rng.integers(0, len(p), 2))
        if j - i < 2:
            continue
        if clear(scene, p[[i, j]], margin):
            p = np.vstack([p[: i + 1], p[j:]])
    # drop corners that are not needed
    i = 1
    while i < len(p) - 1:
        if clear(scene, p[[i - 1, i + 1]], margin):
            p = np.delete(p, i, 0)
        else:
            i += 1
    return p


def smooth(scene: Scene | None, corners: Arr, margin: float) -> Arr:
    """Round the corners as far as the clearance allows; returns closely spaced points."""
    if len(corners) < 3:
        return _dense(corners, STEP)
    for cut in (0.35, 0.2, 0.1, 0.05, 0.02):
        p = corners
        for _ in range(4):  # Chaikin corner cutting
            a, b = p[:-1], p[1:]
            q = np.empty((2 * len(a), p.shape[1]))
            q[0::2], q[1::2] = a + cut * (b - a), b - cut * (b - a)
            p = np.vstack([p[:1], q, p[-1:]])
        if scene is None or clear(scene, p, margin):
            return p
    return _dense(corners, STEP)


def retime(path: Arr, vmax: Arr, amax: Arr, grid: int = 200) -> Move:
    """Time-optimal speed along a fixed path under joint speed and acceleration limits:
    reachability analysis on the squared path speed x (Pham & Pham 2018, TOPP-RA).

    At every grid point |q'|²x ≤ v² and |q''x + q'u| ≤ a must hold for some path acceleration u."""
    step = np.max(np.abs(np.diff(path, axis=0)) / vmax, -1)
    keep = np.concatenate([[True], step > 1e-9])
    path = path[keep]
    if len(path) < 2:
        return Move(np.array([0.0, 1e-3]), np.vstack([path[0], path[0]]))
    s = np.concatenate([[0], np.cumsum(step[step > 1e-9])])
    s /= s[-1]
    if len(path) == 2:
        path = np.vstack([path[0], (path[0] + path[1]) / 2, path[1]])
        s = np.array([0, 0.5, 1.0])
    sp = CubicSpline(s, path, bc_type="natural")
    g = np.linspace(0, 1, grid + 1)
    h = 1.0 / grid
    d1, d2 = sp(g, 1), sp(g, 2)
    safe = 0.98
    a = amax * safe
    top = np.min(
        np.where(np.abs(d1) > 1e-9, (vmax * safe / np.maximum(np.abs(d1), 1e-9)) ** 2, np.inf), -1
    )

    def range_u(i: int, x: float) -> tuple[float, float]:
        lo, hi = -math.inf, math.inf
        for p, c, m in zip(d1[i], d2[i], a, strict=True):
            if abs(p) < 1e-7:
                if abs(c * x) > m:
                    return 1.0, -1.0
                continue
            u1, u2 = (-m - c * x) / p, (m - c * x) / p
            lo, hi = max(lo, min(u1, u2)), min(hi, max(u1, u2))
        return lo, hi

    share = np.linspace(0, 1, 34)

    def fits(i: int, x: Arr, nxt: float) -> Arr:
        """For which of these x some allowed u leads to an x in 0..nxt at the next point."""
        p, c = d1[i], d2[i] * x[:, None]
        flat = np.abs(p) < 1e-7
        q = np.where(flat, 1.0, p)
        u1, u2 = (-a - c) / q, (a - c) / q
        lo = np.where(flat, -np.inf, np.minimum(u1, u2)).max(-1)
        hi = np.where(flat, np.inf, np.maximum(u1, u2)).min(-1)
        ok = np.maximum(lo, -x / (2 * h)) <= np.minimum(hi, (nxt - x) / (2 * h)) + 1e-12
        out: Arr = ok & np.all(~flat | (np.abs(c) <= a), -1)
        return out

    can = np.zeros(grid + 1)  # largest x from which the end can still be reached
    for i in range(grid - 1, -1, -1):
        lo, hi = 0.0, float(min(top[i], 1e6))
        # the allowed x form an interval from 0: narrow its end 33-fold each time
        for _ in range(4):
            tried = lo + share * (hi - lo)
            good = np.flatnonzero(fits(i, tried, float(can[i + 1])))
            k0 = int(good[-1]) if len(good) else 0
            lo, hi = float(tried[k0]), float(tried[min(k0 + 1, 33)])
            if k0 == 33:
                break
        can[i] = lo
    x = np.zeros(grid + 1)
    for i in range(grid):
        _, hi = range_u(i, x[i])
        x[i + 1] = min(can[i + 1], max(0.0, x[i] + 2 * h * hi)) if math.isfinite(hi) else can[i + 1]
    v = np.sqrt(np.maximum(x, 0))
    dt = 2 * h / np.maximum(v[:-1] + v[1:], 1e-9)
    t = np.concatenate([[0], np.cumsum(dt)])
    # resample evenly in time, with constant path acceleration inside each cell
    n = max(2, count(math.ceil(t[-1] / 0.01), f"a motion of {t[-1]:.3g} s") + 1)
    ts = np.linspace(0, t[-1], n)
    k = np.clip(np.searchsorted(t, ts, "right") - 1, 0, grid - 1)
    tau = ts - t[k]
    u = (x[k + 1] - x[k]) / (2 * h)
    out = sp(np.clip(g[k] + v[k] * tau + u * tau * tau / 2, 0, 1))
    out[-1] = path[-1]
    # tight bends between grid points: slow the whole move until the sampled motion keeps limits
    vel = np.diff(out, axis=0) / np.diff(ts)[:, None]
    acc = np.diff(np.vstack([np.zeros(out.shape[1]), vel, np.zeros(out.shape[1])]), axis=0)
    acc /= ts[1]
    slow = max(1.0, float(np.max(np.abs(vel) / vmax)), float(np.max(np.abs(acc) / amax)) ** 0.5)
    return Move(ts * slow, out)


def plan(
    scene: Scene, q0: Arr, q1: Arr, margin: float = 0.01, seed: int = 0, tries: int = 5
) -> tuple[Move | None, dict[str, Any]]:
    """Collision-free timed motion from q0 to q1: the fastest of several random searches."""
    ends = scene.clearance(np.array([q0, q1]), margin)
    if ends.min() < margin:
        which = "start" if ends[0] < margin else "goal"
        return None, {"reason": f"the {which} is closer than {margin * 1000:g} mm to an obstacle"}
    rb = scene.rb
    best: Move | None = None
    info: dict[str, Any] = {"reason": "no collision-free path was found"}
    total = 0
    for k in range(tries):
        corners, samples = rrt_connect(scene, q0, q1, margin, seed + k)
        total += samples
        if corners is None:
            break
        mv = retime(smooth(scene, corners, margin), rb.vmax, rb.amax)
        if float(scene.clearance(mv.q, margin).min()) < margin * 0.5:  # the spline cuts a corner
            mv = retime(_dense(corners, STEP / 2), rb.vmax, rb.amax)
        if best is None or mv.duration < best.duration:
            best, info = mv, {"corners": len(corners)}
        if samples == 0:  # the direct way is free
            break
    if best is not None:
        info["min_clearance_m"] = float(scene.outside(best.q).min())
    return best, info | {"samples": total}
