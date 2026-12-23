"""Serial manipulators: DH and URDF models, forward and inverse kinematics, Jacobian, workspace.

Every joint i is stored as ``pre · motion(q) · post``; DH tables (standard and modified) and URDF
chains both reduce to that form. Units: metres, radians. Configurations may be batched: shape
(..., n)."""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from itertools import pairwise
from typing import Any

import numpy as np
from numpy.typing import NDArray

from vector.robotics.budget import check

type Arr = NDArray[np.float64]
EYE = np.eye(4)


def rot(axis: Arr, angle: Arr | float) -> Arr:
    """Rotation matrices (..., 3, 3) about one unit axis (Rodrigues)."""
    a = np.asarray(angle, float)
    x, y, z = axis
    k = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    s, c = np.sin(a)[..., None, None], np.cos(a)[..., None, None]
    out: Arr = np.eye(3) + s * k + (1 - c) * (k @ k)
    return out


def rpy(r: float, p: float, y: float) -> Arr:
    """Roll, pitch, yaw about fixed x, y, z (URDF convention)."""
    ex, ey, ez = np.eye(3)
    out: Arr = rot(ez, y) @ rot(ey, p) @ rot(ex, r)
    return out


def to_rpy(m: Arr) -> tuple[float, float, float]:
    p = math.asin(max(-1.0, min(1.0, -float(m[2, 0]))))
    if abs(m[2, 0]) > 1 - 1e-12:  # gimbal lock: put all of the turn into yaw
        return 0.0, p, math.atan2(-float(m[0, 1]), float(m[1, 1]))
    return math.atan2(m[2, 1], m[2, 2]), p, math.atan2(m[1, 0], m[0, 0])


def pose(xyz: Any = (0, 0, 0), r: Arr | None = None) -> Arr:
    t = np.eye(4)
    t[:3, 3] = xyz
    if r is not None:
        t[:3, :3] = r
    return t


def rotvec(m: Arr) -> Arr:
    """Rotation vectors (..., 3) of rotation matrices, exact up to and including a half turn."""
    v = np.stack(
        [m[..., 2, 1] - m[..., 1, 2], m[..., 0, 2] - m[..., 2, 0], m[..., 1, 0] - m[..., 0, 1]], -1
    )
    s = np.linalg.norm(v, axis=-1) / 2
    c = (np.trace(m, axis1=-2, axis2=-1) - 1) / 2
    ang = np.arctan2(s, c)
    k = np.where(s > 1e-7, ang / np.maximum(s, 1e-12), 1.0)[..., None] * v / 2
    half = (s <= 1e-7) & (c < 0)
    if np.any(half):  # axis from the symmetric part: R = 2aaᵀ − 1
        b = (m[half] + np.eye(3)) / 2
        i = np.argmax(np.diagonal(b, axis1=-2, axis2=-1), -1)
        col = b[np.arange(len(b)), :, i]
        k[half] = math.pi * col / np.linalg.norm(col, axis=-1, keepdims=True)
    out: Arr = k
    return out


@dataclass(frozen=True)
class Joint:
    name: str
    kind: str  # "revolute" | "prismatic"
    pre: Arr
    post: Arr
    axis: Arr
    lower: float
    upper: float
    velocity: float
    acceleration: float
    #: body carried by this joint: a polyline in the moving frame, wrapped with ``radius``
    body: Arr = field(default_factory=lambda: np.zeros((1, 3)))
    radius: float = 0.04
    #: a sliding joint that extends like a telescope from where it is mounted
    telescopic: bool = False


