"""Detailed designs and library parts in the worker (Directive #5 items B, C, D).

* ``design.build``: build a detailed design (``vector.forge.designs``), write a GLB for the studio
  viewer (one node per part, extras: material preset, link, kind), a JSON sidecar (feature list,
  parameters, assembly tree, joints, BOM, mass, centre of mass, timing) and optionally STEP.
* ``design.part``: one library component as GLB + sidecar.
* ``design.render``: the same design rendered offline by Blender Cycles (still or turntable MP4).
"""

from __future__ import annotations

import json
import math
import os
import shutil
import time
from collections import OrderedDict, defaultdict
from dataclasses import asdict
from typing import Any, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, model_validator

from vector.forge.added import MAX_ADDED, AddedSpec, add_parts, unique_keys
from vector.forge.catalog import BLENDER_ARGV, JobContext, Operation, OperationError
from vector.forge.designs import TURNTABLE_MAX_PIXELS, TURNTABLE_PIXEL_BUDGET

DesignName = Literal["arm6", "enclosure", "walker"]
DESIGNS = get_args(DesignName)


class DesignArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    design: DesignName = "arm6"
    params: dict[str, float] = Field(default_factory=dict, max_length=32)
    step: bool = False
    quality: Literal["draft", "standard", "fine"] = "standard"
    added: list[AddedSpec] = Field(default_factory=list, max_length=MAX_ADDED)

    @model_validator(mode="after")
    def _keys(self) -> DesignArgs:
        unique_keys(self.added)
        return self


class PartArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    component: str = Field(min_length=2, max_length=40, pattern=r"^[a-z0-9_]+$")
    overrides: dict[str, float] = Field(default_factory=dict, max_length=4)


class RenderArgs(DesignArgs):
    mode: Literal["still", "turntable"] = "still"
    width: int = Field(default=1920, ge=320, le=3840)
    height: int = Field(default=1080, ge=180, le=2160)
    samples: int = Field(default=96, ge=4, le=512)
    seconds: float = Field(default=10.0, ge=1.0, le=20.0)
    fps: int = Field(default=24, ge=8, le=30)
    azimuth: float = Field(default=35.0, ge=-360, le=360)
    elevation: float = Field(default=16.0, ge=-10, le=85)
    dof: bool = True

    @model_validator(mode="after")
    def _disk_budget(self) -> RenderArgs:
        # turntable frames are PNGs in the job directory until they are encoded: bound them
        if self.mode == "turntable":
            frames = round(self.seconds * self.fps)
            if self.width * self.height > TURNTABLE_MAX_PIXELS:
                raise ValueError("a turntable is at most 1920 x 1080 pixels")
            if self.width * self.height * frames > TURNTABLE_PIXEL_BUDGET:
                raise ValueError("turntable too large: lower the size, length or frame rate")
        return self


_TOL = {"draft": (0.12, 0.35), "standard": (0.04, 0.2), "fine": (0.02, 0.12)}


def _module(name: str) -> Any:
    if name == "arm6":
        from vector.forge.designs import arm6

        return arm6
    if name == "enclosure":
        from vector.forge.designs import enclosure

        return enclosure
    if name == "walker":
        from vector.forge.designs import walker

        return walker
    raise OperationError("invalid_design", f"no design {name!r}")


Props = tuple[float, tuple[float, float, float], tuple[tuple[float, float, float], ...]]
# mass properties of shared library solids, kept with the memoized solids of a warm worker
_LOCAL_PROPS: dict[str, Props] = {}


Mesh = tuple[list[float], list[float], list[int]]
_MESHES: OrderedDict[tuple[str, float, float], Mesh] = OrderedDict()  # by ``mesh_key``
_MESHES_KEPT = 512  # more than one machine has
_LOCAL_VALID: dict[str, bool] = {}


def _mesh(key: str | None, shape: Any, tol: float, ang: float) -> Mesh:
    """The mesh of a shape; one with a key is kept for the next build of a warm worker."""
    from vector.forge.library.build import face_mesh

    if not key:
        return face_mesh(shape, tol, ang)
    k = (key, tol, ang)
    if k not in _MESHES:
        _MESHES[k] = face_mesh(shape, tol, ang)
        if len(_MESHES) > _MESHES_KEPT:
            _MESHES.popitem(last=False)
    _MESHES.move_to_end(k)
    return _MESHES[k]


def _valid(p: Any) -> bool:
    """OpenCascade's own check; the copies of a library solid are checked once, unmoved."""
    if p.local is None or p.placement is None or not p.mesh_key:
        return bool(p.shape.isValid())
    if p.mesh_key not in _LOCAL_VALID:
        _LOCAL_VALID[p.mesh_key] = bool(p.local.isValid())
    return _LOCAL_VALID[p.mesh_key]


