"""Robotics tools (``vector.robotics``; Directive #6 M2).

All R0, ``robot.model``: pure computation on validated, bounded input. No robot is connected.
Methods, checks and limits: docs/robotics.md.
"""

from __future__ import annotations

import asyncio
import math
import threading
from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Annotated, Any, Literal

from pydantic import ConfigDict, Field, StringConstraints, model_validator

from vector.tools.base import Args, Out, Tool, ToolContext, define
from vector.tools.models import Limits, ToolError

CAP = "robot.model"
Num = Annotated[float, Field(allow_inf_nan=False)]
Name = Annotated[str, StringConstraints(min_length=1, max_length=40, strip_whitespace=True)]
NOTE = "Simulation only: no robot is connected."
_BUSY = threading.BoundedSemaphore(2)  # planning is CPU work in threads: two at a time


class RobotOut(Out):
    tool: str
    data: dict[str, Any]
    text: str


def _f(lo: float, hi: float, default: Any = ..., doc: str | None = None) -> Any:
    return Field(default, ge=lo, le=hi, description=doc)


Xyz = tuple[
    Annotated[float, Field(ge=-20, le=20, allow_inf_nan=False)],
    Annotated[float, Field(ge=-20, le=20, allow_inf_nan=False)],
    Annotated[float, Field(ge=-20, le=20, allow_inf_nan=False)],
]
Deg3 = tuple[
    Annotated[float, Field(ge=-360, le=360, allow_inf_nan=False)],
    Annotated[float, Field(ge=-360, le=360, allow_inf_nan=False)],
    Annotated[float, Field(ge=-360, le=360, allow_inf_nan=False)],
]
Joints = Annotated[
    list[Annotated[float, Field(ge=-1000, le=1000, allow_inf_nan=False)]],
    Field(min_length=1, max_length=12),
]


class DhRow(Args):
    """One joint of a Denavit-Hartenberg table: metres and degrees."""

    a: Num = _f(-10, 10, 0.0)
    alpha: Num = _f(-360, 360, 0.0, "degrees")
    d: Num = _f(-10, 10, 0.0)
    theta: Num = _f(-360, 360, 0.0, "constant part, degrees")
    kind: Literal["revolute", "prismatic"] = "revolute"
    lower: Num | None = _f(-1000, 1000, None, "degrees, or metres for a prismatic joint")
    upper: Num | None = _f(-1000, 1000, None)
    speed: Num | None = _f(1e-3, 5000, None, "degrees/s or m/s")


class RobotSpec(Args):
    """A robot: a named model with fixed sizes, the link lengths of a flat arm, a DH table, or a
    URDF text."""

    model_config = ConfigDict(extra="forbid", frozen=True, protected_namespaces=())

    model: Literal["puma560", "stanford", "planar2", "scara", "six_axis", "gantry"] | None = Field(
        default=None, description="fixed sizes (planar2: two 1 m links); use planar_links_m for own"
    )
    planar_links_m: list[Annotated[float, Field(gt=0, le=10, allow_inf_nan=False)]] | None = Field(
        default=None, min_length=1, max_length=8, description="flat arm: link lengths in metres"
    )
    dh: list[DhRow] | None = Field(default=None, min_length=1, max_length=10)
    modified_dh: bool = Field(default=False, description="Craig's convention")
    urdf: Annotated[str, StringConstraints(max_length=400_000)] | None = None
    tip: Name | None = Field(default=None, description="URDF: the last link of the chain")
    tool_xyz: Xyz = (0.0, 0.0, 0.0)

    @model_validator(mode="after")
    def _one(self) -> RobotSpec:
        if sum(x is not None for x in (self.model, self.planar_links_m, self.dh, self.urdf)) != 1:
            raise ValueError("give exactly one of model, planar_links_m, dh or urdf")
        return self


class Goal(Args):
    xyz: Xyz
    rpy_deg: Deg3 | None = Field(
        default=None, description="roll, pitch, yaw about fixed axes; empty: position only"
    )


