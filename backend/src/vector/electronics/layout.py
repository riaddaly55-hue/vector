"""Places the parts of a board and routes its nets on a grid (numpy).

Ground is a filled area on the lower side: pads on top reach it through vias, traces of other nets
prefer the upper side, so that the area stays whole."""

from __future__ import annotations

import heapq
import itertools
import math
import random
from dataclasses import dataclass, field
from typing import Any

from vector.electronics import board as B

GRID = 0.25
CLEAR = B.CLEAR + 0.03  # a slanting trace comes nearer between two points of the grid
ROOM = 0.55  # around every part
HOLE = 3.2  # mounting holes for M3
CORNER = 7.0  # kept free of parts at every corner


@dataclass
class Routed:
    size: tuple[float, float]
    items: list[B.Item]
    lines: dict[str, list[tuple[int, list[tuple[float, float]], float]]] = field(
        default_factory=dict
    )  # net: layer (0 top), points, width
    vias: dict[str, list[tuple[float, float]]] = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)


def place(items: list[B.Item], size: tuple[float, float], seed: int) -> bool:
    """Annealing: short nets, no overlaps, terminals at the edges. True when nothing overlaps."""
    rng = random.Random(seed)  # noqa: S311 - a layout, not a secret
    w, h = size
    plugs = [i for i in items if i.foot.look == "plug"]
    others = [i for i in items if i.foot.look != "plug"]
    for k, p in enumerate(plugs):
        p.turn = 3 if k % 2 == 0 else 1
        side = plugs[k % 2 :: 2]
        n = side.index(p)
        p.x = 5.5 if k % 2 == 0 else w - 5.5
        p.y = h * (n + 1) / (len(side) + 1)
    for p in others:
        p.x, p.y, p.turn = rng.uniform(9, w - 9), rng.uniform(3, h - 3), rng.randrange(4)
    nets: dict[str, list[tuple[int, str]]] = {}
    for n, it in enumerate(items):
        for pin, net in it.nets.items():
            nets.setdefault(net, []).append((n, pin))
    nets = {k: v for k, v in nets.items() if len(v) > 1}
    of: list[list[str]] = [[k for k in dict.fromkeys(it.nets.values()) if k in nets]
                           for it in items]  # fmt: skip
    boxes = [it.box(ROOM) for it in items]
    spots = [{p.pin: (x, y) for p, x, y, _, _ in it.pads()} for it in items]
    corners = [(a, b, a + CORNER, b + CORNER) for a in (0.0, w - CORNER) for b in (0.0, h - CORNER)]

    def length(net: str) -> float:
        xy = [spots[n][pin] for n, pin in nets[net]]
        x, y = [p[0] for p in xy], [p[1] for p in xy]
        return (max(x) - min(x) + max(y) - min(y)) * (0.3 if net == "0" else 1.0)

    def over(n: int) -> float:
        a = boxes[n]
        out = max(0.0, 0.3 - a[0]) + max(0.0, 0.3 - a[1])
        out += max(0.0, a[2] - w + 0.3) + max(0.0, a[3] - h + 0.3)
        total = 30 * out
        for m, b in enumerate([*boxes, *corners]):
            if m != n:
                dx, dy = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
                if dx > 0 and dy > 0:
                    total += 8 + 10 * min(dx, dy)
        return total

    def renew(n: int) -> None:
        boxes[n] = items[n].box(ROOM)
        spots[n] = {p.pin: (x, y) for p, x, y, _, _ in items[n].pads()}

    every = 700 * max(6, len(items))
    hot = (w + h) / 4
    for step in range(every):
        n = rng.randrange(len(items))
        it = items[n]
        share = 1 - step / every
        reach = max(0.5, hot * share)
        old = it.x, it.y, it.turn
        before = over(n) + sum(length(k) for k in of[n])
        swap = None
        if it.foot.look == "plug":
            it.y += rng.uniform(-reach, reach)
        elif rng.random() < 0.15 and len(others) > 1:
            swap = items.index(rng.choice(others))
            if swap == n:
                continue
            two = items[swap]
            both = set(of[n]) | set(of[swap])
            before = over(n) + over(swap) + sum(length(k) for k in both)
            it.x, it.y, two.x, two.y = two.x, two.y, it.x, it.y
            renew(swap)
        elif rng.random() < 0.25:
            it.turn = rng.randrange(4)
        else:
            it.x += rng.uniform(-reach, reach)
            it.y += rng.uniform(-reach, reach)
        renew(n)
        if swap is None:
            after = over(n) + sum(length(k) for k in of[n])
        else:
            after = over(n) + over(swap) + sum(length(k) for k in both)
        heat = max(1e-3, 6 * share**2)
        if after > before and rng.random() >= math.exp((before - after) / heat):
            if swap is not None:
                two.x, two.y = it.x, it.y
                renew(swap)
            it.x, it.y, it.turn = old
            renew(n)
    return all(over(n) < 1e-6 for n in range(len(items)))


