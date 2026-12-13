"""Exact kinematics of joint graphs with linear couplings: motion as a pure function of time.

Every joint coordinate is resolved to a **motion law** ``q(t) = q⁰ + q̇·t``:

* a driven joint takes its driver's constant rate;
* a gear coupling gives the driven joint ``q̇_b = ratio · q̇_a`` (external spur pair:
  ``ratio = −z_a/z_b``); couplings are followed through the graph, so a gear train resolves
  stage by stage, and a cycle is accepted only if its ratios agree;
* any other joint is held at its initial coordinate (and reported as undriven).

Nothing is integrated step by step, so there is no drift: the same document and the same time
always give the same state, bit for bit. Before resolving, every coupling is checked: both
joints revolute, their axes parallel, the distance between the axes equal to the coupling's
centre distance, and its gears mounted on (or below) the coupled joints. A joint coordinate
outside its limits is reported.

This is a **kinematic** model: it says how the parts move if they are rigid and the constraints
hold. It computes no forces, torques, deflections, friction or dynamics.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field

from vector.geometry import transform as T
from vector.reality.scene import Component, Joint, SceneDocument

TOL_RATE = 1e-9
TOL_DIST = 1e-6


@dataclass(frozen=True)
class MotionLaw:
    joint: str
    q0: float
    rate: float
    unit: str
    source: str  # "driver", "coupling:<id>", "undriven"

    def at(self, t: float) -> float:
        return self.q0 + self.rate * t

    def as_dict(self) -> dict[str, object]:
        return {
            "joint": self.joint,
            "q0": self.q0,
            "rate": self.rate,
            "unit": self.unit,
            "source": self.source,
        }


@dataclass
class Resolution:
    laws: dict[str, MotionLaw] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _local(c: Component) -> T.Transform:
    return (T.from_quaternion(c.transform.rotation), tuple(c.transform.translation))  # type: ignore[return-value]


def axis_rotation(axis: T.Vec, angle: float) -> T.Mat:
    x, y, z = axis
    s = math.sin(angle / 2)
    return T.from_quaternion((x * s, y * s, z * s, math.cos(angle / 2)))


def joint_motion(j: Joint, q: float) -> T.Transform:
    """T(origin) · Motion(axis, q) · T(−origin), in the parent's frame."""
    o: T.Vec = tuple(j.origin)  # type: ignore[assignment]
    if j.type == "revolute":
        r = axis_rotation(tuple(j.axis), q)  # type: ignore[arg-type]
        return (r, T.sub(o, T.mat_vec(r, o)))
    if j.type == "prismatic":
        return (T.I3, T.scale(tuple(j.axis), q))  # type: ignore[arg-type]
    return T.IDENTITY


def world_transforms(doc: SceneDocument, coords: dict[str, float]) -> dict[str, T.Transform]:
    """World transform of every component for the given joint coordinates (missing = initial)."""
    by_child = {j.child: j for j in doc.joints}
    comps = {c.id: c for c in doc.components}
    out: dict[str, T.Transform] = {}

    def world(cid: str) -> T.Transform:
        if cid in out:
            return out[cid]
        c = comps[cid]
        parent = world(c.parent) if c.parent else T.IDENTITY
        j = by_child.get(cid)
        local = _local(c)
        if j is not None:
            local = T.compose(joint_motion(j, coords.get(j.id, j.initial)), local)
        out[cid] = T.compose(parent, local)
        return out[cid]

    for c in doc.components:
        world(c.id)
    return out


def _below(doc: SceneDocument, comp: str, ancestor: str) -> bool:
    parent = {c.id: c.parent for c in doc.components}
    p: str | None = comp
    while p is not None:
        if p == ancestor:
            return True
        p = parent[p]
    return False


def check_couplings(doc: SceneDocument) -> list[str]:
    errors: list[str] = []
    joints = {j.id: j for j in doc.joints}
    rest = world_transforms(doc, {})
    for cp in doc.couplings:
        a, b = joints[cp.driver_joint], joints[cp.driven_joint]
        if a.type != "revolute" or b.type != "revolute":
            errors.append(f"coupling {cp.id}: a gear coupling needs two revolute joints")
            continue
        if cp.driver_joint == cp.driven_joint:
            errors.append(f"coupling {cp.id}: a joint cannot drive itself")
            continue
        pa = rest[a.parent] if a.parent else T.IDENTITY
        pb = rest[b.parent] if b.parent else T.IDENTITY
        ax_a = T.apply_dir(pa, tuple(a.axis))  # type: ignore[arg-type]
        ax_b = T.apply_dir(pb, tuple(b.axis))  # type: ignore[arg-type]
        if abs(abs(T.dot(ax_a, ax_b)) - 1.0) > 1e-9:
            errors.append(
                f"coupling {cp.id}: the gear axes are not parallel (spur gears need parallel axes)"
            )
            continue
        oa = T.apply(pa, tuple(a.origin))  # type: ignore[arg-type]
        ob = T.apply(pb, tuple(b.origin))  # type: ignore[arg-type]
        d = T.sub(ob, oa)
        perp = T.sub(d, T.scale(ax_a, T.dot(d, ax_a)))
        dist = T.norm(perp)
        if abs(dist - cp.centre_distance_m) > TOL_DIST:
            errors.append(
                f"coupling {cp.id}: the axes are {dist * 1000:.4f} mm apart but the gears need "
                f"{cp.centre_distance_m * 1000:.4f} mm"
            )
        if not _below(doc, cp.driver_gear, a.child) or not _below(doc, cp.driven_gear, b.child):
            errors.append(f"coupling {cp.id}: each gear must be mounted on the joint it couples")
    return errors