def _robot(spec: RobotSpec) -> Any:
    from vector.robotics import arm

    tool = arm.pose(spec.tool_xyz)
    if spec.model:
        rb = arm.preset(spec.model)
        return arm.with_tool(rb, tool) if any(spec.tool_xyz) else rb
    if spec.urdf:
        rb = arm.from_urdf(spec.urdf, spec.tip)
        return arm.with_tool(rb, tool) if any(spec.tool_xyz) else rb
    table = spec.dh or [DhRow(a=x) for x in spec.planar_links_m or []]
    rows = []
    for r in table:
        slide = r.kind == "prismatic"
        k = 1.0 if slide else math.pi / 180
        lo = r.lower if r.lower is not None else (0.0 if slide else -180.0)
        hi = r.upper if r.upper is not None else (1.0 if slide else 180.0)
        if lo > hi:
            raise ValueError("a joint has lower > upper")
        if slide and max(-lo, hi) > 20:
            raise ValueError("a sliding joint moves at most 20 m")
        fast = r.speed if r.speed is not None else (1.0 if slide else 120.0)
        fast *= k
        rows.append({"a": r.a, "alpha": math.radians(r.alpha), "d": r.d,
                     "theta": math.radians(r.theta), "kind": r.kind, "lower": lo * k,
                     "upper": hi * k, "velocity": fast, "acceleration": 4 * fast})  # fmt: skip
    size = sum(abs(r.a) + abs(r.d) for r in table)
    radius = min(0.2, max(0.005, 0.035 * size))
    return arm.from_dh(
        "DH robot" if spec.dh else "flat arm", rows, spec.modified_dh, tool, radius=radius
    )


def _q(rb: Any, q: list[float] | None) -> Any:
    """Degrees and metres to radians and metres, checked against the limits."""
    import numpy as np

    if q is None:
        return rb.q_home
    if len(q) != rb.n:
        raise ValueError(f"{rb.name} has {rb.n} joints, {len(q)} values were given")
    out = np.array([v if j.kind == "prismatic" else math.radians(v)
                    for v, j in zip(q, rb.joints, strict=True)])  # fmt: skip
    for j, v in zip(rb.joints, out, strict=True):
        if not j.lower - 1e-9 <= v <= j.upper + 1e-9:
            u = 1.0 if j.kind == "prismatic" else 180 / math.pi
            raise ValueError(f"joint {j.name} is limited to {j.lower * u:g} … {j.upper * u:g}")
    return np.clip(out, rb.lower, rb.upper)


def _show(rb: Any, q: Any) -> list[float]:
    return [float(v) if j.kind == "prismatic" else math.degrees(v)
            for v, j in zip(q, rb.joints, strict=True)]  # fmt: skip


def _target(g: Goal) -> Any:
    from vector.robotics import arm

    r, p, y = (math.radians(v) for v in (g.rpy_deg or (0.0, 0.0, 0.0)))
    return arm.pose(g.xyz, arm.rpy(r, p, y))


def _describe(rb: Any) -> dict[str, Any]:
    """Everything a viewer needs to draw and move the robot."""
    return {
        "name": rb.name,
        "base": rb.base.round(9).tolist(),
        "tool": rb.tool.round(9).tolist(),
        "home": rb.q_home.tolist(),
        "joints": [
            {"name": j.name, "kind": j.kind, "pre": j.pre.round(9).tolist(),
             "post": j.post.round(9).tolist(), "axis": j.axis.tolist(), "lower": j.lower,
             "upper": j.upper, "body": j.body.round(6).tolist(), "radius": j.radius,
             "telescopic": j.telescopic}
            for j in rb.joints
        ],
    }  # fmt: skip


def _solve(rb: Any, g: Goal, seed: Any) -> Any:
    from vector.robotics import arm

    r = arm.ik(rb, _target(g), seed, position_only=g.rpy_deg is None)
    if not r["solutions"]:
        raise ValueError(
            "the target needs a joint outside its limits"
            if r["outside_limits"]
            else f"no posture reaches the target (closest {r['position_error_m'] * 1000:.3g} mm, "
            f"{math.degrees(r['angle_error_rad']):.3g}° away)"
        )
    return r["solutions"]


# ---- kinematics


class KinematicsArgs(Args):
    """Tool pose of a posture and, with a target, every posture found that reaches it."""

    robot: RobotSpec
    q: Joints | None = Field(default=None, description="degrees; metres for prismatic joints")
    target: Goal | None = None