@dataclass(frozen=True)
class Robot:
    name: str
    joints: tuple[Joint, ...]
    base: Arr = field(default_factory=lambda: np.eye(4))
    tool: Arr = field(default_factory=lambda: np.eye(4))
    home: tuple[float, ...] = ()

    @property
    def n(self) -> int:
        return len(self.joints)

    @property
    def lower(self) -> Arr:
        return np.array([j.lower for j in self.joints])

    @property
    def upper(self) -> Arr:
        return np.array([j.upper for j in self.joints])

    @property
    def vmax(self) -> Arr:
        return np.array([j.velocity for j in self.joints])

    @property
    def amax(self) -> Arr:
        return np.array([j.acceleration for j in self.joints])

    @property
    def q_home(self) -> Arr:
        q = np.array(self.home) if self.home else np.zeros(self.n)
        out: Arr = np.clip(q, self.lower, self.upper)
        return out

    def at(self, base: Arr) -> Robot:
        return replace(self, base=base)


def frames(rb: Robot, q: Arr) -> tuple[Arr, Arr, Arr]:
    """Moving frames right after each joint's motion (..., n, 4, 4), joint frames before the
    motion (..., n, 4, 4), and the tool pose (..., 4, 4)."""
    check()
    q = np.asarray(q, float)
    t = np.broadcast_to(rb.base, (*q.shape[:-1], 4, 4))
    moved, before = [], []
    for i, j in enumerate(rb.joints):
        t = t @ j.pre
        before.append(t)
        m = np.broadcast_to(EYE, (*q.shape[:-1], 4, 4)).copy()
        if j.kind == "revolute":
            m[..., :3, :3] = rot(j.axis, q[..., i])
        else:
            m[..., :3, 3] = q[..., i, None] * j.axis
        t = t @ m
        moved.append(t)
        t = t @ j.post
    return np.stack(moved, -3), np.stack(before, -3), t @ rb.tool


def fk(rb: Robot, q: Arr) -> Arr:
    return frames(rb, q)[2]


def jacobian(rb: Robot, q: Arr) -> tuple[Arr, Arr]:
    """Geometric Jacobian (..., 6, n) in base axes, linear rows first, and the tool pose."""
    _, before, tip = frames(rb, q)
    cols = []
    for i, j in enumerate(rb.joints):
        z = before[..., i, :3, :3] @ j.axis
        if j.kind == "revolute":
            v = np.cross(z, tip[..., :3, 3] - before[..., i, :3, 3])
            cols.append(np.concatenate([v, z], -1))
        else:
            cols.append(np.concatenate([z, np.zeros_like(z)], -1))
    return np.stack(cols, -1), tip


def manipulability(jac: Arr) -> float:
    """Yoshikawa's measure √det(J Jᵀ), over the directions that the arm can move in."""
    s = np.linalg.svd(jac, compute_uv=False)
    k = min(jac.shape)
    return float(np.prod(s[:k]))


# ---- inverse kinematics


def _wrap(rb: Robot, q: Arr) -> Arr:
    """Bring revolute joints into their range by whole turns where that is possible."""
    out = q.copy()
    for i, j in enumerate(rb.joints):
        if j.kind != "revolute":
            continue
        mid = (j.lower + j.upper) / 2
        out[..., i] = mid + (out[..., i] - mid + math.pi) % (2 * math.pi) - math.pi
    return out


def _near(rb: Robot, q: Arr, ref: Arr) -> Arr:
    """The same posture with every revolute joint as close to ``ref`` as whole turns inside its
    limits allow (a wrist with a range of more than one turn has several such angles)."""
    turns = np.round((ref - q) / (2 * math.pi))
    turns[..., [j.kind != "revolute" for j in rb.joints]] = 0
    out = q + 2 * math.pi * turns
    ok = (out >= rb.lower) & (out <= rb.upper)
    res: Arr = np.where(ok, out, q)
    return res