def _solid_props(shape: Any) -> Props:
    """Volume (mm³), centre of mass and inertia about it at unit density (mm⁵)."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    gp = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape.wrapped, gp)
    c, mi = gp.CentreOfMass(), gp.MatrixOfInertia()
    rows = [(mi.Value(i, 1), mi.Value(i, 2), mi.Value(i, 3)) for i in (1, 2, 3)]
    return gp.Mass(), (c.X(), c.Y(), c.Z()), tuple(rows)


def part_props(p: Any) -> Props:
    """``_solid_props`` of a design part, computed once: a library instance takes its component's
    values through the placement (c' = R c + t, I' = R I Rᵀ)."""
    if p.props is not None:
        return p.props  # type: ignore[no-any-return]
    if p.local is None or p.placement is None or not p.mesh_key:
        p.props = _solid_props(p.shape)
        return p.props  # type: ignore[no-any-return]
    if p.mesh_key not in _LOCAL_PROPS:
        _LOCAL_PROPS[p.mesh_key] = _solid_props(p.local)
    vol, c, inertia = _LOCAL_PROPS[p.mesh_key]
    m = p.placement
    rot = (m[0:3], m[4:7], m[8:11])
    centre = tuple(sum(rot[i][k] * c[k] for k in range(3)) + m[4 * i + 3] for i in range(3))
    ri = [[sum(rot[i][k] * inertia[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    turned = tuple(
        tuple(sum(ri[i][k] * rot[j][k] for k in range(3)) for j in range(3)) for i in range(3)
    )
    p.props = (vol, centre, turned)
    return p.props  # type: ignore[no-any-return]


def part_masses(design: Any) -> list[tuple[Any, float]]:
    """Each part with its mass in grams: custom solids from volume x density; a library
    instance's datasheet (or computed) mass shared over its solids by volume."""
    from vector.forge.library import CATALOGUE

    groups: dict[str, list[Any]] = defaultdict(list)
    for p in design.parts:
        if p.library:
            groups[p.name.split("/")[0]].append(p)
    out: list[tuple[Any, float]] = []
    for p in design.parts:
        if not p.library:
            out.append((p, part_props(p)[0] / 1000 * (p.density or 1.0)))
            continue
        inst = groups[p.name.split("/")[0]]
        vols = [max(part_props(q)[0], 0.0) for q in inst]
        comp = CATALOGUE[p.library]
        if comp.mass_g is not None:
            total = comp.mass_g
        else:
            steel = p.library.startswith(("screw", "nut", "washer"))
            total = sum(vols) / 1000 * (7.85 if steel else 1.2)
        share = max(part_props(p)[0], 0.0) / sum(vols) if sum(vols) > 0 else 1.0 / len(inst)
        out.append((p, total * share))
    return out


G_PER_KGCM_NM = 0.0980665  # 1 kgf·cm in N·m


def _driver_torque_nm(library_id: str | None) -> float | None:
    """Rated torque of a joint's actuator from its datasheet entry (servo stall torque or
    stepper holding torque), or None when the catalogue gives none (BLDC: no gearbox data)."""
    from vector.forge.library import CATALOGUE

    comp = CATALOGUE.get(library_id or "")
    if comp is None:
        return None
    if "stall_torque_kgcm" in comp.specs:
        return float(comp.specs["stall_torque_kgcm"]) * G_PER_KGCM_NM
    if "holding_torque_ncm" in comp.specs:
        return float(comp.specs["holding_torque_ncm"]) / 100.0
    return None


# Rotor inertia, g·cm²: typical maker values for the frame size and length. A gearbox multiplies it
# by the square of its ratio, which on the light wrist joints is more than the link itself.
_ROTOR_GCM2 = {
    "nema14_28": 11.0, "nema14_34": 14.0, "nema17_34": 38.0, "nema17_40": 57.0,
    "nema17_48": 82.0, "nema23_56": 300.0, "nema23_76": 480.0,
}  # fmt: skip
# The rotor of a hobby servo seen at its output: no maker gives it. Assumed so that the unloaded
# servo reaches its speed with a time constant of 30 ms.
_SERVO_START_S = 0.03


def _driver_inertia(library_id: str | None) -> tuple[float, bool]:
    """(inertia at the drive's own output in kg·m², whether the drive already has gears)."""
    if (library_id or "").startswith("servo_"):
        from vector.forge.library import CATALOGUE

        speed = math.radians(60) / float(CATALOGUE[str(library_id)].specs["speed_s_per_60deg"])
        return (_driver_torque_nm(library_id) or 0.0) / speed * _SERVO_START_S, True
    return _ROTOR_GCM2.get(library_id or "", 0.0) * 1e-7, False