def _kinematics(a: KinematicsArgs) -> tuple[dict[str, Any], str]:
    import numpy as np

    from vector.robotics import arm

    rb = _robot(a.robot)
    q = _q(rb, a.q)
    found: list[Any] = []
    if a.target:
        found = _solve(rb, a.target, q)
        q = found[0]
    jac, tip = arm.jacobian(rb, q)
    s = np.linalg.svd(jac, compute_uv=False)
    k = min(jac.shape)
    # the directions this kind of arm can ever move in, from random postures
    some = np.random.default_rng(0).uniform(rb.lower, rb.upper, (40, rb.n))
    typical = np.median(np.linalg.svd(arm.jacobian(rb, some)[0], compute_uv=False), 0)
    rank = int(np.sum(typical > 1e-9))
    singular = bool(s[rank - 1] < 0.02 * typical[rank - 1])
    value = arm.manipulability(jac)
    if rank < 6:
        # an arm with fewer freedoms is judged by the motion of its tool point: turning alone
        # would hide a stretched or folded arm
        move = np.linalg.svd(jac[:3], compute_uv=False)
        usual = np.median(np.linalg.svd(arm.jacobian(rb, some)[0][:, :3], compute_uv=False), 0)
        ways = int(np.sum(usual > 1e-9))
        value = float(np.prod(move[:ways]))
        singular = singular or bool(ways and move[ways - 1] < 0.02 * usual[ways - 1])
    angles = [round(math.degrees(v), 9) for v in arm.to_rpy(tip[:3, :3])]
    roll, pitch, yaw = (round(v, 1) + 0.0 for v in angles)
    d = {
        "robot": _describe(rb),
        "q": _show(rb, q),
        "q_rad": q.tolist(),
        "position_m": tip[:3, 3].tolist(),
        "rpy_deg": angles,
        "pose": tip.tolist(),
        "jacobian": jac.tolist(),
        "singular_values": s[:k].tolist(),
        "manipulability": value,
        "manipulability_of": "tool point" if rank < 6 else "tool point and turn",
        "freedom": rank,
        "near_singular": singular,
        "solutions": [_show(rb, x) for x in found],
        "solutions_rad": [x.tolist() for x in found],
        "urdf": arm.to_urdf(rb),
    }
    p = d["position_m"]
    text = (
        f"{rb.name}: tool at ({p[0]:.4f}, {p[1]:.4f}, {p[2]:.4f}) m, roll/pitch/yaw "
        f"{roll}/{pitch}/{yaw}°, manipulability "
        f"{d['manipulability']:.3g}."
    )
    if found:
        text += f" {len(found)} posture{'s' if len(found) > 1 else ''} reach the target."
    if singular:
        text += " This posture is close to a singularity: some directions need very fast joints."
    return d, text


class WorkspaceArgs(Args):
    """Reach of a robot by sampling its joints."""

    robot: RobotSpec


def _workspace(a: WorkspaceArgs) -> tuple[dict[str, Any], str]:
    from vector.robotics import arm

    rb = _robot(a.robot)
    w = arm.workspace(rb)
    lo, hi = w["box_m"]
    text = (
        f"{rb.name}: the tool reaches {w['min_reach_m']:.3f} to {w['max_reach_m']:.3f} m from the "
        f"foot of its base, up to {w['horizontal_reach_m']:.3f} m sideways, height {lo[2]:.2f} "
        f"to {hi[2]:.2f} m, "
        + (
            f"volume {w['volume_m3']:.3g} ± {w['volume_error_m3']:.1g} m³"
            if w["volume_m3"]
            else "all in one plane or line, so no volume"
        )
        + ". Joint limits only: self-contact and the floor are not considered."
    )
    return {"robot": _describe(rb), "q_rad": rb.q_home.tolist(), **w}, text


# ---- trajectories


class TrajectoryArgs(Args):
    """A timed motion between two postures or to a tool pose."""

    robot: RobotSpec
    start: Joints | None = Field(default=None, description="degrees / metres; empty: home")
    end: Joints | None = None
    target: Goal | None = None
    path: Literal["joint", "line"] = Field(
        default="joint", description="line: the tool moves on a straight line"
    )
    profile: Literal["quintic", "trapezoid"] = "quintic"
    duration_s: Num | None = _f(0.01, 600, None, "empty: as fast as the joints allow")

    @model_validator(mode="after")
    def _one(self) -> TrajectoryArgs:
        if (self.end is None) == (self.target is None):
            raise ValueError("give exactly one of end or target")
        return self