def ik(
    rb: Robot,
    target: Arr,
    seed: Arr | None = None,
    position_only: bool = False,
    tries: int = 192,
    steps: int = 120,
    rng_seed: int = 0,
) -> dict[str, Any]:
    """Damped least squares (Levenberg-Marquardt, damping by the error, Sugihara 2011) from many
    starting points at once. Only solutions inside the joint limits count; distinct ones are
    returned, nearest to the seed first."""
    rng = np.random.default_rng(rng_seed)
    lo, hi = rb.lower, rb.upper
    start = rb.q_home if seed is None else np.asarray(seed, float)
    q = np.vstack([start[None], rng.uniform(lo, hi, (tries - 1, rb.n))])
    rows = 3 if position_only else 6

    def error(t: Arr) -> Arr:
        e = target[:3, 3] - t[..., :3, 3]
        if position_only:
            return np.asarray(e)
        return np.concatenate([e, rotvec(target[:3, :3] @ np.swapaxes(t[..., :3, :3], -1, -2))], -1)

    for _ in range(steps):
        jac, tip = jacobian(rb, q)
        jac, e = jac[..., :rows, :], error(tip)
        sq = np.sum(e * e, -1)
        if np.all(sq < 1e-22):
            break
        jt = np.swapaxes(jac, -1, -2)
        h = jt @ jac + (0.5 * sq + 1e-9)[:, None, None] * np.eye(rb.n)
        dq = np.linalg.solve(h, jt @ e[..., None])[..., 0]
        big = np.max(np.abs(dq), -1, keepdims=True)
        q = _wrap(rb, q + dq * np.minimum(1.0, 1.0 / np.maximum(big, 1e-12)))
    q = _near(rb, q, start)
    e = error(fk(rb, q))
    pos = np.linalg.norm(e[:, :3], axis=-1)
    ang = np.linalg.norm(e[:, 3:], axis=-1) if rows == 6 else np.zeros(len(q))
    good = (pos < 1e-6) & (ang < 1e-6)
    inside = np.all((q >= lo - 1e-9) & (q <= hi + 1e-9), -1)
    span = np.maximum(hi - lo, 1e-9)
    order = np.argsort(np.max(np.abs(q - start) / span, -1))
    found: list[Arr] = []
    for k in order:
        if good[k] and inside[k]:
            c = np.clip(q[k], lo, hi)
            if all(np.max(np.abs(c - f) / span) > 1e-3 for f in found):
                found.append(c)
    k = int(np.argmin(pos + ang + np.where(inside, 0, 1e-3)))
    return {
        "solutions": found,
        "outside_limits": bool(not found and np.any(good)),
        "best": q[k],
        "position_error_m": float(pos[k]),
        "angle_error_rad": float(ang[k]),
    }


# ---- workspace