Bounds = tuple[list[float], list[float]]


def _bounds(p: Any) -> Bounds:
    bb = p.shape.BoundingBox()
    return [bb.xmin, bb.ymin, bb.zmin], [bb.xmax, bb.ymax, bb.zmax]


def _axis_inertia(design: Any, joint: Any, about: dict[str, Any]) -> float:
    """Inertia of everything the joint carries about its axis, at the home pose (kg·m²)."""
    carried, grew = {joint.child}, True
    while grew:
        more = {j.child for j in design.joints if j.parent in carried} - carried
        grew = bool(more)
        carried |= more
    norm = math.sqrt(sum(c * c for c in joint.axis))
    u = [c / norm for c in joint.axis]
    total = 0.0
    for link in carried & about.keys():
        m, com, i = about[link]
        r = [com[k] - joint.origin[k] / 1000.0 for k in range(3)]
        along = sum(a * b for a, b in zip(r, u, strict=True))
        total += m * (sum(c * c for c in r) - along**2)
        total += sum(u[a] * i[a][b] * u[b] for a in range(3) for b in range(3))
    return float(total)


def holding_torque(design: Any, masses: list[tuple[Any, float]] | None = None) -> dict[str, float]:
    """The largest torque gravity asks of each driven joint along the design's own motions, N·m:
    the change of the potential energy of all parts with the angle, linkages included."""
    from vector.forge.designs.check import at_time, link_poses

    weight: dict[str, list[float]] = {}
    for part, g in masses or part_masses(design):
        acc, c = weight.setdefault(part.link, [0.0] * 4), part_props(part)[1]
        for k, v in enumerate((g, g * c[0], g * c[1], g * c[2])):
            acc[k] += v

    def energy(angles: dict[str, float]) -> float:  # N·m
        where = link_poses(design, angles)
        gmm = sum(
            where[k][8] * w[1] + where[k][9] * w[2] + where[k][10] * w[3] + where[k][11] * w[0]
            for k, w in weight.items()
        )
        return gmm * 1e-6 * 9.80665

    driven = {j.follows[0] if j.follows else j.name for j in design.joints if j.driver}
    out = dict.fromkeys(sorted(driven), 0.0)
    for m in design.motions:
        for t in (m["keys"][-1]["t"] * k / 24 for k in range(25)):
            now = at_time(m["keys"], t)
            for name in out:
                a = now.get(name, 0.0)
                lift = energy(now | {name: a + 0.5}) - energy(now | {name: a - 0.5})
                out[name] = max(out[name], abs(lift) / math.radians(1.0))
    return out