def _trajectory(a: TrajectoryArgs) -> tuple[dict[str, Any], str]:
    import numpy as np

    from vector.robotics import arm, plan

    rb = _robot(a.robot)
    q0 = _q(rb, a.start)
    q1 = _q(rb, a.end) if a.end is not None else _solve(rb, a.target, q0)[0]  # type: ignore[arg-type]
    if float(np.max(np.abs(q1 - q0))) < 1e-9:
        raise ValueError("start and end are the same posture")
    if a.path == "line":
        if a.target is not None and a.target.rpy_deg is None:
            keep = arm.fk(rb, q0)[:3, :3]
            goal = arm.pose(a.target.xyz, keep)
        else:
            goal = arm.fk(rb, q1)
        way = plan.straight(rb, q0, goal)
        if way is None:
            raise ValueError(
                "the tool cannot follow this straight line without leaving the joint limits or "
                "changing posture; use a joint path"
            )
        mv = plan.retime(way, rb.vmax, rb.amax)
        t, q = mv.t, mv.q
        if a.duration_s is not None and a.duration_s > t[-1]:
            t = t * (a.duration_s / t[-1])
        qd = np.gradient(q, t, axis=0)
        qdd = np.gradient(qd, t, axis=0)
        fast = a.duration_s is not None and a.duration_s < mv.duration
    else:
        if a.profile == "quintic":
            best = plan.quintic_time(q0, q1, rb.vmax, rb.amax)
            r = plan.quintic(q0, q1, a.duration_s or best)
        else:
            r = plan.trapezoid(q0, q1, rb.vmax, rb.amax)
            best = float(r["t"][-1])
            if a.duration_s is not None:
                k = a.duration_s / best
                r = {"t": r["t"] * k, "q": r["q"], "qd": r["qd"] / k, "qdd": r["qdd"] / k**2}
        t, q, qd, qdd = r["t"], r["q"], r["qd"], r["qdd"]
        fast = a.duration_s is not None and a.duration_s < best * (1 - 1e-9)
    if a.path == "line" and fast:
        raise ValueError(f"the joints need at least {mv.duration:.3g} s for this line")
    tip = arm.fk(rb, q)[:, :3, 3]
    speed = np.linalg.norm(np.gradient(tip, t, axis=0), axis=1)
    use = np.max(np.abs(qd), 0) / rb.vmax
    keep = np.unique(np.linspace(0, len(t) - 1, min(len(t), 201)).astype(int))
    unit = np.array([1.0 if j.kind == "prismatic" else 180 / math.pi for j in rb.joints])
    d = {
        "robot": _describe(rb),
        "duration_s": float(t[-1]),
        "tool_path_m": float(np.linalg.norm(np.diff(tip, axis=0), axis=1).sum()),
        "peak_tool_speed_m_s": float(speed.max()),
        "peak_speed_share": use.tolist(),
        "within_limits": not fast,
        "t_s": t[keep].tolist(),
        "q_rad": np.round(q[keep], 6).tolist(),
        "q": np.round(q[keep] * unit, 5).tolist(),
        "qd": np.round(qd[keep] * unit, 5).tolist(),
        "qdd": np.round(qdd[keep] * unit, 5).tolist(),
        "tool": np.round(tip[keep], 5).tolist(),
        "tool_speed": np.round(speed[keep], 5).tolist(),
    }
    text = (
        f"{rb.name}: {'straight tool line' if a.path == 'line' else a.profile + ' joint motion'} "
        f"in {d['duration_s']:.3g} s, tool path {d['tool_path_m']:.3g} m, peak tool speed "
        f"{d['peak_tool_speed_m_s']:.3g} m/s"
        + (
            f". Too fast for the joints: they need {best:.3g} s."
            if fast
            else f"; the busiest joint uses {use.max():.0%} of its speed."
        )
    )
    return d, text


# ---- planning around obstacles


class BoxSpec(Args):
    name: Name = "box"
    centre: Xyz
    size: tuple[
        Annotated[float, Field(gt=0, le=20, allow_inf_nan=False)],
        Annotated[float, Field(gt=0, le=20, allow_inf_nan=False)],
        Annotated[float, Field(gt=0, le=20, allow_inf_nan=False)],
    ]
    yaw_deg: Num = _f(-360, 360, 0.0)


def _box(b: BoxSpec) -> Any:
    import numpy as np

    from vector.robotics.collide import Box

    return Box(np.array(b.centre), np.array(b.size) / 2, math.radians(b.yaw_deg), b.name)