class Router:
    def __init__(self, size: tuple[float, float], items: list[B.Item]) -> None:
        import numpy as np

        self.np = np
        self.nx, self.ny = round(size[0] / GRID) + 1, round(size[1] / GRID) + 1
        self.x = np.arange(self.nx)[:, None] * GRID
        self.y = np.arange(self.ny)[None, :] * GRID
        self.size = size
        self.out = Routed(size, items)
        # least distance to copper of every net, for both layers; to every plated hole
        self.near: dict[str, Any] = {}
        self.pads: dict[str, list[tuple[float, float, float, float, bool]]] = {}
        self.holes = np.full((self.nx, self.ny), 99.0)
        for it in items:
            for p, x, y, w, h in it.pads():
                net = it.nets.get(p.pin, f"~{it.name}.{p.pin}")
                self.pads.setdefault(net, []).append((x, y, w, h, p.drill > 0))
                d = np.hypot(np.maximum(np.abs(self.x - x) - w / 2, 0),
                             np.maximum(np.abs(self.y - y) - h / 2, 0))  # fmt: skip
                for layer in (0, 1) if p.drill else (0,):
                    self._add(net, layer, d)
                if p.drill:
                    self._hole(x, y, p.drill)
        rim = np.minimum(np.minimum(self.x, size[0] - self.x), np.minimum(self.y, size[1] - self.y))
        self.rim = rim - B.EDGE + CLEAR  # as if other copper lay there
        for x, y in mounts(size):
            d = np.hypot(self.x - x, self.y - y) - HOLE / 2 - 1.5 + CLEAR  # room for the screw head
            self.rim = np.minimum(self.rim, d)
            self._hole(x, y, HOLE)

    def _add(self, net: str, layer: int, d: Any) -> None:
        np = self.np
        if net not in self.near:
            self.near[net] = np.full((2, self.nx, self.ny), 99.0)
        self.near[net][layer] = np.minimum(self.near[net][layer], d)

    def _hole(self, x: float, y: float, drill: float) -> None:
        self.holes = self.np.minimum(self.holes, self.np.hypot(self.x - x, self.y - y) - drill / 2)

    def _others(self, net: str) -> Any:
        np = self.np
        out = np.broadcast_to(self.rim, (2, self.nx, self.ny)).copy()
        for k, d in self.near.items():
            if k != net:
                np.minimum(out, d, out=out)
        return out

    def line(self, net: str, layer: int, points: list[tuple[float, float]], width: float) -> None:
        np = self.np
        self.out.lines.setdefault(net, []).append((layer, points, width))
        for a, b in itertools.pairwise(points):
            dx, dy = b[0] - a[0], b[1] - a[1]
            n = dx * dx + dy * dy
            t = 0.0 if n == 0 else np.clip(((self.x - a[0]) * dx + (self.y - a[1]) * dy) / n, 0, 1)
            d = np.hypot(self.x - a[0] - t * dx, self.y - a[1] - t * dy) - width / 2
            self._add(net, layer, d)

    def via(self, net: str, x: float, y: float) -> None:
        self.out.vias.setdefault(net, []).append((x, y))
        d = self.np.hypot(self.x - x, self.y - y) - B.VIA / 2
        self._add(net, 0, d)
        self._add(net, 1, d)
        self._hole(x, y, B.VIA_DRILL)

    def cell(self, x: float, y: float) -> tuple[int, int]:
        return round(x / GRID), round(y / GRID)

    def connect(self, net: str, width: float) -> bool:
        """All pads of a net, nearest first, as one tree."""
        pads = sorted(self.pads[net], key=lambda p: p[0])
        done, left = [pads[0]], pads[1:]
        while left:
            other = self._others(net)
            free = other >= width / 2 + CLEAR
            vias = self._vias(other)
            starts = {(0, *self.cell(p[0], p[1])) for p in done}
            starts |= {(1, *self.cell(p[0], p[1])) for p in done if p[4]}
            for layer, points, _ in self.out.lines.get(net, []):
                starts |= {(layer, *self.cell(*q)) for q in points}
            for v in self.out.vias.get(net, []):
                starts |= {(0, *self.cell(*v)), (1, *self.cell(*v))}
            goals = {}
            for i, p in enumerate(left):
                for layer in (0, 1) if p[4] else (0,):
                    goals[(layer, *self.cell(p[0], p[1]))] = i
            path = self._search(free, vias, starts, goals)
            if path is None:
                return False
            hit = left.pop(goals[path[-1]])
            self._keep(net, path, width, done, hit)
            done.append(hit)
        return True

    def _vias(self, other: Any) -> Any:
        return ((other.min(axis=0) >= B.VIA / 2 + CLEAR)
                & (self.holes >= B.VIA_DRILL / 2 + 0.3))  # fmt: skip

    def _keep(self, net: str, path: list[tuple[int, int, int]], width: float, done: list[Any],
              hit: Any) -> None:  # fmt: skip
        run: list[tuple[float, float]] = []
        layer = path[0][0]

        def end(p: tuple[int, int, int], pads: list[Any]) -> tuple[float, float] | None:
            return next(((q[0], q[1]) for q in pads if self.cell(q[0], q[1]) == p[1:]
                         and (p[0] == 0 or q[4])), None)  # fmt: skip

        if first := end(path[0], done):
            run.append(first)
        for p in path:
            at = p[1] * GRID, p[2] * GRID
            if p[0] != layer:
                if len(run) > 1:
                    self.line(net, layer, _straight(run), width)
                self.via(net, *at)
                run, layer = [], p[0]
            run.append(at)
        if last := end(path[-1], [hit]):
            run.append(last)
        if len(run) > 1:
            self.line(net, layer, _straight(run), width)

    def _search(self, free: Any, vias: Any, starts: set[Any], goals: Any,
                far: Any = None) -> list[tuple[int, int, int]] | None:  # fmt: skip
        """Shortest way on both layers. The lower layer costs more, a via like 6 mm."""
        nx, ny = self.nx, self.ny
        ok = free.reshape(-1).tolist()
        may = vias.reshape(-1).tolist()
        plane = nx * ny
        aim = {k[0] * plane + k[1] * ny + k[2]: k for k in goals} if goals else {}
        best = {}
        back: dict[int, int] = {}
        heap = []
        for s in starts:
            i = s[0] * plane + s[1] * ny + s[2]
            best[i] = 0.0
            heap.append((0.0, i))
        heapq.heapify(heap)
        steps = [(ny, 1.0), (-ny, 1.0), (1, 1.0), (-1, 1.0), (ny + 1, 1.4142), (ny - 1, 1.4142),
                 (1 - ny, 1.4142), (-ny - 1, 1.4142)]  # fmt: skip
        shut = set()
        while heap:
            cost, i = heapq.heappop(heap)
            if i in shut:
                continue
            shut.add(i)
            flat = i % plane
            if i in aim or (far is not None and i < plane and may[flat] and far[flat]):
                way = [i]
                while way[-1] in back:
                    way.append(back[way[-1]])
                return [(k // plane, k % plane // ny, k % plane % ny) for k in reversed(way)]
            low = i >= plane
            for d, c in steps:
                j = i + d
                if 0 <= j < 2 * plane and (ok[j] or j in aim) and j not in shut:
                    new = cost + c * (3.0 if low else 1.0)
                    if new < best.get(j, 1e18):
                        best[j], back[j] = new, i
                        heapq.heappush(heap, (new, j))
            if may[flat]:
                j = flat if low else flat + plane
                if ok[j] and cost + 24 < best.get(j, 1e18):
                    best[j], back[j] = cost + 24, i
                    heapq.heappush(heap, (cost + 24, j))
        return None

    def ground(self, width: float, count: dict[tuple[float, float], int]) -> list[str]:
        """Every ground pad without a hole gets its vias to the area below."""
        np = self.np
        lost = []
        for p in self.pads.get("0", []):
            if p[4]:
                continue
            w = min(width, p[2], p[3])
            for n in range(count.get((p[0], p[1]), 1)):
                other = self._others("0")
                free = other >= w / 2 + CLEAR
                free[1] = False
                gap = np.hypot(np.maximum(np.abs(self.x - p[0]) - p[2] / 2, 0),
                               np.maximum(np.abs(self.y - p[1]) - p[3] / 2, 0))  # fmt: skip
                away = (gap >= B.VIA / 2 + 0.1).reshape(-1).tolist()
                path = self._search(free, self._vias(other), {(0, *self.cell(p[0], p[1]))}, None,
                                    away)  # fmt: skip
                if path is None:
                    if n == 0:
                        lost.append("0")
                    break
                at = path[-1][1] * GRID, path[-1][2] * GRID
                run = [(p[0], p[1]), *((q[1] * GRID, q[2] * GRID) for q in path)]
                self.line("0", 0, _straight(run), w)
                self.via("0", *at)
        return lost


def mounts(size: tuple[float, float]) -> list[tuple[float, float]]:
    return [(x, y) for x in (3.6, size[0] - 3.6) for y in (3.6, size[1] - 3.6)]


def _straight(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for p in points:
        if out and math.dist(p, out[-1]) < 1e-9:
            continue
        if len(out) > 1:
            (ax, ay), (bx, by) = out[-2], out[-1]
            turn = (bx - ax) * (p[1] - by) - (by - ay) * (p[0] - bx)
            if abs(turn) < 1e-9 and (bx - ax) * (p[0] - bx) + (by - ay) * (p[1] - by) > 0:
                out.pop()
        out.append(p)
    return out if len(out) > 1 else [*out, *out]


def route(items: list[B.Item], size: tuple[float, float], widths: dict[str, float],
          vias: dict[tuple[float, float], int]) -> Routed:  # fmt: skip
    """Ground first, then the nets from short to long; what fails goes first in the next round."""
    span: dict[str, float] = {}
    first = Router(size, items)
    for net, pads in first.pads.items():
        if net != "0" and len(pads) > 1:
            x, y = [p[0] for p in pads], [p[1] for p in pads]
            span[net] = max(x) - min(x) + max(y) - min(y)
    order = sorted(span, key=lambda n: span[n])
    best: Routed | None = None
    for _ in range(6):
        r = Router(size, items)
        missing = r.ground(max(B.NARROW, widths.get("0", 0.5)), vias)
        for net in order:
            want = widths.get(net, 0.4)
            pads = r.pads[net]
            want = min([want, *(min(p[2], p[3]) for p in pads)])
            tries = [want, want * 0.7, want * 0.5, B.NARROW]
            for w in dict.fromkeys(round(max(B.NARROW, t), 3) for t in tries):
                lines, holes = r.out.lines.pop(net, None), r.out.vias.pop(net, None)
                if lines or holes:  # a try that did not reach all pads
                    r = _again(r, net)
                if r.connect(net, w):
                    break
            else:
                missing.append(net)
        r.out.missing = missing
        if best is None or len(missing) < len(best.missing):
            best = r.out
        if not missing:
            return r.out
        bad = [n for n in missing if n != "0"]
        order = bad + [n for n in order if n not in bad]
    assert best is not None
    return best


def _again(old: Router, net: str) -> Router:
    """The same board without the copper of one net."""
    r = Router(old.size, old.out.items)
    for n, lines in old.out.lines.items():
        for layer, points, width in lines:
            r.line(n, layer, points, width)
    for n, spots in old.out.vias.items():
        for x, y in spots:
            r.via(n, x, y)
    return r
