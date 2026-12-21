"""CAD operations on OpenCascade through CadQuery (run only inside the forge worker).

``cad.part``      build a part from a ``PartSpec``; mass properties; STEP / STL / 3MF export;
                  a display mesh for the HUD; independent checks.
``cad.assembly``  build an assembly from an ``AssemblySpec``: parts placed by their joints,
                  assembly mass properties, interference at the requested poses, the
                  collision-free range of each revolute joint, STEP export of the assembly with
                  every part, and display meshes plus joint frames so the HUD can move joints.
``cad.import_step`` read a STEP file produced earlier (an artifact) and report its properties.

Checks reported with every part (independent of the OpenCascade mass computation):

* ``mesh_volume``: the volume of the tessellated surface by the divergence theorem (our own
  code over the triangle list), within the tessellation tolerance of the exact volume;
* ``mesh_closed``: after merging coincident vertices every mesh edge is shared by exactly two
  triangles (a closed, manifold surface);
* ``brep_valid``: OpenCascade's own BRepCheck validity;
* ``step_roundtrip``: the exported STEP file read back has the same volume and bounding box.
"""

from __future__ import annotations

import base64
import math
from typing import Any

from vector.forge.cad_spec import (
    UNITS,
    AssemblySpec,
    BooleanOp,
    Box,
    Chamfer,
    Circle,
    Cylinder,
    Extrude,
    Fillet,
    HelixPath,
    Hole,
    Instance,
    Loft,
    PartSpec,
    Pattern,
    Polygon,
    Polyline,
    Rect,
    Revolve,
    Shell,
    Slot,
    Sphere,
    Sweep,
    Transform,
)
from vector.forge.catalog import JobContext, Operation, OperationError

MESH_TOL_MM = 0.05  # linear deflection of the display / check mesh
MESH_ANG = 0.2  # radians
INLINE_TRIANGLES = 60_000
DEFAULT_DENSITY = 2700.0  # only when neither material nor density is given (flagged)


def _cq() -> Any:
    import cadquery as cq

    return cq


# ---- building ------------------------------------------------------------------------------


def _profile(wp: Any, prof: Any) -> Any:
    if isinstance(prof, Rect):
        return wp.center(*prof.center).rect(prof.width, prof.height)
    if isinstance(prof, Circle):
        return wp.center(*prof.center).circle(prof.radius)
    if isinstance(prof, Slot):
        return wp.center(*prof.center).slot2D(prof.length + prof.width, prof.width, prof.angle)
    if isinstance(prof, Polygon):
        return wp.center(*prof.center).polygon(prof.sides, prof.diameter)
    if isinstance(prof, Polyline):
        return wp.polyline([tuple(p) for p in prof.points]).close()
    raise OperationError("invalid_spec", f"unknown profile {type(prof).__name__}")


def _combine(current: Any, body: Any, mode: str) -> Any:
    if current is None:
        if mode == "cut":
            raise OperationError("invalid_spec", "a cut feature needs an existing body")
        return body
    return current.cut(body) if mode == "cut" else current.union(body)


def _solid_of(feature_list: list[Any]) -> Any:
    current = None
    for f in feature_list:
        current = _apply(current, f)
    return current