def resolve(doc: SceneDocument) -> Resolution:
    res = Resolution()
    res.errors += check_couplings(doc)
    joints = {j.id: j for j in doc.joints}
    unit = {jid: ("m" if j.type == "prismatic" else "rad") for jid, j in joints.items()}
    driven: dict[str, list[str]] = {}
    for d in doc.drivers:
        driven.setdefault(d.joint, []).append("driver")
        if joints[d.joint].type == "fixed":
            res.errors.append(f"driver on fixed joint {d.joint}")
    for jid, srcs in driven.items():
        if len(srcs) > 1:
            res.errors.append(f"joint {jid} has more than one driver")
    if res.errors:
        return res
    # axis sign: a coupling between joints whose axes point opposite ways flips the ratio
    rest = world_transforms(doc, {})

    def sign(cp_a: Joint, cp_b: Joint) -> float:
        pa = rest[cp_a.parent] if cp_a.parent else T.IDENTITY
        pb = rest[cp_b.parent] if cp_b.parent else T.IDENTITY
        return 1.0 if T.dot(T.apply_dir(pa, cp_a.axis), T.apply_dir(pb, cp_b.axis)) > 0 else -1.0

    edges: dict[str, list[tuple[str, float, str]]] = {}
    for cp in doc.couplings:
        r = cp.ratio * sign(joints[cp.driver_joint], joints[cp.driven_joint])
        edges.setdefault(cp.driver_joint, []).append((cp.driven_joint, r, cp.id))
        edges.setdefault(cp.driven_joint, []).append((cp.driver_joint, 1.0 / r, cp.id))
    rate: dict[str, float] = {}
    source: dict[str, str] = {}
    queue: deque[str] = deque()
    for d in doc.drivers:
        rate[d.joint] = d.rate
        source[d.joint] = "driver"
        queue.append(d.joint)
    while queue:
        a = queue.popleft()
        for b, r, cid in edges.get(a, []):
            want = rate[a] * r
            if b in rate:
                if abs(rate[b] - want) > TOL_RATE * max(1.0, abs(want)):
                    res.errors.append(
                        f"joint {b} is over-constrained: coupling {cid} requires {want:.6g} "
                        f"but it already moves at {rate[b]:.6g}"
                    )
                continue
            rate[b] = want
            source[b] = f"coupling:{cid}"
            queue.append(b)
    for jid, j in joints.items():
        if j.type == "fixed":
            res.laws[jid] = MotionLaw(jid, 0.0, 0.0, unit[jid], "fixed")
            continue
        if jid not in rate:
            res.warnings.append(f"joint {jid} is undriven and stays at its initial coordinate")
        res.laws[jid] = MotionLaw(
            jid, j.initial, rate.get(jid, 0.0), unit[jid], source.get(jid, "undriven")
        )
    return res


def coordinates(res: Resolution, t: float) -> dict[str, float]:
    if not math.isfinite(t) or abs(t) > 1e7:
        raise ValueError("time must be finite and within 10⁷ s")
    return {jid: law.at(t) for jid, law in res.laws.items()}


def limit_violations(doc: SceneDocument, coords: dict[str, float]) -> list[str]:
    out = []
    for j in doc.joints:
        q = coords.get(j.id, j.initial)
        if j.lower is not None and q < j.lower - 1e-12:
            out.append(f"joint {j.id} below its lower limit")
        if j.upper is not None and q > j.upper + 1e-12:
            out.append(f"joint {j.id} above its upper limit")
    return out


def state(doc: SceneDocument, res: Resolution, t: float) -> dict[str, object]:
    """Joint coordinates, rates and component world poses at time ``t`` (glTF quaternions)."""
    q = coordinates(res, t)
    poses = world_transforms(doc, q)
    return {
        "t": t,
        "joints": {
            jid: {"q": q[jid], "rate": res.laws[jid].rate, "unit": res.laws[jid].unit}
            for jid in sorted(q)
        },
        "components": {
            cid: {"translation": list(tr[1]), "rotation": list(T.quaternion(tr[0]))}
            for cid, tr in sorted(poses.items())
        },
        "limit_violations": limit_violations(doc, q),
    }