class PlanArgs(Args):
    """A collision-free motion around boxes."""

    robot: RobotSpec
    start: Joints | None = Field(default=None, description="degrees / metres; empty: home")
    end: Joints | None = None
    target: Goal | None = None
    obstacles: list[BoxSpec] = Field(default_factory=list, max_length=20)
    floor: bool = Field(default=True, description="keep the arm above z = 0")
    margin_mm: Num = _f(0, 200, 10.0)
    seed: int = Field(default=0, ge=0, le=10**6)

    @model_validator(mode="after")
    def _one(self) -> PlanArgs:
        if (self.end is None) == (self.target is None):
            raise ValueError("give exactly one of end or target")
        return self


def _plan(a: PlanArgs) -> tuple[dict[str, Any], str]:
    import numpy as np

    from vector.robotics import arm, plan
    from vector.robotics.collide import Scene

    rb = _robot(a.robot)
    q0 = _q(rb, a.start)
    boxes = [_box(b) for b in a.obstacles]
    lies = a.floor and float(Scene(rb, []).outside(q0).min()) < 0
    scene = Scene(rb, boxes, 0.0 if a.floor and not lies else None)
    ends = [_q(rb, a.end)] if a.end is not None else _solve(rb, a.target, q0)  # type: ignore[arg-type]
    margin = a.margin_mm / 1000
    mv, info = None, {"reason": "no posture at the target is clear of the obstacles"}
    for q1 in ends[:6]:
        mv, info = plan.plan(scene, q0, q1, margin, a.seed)
        if mv is not None or "start" in info.get("reason", ""):
            break
    if mv is None:
        raise ValueError(info["reason"])
    way = np.linspace(q0, mv.q[-1], 60)
    straight = float(scene.outside(way).min())
    folds = straight >= 0 and float(scene.clearance(way).min()) < 0
    t = np.linspace(0, mv.duration, min(301, max(2, len(mv.t))))
    q = mv.at(t)
    tip = arm.fk(rb, q)[:, :3, 3]
    gap = scene.outside(q)
    d: dict[str, Any] = {
        "robot": _describe(rb),
        "duration_s": mv.duration,
        "tool_path_m": float(np.linalg.norm(np.diff(tip, axis=0), axis=1).sum()),
        "min_clearance_m": info["min_clearance_m"],
        "direct_path_clearance_m": straight,
        "corners": info["corners"],
        "samples": info["samples"],
        "t_s": t.tolist(),
        "q_rad": np.round(q, 6).tolist(),
        "tool": np.round(tip, 5).tolist(),
        "clearance_m": np.round(gap, 5).tolist(),
        "obstacles": [b.model_dump() for b in a.obstacles],
    }
    text = f"{rb.name}: collision-free motion of {mv.duration:.3g} s, " + (
        f"at least {info['min_clearance_m'] * 1000:.0f} mm clear. "
        if d["direct_path_clearance_m"] < math.inf
        else "nothing is in the way. "
    )
    if straight < 0:
        text += f"The direct joint motion would hit something ({-straight * 1000:.0f} mm deep)."
    if folds:
        text += "In the direct joint motion the arm would hit itself."
    if lies:
        text += " The floor is ignored: this arm starts on or below it."
    for k in ("min_clearance_m", "direct_path_clearance_m"):
        if not math.isfinite(d[k]):
            d[k] = None
    if not np.all(np.isfinite(gap)):
        d["clearance_m"] = None
    return d, text


# ---- assembly cell


class CellRobot(Args):
    model_config = ConfigDict(extra="forbid", frozen=True, protected_namespaces=())

    name: Name
    model: Literal["six_axis", "scara", "gantry", "puma560"] = "six_axis"
    xyz: Xyz = (0.0, 0.0, 0.0)
    yaw_deg: Num = _f(-360, 360, 0.0)
    home: Joints | None = Field(default=None, description="rest posture, degrees / metres")


PartXyz = Annotated[Xyz, Field(description="centre of the bottom face, metres")]


class CellPart(Args):
    name: Name
    size: tuple[
        Annotated[float, Field(ge=0.005, le=1, allow_inf_nan=False)],
        Annotated[float, Field(ge=0.005, le=1, allow_inf_nan=False)],
        Annotated[float, Field(ge=0.005, le=1, allow_inf_nan=False)],
    ]
    shape: Literal["box", "cylinder"] = "box"
    start: PartXyz
    goal: PartXyz
    start_yaw_deg: Num = _f(-360, 360, 0.0)
    goal_yaw_deg: Num = _f(-360, 360, 0.0)
    after: list[Name] = Field(default_factory=list, max_length=12)
    robot: Name | None = Field(default=None, description="empty: whichever is free and reaches it")