def _apply(current: Any, f: Any) -> Any:
    cq = _cq()
    if isinstance(f, Box):
        body = cq.Workplane("XY").box(f.x, f.y, f.z, centered=f.centered)
        return _combine(current, body, "add")
    if isinstance(f, Cylinder):
        planes = {"Z": "XY", "X": "YZ", "Y": "XZ"}
        body = cq.Workplane(planes[f.axis]).cylinder(f.height, f.radius, centered=f.centered)
        return _combine(current, body, "add")
    if isinstance(f, Sphere):
        return _combine(current, cq.Workplane("XY").sphere(f.radius), "add")
    if isinstance(f, Extrude):
        wp = cq.Workplane(f.plane).workplane(offset=f.offset)
        body = _profile(wp, f.profile).extrude(f.distance, both=f.both, taper=f.taper or None)
        if isinstance(f.profile, Polyline):
            for h in f.profile.holes:
                hw = cq.Workplane(f.plane).workplane(offset=f.offset)
                tool = hw.center(*h.center).circle(h.radius).extrude(f.distance, both=f.both)
                body = body.cut(tool)
        return _combine(current, body, f.mode)
    if isinstance(f, Revolve):
        wp = cq.Workplane(f.plane).polyline([tuple(p) for p in f.profile.points]).close()
        body = wp.revolve(f.angle, (0, 0, 0), (0, 1, 0))
        return _combine(current, body, f.mode)
    if isinstance(f, Loft):
        wp = cq.Workplane(f.plane).workplane(offset=f.sections[0].offset)
        wp = _profile(wp, f.sections[0].profile)
        prev = f.sections[0].offset
        for s in f.sections[1:]:
            wp = _profile(wp.workplane(offset=s.offset - prev), s.profile)
            prev = s.offset
        return _combine(current, wp.loft(ruled=f.ruled, combine=True), f.mode)
    if isinstance(f, Sweep):
        return _combine(current, _sweep(f), f.mode)
    if current is None:
        raise OperationError("invalid_spec", f"{f.op} needs an existing body")
    if isinstance(f, Fillet):
        sel = current.edges(f.edges) if f.edges else current.edges()
        return _dressup(sel, "fillet", f.radius)
    if isinstance(f, Chamfer):
        sel = current.edges(f.edges) if f.edges else current.edges()
        return _dressup(sel, "chamfer", f.length)
    if isinstance(f, Shell):
        try:
            return (
                current.faces(f.faces).shell(f.thickness) if f.faces else current.shell(f.thickness)
            )
        except Exception as exc:
            raise OperationError(
                "feature_failed", f"shell {f.thickness} failed: {exc}", feature="shell"
            ) from exc
    if isinstance(f, Hole):
        wp = current.faces(f.face).workplane(centerOption="CenterOfBoundBox")
        wp = wp.pushPoints([tuple(p) for p in f.points])
        if f.counterbore_diameter and f.counterbore_depth:
            return wp.cboreHole(f.diameter, f.counterbore_diameter, f.counterbore_depth, f.depth)
        return wp.hole(f.diameter, f.depth)
    if isinstance(f, Pattern):
        return _combine(current, _pattern(f), f.mode)
    if isinstance(f, Transform):
        return _transform(current, f.rotate, f.translate)
    if isinstance(f, BooleanOp):
        other = build_part(f.other)[0]
        if f.kind == "union":
            return current.union(other)
        if f.kind == "cut":
            return current.cut(other)
        return current.intersect(other)
    raise OperationError("invalid_spec", f"unsupported feature {f.op}")


def _dressup(sel: Any, kind: str, size: float) -> Any:
    try:
        return sel.fillet(size) if kind == "fillet" else sel.chamfer(size)
    except Exception as exc:
        raise OperationError(
            "feature_failed",
            f"{kind} of {size} failed (too large for the selected edges?): {exc}",
            feature=kind,
        ) from exc


def _sweep(f: Sweep) -> Any:
    cq = _cq()
    if isinstance(f.path, HelixPath):
        path = cq.Wire.makeHelix(f.path.pitch, f.path.height, f.path.radius)
        start = cq.Vector(f.path.radius, 0, 0)
        tangent = cq.Vector(0, 2 * math.pi * f.path.radius, f.path.pitch).normalized()
        frenet = True
    else:
        pts = [cq.Vector(*p) for p in f.path.points]
        path = cq.Wire.makePolygon(pts)
        start, tangent = pts[0], (pts[1] - pts[0]).normalized()
        frenet = False
    plane = cq.Plane(origin=start, xDir=_perp(tangent), normal=tangent)
    prof = cq.Workplane(plane)
    prof = (
        prof.rect(f.profile.width, f.profile.height)
        if isinstance(f.profile, Rect)
        else (prof.circle(f.profile.radius))
    )
    return prof.sweep(cq.Workplane(obj=path), isFrenet=frenet, transition="round")


def _perp(v: Any) -> Any:
    cq = _cq()
    ref = cq.Vector(0, 0, 1) if abs(v.z) < 0.9 else cq.Vector(1, 0, 0)
    return v.cross(ref).normalized()


