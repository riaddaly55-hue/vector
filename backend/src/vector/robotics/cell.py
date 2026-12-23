"""Assembly cells: several robots move parts from where they lie to where they belong.

Each pick-and-place is planned collision-free against the fixed surroundings, then placed on a
common clock: it starts at the first moment at which its whole motion keeps clear of every robot
already scheduled (prioritised planning with start delays, Erdmann & Lozano-Pérez 1987). Every
robot rests where it stops, and resting robots count as obstacles for the others."""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np

from vector.robotics.arm import Arr, Robot, fk, ik, pose, rot
from vector.robotics.budget import check
from vector.robotics.collide import Box, Scene, between, capsules, depth, segment_box
from vector.robotics.plan import Move, plan, retime, straight

DT = 0.05  # s, the common clock for playback
FINE = 4  # clearances between robots are measured this many times per tick
TOUCH = 1e-3  # m, parts and tables may touch
EX = np.array([1.0, 0.0, 0.0])
EZ = np.array([0.0, 0.0, 1.0])


@dataclass(frozen=True)
class Part:
    """A box (or a cylinder in its box) with the centre of its bottom face at start and goal."""

    name: str
    size: tuple[float, float, float]
    start: tuple[float, float, float]
    goal: tuple[float, float, float]
    start_yaw: float = 0.0
    goal_yaw: float = 0.0
    shape: str = "box"
    after: tuple[str, ...] = ()
    robot: str | None = None

    def box(self, at_goal: bool) -> Box:
        x, y, z = self.goal if at_goal else self.start
        half = np.array(self.size) / 2
        return Box(np.array([x, y, z + half[2]]), half,
                   self.goal_yaw if at_goal else self.start_yaw, self.name,
                   self.shape == "cylinder")  # fmt: skip

    @property
    def radius(self) -> float:
        return float(np.linalg.norm(self.size)) / 2

    @property
    def ball(self) -> tuple[float, float]:
        """The ball it is carried in: radius, and centre ahead of the tool."""
        return self.radius, self.size[2] / 2


NOTHING = (0.0, 0.0)


def _between_ticks(x: Arr) -> Arr:
    """``FINE`` rows per tick; a held part counts for the whole tick at either end of it."""
    n = len(x)
    if n < 2:
        return x
    at = np.arange((n - 1) * FINE + 1) / FINE
    lo = np.minimum(at.astype(int), n - 2)
    s = (at - lo)[:, None]
    out: Arr = x[lo] * (1 - s) + x[lo + 1] * s
    return out