class CellArgs(Args):
    """An assembly cell: robots, tables and parts with a start and a goal. ``example`` runs a
    generic built-in cell instead."""

    example: Literal["two_arms", "gantry_and_arm", "scara_pair"] | None = None
    robots: list[CellRobot] = Field(default_factory=list, max_length=4)
    tables: list[BoxSpec] = Field(default_factory=list, max_length=10)
    parts: list[CellPart] = Field(default_factory=list, max_length=12)
    grip_s: Num = _f(0.05, 10, 0.3)
    robot_gap_mm: Num = _f(5, 500, 40.0, "smallest distance allowed between two robots")

    @model_validator(mode="after")
    def _either(self) -> CellArgs:
        own = bool(self.robots or self.parts or self.tables)
        if (self.example is not None) == own:
            raise ValueError("give either example or robots and parts")
        if own:
            if not self.robots or not self.parts:
                raise ValueError("a cell needs at least one robot and one part")
            for what in (self.robots, self.parts):
                names = [x.name for x in what]
                if len(set(names)) != len(names):
                    raise ValueError("names must be unique")
            known = {r.name for r in self.robots}
            if any(p.robot is not None and p.robot not in known for p in self.parts):
                raise ValueError("a part names a robot that is not in the cell")
        return self


def _example(kind: str) -> CellArgs:
    """Generic assembly cells: a base plate, two columns, a cover and pegs."""

    def part(name: str, size: Any, start: Any, goal: Any, **k: Any) -> dict[str, Any]:
        at = [round(v, 4) for v in goal]  # sums such as 0.3 + 0.03 are shown to the user
        return {"name": name, "size": size, "start": start, "goal": at, **k}

    def stack(table: float) -> list[dict[str, Any]]:
        """Goals of the plate, two columns and the cover on the middle of a table."""
        return [
            {"goal": (0, 0, table)},
            {"goal": (-0.07, 0, table + 0.03), "after": ["base plate"]},
            {"goal": (0.07, 0, table + 0.03), "after": ["base plate"]},
            {"goal": (0, 0, table + 0.11), "after": ["column A", "column B"]},
        ]

    sizes = [(0.24, 0.16, 0.03), (0.05, 0.05, 0.08), (0.05, 0.05, 0.08), (0.22, 0.14, 0.02)]
    names = ["base plate", "column A", "column B", "cover"]
    pin = {"shape": "cylinder"}
    tray = (0.5, 0.4, 0.2)
    if kind == "two_arms":
        starts = [(-0.75, 0.62, 0.2), (0.65, -0.55, 0.2), (0.85, -0.55, 0.2), (0.75, -0.70, 0.2)]
        parts = [
            part(n, s, a, **g) for n, s, a, g in zip(names, sizes, starts, stack(0.3), strict=True)
        ]
        parts += [
            part("pin 1", (0.04, 0.04, 0.05), (-0.60, 0.75, 0.2), (0, 0.30, 0.3), **pin),
            part("pin 2", (0.04, 0.04, 0.05), (0.60, -0.75, 0.2), (0, -0.30, 0.3), **pin),
        ]
        raw: dict[str, Any] = {
            "robots": [{"name": "left arm", "xyz": (-0.72, 0, 0)},
                       {"name": "right arm", "xyz": (0.72, 0, 0), "yaw_deg": 180}],
            "tables": [{"name": "table", "centre": (0, 0, 0.15), "size": (0.7, 1.2, 0.3)},
                       {"name": "left tray", "centre": (-0.75, 0.62, 0.1), "size": tray},
                       {"name": "right tray", "centre": (0.75, -0.62, 0.1), "size": tray}],
        }  # fmt: skip
    elif kind == "gantry_and_arm":
        starts = [(-0.75, 0.45, 0.3), (0.70, 0.45, 0.3), (0.85, 0.45, 0.3), (-0.75, -0.45, 0.3)]
        parts = [
            part(n, s, a, **g) for n, s, a, g in zip(names, sizes, starts, stack(0.3), strict=True)
        ]
        for x in (0, 3):
            parts[x]["robot"] = "gantry"
        pin["robot"] = "arm"
        parts += [
            part("pin 1", (0.04, 0.04, 0.05), (0.62, -0.42, 0.3), (0.30, -0.15, 0.3), **pin),
            part("pin 2", (0.04, 0.04, 0.05), (0.72, -0.42, 0.3), (0.30, 0.15, 0.3), **pin),
        ]
        raw = {
            "robots": [{"name": "gantry", "model": "gantry"},
                       {"name": "arm", "xyz": (0.72, 0, 0.3), "yaw_deg": 180}],
            "tables": [{"name": "table", "centre": (0, 0, 0.15), "size": (2.0, 1.3, 0.3)}],
        }  # fmt: skip
    else:
        tray = (0.3, 0.3, 0.1)
        parts = []
        for k in range(3):
            y = -0.07 + 0.07 * k
            parts.append(part(f"chip {k + 1}", (0.05, 0.05, 0.02), (-0.36, 0.30 + 0.08 * k, 0.1),
                              (-0.035, y, 0.12), after=["carrier"]))  # fmt: skip
            parts.append(part(f"cap {k + 1}", (0.05, 0.05, 0.02), (0.36, -0.30 - 0.08 * k, 0.1),
                              (0.035, y, 0.12), after=["carrier"]))  # fmt: skip
        parts.insert(0, part("carrier", (0.16, 0.22, 0.02), (-0.32, -0.36, 0.1), (0, 0, 0.1)))
        raw = {
            "robots": [{"name": "left SCARA", "model": "scara", "xyz": (-0.5, 0, 0),
                        "home": [100, -60, 0.05, 0]},
                       {"name": "right SCARA", "model": "scara", "xyz": (0.5, 0, 0), "yaw_deg": 180,
                        "home": [100, -60, 0.05, 0]}],
            "tables": [{"name": "bench", "centre": (0, 0, 0.05), "size": (0.5, 0.4, 0.1)},
                       {"name": "left tray", "centre": (-0.36, 0.38, 0.05), "size": tray},
                       {"name": "carrier tray", "centre": (-0.32, -0.36, 0.05), "size": tray},
                       {"name": "right tray", "centre": (0.36, -0.38, 0.05), "size": tray}],
        }  # fmt: skip
    return CellArgs.model_validate(raw | {"parts": parts})