def twin_model(
    design: Any,
    *,
    kp: float = 200.0,
    kv: float = 5.0,
    bounds: dict[str, Bounds] | None = None,
) -> dict[str, Any]:
    """A MuJoCo ``ModelSpec`` of this design for the digital twin: one body per link with the
    mass, centre of mass and full inertia tensor summed from its CAD solids (OpenCascade volume
    properties, scaled to each part's mass: material density, or the datasheet mass of library
    parts), the design's joints with their limits, and a position servo per joint saturated at
    the driving actuator's datasheet torque. Every body frame is the model frame at the home
    pose (all joints 0), so joint origins and axes are used as the design states them.
    ``bounds``: each part's extent, when the caller already has it from the mesh (the boxes are
    for display only, and OpenCascade's exact bounding box is slow)."""
    links: dict[str, dict[str, Any]] = {
        name: {"m": 0.0, "mc": [0.0, 0.0, 0.0], "parts": [], "lo": None, "hi": None}
        for name in design.links
    }
    # a strut has no joint of its own: its parts count with the links that hold their pins
    held = {k: s.link_a for s in design.struts for k in (s.barrel, s.spring)}
    held |= {s.rod: s.link_b for s in design.struts}
    for part, mass_g in part_masses(design):
        acc = links.get(held.get(part.link, part.link))
        if acc is None or mass_g <= 0:
            continue
        vol, com_part, unit_inertia = part_props(part)
        if vol <= 0:
            continue
        rho = mass_g / vol  # g/mm³
        centre = list(com_part)
        inertia = [[v * rho for v in row] for row in unit_inertia]  # g·mm²
        acc["m"] += mass_g
        acc["mc"] = [acc["mc"][k] + mass_g * centre[k] for k in range(3)]
        acc["parts"].append((mass_g, centre, inertia))
        lo, hi = (bounds or {}).get(part.name) or _bounds(part)
        acc["lo"] = (
            lo if acc["lo"] is None else [min(a, b) for a, b in zip(acc["lo"], lo, strict=True)]
        )
        acc["hi"] = (
            hi if acc["hi"] is None else [max(a, b) for a, b in zip(acc["hi"], hi, strict=True)]
        )
    joint_of = {j.child: j for j in design.joints}
    about: dict[str, tuple[float, list[float], list[list[float]]]] = {}
    bodies: list[dict[str, Any]] = []
    actuators: list[dict[str, Any]] = []
    summary: list[dict[str, Any]] = []
    for name in design.links:
        acc = links[name]
        if acc["m"] <= 0:
            continue
        m = acc["m"]
        com = [x / m for x in acc["mc"]]
        tensor = [[0.0] * 3 for _ in range(3)]
        for mass_g, centre, inertia in acc["parts"]:
            d = [centre[k] - com[k] for k in range(3)]
            dd = sum(x * x for x in d)
            for i in range(3):
                for k in range(3):
                    shift = mass_g * ((dd if i == k else 0.0) - d[i] * d[k])  # parallel axis
                    tensor[i][k] += inertia[i][k] + shift
        tk = [[v * 1e-9 for v in row] for row in tensor]  # g·mm² -> kg·m²
        about[name] = (m / 1000.0, [x / 1000.0 for x in com], tk)
        half = [max((h - lo) / 2000.0, 1e-3) for lo, h in zip(acc["lo"], acc["hi"], strict=True)]
        mid = [(h + lo) / 2000.0 for lo, h in zip(acc["lo"], acc["hi"], strict=True)]
        body: dict[str, Any] = {
            "name": name,
            "parent": None,
            "inertial": {
                "mass": round(m / 1000.0, 6),
                "pos": [x / 1000.0 for x in com],
                "inertia": [tk[0][0], tk[1][1], tk[2][2], tk[0][1], tk[0][2], tk[1][2]],
            },
            "geoms": [{"type": "box", "size": half, "pos": mid}],
        }
        j = joint_of.get(name)
        torque = None
        if j is not None:
            body["parent"] = j.parent
            body["joint"] = {
                "name": j.name,
                "type": "hinge",
                "axis": list(j.axis),
                "pos": [x / 1000.0 for x in j.origin],
                "range": [j.lower, j.upper],
                "damping": 0.002 if design.pins else 0.05,
            }
        if j is not None and (j.driver or not design.pins):  # a linkage has passive joints
            torque = _driver_torque_nm(j.driver)
            act: dict[str, Any] = {
                "name": f"servo_{j.name}",
                "joint": j.name,
                "kind": "position",
                "kp": kp,
                "kv": kv,
                "ctrlrange": [j.lower, j.upper],
            }
            if torque is not None:
                act["forcerange"] = [-torque, torque]
            actuators.append(act)
        bodies.append(body)
        summary.append(
            {
                "link": name,
                "mass_kg": round(m / 1000.0, 4),
                "com_mm": [round(x, 2) for x in com],
                "joint": j.name if j else None,
                "driver": j.driver if j else None,
                "torque_limit_nm": round(torque, 3) if torque is not None else None,
                "drive_inertia_kg_m2": _driver_inertia(j.driver)[0] if j else None,
                "drive_has_gears": _driver_inertia(j.driver)[1] if j else None,
            }
        )
    for row in summary:
        j = joint_of.get(row["link"])
        # a crank carries what its linkage moves
        moved = next((k for k in design.joints if j and j.follows and k.name == j.follows[0]), j)
        row["axis_inertia_kg_m2"] = _axis_inertia(design, moved, about) if moved else None
    return {
        "model": {
            "name": f"{design.name}_twin"[:48].replace(" ", "_"),
            "bodies": bodies,
            "actuators": actuators,
            "connects": [
                {
                    "body1": p.link_a,
                    "body2": p.link_b,
                    "anchor": [x / 1000.0 for x in p.at],
                    "timeconst": 0.004,
                }
                for p in design.pins
            ],
            "initial": {j.name: 0.0 for j in design.joints},
            "timestep": 0.001,
            "integrator": "implicitfast",
        },
        "links": summary,
        "basis": "masses, centres of mass and inertia tensors from the CAD solids (OpenCascade "
        "volume properties scaled to each part's mass); servo torque limits from the actuator "
        "datasheets; rotor inertia typical for the motor size (assumed for servos); contacts off; "
        "box geoms are for display only",
    }