def _hold(x: Arr) -> Arr:
    n = len(x)
    if n < 2:
        return x
    at = np.arange((n - 1) * FINE + 1)
    a, b = x[at // FINE], x[np.minimum((at + FINE - 1) // FINE, n - 1)]
    out: Arr = np.where((a[:, :1] >= b[:, :1]), a, b)
    return out


@dataclass
class Track:
    """One robot's motion on the common clock."""

    rb: Robot
    q: list[Arr] = field(default_factory=list)  # one row per tick
    held: list[tuple[float, float]] = field(default_factory=list)  # ball of the held part
    steps: list[dict[str, Any]] = field(default_factory=list)

    @property
    def ticks(self) -> int:
        return len(self.q)

    def window(self, a: int, b: int) -> tuple[Arr, Arr]:
        """Rows a..b-1; the last pose is held for ever."""
        idx = np.minimum(np.arange(a, b), self.ticks - 1)
        return np.array(self.q)[idx], np.array(self.held)[idx]


@dataclass
class Unit:
    """One robot's motion for one part, on its own clock."""

    q: Arr
    held: Arr
    steps: list[dict[str, Any]]
    grip: int
    release: int


def _ticks(mv: Move) -> Arr:
    n = max(1, math.ceil(mv.duration / DT - 1e-9))
    # the last tick is the end; stretching by less than one tick only slows the motion
    return mv.at(np.linspace(0, mv.duration, n + 1)[1:])


class Cell:
    def __init__(
        self,
        robots: dict[str, Robot],
        parts: list[Part],
        tables: list[Box],
        *,
        lift: float = 0.10,
        grip_s: float = 0.3,
        margin: float = 0.01,
        apart: float = 0.04,
        seed: int = 0,
    ) -> None:
        self.robots, self.parts, self.tables = robots, parts, tables
        self.lift, self.grip, self.margin, self.apart, self.seed = lift, grip_s, margin, apart, seed
        self.tracks = {k: Track(r, [r.q_home], [NOTHING]) for k, r in robots.items()}
        self.placed: dict[str, int] = {}  # tick at which a part is released at its goal
        self.waits: dict[str, float] = dict.fromkeys(robots, 0.0)
        self.min_env = math.inf
        self.taken: dict[str, tuple[int, int, str]] = {}  # ticks: descent, lift; robot
        self.notes: list[str] = []
        self._grasps: dict[tuple[str, str], list[tuple[Arr, Arr, Arr, Arr]]] = {}

    # ---- the layout

    def check_layout(self) -> None:
        """Refuse parts that lie inside something; note parts that nothing holds up."""
        for goal in (False, True):
            where = "goal" if goal else "start"
            for i, p in enumerate(self.parts):
                box = p.box(goal)
                if box.centre[2] - box.half[2] < -TOUCH:
                    raise ValueError(f"the {where} of {p.name} is below the floor")
                others = [(x, x.name) for x in self.tables]
                others += [(x.box(goal), f"the {where} of {x.name}") for x in self.parts[:i]]
                for other, name in others:
                    deep = depth(box, other)
                    if deep > TOUCH:
                        raise ValueError(
                            f"the {where} of {p.name} is inside {name} ({deep * 1000:.0f} mm deep)"
                        )
                under = [0.0]
                top = replace(box, half=box.half * [1, 1, 0], centre=box.centre - EZ * box.half[2])
                for x in [*self.tables, *(k.box(goal) for k in self.parts if k.name != p.name)]:
                    high = float(x.centre[2] + x.half[2])
                    flat = replace(x, half=x.half * [1, 1, 0], centre=x.centre * [1, 1, 0])
                    probe = replace(top, centre=top.centre * [1, 1, 0])
                    solid = [replace(k, half=k.half + EZ) for k in (flat, probe)]
                    if depth(solid[0], solid[1]) > TOUCH and high <= top.centre[2] + 2e-3:
                        under.append(high)
                gap = float(top.centre[2]) - max(under)
                if gap > 2e-3:
                    self.notes.append(
                        f"nothing holds {p.name} at its {where}: it is {gap * 1000:.0f} mm above "
                        "what lies below"
                    )

    # ---- grasps

    def _down(self, xyz: Arr, yaw: float) -> Arr:
        return pose(xyz, rot(EZ, yaw) @ rot(EX, math.pi))

    def grasps(self, name: str, p: Part) -> list[tuple[Arr, Arr, Arr, Arr]]:
        """(above start, at start, above goal, at goal) postures that reach the part from above,
        for the four ways to hold a rectangle; empty when the robot cannot do it."""
        key = (name, p.name)
        if key in self._grasps:
            return self._grasps[key]
        rb, h = self.robots[name], p.size[2]
        up = EZ * max(self.lift, 1.1 * p.radius + self.margin - h / 2)
        a, b = np.array(p.start) + EZ * h, np.array(p.goal) + EZ * h
        out = []
        quarter = p.shape == "cylinder" or abs(p.size[0] - p.size[1]) < 1e-9
        for k in range(4 if quarter else 2):
            turn = k * math.pi / (2 if quarter else 1)
            above = ik(rb, self._down(a + up, p.start_yaw + turn), rb.q_home, tries=16, steps=35)
            for q0 in above["solutions"][:3]:
                q1 = ik(rb, self._down(a, p.start_yaw + turn), q0, tries=1, steps=25)["solutions"]
                if not q1 or np.max(np.abs(q1[0] - q0)) > 1.2:
                    continue
                far = ik(rb, self._down(b + up, p.goal_yaw + turn), q0, tries=16, steps=35)
                for q2 in far["solutions"][:2]:
                    q3 = ik(rb, self._down(b, p.goal_yaw + turn), q2, tries=1, steps=25)[
                        "solutions"
                    ]
                    if q3 and np.max(np.abs(q3[0] - q2)) <= 1.2:
                        out.append((q0, q1[0], q2, q3[0]))
        span = np.maximum(rb.upper - rb.lower, 1e-9)
        out.sort(key=lambda g: float(np.max(np.abs(g[2] - g[0]) / span)))
        self._grasps[key] = out[:4]
        return self._grasps[key]

    def _around(self, p: Part | None, now: int) -> list[Box]:
        """Tables and every other part, wherever it may lie from tick ``now`` on: at its start
        until it has been taken, at its goal as soon as it is scheduled to be there."""
        out = list(self.tables)
        for x in self.parts:
            if p is not None and x.name == p.name:
                continue
            if x.name in self.placed:
                out.append(x.box(True))
            if x.name not in self.taken or self.taken[x.name][1] > now:
                out.append(x.box(False))
        return out

    # ---- one pick and place

    def unit(self, name: str, p: Part, start: Arr) -> tuple[Unit | None, str]:
        rb = self.robots[name]
        around = self._around(p, self.tracks[name].ticks)
        # the part itself goes straight up and straight down
        rise = max(self.lift, 1.1 * p.radius + self.margin - p.size[2] / 2) / 2
        for goal in (False, True):
            b = p.box(goal)
            way = replace(b, centre=b.centre + EZ * rise, half=b.half + EZ * rise)
            for x in around:
                if depth(way, x) > TOUCH:
                    where = "down to its goal" if goal else "up from its start"
                    return None, f"{x.name} is in the way of {p.name} {where}"
        free = Scene(rb, [*around, p.box(False)])
        # the held part travels as a ball around the tool point's underside
        carry = Scene(rb, around, held=p.radius, held_drop=p.size[2] / 2)
        near = Scene(rb, around)
        why = f"{name} cannot reach {p.name} from above"
        for q0, q1, q2, q3 in self.grasps(name, p):
            down, back = self._line(near, q0, q1), None
            lay = self._line(near, q2, q3) if down is not None else None
            if down is None or lay is None:
                why = f"{name} has no straight approach to {p.name}"
                continue
            back = Move(down.t, down.q[::-1])
            go, info = plan(free, start, q0, self.margin, self.seed, 2)
            if go is None:
                why = f"{name} to {p.name}: {info['reason']}"
                continue
            over, info = plan(carry, q0, q2, self.margin, self.seed, 2)
            if over is None:
                why = f"{name} carrying {p.name}: {info['reason']}"
                continue
            hold = max(1, round(self.grip / DT))
            rows: list[Arr] = []
            held: list[tuple[float, float]] = []
            steps: list[dict[str, Any]] = []

            stages = [
                ("approach", _ticks(go), NOTHING),
                ("descend", _ticks(down), NOTHING),
                ("grip", np.repeat(q1[None], hold, 0), p.ball),
                ("lift", _ticks(back), p.ball),
                ("transfer", _ticks(over), p.ball),
                ("place", _ticks(lay), p.ball),
                ("release", np.repeat(q3[None], hold, 0), p.ball),
                ("retreat", _ticks(Move(lay.t, lay.q[::-1])), NOTHING),
            ]
            at = 0
            for kind, q, ball in stages:
                steps.append({"kind": kind, "part": p.name, "from": at, "to": at + len(q)})
                at += len(q)
                rows.extend(q)
                held.extend([ball] * len(q))
            ends = {x["kind"]: x["to"] for x in steps}
            for scene, move in ((free, go), (carry, over), (near, down), (near, lay)):
                self.min_env = min(self.min_env, float(scene.outside(move.q).min()))
            return Unit(np.array(rows), np.array(held), steps, ends["grip"], ends["release"]), ""
        return None, why

    def _line(self, scene: Scene, a: Arr, b: Arr) -> Move | None:
        rb = scene.rb
        path = straight(rb, a, fk(rb, b))
        if path is None or float(scene.clearance(path).min()) < 0:
            return None
        return retime(path, rb.vmax * 0.5, rb.amax * 0.5, grid=80)

    # ---- the common clock

    def _clear(self, name: str, q: Arr, held: Arr, at: int) -> int | None:
        """First tick (from 0) at which the motion comes too close to another robot, counted to
        the end of everything already scheduled; None when it never does."""
        me = self.robots[name]
        end = max([at + len(q), *(t.ticks for k, t in self.tracks.items() if k != name)])
        idx = np.minimum(np.arange(end - at), len(q) - 1)
        mine, my_ball = _between_ticks(q[idx]), _hold(held[idx])
        first = None
        for k, t in self.tracks.items():
            if k == name:
                continue
            other, ball = t.window(at, end)
            gap = between(me, mine, my_ball, t.rb, _between_ticks(other), _hold(ball))
            bad = np.flatnonzero(gap < self.apart)
            if len(bad) and (first is None or bad[0] < first):
                first = int(bad[0]) // FINE
        return first

    def _start(self, name: str, q: Arr, held: Arr, earliest: int) -> int | None:
        """The first start at or after ``earliest`` that keeps clear, waiting included."""
        track = self.tracks[name]
        now = track.ticks
        last = max(t.ticks for t in self.tracks.values()) + 1
        rest = track.q[-1]
        at = max(now, earliest)
        while at <= max(last, earliest) + 1:
            wait = np.repeat(rest[None], at - now, 0)
            rows = np.vstack([wait, q])
            balls = np.concatenate([np.zeros((at - now, 2)), held])
            hit = self._clear(name, rows, balls, now)
            if hit is None:
                return at
            if hit < at - now:  # not even waiting here is possible
                return None
            at += 4
        return None

    def _commit(self, name: str, q: Arr, held: Arr, steps: list[dict[str, Any]], at: int) -> None:
        t = self.tracks[name]
        wait = at - t.ticks
        if wait > 0:
            t.steps.append({"kind": "wait", "part": None, "from": t.ticks, "to": at})
            self.waits[name] += wait * DT
            t.q.extend([t.q[-1]] * wait)
            t.held.extend([NOTHING] * wait)
        t.steps.extend(s | {"from": s["from"] + at, "to": s["to"] + at} for s in steps)
        t.q.extend(q)
        t.held.extend(tuple(x) for x in held)

    def _home(self, name: str) -> bool:
        t = self.tracks[name]
        rb = t.rb
        if np.max(np.abs(t.q[-1] - rb.q_home)) < 1e-9:
            return True
        mv, _ = plan(
            Scene(rb, self._around(None, t.ticks)), t.q[-1], rb.q_home, self.margin, self.seed
        )
        if mv is None:
            return False
        rows = _ticks(mv)
        balls = np.zeros((len(rows), 2))
        at = self._start(name, rows, balls, 0)
        if at is None:
            return False
        step = [{"kind": "home", "part": None, "from": 0, "to": len(rows)}]
        self._commit(name, rows, balls, step, at)
        return True

    def run(self) -> dict[str, Any]:
        """Schedule every part; raises ``ValueError`` naming the part that cannot be done."""
        self.check_layout()
        todo = list(self.parts)
        names = {p.name for p in todo}
        keys = list(self.robots)
        for i, a in enumerate(keys):
            for b in keys[i + 1 :]:
                qa, ha = self.tracks[a].window(0, 1)
                qb, hb = self.tracks[b].window(0, 1)
                if between(self.robots[a], qa, ha, self.robots[b], qb, hb)[0] < self.apart:
                    raise ValueError(f"{a} and {b} are too close to each other at rest")
        for p in todo:
            if set(p.after) - names:
                raise ValueError(f"{p.name} waits for an unknown part")
        while todo:
            check()
            ready = [p for p in todo if set(p.after) <= set(self.placed)]
            if not ready:
                raise ValueError("the order of the parts is circular")
            done = False
            reasons: list[str] = []
            # the robot that is free first takes the part it can reach; parts keep their order
            for name in sorted(self.robots, key=lambda k: self.tracks[k].ticks):
                for p in ready:
                    if p.robot not in (None, name):
                        continue
                    ok, why = self._try(name, p)
                    if ok:
                        todo.remove(p)
                        done = True
                        break
                    reasons.append(why)
                if done:
                    break
            if not done:
                raise ValueError(f"no robot can do {ready[0].name}: " + "; ".join(reasons[:4]))
            for name in self.robots:  # out of the way when nothing is left for it
                if not any(p.robot in (None, name) and self.grasps(name, p) for p in todo):
                    self._home(name)
        for name in self.robots:
            self._home(name)
        return self.report()

    def _try(self, name: str, p: Part) -> tuple[bool, str]:
        why = ""
        for attempt in range(2):
            t = self.tracks[name]
            u, why = self.unit(name, p, t.q[-1])
            if u is None:
                return False, why
            # the part goes down only after the ones below it, and is taken only when they lie
            need = max((self.placed[k] for k in p.after), default=0)
            at = self._start(name, u.q, u.held, need - u.release + 1 if need else 0)
            if at is not None:
                self._commit(name, u.q, u.held, u.steps, at)
                self.placed[p.name] = at + u.release
                first = at + next(x["from"] for x in u.steps if x["kind"] == "descend")
                self.taken[p.name] = (first, at + u.grip, name)
                return True, ""
            why = f"{name} cannot keep clear of the other robots with {p.name}"
            if attempt == 0 and not self._home(name):
                break
        return False, why

    # ---- results

    def _parts_gap(self, end: int) -> float | None:
        """Check of the finished schedule: the smallest distance of any robot to any part where
        that part lies at that moment, except the one it is handling."""
        best = math.inf
        clock = np.arange(end)
        for name, t in self.tracks.items():
            q, _ = t.window(0, end)
            a, b, r, _ = capsules(t.rb, q)
            for p in self.parts:
                first, lifted, who = self.taken[p.name]
                put = self.placed[p.name]
                mine = who == name
                after = put + (lifted - first) if mine else put
                for box, when in (
                    (p.box(False), clock < (first if mine else lifted)),
                    (p.box(True), clock >= after),
                ):
                    if np.any(when):
                        gap = segment_box(a[when], b[when], box) - r
                        best = min(best, float(gap.min()))
        return best if self.parts else None

    def report(self) -> dict[str, Any]:
        end = max(t.ticks for t in self.tracks.values())
        total = (end - 1) * DT
        robots = {}
        for name, t in self.tracks.items():
            q, _ = t.window(0, end)
            tip = fk(t.rb, q)[:, :3, 3]
            busy = sum(s["to"] - s["from"] for s in t.steps if s["kind"] not in ("wait", "home"))
            v = np.abs(np.diff(q, axis=0)) / DT / t.rb.vmax if end > 1 else np.zeros((1, 1))
            robots[name] = {
                "parts": sum(s["kind"] == "grip" for s in t.steps),
                "busy_s": busy * DT,
                "wait_s": self.waits[name],
                "utilisation": busy * DT / total if total else 0.0,
                "path_m": float(np.linalg.norm(np.diff(tip, axis=0), axis=1).sum()),
                "peak_speed_share": float(v.max()),
                "steps": [
                    s | {k: round((s[k] - 1) * DT, 3) for k in ("from", "to")} for s in t.steps
                ],
                "q": np.round(q, 4).tolist(),
            }  # fmt: skip
        gaps: list[Arr] = []
        closest = math.inf
        keys = list(self.tracks)
        for i, a in enumerate(keys):
            for b in keys[i + 1 :]:
                qa, ha = self.tracks[a].window(0, end)
                qb, hb = self.tracks[b].window(0, end)
                fine = between(self.robots[a], _between_ticks(qa), _hold(ha), self.robots[b],
                               _between_ticks(qb), _hold(hb))  # fmt: skip
                closest = min(closest, float(fine.min()))
                gaps.append(fine[::FINE])
        gap = np.min(gaps, 0) if gaps else None
        clash = self._parts_gap(end)
        moves = []
        for name, t in self.tracks.items():
            for s in t.steps:
                if s["kind"] == "grip":
                    moves.append({"part": s["part"], "robot": name, "taken_s": (s["to"] - 1) * DT,
                                  "placed_s": (self.placed[s["part"]] - 1) * DT})  # fmt: skip
        moves.sort(key=lambda m: m["placed_s"])
        # one robot at a time: the same motions, the way home included, without waiting
        work = sum((s["to"] - s["from"]) * DT for t in self.tracks.values() for s in t.steps
                   if s["kind"] != "wait")  # fmt: skip
        return {
            "cycle_s": total,
            "cycles_per_hour": 3600 / total if total else 0.0,
            "one_robot_at_a_time_s": work,
            "speed_up": work / total if total else 1.0,
            "robots": robots,
            "moves": moves,
            "min_robot_gap_m": closest if gaps else None,
            "robot_gap_m": np.round(gap, 4).tolist() if gap is not None else None,
            "min_obstacle_gap_m": self.min_env,
            "min_part_gap_m": clash,
            "notes": self.notes,
            "dt_s": DT,
        }