def _cell(a: CellArgs) -> tuple[dict[str, Any], str]:
    import numpy as np

    from vector.robotics import arm
    from vector.robotics.cell import Cell, Part

    grip, gap = a.grip_s, a.robot_gap_mm
    if a.example:
        a = _example(a.example)
    robots = {}
    for r in a.robots:
        turn = arm.rot(np.array([0.0, 0.0, 1.0]), math.radians(r.yaw_deg))
        rb = arm.preset(r.model).at(arm.pose(r.xyz, turn))
        if r.home is not None:
            rb = replace(rb, home=tuple(float(v) for v in _q(rb, r.home)))
        robots[r.name] = rb
    parts = [
        Part(p.name, p.size, p.start, p.goal, math.radians(p.start_yaw_deg),
             math.radians(p.goal_yaw_deg), p.shape, tuple(p.after), p.robot)
        for p in a.parts
    ]  # fmt: skip
    cell = Cell(robots, parts, [_box(t) for t in a.tables], grip_s=grip, apart=gap / 1000)
    d = cell.run()
    for name, rb in robots.items():
        d["robots"][name]["model"] = _describe(rb)
    # what was simulated, ready to be changed and sent again
    d["cell"] = {
        "robots": [r.model_dump(mode="json") for r in a.robots],
        "tables": [t.model_dump(mode="json") for t in a.tables],
        "parts": [p.model_dump(mode="json") for p in a.parts],
        "grip_s": grip,
        "robot_gap_mm": gap,
    }
    busy = max(d["robots"], key=lambda k: d["robots"][k]["utilisation"])
    text = (
        f"{len(parts)} parts, {len(robots)} robot{'s' if len(robots) > 1 else ''}: cycle "
        f"{d['cycle_s']:.1f} s ({d['cycles_per_hour']:.0f} per hour). {busy} is busiest at "
        f"{d['robots'][busy]['utilisation']:.0%}."
    )
    if d["min_robot_gap_m"] is not None:
        text += (
            f" The robots stay at least {d['min_robot_gap_m'] * 1000:.0f} mm apart; working "
            f"together is {d['speed_up']:.2f}× as fast as one after the other."
        )
    if d["notes"]:
        text += " Note: " + "; ".join(d["notes"][:4]) + "."
    d["assumed"] = [
        "robots are drawn and checked as rounded links; grippers, cables and part tolerances are "
        "not modelled",
        "a part is held from above at its centre; it travels inside a ball around it",
        "joint speed and acceleration limits are typical values, not a maker's data",
        "schedule: each part in turn at its first collision-free start, not a proven optimum",
    ]
    return d, text