def _covered(u: Arr, v: Arr, w: Arr, turn: bool, sweep: tuple[float, float], n: int) -> float:
    """Volume of the points (u, v) spread along a third direction by the first joint. ``w`` is
    where each point lies along it before that joint moves by ``sweep``: an angle about its axis
    (u is then the radius) or a height on it. The (u, v) plane is cut into n × n cells; in each,
    the overlapping stretches are united."""
    lo, hi = sweep
    du, dv = float(np.ptp(u)), float(np.ptp(v))
    i = np.minimum((u - u.min()) / du * n, n - 1).astype(int)
    k = np.minimum((v - v.min()) / dv * n, n - 1).astype(int)
    cell = i * n + k
    if turn:
        w = np.mod(w, 2 * math.pi)
    order = np.lexsort((w, cell))
    cell, w = cell[order], w[order]
    first = np.concatenate([[True], cell[1:] != cell[:-1]])
    width = hi - lo
    # to the next stretch in the same cell; the last one adds its full width
    gap = np.append(np.diff(w), 0.0)
    last = np.append(first[1:], True)
    length = np.minimum(gap, width)
    length[last] = width
    if turn:  # around the circle, from the last stretch back to the first
        start = w[np.flatnonzero(first)]
        length[last] = np.minimum(start + 2 * math.pi - w[last], width)
    area = du * dv / n**2
    if not turn:
        return float(length.sum()) * area
    # each stretch counts at the middle radius of its cell
    return float(np.sum(length * (u.min() + (cell // n + 0.5) * du / n))) * area


def workspace(rb: Robot, samples: int = 400_000, rng_seed: int = 0) -> dict[str, Any]:
    """Reach of the tool point by joint sampling: distances, box, volume and the outline of the
    section in the plane of the first joint (radius from its axis against height along it).

    The first joint only turns (or slides) what the others reach, so the volume follows from a
    flat map of the others: two cell sizes and halves of the samples give its uncertainty."""
    rng = np.random.default_rng(rng_seed)
    parts = []
    for _ in range(max(1, math.ceil(samples / 20_000))):
        q = rng.uniform(rb.lower, rb.upper, (20_000, rb.n))
        at = rng.random(q.shape)  # the ends of the joint ranges are part of the boundary
        q = np.where(at < 0.04, rb.lower, np.where(at > 0.96, rb.upper, q))
        parts.append((q, fk(rb, q)[:, :3, 3]))
    q, p = np.concatenate([x[0] for x in parts]), np.concatenate([x[1] for x in parts])
    base = rb.base[:3, 3]
    first = rb.joints[0]
    turn = first.kind == "revolute"
    root = rb.base @ first.pre
    z = root[:3, :3] @ first.axis
    x = np.cross(z, [0.0, 0.0, 1.0] if abs(z[2]) < 0.9 else [1.0, 0.0, 0.0])
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    rel = p - root[:3, 3]
    a, b, h = rel @ x, rel @ y, rel @ z
    if turn:
        u, v, w = np.hypot(a, b), h, np.arctan2(b, a) - q[:, 0]
    else:
        u, v, w = a, b, h - q[:, 0]
    sweep = (first.lower, first.upper)
    flat = bool(np.any(np.ptp(p, 0) < 1e-9)) or min(np.ptp(u), np.ptp(v)) < 1e-9
    volume = spread = 0.0
    if not flat and sweep[1] - sweep[0] > 1e-9:
        width = sweep[1] - sweep[0]
        if turn and width >= 2 * math.pi:
            sweep = (0.0, 2 * math.pi)

        def rough(some: Any, n: int) -> float:
            return _covered(u[some], v[some], w[some], turn, sweep, n)

        half = slice(0, len(u) // 2)
        # cells on the edge count whole: the excess halves with the cell size
        fine, coarse = rough(slice(None), 64), rough(slice(None), 32)
        volume = 2 * fine - coarse
        other = 2 * rough(half, 64) - rough(half, 32)
        spread = max(abs(volume - other) * 2, abs(fine - volume) / 3, 0.005 * volume)
    section = None
    if turn:
        bins = np.linspace(v.min(), v.max() + 1e-12, 49)
        which = np.digitize(v, bins) - 1
        section = [
            (float(bins[k] + bins[k + 1]) / 2, float(np.min(at)), float(np.max(at)))
            for k in range(48)
            if len(at := u[which == k])
        ]  # fmt: skip
    r = np.linalg.norm(p - base, axis=1)
    far = np.hypot(p[:, 0] - base[0], p[:, 1] - base[1])
    return {
        "max_reach_m": float(r.max()),
        "min_reach_m": float(r.min()),
        "horizontal_reach_m": float(far.max()),
        "box_m": [p.min(0).tolist(), p.max(0).tolist()],
        "volume_m3": volume,
        "volume_error_m3": spread,
        "section": section,
        "points": np.round(p[:: max(1, len(p) // 9000)], 3).tolist(),
        "samples": len(p),
    }


# ---- models


def from_dh(
    name: str,
    rows: list[dict[str, Any]],
    modified: bool = False,
    tool: Arr | None = None,
    home: tuple[float, ...] = (),
    radius: float = 0.05,
) -> Robot:
    """Rows: a, alpha, d, theta (the constant part), kind, lower, upper, velocity, acceleration."""
    ez = np.array([0.0, 0.0, 1.0])
    ex = np.array([1.0, 0.0, 0.0])
    joints = []
    for i, w in enumerate(rows):
        a, al, d, th = (float(w.get(k, 0.0)) for k in ("a", "alpha", "d", "theta"))
        slide = w.get("kind", "revolute") == "prismatic"
        turn = pose((0, 0, 0), rot(ez, th))
        along, out = pose((0, 0, d)), pose((a, 0, 0), rot(ex, al))
        if modified:
            head = pose((0, 0, 0), rot(ex, al)) @ pose((a, 0, 0)) @ (turn if slide else EYE)
            tail = along if slide else turn @ along
            corner = [np.zeros(3), tail[:3, 3]]
        else:
            head = turn if slide else EYE
            tail = (along if slide else turn @ along) @ out
            corner = [np.zeros(3), np.array([0, 0, d]), tail[:3, 3]]
        body = np.array(corner)
        keep = [0] + [
            k for k in range(1, len(body)) if np.linalg.norm(body[k] - body[k - 1]) > 1e-9
        ]
        r = float(w.get("radius") or radius)
        joints.append(
            Joint(str(w.get("name") or f"q{i + 1}"), "prismatic" if slide else "revolute",
                  head, tail, ez, float(w.get("lower", -math.pi)), float(w.get("upper", math.pi)),
                  float(w.get("velocity", 2.0)), float(w.get("acceleration", 6.0)), body[keep], r,
                  slide)
        )  # fmt: skip
    return _with_next(Robot(name, tuple(joints), tool=EYE if tool is None else tool, home=home))


def _with_next(rb: Robot) -> Robot:
    """Extend every body to the next joint (or to the tool), so that the drawing is connected."""
    out = []
    for i, j in enumerate(rb.joints):
        end = j.post @ (rb.joints[i + 1].pre if i + 1 < rb.n else rb.tool)
        pts = j.body
        if np.linalg.norm(pts[-1] - end[:3, 3]) > 1e-9:
            pts = np.vstack([pts, end[:3, 3]])
        if i + 1 == rb.n and len(pts) > 1:  # the rounded end of the tool stops at the tool point
            d = pts[-1] - pts[-2]
            size = float(np.linalg.norm(d))
            pts = pts.copy()
            pts[-1] -= d / size * min(j.radius, 0.9 * size)
        out.append(replace(j, body=pts))
    return replace(rb, joints=tuple(out))


def with_tool(rb: Robot, tool: Arr) -> Robot:
    """The robot with a tool point moved by ``tool`` from its present one."""
    last = rb.joints[-1]
    end = (last.post @ rb.tool @ tool)[:3, 3]
    body = np.vstack([last.body, end]) if np.linalg.norm(tool[:3, 3]) > 1e-9 else last.body
    return replace(rb, tool=rb.tool @ tool, joints=(*rb.joints[:-1], replace(last, body=body)))


def _floats(text: str | None, count: int, default: tuple[float, ...]) -> tuple[float, ...]:
    if text is None:
        return default
    v = tuple(float(x) for x in text.split())
    if len(v) != count or not all(math.isfinite(x) and abs(x) < 1e6 for x in v):
        raise ValueError(f"URDF: expected {count} finite numbers, got {text[:60]!r}")
    return v


def from_urdf(text: str, tip: str | None = None) -> Robot:
    """The chain from the root link to ``tip`` (default: the leaf with the most moving joints)."""
    if len(text) > 400_000:
        raise ValueError("URDF is larger than 400 kB")
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise ValueError("URDF with a document type or entities is not accepted")
    try:
        root = ET.fromstring(text)  # noqa: S314 - size limited, no DTD or entities
    except ET.ParseError as exc:
        raise ValueError(f"URDF is not valid XML: {exc}") from None
    if root.tag != "robot":
        raise ValueError("URDF needs a <robot> element")
    parent: dict[str, ET.Element] = {}
    for el in root.findall("joint"):
        p, c = el.find("parent"), el.find("child")
        if p is None or c is None:
            raise ValueError(f"URDF joint {el.get('name')!r} needs a parent and a child")
        child = str(c.get("link"))
        if child in parent:
            raise ValueError(f"URDF link {child!r} has two parents")
        parent[child] = el
    names = {str(k.get("name")) for k in root.findall("link")}

    def chain(link: str) -> list[ET.Element]:
        out: list[ET.Element] = []
        while link in parent:
            out.append(parent[link])
            if len(out) > 60:
                raise ValueError("URDF joints form a loop or a chain longer than 60")
            link = str(parent[link].find("parent").get("link"))  # type: ignore[union-attr]
        return out[::-1]

    if tip is None:
        above = {str(e.find("parent").get("link")) for e in parent.values()}  # type: ignore[union-attr]
        leaves = sorted((names | set(parent)) - above)
        if not leaves:
            raise ValueError("URDF has no end link")
        tip = max(leaves, key=lambda k: sum(e.get("type") != "fixed" for e in chain(k)))
    elif tip not in names | set(parent):
        raise ValueError(f"URDF has no link {tip!r}")
    fixed = EYE
    joints: list[Joint] = []
    for el in chain(tip):
        o = el.find("origin")
        xyz = _floats(o.get("xyz") if o is not None else None, 3, (0, 0, 0))
        ang = _floats(o.get("rpy") if o is not None else None, 3, (0, 0, 0))
        if max(map(abs, xyz)) > 100:
            raise ValueError(f"URDF joint {el.get('name')!r} lies more than 100 m away")
        fixed = fixed @ pose(xyz, rpy(*ang))
        kind = el.get("type")
        if kind == "fixed":
            continue
        if kind not in ("revolute", "continuous", "prismatic"):
            raise ValueError(f"URDF joint type {kind!r} is not supported")
        if el.find("mimic") is not None:
            raise ValueError("URDF mimic joints are not supported")
        ax_el = el.find("axis")
        axis = np.array(_floats(ax_el.get("xyz") if ax_el is not None else None, 3, (1, 0, 0)))
        if np.linalg.norm(axis) < 1e-9:
            raise ValueError("URDF joint axis is zero")
        lim = el.find("limit")
        if kind == "continuous":
            lo, hi = -math.pi, math.pi
        elif lim is None:
            raise ValueError(f"URDF joint {el.get('name')!r} needs a limit")
        else:
            lo = _floats(lim.get("lower"), 1, (0,))[0]
            hi = _floats(lim.get("upper"), 1, (0,))[0]
            if lo > hi:
                raise ValueError(f"URDF joint {el.get('name')!r} has lower > upper")
        most = 20.0 if kind == "prismatic" else 20 * math.pi
        if max(-lo, hi) > most:
            raise ValueError(f"URDF joint {el.get('name')!r} moves too far: at most {most:.3g}")
        v = _floats(lim.get("velocity") if lim is not None else None, 1, (2.0,))[0]
        joints.append(
            Joint(str(el.get("name")), "prismatic" if kind == "prismatic" else "revolute", fixed,
                  EYE, axis / np.linalg.norm(axis), lo, hi, max(v, 1e-3) if v > 0 else 2.0, 6.0,
                  telescopic=kind == "prismatic" and bool(joints))
        )  # fmt: skip
        fixed = EYE
    if not 1 <= len(joints) <= 12:
        raise ValueError(f"URDF chain has {len(joints)} moving joints; 1 to 12 are supported")
    home = tuple(min(max(0.0, j.lower), j.upper) for j in joints)
    rb = _with_next(
        Robot(str(root.get("name") or "robot")[:60], tuple(joints), tool=fixed, home=home)
    )
    reach = sum(float(np.linalg.norm(np.diff(j.body, axis=0), axis=1).sum()) for j in rb.joints)
    if reach < 1e-6:
        raise ValueError("this robot has no length between its joints")
    r = max(0.005, 0.035 * reach)
    return replace(rb, joints=tuple(replace(j, radius=r) for j in rb.joints))


def to_urdf(rb: Robot) -> str:
    """URDF of the chain (kinematics, limits, simple cylinder visuals)."""

    def org(parent: ET.Element, t: Arr) -> None:
        ET.SubElement(parent, "origin", xyz=" ".join(f"{v:.12g}" for v in t[:3, 3]),
                      rpy=" ".join(f"{v:.15g}" for v in to_rpy(t)))  # fmt: skip

    root = ET.Element("robot", name=rb.name)
    ET.SubElement(root, "link", name="base")
    link, carry = "base", rb.base
    for i, j in enumerate(rb.joints):
        child = f"link{i + 1}"
        el = ET.SubElement(root, "joint", name=j.name, type=j.kind)
        ET.SubElement(el, "parent", link=link)
        ET.SubElement(el, "child", link=child)
        org(el, carry @ j.pre)
        ET.SubElement(el, "axis", xyz=" ".join(f"{v:.12g}" for v in j.axis))
        ET.SubElement(el, "limit", lower=f"{j.lower:.9g}", upper=f"{j.upper:.9g}",
                      velocity=f"{j.velocity:.6g}", effort="0")  # fmt: skip
        body = ET.SubElement(root, "link", name=child)
        for p, q in pairwise(j.body):
            d = q - p
            length = float(np.linalg.norm(d))
            z = d / length
            up = np.array([1.0, 0, 0]) if abs(z[0]) < 0.9 else np.array([0, 1.0, 0])
            x = np.cross(up, z)
            x /= np.linalg.norm(x)
            vis = ET.SubElement(body, "visual")
            org(vis, pose((p + q) / 2, np.column_stack([x, np.cross(z, x), z])))
            geo = ET.SubElement(vis, "geometry")
            ET.SubElement(geo, "cylinder", radius=f"{j.radius:.6g}", length=f"{length:.9g}")
        link, carry = child, j.post
    ET.SubElement(root, "link", name="tool0")
    end = ET.SubElement(root, "joint", name="tool", type="fixed")
    ET.SubElement(end, "parent", link=link)
    ET.SubElement(end, "child", link="tool0")
    org(end, carry @ rb.tool)
    ET.indent(root)
    return ET.tostring(root, encoding="unicode")


def _rows(
    table: Sequence[tuple[float, ...]], v: float = 2.0, acc: float = 8.0
) -> list[dict[str, Any]]:
    """(a, alpha, d, theta0, lower°, upper°)."""
    return [
        {"a": a, "alpha": al, "d": d, "theta": th, "lower": math.radians(lo),
         "upper": math.radians(hi), "velocity": v, "acceleration": acc}
        for a, al, d, th, lo, hi in table
    ]  # fmt: skip


H = math.pi / 2


def preset(name: str) -> Robot:
    """Textbook arms and generic machines."""
    if name == "puma560":  # Corke & Armstrong-Helouvry 1994; limits of the Robotics Toolbox
        t = [(0, H, 0.67183, 0, -160, 160), (0.4318, 0, 0, 0, -110, 110),
             (0.0203, -H, 0.15005, 0, -135, 135), (0, H, 0.4318, 0, -266, 266),
             (0, -H, 0, 0, -100, 100), (0, 0, 0, 0, -266, 266)]  # fmt: skip
        return from_dh("Puma 560", _rows(t), home=(0, -0.417, 0.098, 0, -1.25, 0), radius=0.055)
    if name == "stanford":
        rows = _rows([(0, -H, 0.412, 0, -170, 170), (0, H, 0.154, 0, -170, 170),
                      (0, 0, 0, -H, 0, 0),
                      (0, -H, 0, 0, -170, 170), (0, H, 0, 0, -90, 90),
                      (0, 0, 0, 0, -170, 170)])  # fmt: skip
        rows[2] |= {"kind": "prismatic", "lower": 0.3048, "upper": 1.27, "velocity": 1.0}
        return from_dh("Stanford arm", rows, home=(0, -0.8, 0.6, 0, 0.8, 0))
    if name == "planar2":
        return from_dh("Planar 2R", _rows([(1, 0, 0, 0, -180, 180), (1, 0, 0, 0, -180, 180)]),
                       home=(0.4, 0.9), radius=0.05)  # fmt: skip
    if name == "scara":
        rows = _rows([(0.35, 0, 0.4, 0, -130, 130), (0.3, math.pi, 0, 0, -145, 145),
                      (0, 0, 0, 0, 0, 0), (0, 0, 0.05, 0, -180, 180)], 5.0, 25.0)  # fmt: skip
        rows[2] |= {
            "kind": "prismatic",
            "lower": 0.0,
            "upper": 0.3,
            "velocity": 1.0,
            "acceleration": 8.0,
            "radius": 0.025,
        }
        rows[3]["radius"] = 0.018  # fmt: skip
        return from_dh("SCARA", rows, home=(0.6, -1.2, 0.05, 0), radius=0.045)
    if name == "six_axis":  # generic 6R arm with a spherical wrist, 1.0 m reach class
        arm: list[tuple[float, ...]] = [
             (0.08, -H, 0.42, 0.0, -170, 170), (0.42, 0, 0, -H, -110, 130),
             (0.05, -H, 0, 0, -200, 65),
             (0, H, 0.42, 0, -185, 185), (0, -H, 0, 0, -120, 120),
             (0, 0, 0.09, math.pi, -350, 350)]  # fmt: skip
        wrist = _rows(arm, 3.0, 10.0)
        wrist[5]["radius"] = 0.022
        return from_dh("Six-axis arm", wrist, tool=pose((0, 0, 0.10)),
                       home=(0, -0.5, 0.75, 0, 1.3208, 0), radius=0.055)  # fmt: skip
    if name == "gantry":
        return gantry(2.2, 1.6, 1.25)
    raise ValueError(f"unknown robot {name!r}")


def gantry(length: float, width: float, height: float) -> Robot:
    """Overhead x-y-z portal with a turning tool axis; the tool points down at yaw = 0."""
    ex, ey, ez = np.eye(3)
    down = np.array([0, 0, -1.0])
    s = {"velocity": 1.5, "acceleration": 6.0}

    def slide(name: str, pre: Arr, axis: Arr, hi: float, body: list[Any], r: float) -> Joint:
        return Joint(name, "prismatic", pre, EYE, axis, 0.0, hi, s["velocity"], s["acceleration"],
                     np.array(body, float), r)  # fmt: skip

    flip = pose((0, 0, 0), rot(ex, math.pi))
    ram = 0.75 * height
    return Robot(
        "Gantry",
        (
            slide("x", pose((-length / 2, -width / 2, height)), ex, length,
                  [(0, 0, 0), (0, width, 0)], 0.05),
            slide("y", EYE, ey, width, [(0, 0, 0), (0, 0, 0.12)], 0.09),
            slide("z", EYE, down, ram, [(0, 0, 0), (0, 0, ram * 0.98)], 0.03),
            Joint("yaw", "revolute", flip, EYE, ez, -math.pi, math.pi, 4.0, 20.0,
                  np.array([(0, 0, 0), (0, 0, 0.078)]), 0.022),
        ),
        tool=pose((0, 0, 0.10)),
        home=(length / 2, width / 2, 0.0, 0.0),
    )  # fmt: skip


PRESETS = ("puma560", "stanford", "planar2", "scara", "six_axis", "gantry")