def _bom_and_mass(design: Any) -> dict[str, Any]:
    from vector.forge.library import CATALOGUE

    rows: dict[str, dict[str, Any]] = {}
    total = 0.0
    mx = my = mz = 0.0
    seen_instances: set[str] = set()
    instances: dict[str, list[Any]] = defaultdict(list)
    for p in design.parts:
        instances[p.name.split("/")[0]].append(p)
    for p in design.parts:
        inst = p.name.split("/")[0]
        bb = part_props(p)[1]
        if p.library:
            if inst in seen_instances:
                continue
            seen_instances.add(inst)
            comp = CATALOGUE[p.library]
            # the instance's centre: volume-weighted over all its solids, not the first one
            subs = [part_props(q) for q in instances[inst]]
            vols = [max(q[0], 0.0) for q in subs]
            if sum(vols) > 0:
                cx, cy, cz = (
                    sum(v * q[1][k] for v, q in zip(vols, subs, strict=True)) / sum(vols)
                    for k in range(3)
                )
                bb = (cx, cy, cz)
            if comp.mass_g is not None:
                mass = comp.mass_g
            else:
                vol = sum(q[0] for q in subs)
                mass = (
                    vol / 1000 * 7.85
                    if p.library.startswith(("screw", "nut", "washer"))
                    else vol / 1000 * 1.2
                )
            # copies with another length are another BOM line
            variant = (p.mesh_key or p.library).split("/")[0]
            length = variant.partition(";length=")[2]
            row = rows.setdefault(
                variant,
                {
                    "item": comp.name + (f", {length} mm long" if length else ""),
                    "kind": "library",
                    "id": p.library,
                    "family": comp.family,
                    "qty": 0,
                    "unit_mass_g": round(mass, 2),
                    "source": comp.source,
                },
            )
        else:
            vol = part_props(p)[0]  # mm3
            mass = vol / 1000 * (p.density or 1.0)
            row = rows.setdefault(
                p.kind,
                {
                    "item": p.kind.replace("_", " "),
                    "kind": "custom",
                    "id": p.kind,
                    "material": p.material,
                    "qty": 0,
                    "unit_mass_g": round(mass, 2),
                    "volume_mm3": round(vol, 1),
                },
            )
        row["qty"] += 1
        total += mass
        mx, my, mz = mx + mass * bb[0], my + mass * bb[1], mz + mass * bb[2]
    bom = sorted(rows.values(), key=lambda r: (r["kind"] != "custom", r["id"], r["item"]))
    com = [round(v / total, 2) for v in (mx, my, mz)] if total else None
    return {
        "bom": bom,
        "mass_g": round(total, 1),
        "centre_of_mass_mm": com,
        "mass_basis": design.mass_basis,
    }


def _transform_mesh(
    mesh: tuple[list[float], list[float], list[int]], m: tuple[float, ...]
) -> tuple[list[float], list[float], list[int]]:
    """Apply a rigid row-major 3x4 transform to flat positions and normals."""
    import numpy as np

    pos, nrm, idx = mesh
    rows = np.array(m, dtype=float).reshape(3, 4)
    turn, move = rows[:, :3].T, rows[:, 3]
    p = np.array(pos, dtype=float).reshape(-1, 3) @ turn + move
    n = np.array(nrm, dtype=float).reshape(-1, 3) @ turn
    return p.ravel().tolist(), n.ravel().tolist(), idx


def _linkage_checks(design: Any) -> list[dict[str, Any]]:
    """Do the linkages stay together along the design's motions, and can the servos hold them?"""
    from vector.forge.designs.check import at_time, pins_off, strut_lengths, struts_off

    off: dict[str, float] = {}
    jammed: list[tuple[str, float]] = []
    lengths: list[float] = []
    frames = 0
    for m in design.motions:
        end = m["keys"][-1]["t"]
        for k in range(round(end * 30) + 1):
            frames += 1
            angles = at_time(m["keys"], k / 30)
            for name, d in pins_off(design, angles):
                off[name] = max(off.get(name, 0.0), d)
            if design.struts:
                jammed += struts_off(design, angles)
                lengths += strut_lengths(design, angles).values()
    need = holding_torque(design)
    drives = {(j.follows[0] if j.follows else j.name): j.driver for j in design.joints if j.driver}
    share = {n: v / (_driver_torque_nm(drives[n]) or math.inf) for n, v in need.items()}
    worst = max(share, key=lambda n: share[n])
    struts = (
        [
            {
                "name": "struts stay within their stroke",
                "status": "failed" if jammed else "passed",
                "detail": "; ".join(f"{n} {d:g} mm" for n, d in jammed[:6])
                or f"{min(lengths):.1f} to {max(lengths):.1f} mm between the pins, "
                f"{design.struts[0].shortest:.1f} to {design.struts[0].longest:.1f} mm possible",
            }
        ]
        if lengths
        else []
    )
    return [
        *struts,
        {
            "name": "linkage pins stay in their holes",
            "status": "failed" if off else "passed",
            "detail": "; ".join(f"{n} {d:g} mm out" for n, d in list(off.items())[:6])
            or f"{len(design.pins)} pins in {frames} frames of the ready-made motion",
        },
        {
            "name": "servos hold the moving parts",
            "status": "passed" if share[worst] <= 0.5 else "failed",
            "detail": f"{worst} needs at most {need[worst]:.3f} N·m against gravity, "
            f"{share[worst]:.0%} of the stall torque of its servo (limit 50%)",
        },
    ]