def _pattern(f: Pattern) -> Any:
    tool = _solid_of(list(f.tool))
    copies = []
    for i in range(f.count):
        if f.kind == "linear":
            copies.append(tool.translate(tuple(c * i for c in f.step)))
        else:
            n = f.count if abs(f.total_angle - 360.0) < 1e-9 else max(f.count - 1, 1)
            copies.append(tool.rotate((0, 0, 0), tuple(f.axis), f.total_angle * i / n))
    out = copies[0]
    for c in copies[1:]:
        out = out.union(c)
    return out


def _transform(wp: Any, rotate: tuple[float, float, float], translate: Any) -> Any:
    rx, ry, rz = rotate
    if rx:
        wp = wp.rotate((0, 0, 0), (1, 0, 0), rx)
    if ry:
        wp = wp.rotate((0, 0, 0), (0, 1, 0), ry)
    if rz:
        wp = wp.rotate((0, 0, 0), (0, 0, 1), rz)
    if any(translate):
        wp = wp.translate(tuple(translate))
    return wp


def build_part(spec: PartSpec) -> tuple[Any, Any]:
    """Return (workplane, solid shape in millimetres)."""
    wp = _solid_of(list(spec.features))
    if wp is None:
        raise OperationError("invalid_spec", "the part has no body")
    shape = wp.val() if len(wp.vals()) == 1 else wp.combine().val()
    if shape is None or not hasattr(shape, "Volume"):
        raise OperationError("invalid_spec", "the features did not produce a solid")
    factor = UNITS[spec.unit] / 1e-3
    if abs(factor - 1.0) > 1e-12:
        shape = shape.scale(factor)
    if shape.Volume() <= 0:
        raise OperationError("invalid_spec", "the resulting solid has no volume")
    return wp, shape


# ---- properties and checks -------------------------------------------------------------


def _density(spec: PartSpec) -> tuple[float, str]:
    if spec.density_kg_m3:
        return spec.density_kg_m3, "given"
    if spec.material:
        from vector.forge.materials import get

        mat = get(spec.material)
        if mat is None:
            raise OperationError("unknown_material", f"no material {spec.material!r}")
        return mat.density_kg_m3, f"materials database: {mat.id}"
    return DEFAULT_DENSITY, "not given: aluminium 2700 kg/m3 assumed"


