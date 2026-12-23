"""Where sensors see: fields of view in 3D, obstacles, coverage of a surface or volume and a
greedy choice of the best places."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

type Arr = NDArray[np.float64]


@dataclass(frozen=True)
class Eye:
    """A sensor: place, yaw (0 = +x, counter-clockwise), pitch (up positive), full angles."""

    name: str
    at: tuple[float, float, float]
    yaw_deg: float
    pitch_deg: float
    h_fov_deg: float
    v_fov_deg: float
    far_m: float
    near_m: float = 0.0
    #: "pyramid" (camera), "cone" (ultrasonic, radar; h_fov is the cone angle) or "scan"
    #: (spinning or sweeping: azimuth and elevation limits)
    shape: str = "pyramid"
    cost: float = 1.0


@dataclass(frozen=True)
class Block:
    """An obstacle: a box turned about the vertical."""

    centre: tuple[float, float, float]
    size: tuple[float, float, float]
    yaw_deg: float = 0.0


def axes(e: Eye) -> Arr:
    """Columns: ahead, left, up."""
    a, b = math.radians(e.yaw_deg), math.radians(e.pitch_deg)
    f = np.array([math.cos(a) * math.cos(b), math.sin(a) * math.cos(b), math.sin(b)])
    left = np.array([-math.sin(a), math.cos(a), 0])
    return np.stack([f, left, np.cross(f, left)], 1)


def in_view(e: Eye, pts: Arr) -> NDArray[np.bool_]:
    d = (pts - np.array(e.at)) @ axes(e)
    r = np.linalg.norm(d, axis=1)
    ok = (r >= e.near_m) & (r <= e.far_m) & (r > 1e-9)
    h, v = math.radians(e.h_fov_deg) / 2, math.radians(e.v_fov_deg) / 2
    eps = 1e-9
    if e.shape == "cone":
        ok &= d[:, 0] >= r * math.cos(h) - eps
        return np.asarray(ok, bool)
    if e.shape == "scan":
        flat = np.hypot(d[:, 0], d[:, 1])
        ok &= np.abs(np.arctan2(d[:, 2], flat)) <= v + eps
        ok &= np.abs(np.arctan2(d[:, 1], d[:, 0])) <= h + eps
        return np.asarray(ok, bool)
    ok &= d[:, 0] > 0
    ok &= np.abs(d[:, 1]) <= d[:, 0] * math.tan(h) + eps
    ok &= np.abs(d[:, 2]) <= d[:, 0] * math.tan(v) + eps
    return np.asarray(ok, bool)


def blocked(at: Arr, pts: Arr, blocks: list[Block], skin: float = 1e-6) -> NDArray[np.bool_]:
    """Whether a box lies between the sensor and each point (slab test)."""
    out = np.zeros(len(pts), bool)
    for b in blocks:
        a = math.radians(b.yaw_deg)
        c, s = math.cos(a), math.sin(a)
        r = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.0]])
        o = (at - np.array(b.centre)) @ r
        d = (pts - at) @ r
        half = np.array(b.size) / 2
        with np.errstate(divide="ignore", invalid="ignore"):
            t1, t2 = (-half - o) / d, (half - o) / d
        flat = np.abs(d) < 1e-12
        inside = np.abs(o) <= half
        t1 = np.where(flat, np.where(inside, -np.inf, np.inf), t1)
        t2 = np.where(flat, np.where(inside, np.inf, -np.inf), t2)
        enter = np.minimum(t1, t2).max(1)
        leave = np.maximum(t1, t2).min(1)
        length = np.linalg.norm(d, axis=1)
        gap = skin / np.maximum(length, 1e-12)
        out |= (leave > enter + gap) & (enter < 1 - gap) & (leave > gap)
    return out


def sees(
    e: Eye, pts: Arr, blocks: list[Block], normals: Arr | None = None, steepest_deg: float = 80.0
) -> NDArray[np.bool_]:
    ok = in_view(e, pts)
    if normals is not None:
        d = np.array(e.at) - pts
        cos = np.sum(d * normals, 1) / np.maximum(np.linalg.norm(d, axis=1), 1e-12)
        ok &= cos >= math.cos(math.radians(steepest_deg))
    i = np.flatnonzero(ok)
    ok[i] = ~blocked(np.array(e.at), pts[i], blocks)
    return ok


def grid(
    lo: tuple[float, float], hi: tuple[float, float], z: float, step: float, blocks: list[Block]
) -> tuple[Arr, tuple[int, int], NDArray[np.bool_]]:
    """Cell centres of a horizontal area and which of them are not inside an obstacle."""
    nx = max(1, round((hi[0] - lo[0]) / step))
    ny = max(1, round((hi[1] - lo[1]) / step))
    x = lo[0] + (np.arange(nx) + 0.5) * (hi[0] - lo[0]) / nx
    y = lo[1] + (np.arange(ny) + 0.5) * (hi[1] - lo[1]) / ny
    gx, gy = np.meshgrid(x, y)
    pts = np.stack([gx.ravel(), gy.ravel(), np.full(nx * ny, z)], 1)
    free = np.ones(len(pts), bool)
    for b in blocks:
        a = math.radians(b.yaw_deg)
        d = pts - np.array(b.centre)
        u = d[:, 0] * math.cos(a) + d[:, 1] * math.sin(a)
        v = -d[:, 0] * math.sin(a) + d[:, 1] * math.cos(a)
        half = np.array(b.size) / 2
        # points on the floor under a box that stands on it are covered by the box
        free &= ~(
            (np.abs(u) < half[0]) & (np.abs(v) < half[1]) & (np.abs(d[:, 2]) <= half[2] + 1e-6)
        )
    return pts, (ny, nx), free


def choose(
    seen: NDArray[np.bool_], cost: Arr, count: int, times: int = 1, goal: float = 1.0
) -> list[int]:
    """Greedy cover: again and again the sensor with the most new points per cost. For equal costs
    and single coverage it reaches at least 63 % of the best possible (Nemhauser 1978)."""
    left = np.full(seen.shape[1], times)
    picked: list[int] = []
    while len(picked) < count and np.mean(left <= 0) < goal:
        gain = (seen & (left > 0)).sum(1) / cost
        gain[picked] = -1
        k = int(np.argmax(gain))
        if gain[k] <= 0:
            break
        picked.append(k)
        left = left - seen[k]
    return picked


def best_cover(seen: NDArray[np.bool_], count: int) -> list[int]:
    """The best ``count`` sensors by trying all combinations (small cases, for checking)."""
    from itertools import combinations

    return list(
        max(combinations(range(len(seen)), count), key=lambda c: int(seen[list(c)].any(0).sum()))
    )