def _write_design(args: DesignArgs, ctx: JobContext, stem: str) -> dict[str, Any]:
    from vector.forge.library.build import write_glb

    t0 = time.perf_counter()
    mod = _module(args.design)
    try:
        design = mod.build(args.params)
    except ValueError as exc:
        raise OperationError("invalid_parameter", str(exc)[:300]) from exc
    try:
        added = add_parts(design, args.added)
    except (TypeError, ValueError) as exc:
        raise OperationError("invalid_parameter", str(exc)[:300]) from exc
    t_build = time.perf_counter() - t0
    invalid = [p.name for p in design.parts if not _valid(p)]
    solids = [len(p.shape.Solids()) for p in design.parts]
    tol, ang = _TOL[args.quality]
    nodes = []
    bounds: dict[str, Bounds] = {}
    for p in design.parts:
        if p.local is not None and p.placement is not None and p.mesh_key:
            # a library instance: tessellate the component once, transform each copy
            pos, nrm, idx = _transform_mesh(_mesh(p.mesh_key, p.local, tol, ang), p.placement)
        else:
            pos, nrm, idx = _mesh(p.mesh_key, p.shape, tol, ang)
        if not idx:
            continue
        xyz = (pos[0::3], pos[1::3], pos[2::3])
        bounds[p.name] = ([min(v) for v in xyz], [max(v) for v in xyz])
        nodes.append(
            {
                "name": p.name,
                "positions": pos,
                "normals": nrm,
                "indices": idx,
                "extras": {
                    "id": p.name,
                    "material": p.material,
                    "link": p.link,
                    "kind": p.kind,
                    "library": p.library,
                },
            }
        )
    glb = f"{stem}.glb"
    tris = write_glb(
        os.path.join(ctx.job_dir, glb), nodes, {"design": design.name, "units": "mm", "up": "Z"}
    )
    t_mesh = time.perf_counter() - t0 - t_build
    files = {"glb": ctx.keep(glb)}
    if args.step:
        import cadquery as cq

        asm = cq.Assembly(name=stem)
        for p in design.parts:
            asm.add(p.shape, name=p.name.replace("/", "__"))
        asm.export(os.path.join(ctx.job_dir, f"{stem}.step"))
        files["step"] = ctx.keep(f"{stem}.step")
    mass = _bom_and_mass(design)
    tree: dict[str, list[str]] = defaultdict(list)
    for p in design.parts:
        tree[p.link].append(p.name)
    fasteners = {
        p.name.split("/")[0]
        for p in design.parts
        if p.library and p.library.startswith(("screw", "nut", "washer"))
    }
    motors = {
        p.name.split("/")[0]
        for p in design.parts
        if p.library and p.library.split("_")[0] in ("nema14", "nema17", "nema23", "servo", "bldc")
    }
    instances = {p.name.split("/")[0] for p in design.parts}
    spec = mod.PARAMS
    kinds = getattr(mod, "KINDS", {})
    counts = {
        **{k: sum(p.kind.endswith(end) for p in design.parts) for k, end in kinds.items()},
        "solids": sum(solids),
        "parts": len(instances),
        "fasteners": len(fasteners),
        "motors": len(motors),
        # those that can be set; the joints of a linkage follow
        "joints": sum(j.follows is None for j in design.joints),
        "panels": sum(p.kind.endswith("_panel") for p in design.parts),
    }
    checks = [
        {
            "name": "B-rep validity",
            "status": "passed" if not invalid else "failed",
            "detail": f"{len(design.parts) - len(invalid)}/{len(design.parts)} shapes valid, "
            f"{sum(solids)} solids",
        },
    ]
    for key, minimum in getattr(mod, "MINIMUMS", {}).items():
        checks.append(
            {
                "name": f"{key} >= {minimum}",
                "status": "passed" if counts[key] >= minimum else "failed",
                "detail": f"{counts[key]} {key}",
            }
        )
    if design.pins:
        checks += _linkage_checks(design)
    if hasattr(mod, "checks"):
        checks += mod.checks(args.params, mass["mass_g"])
    if added:
        hits = [a for a in added if a["overlaps"]]
        lost = [a for a in added if a["status"] == "lost"]
        checks.append(
            {
                "name": "added parts clear of the design",
                "status": "failed" if hits else "passed",
                "detail": "; ".join(
                    f"{a['name']} overlaps {o['with']}"
                    + (f" by {o['volume_mm3']:g} mm³" if o["volume_mm3"] is not None else "")
                    for a in hits
                    for o in a["overlaps"][:3]
                )[:600]
                or f"{len(added)} added parts, no overlap at the home pose",
            }
        )
        if lost:
            checks.append(
                {
                    "name": "added parts keep their mates",
                    "status": "failed",
                    "detail": f"{len(lost)} lost the face or hole they were mated to and stand "
                    "beside the design",
                }
            )
    sidecar = {
        "design": args.design,
        "name": design.name,
        "units": "mm",
        "parameters": [
            {
                "name": k,
                "value": round(
                    float({**{kk: v[0] for kk, v in spec.items()}, **args.params}.get(k, v[0])), 3
                ),
                "default": v[0],
                "min": v[1],
                "max": v[2],
                "unit": v[3],
                "label": v[4],
            }
            for k, v in spec.items()
        ],
        "features": design.features,
        "dimensions": design.dimensions,
        "added": added,
        "links": design.links,
        "tree": {k: tree[k] for k in design.links},
        "joints": [
            {
                "name": j.name,
                "parent": j.parent,
                "child": j.child,
                "origin": list(j.origin),
                "axis": list(j.axis),
                "lower_deg": j.lower,
                "upper_deg": j.upper,
                "kind": j.kind,
                "driver": j.driver,
                "follows": {"joint": j.follows[0], "ratio": j.follows[1]} if j.follows else None,
            }
            for j in design.joints
        ],
        "struts": [asdict(s) for s in design.struts],
        "feet": [{"link": k, "at": list(at), "radius": r} for k, at, r in design.feet],
        "motions": design.motions,
        "coupled_limits": [
            {"joints": list(c[0]), "min_sum_deg": c[1], "why": c[2]} for c in design.coupled
        ],
        "counts": {**counts, "triangles": tris},
        "checks": checks,
        "verified": all(c["status"] == "passed" for c in checks),
        "invalid_solids": invalid,
        **mass,
        "notes": design.notes,
        "timing_s": {
            "build": round(t_build, 2),
            "mesh": round(t_mesh, 2),
            "total": round(time.perf_counter() - t0, 2),
        },
    }
    with open(os.path.join(ctx.job_dir, f"{stem}.json"), "w") as fh:
        json.dump(sidecar, fh)
    files["json"] = ctx.keep(f"{stem}.json")
    if design.joints:
        # the digital twin of exactly this build (the studio's "open in MuJoCo")
        with open(os.path.join(ctx.job_dir, f"{stem}_twin.json"), "w") as fh:
            json.dump(twin_model(design, bounds=bounds), fh)
        files["twin"] = ctx.keep(f"{stem}_twin.json")
    return {
        "files": files,
        **{
            k: sidecar[k]
            for k in (
                "counts",
                "mass_g",
                "centre_of_mass_mm",
                "mass_basis",
                "notes",
                "timing_s",
                "invalid_solids",
                "checks",
                "verified",
                "coupled_limits",
                "added",
            )
        },
        "bom": sidecar["bom"],
        "joints": sidecar["joints"],
        "parameters": sidecar["parameters"],
    }