def bbox(shape: Any) -> tuple[list[float], list[float]]:
    """Tight bounding box (OpenCascade's optimal box, without shape tolerances)."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape.wrapped, box, False, False)
    x0, y0, z0, x1, y1, z1 = box.Get()
    return [x0, y0, z0], [x1, y1, z1]


def mass_properties(shape: Any, density: float) -> dict[str, Any]:
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape.wrapped, props)
    vol_mm3 = props.Mass()
    com = props.CentreOfMass()
    m = props.MatrixOfInertia()  # about the centre of mass, per unit density, mm^5
    k = density * 1e-15  # kg/mm^3 ... inertia in kg m^2: density[kg/m3]*mm^5*1e-15
    inertia = [[m.Value(i, j) * k for j in (1, 2, 3)] for i in (1, 2, 3)]
    lo, hi = bbox(shape)
    return {
        "volume_mm3": vol_mm3,
        "volume_m3": vol_mm3 * 1e-9,
        "mass_kg": vol_mm3 * 1e-9 * density,
        "density_kg_m3": density,
        "center_of_mass_mm": [com.X(), com.Y(), com.Z()],
        "inertia_kg_m2_about_com": inertia,
        "surface_area_mm2": shape.Area(),
        "bbox_mm": {"min": lo, "max": hi, "size": [b - a for a, b in zip(lo, hi, strict=True)]},
    }


def tessellate(
    shape: Any, tol: float = MESH_TOL_MM
) -> tuple[list[Any], list[tuple[int, int, int]]]:
    verts, tris = shape.tessellate(tol, MESH_ANG)
    return [(v.x, v.y, v.z) for v in verts], [tuple(t) for t in tris]


def mesh_checks(verts: list[Any], tris: list[Any]) -> dict[str, Any]:
    """Volume and centroid by the divergence theorem, and closedness after vertex merging."""
    import numpy as np

    v = np.asarray(verts, dtype=float)
    t = np.asarray(tris, dtype=np.int64)
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    signed = np.einsum("ij,ij->i", a, np.cross(b, c)) / 6.0
    volume = float(signed.sum())
    centroid = ((a + b + c) / 4.0 * signed[:, None]).sum(axis=0) / volume if volume else [0, 0, 0]
    key = np.round(v / 1e-4).astype(np.int64)  # merge vertices closer than 0.1 um
    _, inverse = np.unique(key, axis=0, return_inverse=True)
    inverse = inverse.reshape(-1)
    tm = inverse[t]
    edges = np.sort(np.concatenate([tm[:, [0, 1]], tm[:, [1, 2]], tm[:, [2, 0]]]), axis=1)
    edges = edges[edges[:, 0] != edges[:, 1]]  # degenerate slivers
    _, counts = np.unique(edges, axis=0, return_counts=True)
    open_edges = int((counts == 1).sum())
    nonmanifold = int((counts > 2).sum())
    return {
        "volume_mm3": abs(volume),
        "centroid_mm": [float(x) for x in centroid],
        "triangles": len(tris),
        "open_edges": open_edges,
        "nonmanifold_edges": nonmanifold,
    }


def _mesh_inline(verts: list[Any], tris: list[Any]) -> dict[str, Any] | None:
    import numpy as np

    if len(tris) > INLINE_TRIANGLES:
        return None
    pos = np.asarray(verts, dtype=np.float32).reshape(-1)
    idx = np.asarray(tris, dtype=np.uint32).reshape(-1)
    return {
        "unit": "mm",
        "vertices": len(verts),
        "triangles": len(tris),
        "positions_b64": base64.b64encode(pos.tobytes()).decode(),
        "indices_b64": base64.b64encode(idx.tobytes()).decode(),
    }


def _engines(ctx: JobContext) -> None:
    import cadquery as cq

    ctx.engines["cadquery"] = cq.__version__
    try:
        from OCP import __version__ as ocp_version

        ctx.engines["opencascade"] = str(ocp_version)
    except Exception:
        ctx.engines["opencascade"] = "OCP (version not reported)"


def _checks(
    shape: Any, mp: dict[str, Any], mc: dict[str, Any], step_path: str | None
) -> list[dict[str, Any]]:
    cq = _cq()
    checks: list[dict[str, Any]] = []
    exact = mp["volume_mm3"]
    rel = abs(mc["volume_mm3"] - exact) / exact
    area = mp["surface_area_mm2"]
    bound = max(5e-3, 4 * MESH_TOL_MM * area / exact)  # chordal error over the surface
    checks.append(
        {
            "name": "mesh_volume",
            "status": "passed" if rel <= bound else "failed",
            "detail": f"triangle-mesh volume {mc['volume_mm3']:.6g} mm3 vs exact {exact:.6g} mm3 "
            f"(relative difference {rel:.2e}, tessellation bound {bound:.1e})",
        }
    )
    closed = mc["open_edges"] == 0 and mc["nonmanifold_edges"] == 0
    checks.append(
        {
            "name": "mesh_closed",
            "status": "passed" if closed else "failed",
            "detail": f"{mc['open_edges']} open and {mc['nonmanifold_edges']} non-manifold edges",
        }
    )
    checks.append(
        {
            "name": "brep_valid",
            "status": "passed" if shape.isValid() else "failed",
            "detail": "OpenCascade BRepCheck",
        }
    )
    if step_path:
        back = cq.importers.importStep(step_path).val()
        bv = back.Volume()
        (a0, a1), (b0, b1) = bbox(shape), bbox(back)
        dv = abs(bv - exact) / exact
        db = max(abs(x - y) for x, y in zip(a0 + a1, b0 + b1, strict=True))
        ok = dv < 1e-6 and db < 1e-4
        checks.append(
            {
                "name": "step_roundtrip",
                "status": "passed" if ok else "failed",
                "detail": f"STEP read back: volume difference {dv:.1e}, "
                f"bbox difference {db:.1e} mm",
            }
        )
    return checks


# ---- operations ----------------------------------------------------------------------------


def op_part(args: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
    spec = PartSpec.model_validate(args.get("part"))
    exports = [e for e in args.get("exports", ["step", "stl"]) if e in ("step", "stl", "3mf")]
    cq = _cq()
    _engines(ctx)
    _, shape = build_part(spec)
    density, density_source = _density(spec)
    mp = mass_properties(shape, density)
    verts, tris = tessellate(shape)
    mc = mesh_checks(verts, tris)
    files: dict[str, str] = {}
    if "step" in exports:
        files["step"] = ctx.keep(f"{spec.name}.step")
        cq.exporters.export(shape, files["step"], "STEP")
    if "stl" in exports:
        files["stl"] = ctx.keep(f"{spec.name}.stl")
        cq.exporters.export(
            shape, files["stl"], "STL", tolerance=MESH_TOL_MM, angularTolerance=MESH_ANG
        )
    if "3mf" in exports:
        files["3mf"] = ctx.keep(f"{spec.name}.3mf")
        cq.exporters.export(
            shape, files["3mf"], "3MF", tolerance=MESH_TOL_MM, angularTolerance=MESH_ANG
        )
    checks = _checks(shape, mp, mc, files.get("step"))
    return {
        "name": spec.name,
        "mass_properties": mp,
        "density_source": density_source,
        "material": spec.material,
        "features": len(spec.features),
        "faces": len(shape.Faces()),
        "edges": len(shape.Edges()),
        "mesh_check": mc,
        "checks": checks,
        "verified": all(c["status"] == "passed" for c in checks),
        "files": files,
        "mesh": _mesh_inline(verts, tris),
        "color": spec.color,
        "method": "OpenCascade B-rep (exact geometry); mass properties by BRepGProp volume "
        "integration; display mesh by OpenCascade tessellation "
        f"(deflection {MESH_TOL_MM} mm)",
    }


# ---- assemblies ----------------------------------------------------------------------------


def _rot_align(a: Any, b: Any) -> Any:
    """Rotation matrix taking unit vector a onto unit vector b."""
    import numpy as np

    a = a / np.linalg.norm(a)
    b = b / np.linalg.norm(b)
    v = np.cross(a, b)
    c = float(np.dot(a, b))
    if np.linalg.norm(v) < 1e-12:
        if c > 0:
            return np.eye(3)
        p = np.array([1.0, 0, 0]) if abs(a[0]) < 0.9 else np.array([0, 1.0, 0])
        axis = np.cross(a, p)
        axis /= np.linalg.norm(axis)
        return 2 * np.outer(axis, axis) - np.eye(3)
    vx = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + vx + vx @ vx * (1 / (1 + c))


def _axis_rot(axis: Any, deg: float) -> Any:
    import numpy as np

    u = axis / np.linalg.norm(axis)
    t = math.radians(deg)
    k = np.array([[0, -u[2], u[1]], [u[2], 0, -u[0]], [-u[1], u[0], 0]])
    return np.eye(3) + math.sin(t) * k + (1 - math.cos(t)) * (k @ k)


def joint_frames(inst: Instance, scale: float) -> tuple[Any, Any, Any]:
    """A (parent→joint frame, aligned), B (child offset) as 4x4, and the joint axis."""
    import numpy as np

    j = inst.joint
    axis = np.asarray(j.axis, dtype=float)
    a = np.eye(4)
    a[:3, :3] = _rot_align(np.asarray(j.child_axis, dtype=float), axis)
    a[:3, 3] = np.asarray(j.origin, dtype=float) * scale
    b = np.eye(4)
    b[:3, 3] = -np.asarray(j.child_origin, dtype=float) * scale
    return a, b, axis / np.linalg.norm(axis)


def joint_motion(inst: Instance, axis: Any, value: float, scale: float) -> Any:
    import numpy as np

    m = np.eye(4)
    if inst.joint.type == "revolute":
        # the rotation happens about the parent axis through the joint origin: in the frame
        # after alignment, the axis is the parent axis expressed relative to A's rotation
        m[:3, :3] = _axis_rot(axis, value)
    elif inst.joint.type == "prismatic":
        m[:3, 3] = axis * value * scale
    return m


def joint_records(spec: AssemblySpec) -> list[dict[str, Any]]:
    """The joint frames the HUD needs to move parts with the same formula as ``placements``."""
    scale = UNITS[spec.unit] / 1e-3
    joints = []
    for inst in spec.instances:
        if inst.parent is None:
            continue
        a, b, axis = joint_frames(inst, scale)
        joints.append(
            {
                "child": inst.name,
                "parent": inst.parent,
                "type": inst.joint.type,
                "origin_mm": (a[:3, 3]).tolist(),
                "align": a[:3, :3].tolist(),
                "child_offset_mm": (b[:3, 3]).tolist(),
                "axis": axis.tolist(),
                "lower": inst.joint.lower,
                "upper": inst.joint.upper,
                "value": inst.joint.value,
                "mm_per_unit": scale,  # prismatic values are in the spec unit
            }
        )
    return joints


def placements(spec: AssemblySpec, values: dict[str, float]) -> dict[str, Any]:
    """World transform (4x4, mm) of every instance for the given joint values.

    T(child) = T(parent) · Tr(origin) · M(q) · R_align · Tr(-child_origin)
    """
    import numpy as np

    scale = UNITS[spec.unit] / 1e-3
    world: dict[str, Any] = {}
    for inst in spec.instances:
        if inst.parent is None:
            world[inst.name] = np.eye(4)
            continue
        a, b, axis = joint_frames(inst, scale)
        q = values.get(inst.name, inst.joint.value)
        q = min(max(q, inst.joint.lower), inst.joint.upper)
        origin = np.eye(4)
        origin[:3, 3] = a[:3, 3]
        align = np.eye(4)
        align[:3, :3] = a[:3, :3]
        world[inst.name] = (
            world[inst.parent] @ origin @ joint_motion(inst, axis, q, scale) @ align @ b
        )
    return world


def _location(m: Any) -> Any:
    """An exact rigid OpenCascade location from a 4x4 matrix (rotation re-orthonormalized)."""
    import numpy as np
    from OCP.gp import gp_Trsf

    cq = _cq()
    u, _, vt = np.linalg.svd(np.asarray(m, dtype=float)[:3, :3])
    r = u @ vt
    if np.linalg.det(r) < 0:
        u[:, -1] *= -1
        r = u @ vt
    t = np.asarray(m, dtype=float)[:3, 3]
    trsf = gp_Trsf()
    trsf.SetValues(*(float(x) for row in np.hstack([r, t[:, None]]) for x in row))
    return cq.Location(trsf)


def _placed(shape: Any, m: Any) -> Any:
    return shape.moved(_location(m))


def _interference(shapes: dict[str, Any], skip: set[frozenset[str]]) -> list[dict[str, Any]]:
    names = list(shapes)
    hits = []
    for i, a in enumerate(names):
        ba = shapes[a].BoundingBox()
        for b in names[i + 1 :]:
            if frozenset((a, b)) in skip:
                continue
            bb = shapes[b].BoundingBox()
            if (
                ba.xmax < bb.xmin
                or bb.xmax < ba.xmin
                or ba.ymax < bb.ymin
                or bb.ymax < ba.ymin
                or ba.zmax < bb.zmin
                or bb.zmax < ba.zmin
            ):
                continue
            common = shapes[a].intersect(shapes[b])
            vol = common.Volume() if common is not None else 0.0
            if vol > 1e-3:  # mm^3
                hits.append({"a": a, "b": b, "overlap_mm3": vol})
    return hits


def op_assembly(args: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
    import numpy as np

    cq = _cq()
    spec = AssemblySpec.model_validate(args.get("assembly"))
    sweep_samples = int(min(max(int(args.get("sweep_samples", 7)), 0), 19))
    _engines(ctx)
    parts: dict[str, dict[str, Any]] = {}
    local: dict[str, Any] = {}
    for inst in spec.instances:
        _, shape = build_part(inst.part)
        local[inst.name] = shape
        density, source = _density(inst.part)
        mp = mass_properties(shape, density)
        verts, tris = tessellate(shape)
        mc = mesh_checks(verts, tris)
        checks = _checks(shape, mp, mc, None)
        parts[inst.name] = {
            "part": inst.part.name,
            "mass_properties": mp,
            "density_source": source,
            "material": inst.part.material,
            "checks": checks,
            "mesh": _mesh_inline(verts, tris),
            "color": inst.part.color,
        }
    world = placements(spec, {})
    placed = {n: _placed(local[n], world[n]) for n in local}
    # assembly mass properties: our combination (parallel axis) of per-part results
    total = sum(p["mass_properties"]["mass_kg"] for p in parts.values())
    com = np.zeros(3)
    for n, p in parts.items():
        c = np.asarray(p["mass_properties"]["center_of_mass_mm"] + [1.0])
        com += (world[n] @ c)[:3] * p["mass_properties"]["mass_kg"]
    com /= total
    inertia = np.zeros((3, 3))
    for n, p in parts.items():
        r = world[n][:3, :3]
        ic = r @ np.asarray(p["mass_properties"]["inertia_kg_m2_about_com"]) @ r.T
        c = (world[n] @ np.asarray(p["mass_properties"]["center_of_mass_mm"] + [1.0]))[:3]
        d = (c - com) * 1e-3
        inertia += ic + p["mass_properties"]["mass_kg"] * (
            np.dot(d, d) * np.eye(3) - np.outer(d, d)
        )
    # independent of our transform maths: OpenCascade's volume centroid of the placed compound
    # (parts moved by OCC locations) against the volume-weighted world centroids we computed
    compound = cq.Compound.makeCompound(list(placed.values()))
    vol_sum = sum(p["mass_properties"]["volume_mm3"] for p in parts.values())
    occ_c = compound.Center()
    ours = np.zeros(3)
    for n, p in parts.items():
        c = np.asarray(p["mass_properties"]["center_of_mass_mm"] + [1.0])
        ours += (world[n] @ c)[:3] * p["mass_properties"]["volume_mm3"]
    ours /= vol_sum
    gap = float(np.linalg.norm(ours - np.array([occ_c.x, occ_c.y, occ_c.z])))
    size = float(np.linalg.norm(np.ptp(np.array([w[:3, 3] for w in world.values()]), axis=0)))
    checks = [
        {
            "name": "assembly_centroid",
            "status": "passed" if gap <= 1e-6 * max(size, 1.0) + 1e-6 else "failed",
            "detail": f"volume centroid from our joint transforms {ours.round(6).tolist()} mm vs "
            f"OpenCascade's placed compound ({occ_c.x:.6f}, {occ_c.y:.6f}, {occ_c.z:.6f}) mm; "
            f"difference {gap:.2e} mm",
        }
    ]
    # every pair is compared, parent and child included: a joint must have clearance
    revolute = [i for i in spec.instances if i.joint.type == "revolute" and i.parent]
    poses: list[dict[str, float]] = [{}, *spec.check_poses]
    if 1 < len(revolute) <= 4:  # every combination of joint limits
        for mask in range(2 ** len(revolute)):
            poses.append(
                {
                    j.name: (j.joint.upper if mask >> k & 1 else j.joint.lower)
                    for k, j in enumerate(revolute)
                }
            )
    interference = []
    for pose in poses:
        w = placements(spec, pose)
        shapes = {n: _placed(local[n], w[n]) for n in local}
        hits = _interference(shapes, set())
        interference.append({"pose": pose or "as specified", "overlaps": hits})
    combos = 2 ** len(revolute) if 1 < len(revolute) <= 4 else 0
    checks.append(
        {
            "name": "interference",
            "status": "passed" if not any(p["overlaps"] for p in interference) else "failed",
            "detail": f"{len(poses)} pose(s) checked ({len(spec.check_poses)} requested, "
            f"{combos} combinations of joint limits, the pose as specified); every pair of "
            "parts, parent and child included; bounding-box screen, then exact boolean "
            "common volume > 0.001 mm3. Discrete poses only: motion between them is not checked",
        }
    )
    # sampled range of each revolute joint, one joint at a time (others as specified)
    children: dict[str, list[str]] = {}
    for inst in spec.instances:
        if inst.parent:
            children.setdefault(inst.parent, []).append(inst.name)

    def subtree(n: str) -> set[str]:
        out = {n}
        for c in children.get(n, []):
            out |= subtree(c)
        return out

    ranges = []
    for inst in spec.instances:
        if inst.joint.type != "revolute" or sweep_samples < 2:
            continue
        sub = subtree(inst.name)
        free = []
        lo, hi = inst.joint.lower, inst.joint.upper
        # at least one sample every 30 degrees (up to 25 samples)
        count = min(max(sweep_samples, math.ceil((hi - lo) / 30.0) + 1), 25)
        for k in range(count):
            q = lo + (hi - lo) * k / (count - 1)
            w = placements(spec, {inst.name: q})
            shapes = {n_: _placed(local[n_], w[n_]) for n_ in local}
            hits = [h for h in _interference(shapes, set()) if (h["a"] in sub) != (h["b"] in sub)]
            free.append({"value_deg": q, "clear": not hits, "overlaps": hits})
        ranges.append(
            {
                "joint": inst.name,
                "lower": lo,
                "upper": hi,
                "samples": free,
                "method": "sampled, this joint only, the others as specified",
            }
        )
    # STEP of the assembly (each part a named, coloured, placed component)
    assy = cq.Assembly(name=spec.name)
    for inst in spec.instances:
        loc = _location(world[inst.name])
        color = cq.Color(inst.part.color) if inst.part.color else None
        assy.add(local[inst.name], name=inst.name, loc=loc, color=color)
    step = ctx.keep(f"{spec.name}.step")
    assy.save(step, "STEP")
    back = cq.importers.importStep(step)
    back_vol = sum(s.Volume() for s in back.solids().vals())
    checks.append(
        {
            "name": "step_roundtrip",
            "status": "passed" if abs(back_vol - vol_sum) <= 1e-5 * vol_sum else "failed",
            "detail": f"assembly STEP read back: {len(back.solids().vals())} solids, "
            f"volume {back_vol:.6g} mm3 vs {vol_sum:.6g} mm3",
        }
    )
    joints = joint_records(spec)
    for p in parts.values():
        checks += [dict(c, name=f"{p['part']}:{c['name']}") for c in p["checks"]]
    return {
        "name": spec.name,
        "parts": parts,
        "instances": [
            {"name": i.name, "parent": i.parent, "transform": world[i.name].tolist()}
            for i in spec.instances
        ],
        "joints": joints,
        "mass_properties": {
            "mass_kg": total,
            "center_of_mass_mm": com.tolist(),
            "inertia_kg_m2_about_com": inertia.tolist(),
            "volume_mm3": vol_sum,
        },
        "interference": interference,
        "joint_ranges": ranges,
        "checks": checks,
        "verified": all(c["status"] == "passed" for c in checks),
        "files": {"step": step},
        "method": "OpenCascade B-rep parts placed by joint frames (mate: child point on the "
        "joint origin, child axis on the joint axis); assembly inertia combined with the "
        "parallel-axis theorem; interference by exact boolean common volume",
    }


def op_import_step(args: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
    cq = _cq()
    _engines(ctx)
    name = str(args.get("file", ""))
    if "/" in name or not name.lower().endswith((".step", ".stp")):
        raise OperationError("invalid_request", "a STEP file name in the job directory")
    wp = cq.importers.importStep(name)
    solids = wp.solids().vals()
    density = float(args.get("density_kg_m3") or DEFAULT_DENSITY)
    out = []
    for s in solids[:40]:
        out.append(mass_properties(s, density))
    return {"solids": len(solids), "properties": out}


OPS = [
    Operation("cad.part", op_part, preload=("cadquery", "numpy"), summary="build a part"),
    Operation(
        "cad.assembly", op_assembly, preload=("cadquery", "numpy"), summary="build an assembly"
    ),
    Operation("cad.import_step", op_import_step, preload=("cadquery",), summary="read STEP"),
]
