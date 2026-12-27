"""circuit.board: a two-layer board for a simulated circuit, with Gerber and drill files.

The finished files are read again and checked on their own: every net in one piece, no two nets
touching, distances, edge, rings around holes, warming of the traces."""

from __future__ import annotations

import itertools
import json
import math
import zipfile
from typing import Any

from vector.electronics import board as B
from vector.electronics import circuit as C
from vector.electronics import layout as L
from vector.electronics.spec import BoardSpec, CircuitSpec
from vector.forge.catalog import JobContext, Operation, OperationError
from vector.forge.ops.circuit import _check, label, op_circuit

AMPS_VIA = 1.0
SPOKE = 0.8


def _currents(items: list[B.Item], stress: dict[str, dict[str, Any]]) -> dict[str, float]:
    """The most a branch of a net can carry: half the sum of what its pins carry."""
    out: dict[str, float] = {}
    for it in items:
        i = stress.get(it.name, {}).get("amps_rms", 0.0)
        for pin, net in it.nets.items():
            if it.foot.look == "tab" and pin == "G":
                continue  # a gate carries only short pulses
            out[net] = out.get(net, 0.0) + i / 2
    for it in items:  # an added terminal carries what its load would: unknown, the traces there
        for net in it.nets.values():  # are made for the net
            out.setdefault(net, 0.0)
    return out


def rise(amps: float, width: float, ounce: float) -> float:
    """IPC-2221 the other way round: warming of an outer trace."""
    if amps <= 0:
        return 0.0
    area = width / 0.0254 * 1.378 * ounce
    return float((amps / (0.048 * area**0.725)) ** (1 / 0.44))