def op_build(args: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
    spec = DesignArgs.model_validate(args)
    return _write_design(spec, ctx, spec.design)


class MotionArgs(DesignArgs):
    poses: int = Field(default=25, ge=2, le=101)


def op_motion(args: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
    """Do parts of different links meet along the design's ready-made motion? Exact cuts of the
    CAD solids in evenly spaced poses; the parts the user added are included."""
    from vector.forge.designs.check import motion

    spec = MotionArgs.model_validate(args)
    try:
        design = _module(spec.design).build(spec.params)
    except ValueError as exc:
        raise OperationError("invalid_parameter", str(exc)[:300]) from exc
    if spec.added:
        add_parts(design, spec.added)
    if not design.motions:
        raise OperationError("no_motion", f"{spec.design} has no ready-made motion")
    m = design.motions[0]
    end = m["keys"][-1]["t"]
    got = motion(design, m["keys"], [end * k / (spec.poses - 1) for k in range(spec.poses)])
    hits = [p for f in got["failures"] for p in f["pairs"]]
    ok = not got["frames_with_clashes"] and not got["frames_with_loose_pins"]
    return {
        "motion": m["name"], "seconds": end, **got, "verified": ok,
        "checks": [{
            "name": "no collision along the motion",
            "status": "passed" if ok else "failed",
            "detail": "; ".join(f"{a} and {b} share {v:g} mm³" for a, b, v in hits[:4])
            or f"{got['frames']} poses, {got['pairs_cut']} pairs of parts cut with each other",
        }],
    }  # fmt: skip


def op_part(args: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
    from vector.forge.library import CATALOGUE
    from vector.forge.library.build import build, face_mesh, write_glb

    spec = PartArgs.model_validate(args)
    comp = CATALOGUE.get(spec.component)
    if comp is None:
        raise OperationError("invalid_component", f"no library component {spec.component!r}")
    try:
        pieces = build(spec.component, **spec.overrides)
    except (TypeError, ValueError) as exc:
        raise OperationError("invalid_parameter", str(exc)[:300]) from exc
    nodes = []
    volume = 0.0
    for sub, shape, mat in pieces:
        pos, nrm, idx = face_mesh(shape, 0.03, 0.15)
        volume += shape.Volume()
        nodes.append(
            {
                "name": f"{spec.component}/{sub}",
                "positions": pos,
                "normals": nrm,
                "indices": idx,
                "extras": {"material": mat, "library": spec.component},
            }
        )
    tris = write_glb(os.path.join(ctx.job_dir, f"{spec.component}.glb"), nodes)
    info = {**comp.public(), "volume_mm3": round(volume, 1), "triangles": tris}
    with open(os.path.join(ctx.job_dir, f"{spec.component}.json"), "w") as fh:
        json.dump(info, fh)
    return {
        "files": {
            "glb": ctx.keep(f"{spec.component}.glb"),
            "json": ctx.keep(f"{spec.component}.json"),
        },
        "component": info,
    }


SAMPLING_S = 150  # of a still; loading before it and denoising after it fit the solver's 270 s


def op_render(args: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
    spec = RenderArgs.model_validate(args)
    built = _write_design(spec, ctx, spec.design)
    frames = round(spec.seconds * spec.fps) if spec.mode == "turntable" else 0
    out_png = os.path.join(ctx.job_dir, f"{spec.design}_render.png")
    frames_dir = os.path.join(ctx.job_dir, "frames")
    if frames:
        os.mkdir(frames_dir)
    job = {
        "glb": os.path.join(ctx.job_dir, built["files"]["glb"]),
        "out": frames_dir if frames else out_png,
        "width": spec.width,
        "height": spec.height,
        "samples": spec.samples,
        "frames": frames,
        "azimuth": spec.azimuth,
        "elevation": spec.elevation,
        "dof": spec.dof,
        "sampling_s": SAMPLING_S,
    }
    with open(os.path.join(ctx.job_dir, "render_job.json"), "w") as fh:
        json.dump(job, fh)
    script = os.path.join(os.path.dirname(os.path.dirname(__file__)), "render", "cycles_scene.py")
    shutil.copy(script, os.path.join(ctx.job_dir, "cycles_scene.py"))
    for name in ("presets.json", "studio.hdr"):
        shutil.copy(os.path.join(os.path.dirname(script), name), os.path.join(ctx.job_dir, name))
    t0 = time.perf_counter()
    ctx.run_solver("blender-python", list(BLENDER_ARGV), ctx.solver_timeout_s)
    t_render = time.perf_counter() - t0
    files = dict(built["files"])
    if frames:
        mp4 = f"{spec.design}_turntable.mp4"
        ctx.run_solver(
            "ffmpeg",
            [
                "-v",
                "error",
                "-y",
                "-framerate",
                str(spec.fps),
                "-i",
                "frames/frame_%04d.png",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-crf",
                "20",
                "-movflags",
                "+faststart",
                mp4,
            ],
            max(30.0, ctx.solver_timeout_s - t_render),
        )
        files["mp4"] = ctx.keep(mp4)
        shutil.copy(os.path.join(frames_dir, "frame_0001.png"), out_png)
        shutil.rmtree(frames_dir, ignore_errors=True)  # encoded: free the disk now
    files["png"] = ctx.keep(os.path.basename(out_png))
    cut: dict[str, Any] = {}
    if not frames:
        with open(os.path.join(ctx.job_dir, "render_report.json")) as fh:
            if json.load(fh)["stopped_early"]:
                cut = {"samples_note": f"fewer were taken: stopped after {SAMPLING_S} s"}
    return {
        **built,
        "files": files,
        "render": {
            "engine": "Blender Cycles (CPU, OpenImageDenoise)",
            "mode": spec.mode,
            "width": spec.width,
            "height": spec.height,
            "samples": spec.samples,
            **cut,
            "frames": frames,
            "seconds": round(t_render, 1),
        },
    }


OPS = [
    Operation("design.build", op_build, preload=("cadquery",), summary="build a detailed design"),
    Operation(
        "design.motion",
        op_motion,
        preload=("cadquery",),
        summary="collisions of a design along its ready-made motion",
    ),
    Operation("design.part", op_part, preload=("cadquery",), summary="build a library part"),
    Operation(
        "design.render",
        op_render,
        preload=("cadquery",),
        summary="render a design with Blender Cycles",
    ),
]