# ---- registration

Model = Callable[[Any], tuple[dict[str, Any], str]]


def _finite(x: Any) -> bool:
    if isinstance(x, float):
        return math.isfinite(x)
    if isinstance(x, dict):
        return all(map(_finite, x.values()))
    if isinstance(x, list | tuple):
        return all(map(_finite, x))
    return True


def _handler(tid: str, fn: Model, seconds: float) -> Callable[[Any, ToolContext], Awaitable[Any]]:
    def work(a: Any, stopped: Callable[[], bool]) -> tuple[dict[str, Any], str]:
        from vector.kernel import budget

        if not _BUSY.acquire(timeout=5):
            raise ToolError("busy", "two robot calculations are already running; try again")
        try:
            # ends by itself before the service gives up on it, so that the slot is free again
            with budget.limit(seconds - 10, stopped):
                data, text = fn(a)
            if not _finite(data):
                raise ValueError("these values give no finite result")
            return data, text
        finally:
            _BUSY.release()

    async def handle(a: Any, ctx: ToolContext) -> RobotOut:
        try:
            data, text = await asyncio.to_thread(work, a, ctx.cancel.is_set)
        except ImportError as exc:
            raise ToolError("unavailable", "robotics needs the scientific packages") from exc
        except MemoryError as exc:
            raise ToolError("invalid_params", "this needs too much memory") from exc
        except (ValueError, OverflowError, ZeroDivisionError, ArithmeticError) as exc:
            raise ToolError("invalid_params", str(exc) or "outside the model") from exc
        return RobotOut(tool=tid, data=data, text=f"{text} {NOTE}")

    return handle


_TOOLS: list[tuple[str, str, str, type[Args], Model, float]] = [
    ("kinematics", "Robot kinematics",
     "Forward and inverse kinematics of a serial robot (named model, DH table or URDF): tool "
     "pose, all postures found for a target, Jacobian, manipulability, singularity.",
     KinematicsArgs, _kinematics, 30.0),
    ("workspace", "Robot workspace",
     "Reach, height range and volume that a robot's tool can cover.", WorkspaceArgs,
     _workspace, 30.0),
    ("trajectory", "Robot trajectory",
     "Timed motion of a robot between two postures or to a tool pose: quintic or trapezoidal in "
     "the joints, or a straight tool line; checked against joint speed limits.",
     TrajectoryArgs, _trajectory, 30.0),
    ("plan", "Collision-free robot motion",
     "Plan a robot motion around boxes and itself (RRT-Connect), smoothed and timed.",
     PlanArgs, _plan, 60.0),
    ("cell", "Assembly-cell simulation",
     "Several robots (arms, SCARA, gantry) assemble parts together: assignment, collision-free "
     "motion, timing between robots, cycle time and utilisation. Use example for a built-in "
     "generic cell: two_arms, gantry_and_arm or scara_pair.", CellArgs, _cell, 80.0),
]  # fmt: skip


def _scope(_a: Any, _ctx: ToolContext) -> list[tuple[str, str | None]]:
    return [(CAP, None)]


def _sources(_a: Any, out: Any) -> tuple[str, str, str | None, list[str]]:
    return "tool", out.tool.replace(".", ":"), None, [out.text]


def _health(_ctx: ToolContext) -> tuple[str, list[str]]:
    from importlib.util import find_spec

    missing = [m for m in ("numpy", "scipy") if find_spec(m) is None]
    return (
        ("unavailable", [f"{m} is not installed" for m in missing])
        if missing
        else ("available", [])
    )


ARGS: dict[str, type[Args]] = {key: args for key, _, _, args, _, _ in _TOOLS}


def robotics_tools() -> list[Tool]:
    return [
        Tool(
            define(
                id=f"robot.{key}",
                name=name,
                category="engineering",
                description=description,
                input_model=args,
                output_model=RobotOut,
                capabilities=(CAP,),
                risk=0,
                side_effect="none",
                status="implemented",
                timeout_s=limit,
                version="0.3.0" if key == "workspace" else "0.2.0",
                limits=Limits(max_output_bytes=4_000_000),
                documentation="Pure computation; methods, checks and limits in docs/robotics.md.",
            ),
            args,
            RobotOut,
            _handler(f"robot.{key}", fn, limit),
            _scope,
            _sources,
            _health,
        )
        for key, name, description, args, fn, limit in _TOOLS
    ]