def op_board(args: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
    spec = BoardSpec.model_validate(args.get("board") or {})
    try:
        parts = C.parse(spec.circuit)
    except C.CircuitError as exc:
        raise OperationError("invalid_spec", str(exc)) from exc
    if ideal := [p.name for p in parts if p.kind == "S"]:
        raise OperationError(
            "invalid_spec", f"{ideal[0]} is an ideal switch, not a part to solder: for a board "
            "use a transistor, for example 'M1 drain gate source nmos_logic'")  # fmt: skip
    sim = CircuitSpec(circuit=spec.circuit, end_s=spec.end_s, output=spec.output)
    run = op_circuit({"circuit": sim.model_dump()}, ctx)
    stress = {r["name"]: r for r in run["stress"]}
    watts = {n: abs(r["watts"]) for n, r in stress.items()}
    try:
        items = B.items(parts, run["output"], watts)
    except ValueError as exc:
        raise OperationError("invalid_spec", str(exc)) from exc
    texts = {p.name: label(p) for p in parts}
    for it in items:
        it.label = texts.get(it.name, it.label)
        look, volts = it.foot.look, stress.get(it.name, {}).get("volts", 0.0)
        it.marks = (
            {"K": "|"} if "K" in it.nets
            else {"1" if volts >= 0 else "2": "+"} if look == "can"
            else {"1": "."} if look in ("ic", "plug") else {"G": "."} if look == "tab" else {}
        )  # fmt: skip
    amps = _currents(items, stress)
    widths = {
        n: min(B.WIDE, max(0.4, B.trace_width(a, spec.rise_k / 2, spec.copper_oz)))
        for n, a in amps.items()
    }

    area = sum((b[2] - b[0]) * (b[3] - b[1]) for b in (i.box(L.ROOM) for i in items))
    plugs = [i for i in items if i.foot.look == "plug"]
    tall = [sum(i.foot.body[0] + 1.5 for i in plugs[k::2]) + 2 * L.CORNER for k in (0, 1)]
    done, grow = None, 1.0
    for attempt in range(5):
        room = (area * 2.0 + 4 * L.CORNER**2) * grow
        h = max(25.0, *tall, math.sqrt(room / 1.4))
        w = max(35.0, room / h)
        size = float(math.ceil(w)), float(math.ceil(h))
        if max(size) > 250:
            raise OperationError("too_large", "the board would be longer than 250 mm")
        if L.place(items, size, spec.seed + 100 * attempt):
            need = {(x, y): max(1, math.ceil(stress.get(i.name, {}).get("amps_rms", 0) / AMPS_VIA))
                    for i in items for p, x, y, _, _ in i.pads()}  # fmt: skip
            got = L.route(items, size, widths, need)
            if done is None or len(got.missing) < len(done.missing):
                done = got
                kept = [(i.x, i.y, i.turn) for i in items]
            if not got.missing:
                break
        grow *= 1.2
    if done is None:
        raise OperationError("no_layout", "the parts could not be placed without overlaps")
    for it, (x, y, t) in zip(items, kept, strict=True):
        it.x, it.y, it.turn = x, y, t
    done.items = items

    files, pour = _files(done)
    with zipfile.ZipFile("gerbers.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(zipfile.ZipInfo(name, (2020, 1, 1, 0, 0, 0)), text)
    ctx.keep("gerbers.zip")
    ctx.keep("parts.csv")
    with open("parts.csv", "w", encoding="utf-8") as fh:
        fh.write("name,value,footprint,x_mm,y_mm,turn_deg\n")
        for it in items:
            fh.write(f"{it.name},{it.label},{it.foot.name},{it.x:.2f},{it.y:.2f},{it.turn * 90}\n")

    with zipfile.ZipFile("gerbers.zip") as z:
        back = {n: z.read(n).decode("ascii") for n in z.namelist()}
    checks, nets = _verify(back, done, amps, stress, spec)
    checks += [{**c, "name": f"circuit_{c['name']}"} for c in run["checks"]]
    picture = {
        "size": size if done.size == size else done.size,
        "items": [{"name": i.name, "label": i.label, "look": i.foot.look, "foot": i.foot.name,
                   "body": i.foot.body, "x": i.x, "y": i.y, "turn": i.turn,
                   "pads": [[x, y, w, h, p.drill, p.round, i.nets.get(p.pin, "")]
                            for p, x, y, w, h in i.pads()]} for i in items],
        "lines": [[n, layer, width, points] for n, ls in done.lines.items()
                  for layer, points, width in ls],
        "vias": [[n, x, y] for n, vs in done.vias.items() for x, y in vs],
        "pour": pour, "holes": L.mounts(done.size), "drill": L.HOLE, "via": [B.VIA, B.VIA_DRILL],
    }  # fmt: skip
    with open("board.json", "w", encoding="utf-8") as fh:
        json.dump(picture, fh, separators=(",", ":"))
    ctx.keep("board.json")
    return {
        "size_mm": list(done.size), "parts": len(items), "nets": nets, "missing": done.missing,
        "vias": sum(map(len, done.vias.values())),
        "track_mm": sum(math.dist(a, b) for ls in done.lines.values() for _, p, _ in ls
                        for a, b in itertools.pairwise(p)),
        "files": sorted(files), "measured": run.get("measured"), "output": run["output"],
        "bom": _bom(items),
        "checks": checks, "verified": all(c["status"] == "passed" for c in checks),
        "assumed": [
            *run["assumed"],
            f"1.6 mm board, {spec.copper_oz:g} oz copper, holes plated; warming of the traces by "
            "IPC-2221, still air",
            "traces into the ground area are short: their heat flows along the copper into it; the "
            "area itself is not calculated",
            "printed marks: + capacitor, bar cathode, dot pin 1 or gate",
            "not checked: interference, resistance and inductance of the traces, heat of the parts "
            "on the board; an ideal source becomes a terminal",
        ],
    }  # fmt: skip


def _bom(items: list[B.Item]) -> list[dict[str, Any]]:
    out: dict[tuple[str, str], list[str]] = {}
    for i in items:
        out.setdefault((i.label, i.foot.name), []).append(i.name)
    return [{"value": v, "footprint": f, "names": n, "count": len(n)}
            for (v, f), n in out.items()]  # fmt: skip


def _files(r: L.Routed) -> tuple[dict[str, str], Any]:
    from shapely import simplify
    from shapely.geometry import LineString, Point, Polygon, box
    from shapely.ops import unary_union

    w, h = r.size
    copper = B.Copper(), B.Copper()
    mask = B.Copper(), B.Copper()
    holes: list[tuple[float, float, float]] = []
    keep: list[Any] = []  # what the ground area must stay away from
    own: list[Any] = []
    rings: list[Any] = []
    for it in r.items:
        for p, x, y, a, b in it.pads():
            net = it.nets.get(p.pin, "")
            for layer in (0, 1) if p.drill else (0,):
                copper[layer].pads.append((x, y, a, b, p.round))
                m = 2 * B.MASK
                mask[layer].pads.append((x, y, a + m, b + m, p.round))
            if p.drill:
                holes.append((x, y, p.drill))
                shape = Point(x, y).buffer(a / 2) if p.round and a == b else box(
                    x - a / 2, y - b / 2, x + a / 2, y + b / 2)  # fmt: skip
                if net == "0":  # four spokes, so that it can be soldered
                    rings.append(shape.buffer(0.4))
                    reach = max(a, b) / 2 + 0.8
                    for dx, dy in ((reach, 0), (0, reach)):
                        line = [(x - dx, y - dy), (x + dx, y + dy)]
                        own.append(LineString(line).buffer(SPOKE / 2, cap_style="flat"))
                else:
                    keep.append(shape.buffer(B.CLEAR + 0.05))
    for net, lines in r.lines.items():
        for layer, points, width in lines:
            copper[layer].lines.append((points, width))
            if layer == 1 and net != "0":
                keep.append(LineString(points).buffer(width / 2 + B.CLEAR + 0.05))
    for net, spots in r.vias.items():
        for x, y in spots:
            holes.append((x, y, B.VIA_DRILL))
            for layer in (0, 1):
                copper[layer].pads.append((x, y, B.VIA, B.VIA, True))
            if net != "0":
                keep.append(Point(x, y).buffer(B.VIA / 2 + B.CLEAR + 0.05))
    for x, y in L.mounts(r.size):
        keep.append(Point(x, y).buffer(L.HOLE / 2 + 1.0))
    pour = []
    if any("0" in it.nets.values() for it in r.items):
        block = box(B.EDGE, B.EDGE, w - B.EDGE, h - B.EDGE)
        spokes = unary_union(own) if own else Polygon()
        whole = block.difference(unary_union(rings)) if rings else block
        whole = whole.union(spokes).intersection(block).difference(unary_union(keep))
        whole = simplify(whole.buffer(-0.12).buffer(0.12), 0.01)  # no slivers
        touch = [Point(x, y) for x, y, _ in holes]
        for g in getattr(whole, "geoms", [whole]):
            if g.area > 2 and any(g.distance(t) < 1.4 for t in touch):
                loops = [list(g.exterior.coords)[:-1], [list(i.coords)[:-1] for i in g.interiors]]
                pour.append(loops)
                copper[1].areas.append((loops[0], loops[1]))
    ink = B.Copper()
    bare = unary_union([box(x - a / 2 - 0.1, y - b / 2 - 0.1, x + a / 2 + 0.1, y + b / 2 + 0.1)
                        for x, y, a, b, _ in mask[0].pads])  # fmt: skip
    for it in r.items:
        a, b = it._half(0), it._half(1)
        frame = [(it.x - a, it.y - b), (it.x + a, it.y - b), (it.x + a, it.y + b),
                 (it.x - a, it.y + b), (it.x - a, it.y - b)]  # fmt: skip
        up = it.box()[3] + 0.9 if b < 2 else it.y
        for line in [frame, *it.signs(), *B.words(it.name, it.x, min(up, h - 1.0))]:
            left = LineString(line).difference(bare)
            for g in getattr(left, "geoms", [left]):
                if g.length > 0.15:
                    ink.lines.append((list(g.coords), 0.15))
    rim = B.Copper(lines=[([(0, 0), (w, 0), (w, h), (0, h), (0, 0)], 0.1)])
    return {
        "board-F_Cu.gbr": B.gerber(copper[0], "copper top"),
        "board-B_Cu.gbr": B.gerber(copper[1], "copper bottom"),
        "board-F_Mask.gbr": B.gerber(mask[0], "solder mask top (openings)"),
        "board-B_Mask.gbr": B.gerber(mask[1], "solder mask bottom (openings)"),
        "board-F_Silkscreen.gbr": B.gerber(ink, "print top"),
        "board-Edge_Cuts.gbr": B.gerber(rim, "edge"),
        "board-PTH.drl": B.drill(holes),
        "board-NPTH.drl": B.drill([(x, y, L.HOLE) for x, y in L.mounts(r.size)]),
    }, pour  # fmt: skip


def _earth(r: L.Routed, stress: dict[str, Any], ounce: float) -> tuple[float, float, float]:
    """Warmest of the short traces from the pads into the ground area: K, width, current."""
    worst = (0.0, 0.0, 0.0)
    for _, points, width in r.lines.get("0", []):
        near = min(((math.dist((x, y), end), it.name) for it in r.items
                    for p, x, y, _, _ in it.pads() if it.nets.get(p.pin) == "0"
                    for end in (points[0], points[-1])), default=(0.0, ""))  # fmt: skip
        a = stress.get(near[1], {}).get("amps_rms") or max(
            (s.get("amps_rms", 0.0) for s in stress.values()), default=0.0)  # fmt: skip
        long = sum(math.dist(p, q) for p, q in itertools.pairwise(points))
        warm = min(rise(a, width, ounce), B.stub_rise(a, width, long, ounce))
        worst = max(worst, (warm, width, a))
    return worst


def _verify(files: dict[str, str], r: L.Routed, amps: dict[str, float], stress: dict[str, Any],
            spec: BoardSpec) -> tuple[list[dict[str, str]], list[dict[str, Any]]]:  # fmt: skip
    """Only the finished files count as copper here; from the circuit come the pins and nets."""
    from shapely import STRtree
    from shapely.geometry import Point

    sides = [B.read_gerber(files[f"board-{s}_Cu.gbr"]) for s in "FB"]
    pieces = [(k, g) for k, s in enumerate(sides) for g in getattr(s, "geoms", [s])
              if not g.is_empty]  # fmt: skip
    shapes = [g for _, g in pieces]
    tree = STRtree(shapes)
    group = list(range(len(pieces)))

    def root(i: int) -> int:
        while group[i] != i:
            group[i] = group[group[i]]
            i = group[i]
        return i

    holes = B.read_drill(files["board-PTH.drl"])
    ring = 9.0
    for x, y, d in holes:
        wall = Point(x, y).buffer(d / 2, 32)
        hit = [int(i) for i in tree.query(wall, predicate="intersects")]
        for i in hit[1:]:
            group[root(i)] = root(hit[0])
        for k in (0, 1):
            here = [shapes[i] for i in hit if pieces[i][0] == k]
            ring = min(ring, here[0].exterior.distance(Point(x, y)) - d / 2 if here else 0.0)
    where: dict[str, set[int]] = {}
    for it in r.items:
        for p, x, y, _, _ in it.pads():
            hit = [i for i in tree.query(Point(x, y), predicate="intersects")
                   if p.drill or pieces[i][0] == 0]  # fmt: skip
            net = it.nets.get(p.pin, f"{it.name}.{p.pin} (free)")
            where.setdefault(net, set()).update(root(int(i)) for i in hit)
            if not hit:
                where[net].add(-1)
    open_ = [n for n, g in where.items() if len(g) != 1]
    owner: dict[int, str] = {}
    shorts = set()
    for n, g in where.items():
        for i in g:
            if owner.setdefault(i, n) != n:
                shorts.add(f"{owner[i]} and {n}")
    gap, spot = 9.0, ""
    for i, (side, g) in enumerate(pieces):
        for j in tree.query(g.buffer(0.6), predicate="intersects"):
            if j > i and pieces[j][0] == side and root(i) != root(int(j)):
                d = g.distance(shapes[j])
                if d < gap:
                    names = [owner.get(root(k), "copper without a net") for k in (i, int(j))]
                    gap, spot = d, f" between {names[0]} and {names[1]}"
    w, h = r.size
    rim = min(min(b[0], b[1], w - b[2], h - b[3]) for b in (g.bounds for g in shapes))
    for x, y, d in B.read_drill(files["board-NPTH.drl"]):
        near = min(g.distance(Point(x, y)) for g in shapes) - d / 2
        rim = min(rim, near)
    apart = min((math.dist(a[:2], b[:2]) - (a[2] + b[2]) / 2 for i, a in enumerate(holes)
                 for b in holes[:i]), default=9.0)  # fmt: skip

    nets: list[dict[str, Any]] = []
    hot: list[str] = []
    most = 0.0
    for n in where:
        if n.endswith("(free)"):
            continue
        thin = min((x[2] for x in r.lines.get(n, [])), default=None)
        warm, load = 0.0, amps.get(n, 0.0)
        if n == "0":  # the net's current spreads over the area; each stub has that of its part
            warm, wide, load = _earth(r, stress, spec.copper_oz)
            thin_here = wide
        elif thin:
            warm, thin_here = rise(load, thin, spec.copper_oz), thin
        most = max(most, warm)
        if warm > spec.rise_k:
            hot.append(f"{n} {warm:.0f} K at {thin_here:.2f} mm and {load:.2g} A")
        nets.append({"net": n, "amps": amps.get(n, 0.0), "width_mm": thin, "rise_k": warm,
                     "track_mm": sum(math.dist(a, b) for _, p, _ in r.lines.get(n, [])
                                     for a, b in itertools.pairwise(p))})  # fmt: skip
    return [
        _check("connected", not open_, f"not in one piece: {', '.join(open_)}"[:300] if open_ else
               f"all {len(nets)} nets are in one piece in the finished files"),
        _check("no_shorts", not shorts, f"touching: {'; '.join(sorted(shorts))}"[:300] if shorts
               else "no two nets touch"),
        _check("clearance", gap >= B.CLEAR - 0.005,
               f"least distance of copper {gap:.3f} mm{spot}, needed {B.CLEAR} mm"),
        _check("edge", rim >= B.EDGE - 0.005,
               f"copper stays {rim:.2f} mm from the edge and the screw holes, needed {B.EDGE} mm"),
        _check("rings", ring >= 0.15 - 0.005, f"least ring around a hole {ring:.2f} mm, needed "
               "0.15 mm"),
        _check("holes_apart", apart >= 0.25, f"holes at least {apart:.2f} mm apart"),
        _check("trace_heat", not hot, "; ".join(hot)[:300] or "every trace warms by less than "
               f"{spec.rise_k:g} K (warmest {most:.1f} K)"),
    ], nets  # fmt: skip


OPS = [
    Operation("circuit.board", op_board, ("numpy", "shapely"), "lay out a two-layer board"),
]
