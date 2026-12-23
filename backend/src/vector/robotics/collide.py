"""Clearances between robots (chains of capsules) and boxes, spheres and other robots.

A capsule is a segment with a radius. All functions take batches of configurations."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise

import numpy as np

from vector.robotics.arm import Arr, Robot, frames


@dataclass(frozen=True)
class Box:
    """Box with a centre, half sizes and a turn about the vertical."""

    centre: Arr
    half: Arr
    yaw: float = 0.0
    name: str = ""
    round: bool = False  # an upright cylinder that fills the box

    def corners(self) -> Arr:
        """The outline seen from above."""
        c, s = np.cos(self.yaw), np.sin(self.yaw)
        hx, hy = self.half[:2]
        at = np.array([[hx, hy], [-hx, hy], [-hx, -hy], [hx, -hy]])
        out: Arr = at @ np.array([[c, s], [-s, c]]) + self.centre[:2]
        return out


def depth(a: Box, b: Box) -> float:
    """How far two upright solids overlap: the smallest shift that parts them, 0 or less when
    they are apart (separating axes)."""
    best = float(min(a.centre[2] + a.half[2], b.centre[2] + b.half[2])
                 - max(a.centre[2] - a.half[2], b.centre[2] - b.half[2]))  # fmt: skip
    axes = []
    for k in (a, b):
        if not k.round:
            c, s = np.cos(k.yaw), np.sin(k.yaw)
            axes += [np.array([c, s]), np.array([-s, c])]
    for k, o in ((a, b), (b, a)):
        if k.round:  # towards the nearest corner or centre of the other
            to = np.array([o.centre[:2]]) if o.round else o.corners()
            d = to - k.centre[:2]
            near = d[np.argmin(np.linalg.norm(d, axis=1))]
            size = float(np.linalg.norm(near))
            axes.append(near / size if size > 1e-9 else np.array([1.0, 0.0]))
    for n in axes:
        ends = []
        for k in (a, b):
            mid = float(k.centre[:2] @ n)
            r = float(k.half[0]) if k.round else float(np.max(np.abs((k.corners() @ n) - mid)))
            ends.append((mid - r, mid + r))
        best = min(best, min(ends[0][1], ends[1][1]) - max(ends[0][0], ends[1][0]))
    return best


def capsules(rb: Robot, q: Arr, held: float = 0.0, drop: float = 0.0) -> tuple[Arr, Arr, Arr, Arr]:
    """Segment ends (..., m, 3) in world axes, radii (m) and the joint index of each (m);
    ``held`` adds a sphere of that radius, ``drop`` ahead of the tool, on the last joint."""
    moved, _, tip = frames(rb, q)
    a, b, r, own = [], [], [], []
    for i, j in enumerate(rb.joints):
        t = moved[..., i, :, :]
        pts = [t[..., :3, :3] @ p + t[..., :3, 3] for p in j.body]
        for p, s in pairwise(pts):
            a.append(p)
            b.append(s)
            r.append(j.radius)
            own.append(i)
        if j.telescopic:
            a.append(t[..., :3, 3] - q[..., i, None] * (t[..., :3, :3] @ j.axis))
            b.append(t[..., :3, 3])
            r.append(j.radius)
            own.append(i)
    if held > 0:
        ball = tip[..., :3, 3] + drop * tip[..., :3, 2]
        a.append(ball)
        b.append(ball)
        r.append(held)
        own.append(rb.n - 1)
    if not a:
        raise ValueError("this robot has no length between its joints")
    return np.stack(a, -2), np.stack(b, -2), np.array(r), np.array(own)


def segments(a: Arr, b: Arr, c: Arr, d: Arr) -> Arr:
    """Shortest distance between segments ab and cd (Ericson, Real-Time Collision Detection)."""
    u, v, w = b - a, d - c, a - c
    uu, vv, uv = np.sum(u * u, -1), np.sum(v * v, -1), np.sum(u * v, -1)
    uw, vw = np.sum(u * w, -1), np.sum(v * w, -1)
    den = uu * vv - uv * uv
    eps = 1e-14
    s = np.where(den > eps, np.clip((uv * vw - uw * vv) / np.maximum(den, eps), 0, 1), 0.0)
    t = np.where(vv > eps, (uv * s + vw) / np.maximum(vv, eps), 0.0)
    t = np.clip(t, 0, 1)
    s = np.where(uu > eps, np.clip((uv * t - uw) / np.maximum(uu, eps), 0, 1), 0.0)
    gap = w + s[..., None] * u - t[..., None] * v
    out: Arr = np.linalg.norm(gap, axis=-1)
    return out


def _outside(x: Arr, half: Arr) -> Arr:
    out: Arr = np.linalg.norm(np.maximum(np.abs(x) - half, 0), axis=-1)
    return out


def segment_box(a: Arr, b: Arr, box: Box, enough: Arr | None = None) -> Arr:
    """Distance from segments to a solid box. Along a segment the distance to a convex body is a
    convex function, so a golden-section search finds its minimum (within 0.03 mm per metre).

    ``enough`` (same shape as the result): segments whose midpoint shows that they are farther
    than this are not refined; their value is then an upper bound above ``enough``."""
    c, s = np.cos(box.yaw), np.sin(box.yaw)
    turn = np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]])
    p, q = (a - box.centre) @ turn.T, (b - box.centre) @ turn.T
    half = box.half
    mid = _outside((p + q) / 2, half)
    best: Arr = np.minimum(mid, np.minimum(_outside(p, half), _outside(q, half)))
    if enough is None:
        need = best > 0
    else:
        need = (best > 0) & (mid - np.linalg.norm(q - p, axis=-1) / 2 < enough)
    if not np.any(need):
        return best
    p, d = p[need], (q - p)[need]
    g = (np.sqrt(5) - 1) / 2
    lo, hi = np.zeros(len(p)), np.ones(len(p))
    m1, m2 = 1 - g + lo, g + lo
    f1, f2 = _outside(p + m1[:, None] * d, half), _outside(p + m2[:, None] * d, half)
    for _ in range(21):
        left = f1 <= f2
        hi, lo = np.where(left, m2, hi), np.where(left, lo, m1)
        new = np.where(left, hi - g * (hi - lo), lo + g * (hi - lo))
        f = _outside(p + new[:, None] * d, half)
        m1, m2 = np.where(left, new, m2), np.where(left, m1, new)
        f1, f2 = np.where(left, f, f2), np.where(left, f1, f)
    best[need] = np.minimum(best[need], np.minimum(f1, f2))
    return best


def self_pairs(rb: Robot, rng_seed: int = 0) -> list[tuple[int, int]]:
    """Capsule pairs to check inside one arm: not on the same or neighbouring joints, and not
    touching at home or in most configurations (such pairs overlap by design)."""
    rng = np.random.default_rng(rng_seed)
    q = np.vstack([rb.q_home, rng.uniform(rb.lower, rb.upper, (300, rb.n))])
    a, b, r, own = capsules(rb, q)
    out = []
    for i in range(len(r)):
        for k in range(i + 1, len(r)):
            if own[k] - own[i] < 2:
                continue
            gap = segments(a[:, i], b[:, i], a[:, k], b[:, k]) - r[i] - r[k]
            if gap[0] > 0.012 and np.mean(gap < 0) < 0.6:
                out.append((i, k))
    return out


CHUNK = 2000  # postures measured at once


def _chunks(q: Arr) -> range:
    return range(0, len(q), CHUNK)


class Scene:
    """One robot in its fixed surroundings: clearance of many configurations at once. The arm may
    come close to itself, never touch itself; the margin is kept to everything else."""

    def __init__(
        self,
        rb: Robot,
        boxes: list[Box],
        floor: float | None = 0.0,
        held: float = 0.0,
        held_drop: float = 0.0,
    ) -> None:
        self.rb, self.boxes, self.floor = rb, boxes, floor
        self.held, self.drop = held, held_drop
        self.pairs = self_pairs(rb)
        _, _, _, own = capsules(rb, rb.q_home[None], held)
        if held > 0:  # a carried part against the arm, except the wrist that holds it
            self.pairs += [(int(i), len(own) - 1) for i in np.flatnonzero(own <= rb.n - 4)]
        # the first link is bolted down: it may touch the floor and what the robot stands on
        self.free = own > 0
        foot = float(rb.base[2, 3]) + 1e-3
        self.mounts = [float(b.centre[2] + b.half[2]) <= foot for b in boxes]

    def outside(self, q: Arr) -> Arr:
        """Smallest distance to the boxes and the floor for each configuration."""
        q = np.atleast_2d(q)
        if len(q) > CHUNK:
            return np.concatenate([self.outside(q[k : k + CHUNK]) for k in _chunks(q)])
        a, b, r, _ = capsules(self.rb, q, self.held, self.drop)
        return self._outside(a, b, r)

    def _outside(self, a: Arr, b: Arr, r: Arr) -> Arr:
        best = np.full(len(a), np.inf)
        free = self.free
        af, bf, rf = a[:, free], b[:, free], r[free]
        if self.floor is not None and len(rf):
            best = (np.minimum(af[..., 2], bf[..., 2]) - rf - self.floor).min(-1)
        for box, mount in zip(self.boxes, self.mounts, strict=True):
            p, q, s = (af, bf, rf) if mount else (a, b, r)
            if len(s):
                best = np.minimum(best, np.min(segment_box(p, q, box, best[:, None] + s) - s, -1))
        return best

    def clearance(self, q: Arr, margin: float = 0.0) -> Arr:
        """As ``outside``, and below ``margin`` where the arm touches itself."""
        q = np.atleast_2d(q)
        if len(q) > CHUNK:
            return np.concatenate([self.clearance(q[k : k + CHUNK], margin) for k in _chunks(q)])
        a, b, r, _ = capsules(self.rb, q, self.held, self.drop)
        best = self._outside(a, b, r)
        for i, k in self.pairs:
            gap = segments(a[:, i], b[:, i], a[:, k], b[:, k]) - r[i] - r[k]
            best = np.where(gap < 0, np.minimum(best, margin + gap), best)
        return best


def between(r1: Robot, q1: Arr, h1: Arr, r2: Robot, q2: Arr, h2: Arr) -> Arr:
    """Clearance between two robots over matching rows; h: per row the radius of the ball around
    the held part (0: none) and how far its centre lies ahead of the tool."""
    a1, b1, ra, _ = capsules(r1, q1)
    a2, b2, rb, _ = capsules(r2, q2)
    f1, f2 = frames(r1, q1)[2], frames(r2, q2)[2]
    t1 = f1[:, :3, 3] + h1[:, 1:] * f1[:, :3, 2]
    t2 = f2[:, :3, 3] + h2[:, 1:] * f2[:, :3, 2]
    a1, b1 = np.concatenate([a1, t1[:, None]], 1), np.concatenate([b1, t1[:, None]], 1)
    a2, b2 = np.concatenate([a2, t2[:, None]], 1), np.concatenate([b2, t2[:, None]], 1)
    s1 = np.concatenate([np.broadcast_to(ra, (len(q1), len(ra))), h1[:, :1]], 1)
    s2 = np.concatenate([np.broadcast_to(rb, (len(q2), len(rb))), h2[:, :1]], 1)
    gap = segments(a1[:, :, None], b1[:, :, None], a2[:, None], b2[:, None])
    out: Arr = np.min((gap - s1[:, :, None] - s2[:, None]).reshape(len(q1), -1), -1)
    return out
