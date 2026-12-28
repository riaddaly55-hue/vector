"""3D finite-element analysis: gmsh meshes the CAD solid, CalculiX solves (forge worker only).

``fea.solve``  a linear static or a modal (natural frequency) analysis of one solid with
               second-order tetrahedra (C3D10).

Pipeline: the solid is built by the CAD engine (or a generic benchmark template), exported as an
OpenCascade BREP into the job directory and meshed by gmsh. Faces chosen with CadQuery selectors
are matched to gmsh surfaces by centre of mass and area. Supports become node sets. Loads become
consistent nodal forces: for a uniform traction on a 6-node triangle the corner nodes carry
nothing and each mid-side node carries a third of the triangle's area. The model is written as
a CalculiX input deck and ``ccx`` runs as an allowlisted solver inside the job directory.
Displacements and nodal stresses are read from the ``.frd`` file, reactions and eigenvalues
from the ``.dat`` file.

Checks reported with every analysis:

* ``mesh_volume``: the volume of the tetrahedra against the exact B-rep volume;
* ``equilibrium`` (static): the support reactions balance the applied loads;
* ``mesh_convergence``: the analysis repeated on a mesh 1.5 x finer changes the result by
  less than the stated tolerance;
* ``reference`` (templates only): a closed-form textbook result within the stated tolerance.

Peak stresses at supports are usually singular (a clamped corner has no finite stress), so the
result also gives the peak away from supports, which is what the safety factor uses.
"""

from __future__ import annotations

import base64
import gc
import math
from dataclasses import dataclass
from typing import Any

from vector.forge.catalog import JobContext, Operation, OperationError
from vector.forge.fea_spec import (
    MAX_NODES,
    CantileverParams,
    FeaSpec,
    ForceLoad,
    PlateHoleParams,
    PressureLoad,
)

DISPLAY_TRIANGLES = 80_000
_DOF = {"x": 1, "y": 2, "z": 3}


# ---- geometry ------------------------------------------------------------------------------


@dataclass
class Model:
    shape: Any
    supports: list[tuple[str, str]]  # (selector, dofs)
    loads: list[ForceLoad | PressureLoad]
    refine: list[tuple[str, float]]
    mesh_size: float
    reference: dict[str, Any] | None
    name: str
    # detailed parts (small fillets): straight-sided quadratic tets
    detailed: bool = False


def _cq() -> Any:
    import cadquery as cq

    return cq


CUP_TO_LOAD = 25.0  # mm from the lip of the cup to the middle of the payload (a 50 mm cube)


def farthest(design: Any, payload_kg: float) -> tuple[float, float, float]:
    """The weight moment about J2 that no pose of the arm exceeds (N mm), the mass J2 carries (kg)
    and the distance of the payload (mm).

    Every part beyond J2 counts at the longest distance its joints could ever give it: the links
    laid out in one line and the part's own distance from the last joint before it, whatever way
    J4 and J6 are turned (triangle inequality)."""
    from vector.forge.ops.design import part_masses

    at = {j.name: j.origin for j in design.joints}
    upper, fore = math.dist(at["J2"], at["J3"]), math.dist(at["J3"], at["J5"])
    link: dict[str, tuple[float, tuple[float, float, float]]] = {
        "link2": (0.0, at["J2"]), "link3": (upper, at["J3"]), "link4": (upper, at["J3"]),
        "link5": (upper + fore, at["J5"]), "link6": (upper + fore, at["J5"]),
    }  # fmt: skip
    moment = grams = 0.0
    lip = math.inf
    for part, g in part_masses(design):
        if part.link not in link:
            continue
        so_far, joint = link[part.link]
        c = part.shape.Center()
        moment += g * (so_far + math.dist((c.x, c.y, c.z), joint))
        grams += g
        if part.link == "link6":
            lip = min(lip, part.shape.BoundingBox().zmin)
    reach = upper + fore + abs(at["J5"][2] - lip) + CUP_TO_LOAD
    moment += payload_kg * 1000.0 * reach
    return moment / 1000.0 * 9.80665, grams / 1000.0, reach


def _arm_link(spec: FeaSpec) -> Model:
    """The B1 arm's upper link (fillets, bearing bores, lightening holes), J2 at the origin and J3
    at z = L, loaded by the arm's own masses from the built design.

    Load case (an upper bound, stated in the result): more than any pose can ask, every
    part of link2 to link6 (motors, housings, fasteners, cables, gripper) and the payload at the
    longest distance the joints can ever give it (``farthest``); the J2 moment of all that weight
    times the dynamic factor is applied as an equivalent force at the J3 bore (same J2 moment: the
    root stress is right, the shear is conservative). The J2 bore is held. The link's own
    body weight is in the moment."""
    from vector.forge.designs import arm6, bounded
    from vector.forge.fea_spec import ARM_LINK_GEOMETRY, ARM_LINK_PARAMS

    cq = _cq()
    p = bounded(spec.params, ARM_LINK_PARAMS | {k: arm6.PARAMS[k] for k in ARM_LINK_GEOMETRY})
    L, W, F = p["upper_arm_length"], p["arm_width"], p["housing_fillet"]
    shape = arm6.upper_arm(cq, L, W, F, W / 2).val()
    design = arm6.build({k: p[k] for k in ARM_LINK_GEOMETRY})
    static, mass, reach = farthest(design, p["payload_kg"])
    del design  # only its masses are needed: free the B-reps before meshing
    gc.collect()
    g_moment = static * p["dynamic_factor"]  # N mm
    force = g_moment / L
    r2, r3 = arm6.BORE_J2 + 2.0, arm6.BORE_J3 + 2.0
    h = spec.mesh_size_mm or min(W, 40.0) * 0.26
    # local refinement on the four web-to-hub junction fillets, where the peak away from the
    # supports sits; the lightening holes are reported by the peak location if they govern
    fine = h * 0.35
    junctions = [e.Center() for e in arm6._link_profile(cq, 40, 34, L, W / 2, W).edges("|Y").vals()]
    pad = arm6.JUNCTION_FILLET + 6.0
    refine = [
        (f"box:{c.x - pad},{-W},{c.z - pad},{c.x + pad},{W},{c.z + pad}", fine) for c in junctions
    ]
    return Model(
        shape=shape,
        supports=[(f"box:{-r2},{-W},{-r2},{r2},{W},{r2}", "xyz")],
        loads=[ForceLoad(faces=f"box:{-r3},{-W},{L - r3},{r3},{W},{L + r3}", vector=(force, 0, 0))],
        refine=refine,
        mesh_size=h,
        reference={
            "template": "arm6_upper_arm",
            **p,
            "load_case": (
                f"upper bound beyond any pose the arm can reach; J2 bore held; link2-link6 parts "
                f"({mass:.2f} kg from the built design, solid housings) plus "
                f"{p['payload_kg']:g} kg payload at {reach:.0f} mm, each at the longest distance "
                f"from J2 its joints allow, x {p['dynamic_factor']:g} dynamic factor: "
                f"J2 moment {g_moment / 1000:.1f} N m"
                f" applied as {force:.1f} N at the J3 bore"
            ),
            "distal_mass_kg": round(mass, 3),
            "j2_moment_nm": round(g_moment / 1000, 2),
            "end_force_n": force,
        },
        name="arm6_upper_arm",
        detailed=True,
    )


def _template(spec: FeaSpec) -> Model:
    cq = _cq()
    if spec.template == "arm6_upper_arm":
        return _arm_link(spec)
    if spec.template == "cantilever":
        p = CantileverParams.model_validate(spec.params)
        shape = cq.Workplane().box(p.length, p.width, p.height, centered=(False, True, True)).val()
        return Model(
            shape=shape,
            supports=[("<X", "xyz")],
            loads=[ForceLoad(faces=">X", vector=(0.0, 0.0, -p.load_n))],
            refine=[],
            mesh_size=spec.mesh_size_mm or min(p.width, p.height) / 3.0,
            reference={"template": "cantilever", **p.model_dump()},
            name="cantilever",
        )
    if spec.template == "nafems_le1":
        # NAFEMS LE1 elliptic membrane (NAFEMS R0015, 1990): a quarter of the membrane between
        # x²/2000² + y²/1000² = 1 and x²/3250² + y²/2750² = 1 (mm), 10 MPa outward pressure on
        # the outer edge, symmetry on x = 0 and y = 0. Plane stress is modelled as half the
        # 100 mm thickness with a mid-plane symmetry face, which is exact for in-plane loading.
        t = 50.0
        outer = cq.Workplane().ellipse(3250.0, 2750.0).extrude(t)
        inner = cq.Workplane().ellipse(2000.0, 1000.0).extrude(t)
        quadrant = cq.Workplane().box(3300.0, 2800.0, t, centered=False)
        return Model(
            shape=outer.cut(inner).intersect(quadrant).val(),
            supports=[("<Y", "y"), ("<X", "x"), ("<Z", "z")],
            loads=[PressureLoad(faces="not %PLANE then >X", value=-10.0)],
            refine=[("not %PLANE then <X", 25.0)],
            mesh_size=spec.mesh_size_mm or 100.0,
            reference={"template": "nafems_le1"},
            name="nafems_le1",
        )
    p2 = PlateHoleParams.model_validate(spec.params)
    shape = (
        cq.Workplane()
        .box(p2.length, p2.width, p2.thickness)
        .faces(">Z")
        .workplane()
        .hole(p2.hole_diameter)
        .val()
    )
    force = p2.stress_mpa * p2.width * p2.thickness
    return Model(
        shape=shape,
        supports=[("<X", "xyz")],
        loads=[ForceLoad(faces=">X", vector=(force, 0.0, 0.0))],
        refine=[("%CYLINDER", p2.hole_diameter / 14.0)],
        mesh_size=spec.mesh_size_mm or max(p2.thickness, p2.width / 12.0),
        reference={"template": "plate_with_hole", **p2.model_dump()},
        name="plate_with_hole",
    )


def _model(spec: FeaSpec) -> Model:
    if spec.template is not None:
        return _template(spec)
    from vector.forge.ops.cad import bbox, build_part

    assert spec.part is not None
    _, shape = build_part(spec.part)
    lo, hi = bbox(shape)
    sides = sorted(b - a for a, b in zip(lo, hi, strict=True))
    diag = math.sqrt(sum(s * s for s in sides))
    return Model(
        shape=shape,
        supports=[(s.faces, s.dofs) for s in spec.supports],
        loads=list(spec.loads),
        refine=[(r.faces, r.size_mm) for r in spec.refine],
        mesh_size=spec.mesh_size_mm or max(sides[0] / 2.0, diag / 60.0),
        reference=None,
        name=spec.part.name,
    )


def _material(spec: FeaSpec) -> dict[str, Any]:
    from vector.forge import materials

    mid = spec.material or (spec.part.material if spec.part else None)
    explicit = mid is not None or spec.youngs_modulus_mpa is not None
    if spec.template == "nafems_le1" and not explicit:
        # the benchmark's own material, so its published target applies
        return {
            "id": None,
            "name": "NAFEMS LE1 benchmark material (E 210 GPa, ν 0.3)",
            "youngs_modulus_mpa": 210_000.0,
            "poisson": 0.3,
            "density_kg_m3": 7800.0,
            "yield_strength_mpa": None,
            "source": "NAFEMS R0015 (1990), test LE1",
        }
    if spec.template == "arm6_upper_arm" and mid is None and spec.youngs_modulus_mpa is None:
        mid = "al6061-t6"  # the arm's machined housings
    if spec.template is not None and mid is None and spec.youngs_modulus_mpa is None:
        mid = "steel-1018"
    m = materials.get(mid) if mid else None
    if mid and m is None:
        raise OperationError("invalid_spec", f"no material {mid!r} in the database")
    e = spec.youngs_modulus_mpa or (
        m.youngs_modulus_gpa * 1000.0 if m and m.youngs_modulus_gpa is not None else None
    )
    nu = spec.poisson if spec.poisson is not None else (m.poisson if m else None)
    rho = spec.density_kg_m3 or (m.density_kg_m3 if m else None)
    if e is None or nu is None:
        raise OperationError("invalid_spec", "the material needs a Young's modulus and Poisson")
    return {
        "id": m.id if m else None,
        "name": m.name if m else "user-defined",
        "youngs_modulus_mpa": float(e),
        "poisson": float(nu),
        "density_kg_m3": float(rho) if rho else None,
        "yield_strength_mpa": m.yield_strength_mpa if m else None,
        "source": materials.SOURCES.get(m.source, m.source) if m else "given in the request",
    }


def _faces(shape: Any, sel: str) -> list[Any]:
    cq = _cq()
    if sel.startswith("box:"):
        # faces whose centre lies in an axis-aligned box: "box:x0,y0,z0,x1,y1,z1" (mm)
        try:
            v = [float(x) for x in sel[4:].split(",")]
            if len(v) != 6 or not all(math.isfinite(x) for x in v):
                raise ValueError
        except ValueError as exc:
            raise OperationError("invalid_spec", f"bad box selector {sel[:80]!r}") from exc
        lo, hi = v[:3], v[3:]
        faces = [
            f
            for f in shape.Faces()
            if all(lo[i] <= c <= hi[i] for i, c in enumerate(f.Center().toTuple()))
        ]
        if not faces:
            raise OperationError("invalid_spec", f"face selector {sel!r} selects no face")
        return faces
    try:
        wp = cq.Workplane().add(shape)
        for part in sel.split(" then "):  # successive filters, e.g. "%CYLINDER then <X"
            wp = wp.faces(part.strip())
        found = wp.vals()
    except Exception as exc:
        raise OperationError("invalid_spec", f"face selector {sel!r} failed: {exc}") from exc
    faces = [f for f in found if hasattr(f, "Area")]
    if not faces:
        raise OperationError("invalid_spec", f"face selector {sel!r} selects no face")
    return faces


# ---- mesh ----------------------------------------------------------------------------------


@dataclass
class Mesh:
    ids: Any  # (n,) gmsh node tags
    xyz: Any  # (n, 3)
    tets: Any  # (m, 10) node tags, gmsh order
    groups: dict[str, Any]  # selector -> (k, 6) node tags of the surface triangles
    surface: Any  # (k, 6) node tags of every boundary triangle: corners, then mid-sides
    drawn: dict[int, tuple[float, float, float]]  # for the picture: mid-sides on the CAD surface
    size: float


def _match_surfaces(gmsh: Any, faces: list[Any]) -> list[int]:
    import numpy as np

    ents = gmsh.model.getEntities(2)
    cents = np.array([gmsh.model.occ.getCenterOfMass(2, t) for _, t in ents])
    areas = np.array([gmsh.model.occ.getMass(2, t) for _, t in ents])
    tags = []
    for f in faces:
        c = f.Center()
        d = np.linalg.norm(cents - np.array([c.x, c.y, c.z]), axis=1)
        d = d + np.abs(areas - f.Area()) / max(f.Area(), 1e-9) * 1e3
        tags.append(int(ents[int(np.argmin(d))][1]))
    return tags


_ANALYTIC = {"Plane", "Cylinder", "Cone", "Sphere", "Torus"}


def _mesh(model: Model, size: float, scale: float, job_dir: str) -> Mesh:
    import gmsh
    import numpy as np

    brep = f"{job_dir}/geometry.brep"
    model.shape.exportBrep(brep)
    groups = {sel: _faces(model.shape, sel) for sel, _ in model.supports}
    for ld in model.loads:
        groups.setdefault(ld.faces, _faces(model.shape, ld.faces))
    refine = [(_faces(model.shape, sel), s * scale) for sel, s in model.refine]
    # refuse a hopeless mesh before gmsh spends the whole job budget on it: tet10 nodes are
    # about 12 V / h³ for a uniform size h, plus about 80 A / s² for a face refined to size s
    # over its 10 s band (calibrated on the templates; rough, so the bound is 3 x the limit)
    estimate = 12.0 * float(model.shape.Volume()) / size**3 + sum(
        80.0 * sum(float(f.Area()) for f in fs) / s**2 for fs, s in refine
    )
    if estimate > 3 * MAX_NODES:
        raise OperationError(
            "too_large",
            f"the mesh would have about {estimate:.3g} nodes (limit {MAX_NODES}); "
            "use a larger mesh size",
        )
    gmsh.initialize(["-noenv"], readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("General.NumThreads", 1)
        gmsh.model.occ.importShapes(brep)
        gmsh.model.occ.synchronize()
        if len(gmsh.model.getEntities(3)) != 1:
            raise OperationError("invalid_spec", "FEA needs exactly one solid body")
        # gmsh's default Frontal-Delaunay surface mesher scrambles some parametric surfaces (e.g.
        # OCC surfaces of linear extrusion of an ellipse: triangles span the whole face); MeshAdapt
        # meshes them correctly, so use it on every surface that is not a standard analytic type
        for _, stag in gmsh.model.getEntities(2):
            if gmsh.model.getType(2, stag) not in _ANALYTIC:
                gmsh.model.mesh.setAlgorithm(2, stag, 1)
        tags = {sel: _match_surfaces(gmsh, fs) for sel, fs in groups.items()}
        gmsh.option.setNumber("Mesh.MeshSizeMax", size)
        gmsh.option.setNumber("Mesh.MeshSizeMin", size / 50.0)
        gmsh.option.setNumber("Mesh.ElementOrder", 2)
        gmsh.option.setNumber("Mesh.SecondOrderLinear", 0)
        gmsh.option.setNumber("Mesh.Optimize", 1)
        if model.detailed:
            # straight-sided C3D10: a curved mid-side node on a 1 mm fillet inverts the element
            gmsh.option.setNumber("Mesh.SecondOrderLinear", 1)
        if refine:
            fields = []
            for fs, s in refine:
                dist = gmsh.model.mesh.field.add("Distance")
                gmsh.model.mesh.field.setNumbers(dist, "SurfacesList", _match_surfaces(gmsh, fs))
                gmsh.model.mesh.field.setNumber(dist, "Sampling", 60)
                thr = gmsh.model.mesh.field.add("Threshold")
                gmsh.model.mesh.field.setNumber(thr, "InField", dist)
                gmsh.model.mesh.field.setNumber(thr, "SizeMin", s)
                gmsh.model.mesh.field.setNumber(thr, "SizeMax", size)
                gmsh.model.mesh.field.setNumber(thr, "DistMin", 2 * s)
                gmsh.model.mesh.field.setNumber(thr, "DistMax", 10 * s)
                fields.append(thr)
            mn = gmsh.model.mesh.field.add("Min")
            gmsh.model.mesh.field.setNumbers(mn, "FieldsList", fields)
            gmsh.model.mesh.field.setAsBackgroundMesh(mn)
        gmsh.model.mesh.generate(3)
        ids, xyz, _ = gmsh.model.mesh.getNodes()
        if len(ids) > MAX_NODES:
            raise OperationError(
                "too_large", f"the mesh has {len(ids)} nodes (limit {MAX_NODES}); use a larger size"
            )
        et, _, en = gmsh.model.mesh.getElements(3)
        if 11 not in list(et):
            raise OperationError("mesh_failed", "gmsh produced no second-order tetrahedra")
        tets = np.asarray(en[list(et).index(11)], dtype=np.int64).reshape(-1, 10)

        def tri6(surface_tags: list[int]) -> Any:
            rows = []
            for t in surface_tags:
                t2, _, n2 = gmsh.model.mesh.getElements(2, t)
                if 9 in list(t2):
                    rows.append(np.asarray(n2[list(t2).index(9)], dtype=np.int64).reshape(-1, 6))
            return np.concatenate(rows) if rows else np.zeros((0, 6), dtype=np.int64)

        group_tris = {sel: tri6(ts) for sel, ts in tags.items()}
        surface = tri6([t for _, t in gmsh.model.getEntities(2)])
        drawn: dict[int, tuple[float, float, float]] = {}
        if model.detailed:  # straight elements: only the picture gets the round holes
            for _, t in gmsh.model.getEntities(2):
                if gmsh.model.getType(2, t) != "Plane":
                    mids = np.unique(tri6([t])[:, 3:])
                    at = np.asarray(xyz).reshape(-1, 3)[np.searchsorted(ids, mids)]
                    near, _ = gmsh.model.getClosestPoint(2, t, at.reshape(-1))
                    drawn |= dict(
                        zip(mids.tolist(), np.reshape(near, (-1, 3)).tolist(), strict=True)
                    )
    finally:
        gmsh.finalize()
    return Mesh(
        ids=np.asarray(ids, dtype=np.int64),
        xyz=np.asarray(xyz, dtype=float).reshape(-1, 3),
        tets=tets,
        groups=group_tris,
        surface=surface,
        drawn=drawn,
        size=size,
    )


# ---- CalculiX ------------------------------------------------------------------------------


def _tri_geometry(mesh: Mesh, index: Any, tris: Any) -> tuple[Any, Any]:
    """Areas and outward unit normals of 6-node boundary triangles."""
    import numpy as np

    p = mesh.xyz[index[tris[:, :3]]]
    n = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    area = 0.5 * np.linalg.norm(n, axis=1)
    n = n / np.maximum(2 * area, 1e-30)[:, None]
    # orient away from the tetrahedron that owns the face
    owner: dict[tuple[int, int, int], int] = {}
    wanted = {tuple(sorted(t)) for t in tris[:, :3].tolist()}
    for k, t in enumerate(mesh.tets[:, :4].tolist()):
        for a, b, c in ((0, 1, 2), (0, 1, 3), (0, 2, 3), (1, 2, 3)):
            key = tuple(sorted((t[a], t[b], t[c])))
            if key in wanted:
                owner[key] = k
    for i, t in enumerate(tris[:, :3].tolist()):
        own = owner.get(tuple(sorted(t)))
        if own is None:
            continue
        inner = next(v for v in mesh.tets[own, :4].tolist() if v not in t)
        if np.dot(n[i], mesh.xyz[index[inner]] - p[i, 0]) > 0:
            n[i] = -n[i]
    return area, n


def _nodal_loads(model: Model, mesh: Mesh, index: Any) -> tuple[dict[int, Any], Any]:
    import numpy as np

    forces: dict[int, Any] = {}
    applied = np.zeros(3)
    for ld in model.loads:
        tris = mesh.groups[ld.faces]
        area, normal = _tri_geometry(mesh, index, tris)
        if isinstance(ld, ForceLoad):
            traction = np.tile(np.asarray(ld.vector, dtype=float) / area.sum(), (len(tris), 1))
        else:
            traction = -ld.value * normal
        for i, t in enumerate(tris.tolist()):
            f = traction[i] * area[i] / 3.0
            for node in t[3:]:
                forces[node] = forces.get(node, np.zeros(3)) + f
        applied += (traction * area[:, None]).sum(axis=0)
    return forces, applied


def _write_deck(
    path: str, model: Model, mesh: Mesh, mat: dict[str, Any], spec: FeaSpec, forces: dict[int, Any]
) -> tuple[dict[int, set[int]], list[float], float]:
    """Write the CalculiX deck; return the held directions per node, the load carried directly by
    held directions (a load on a held degree of freedom never deforms the body: CalculiX's
    reaction output leaves it out, so it is added back when the reactions are reported), and the
    total magnitude of the loads written on free directions (0 = nothing can deform the body)."""
    sets = []
    held: dict[int, set[int]] = {}
    for sel, dofs in model.supports:
        for node in mesh.groups[sel].reshape(-1).tolist():
            held.setdefault(node, set()).update(_DOF[a] - 1 for a in dofs)
    direct = [0.0, 0.0, 0.0]
    free_load = 0.0
    with open(path, "w", encoding="ascii") as f:
        f.write("*NODE\n")
        for n, (x, y, z) in zip(mesh.ids.tolist(), mesh.xyz.tolist(), strict=True):
            f.write(f"{n},{x:.10g},{y:.10g},{z:.10g}\n")
        f.write("*ELEMENT,TYPE=C3D10,ELSET=EALL\n")
        for k, t in enumerate(mesh.tets.tolist(), 1):
            o = (t[0], t[1], t[2], t[3], t[4], t[5], t[6], t[7], t[9], t[8])
            f.write(f"{k}," + ",".join(str(v) for v in o) + "\n")
        for i, (sel, _dofs) in enumerate(model.supports):
            name = f"SUP{i + 1}"
            sets.append(name)
            nodes = sorted(set(mesh.groups[sel].reshape(-1).tolist()))
            f.write(f"*NSET,NSET={name}\n")
            for j in range(0, len(nodes), 12):
                f.write(",".join(str(v) for v in nodes[j : j + 12]) + "\n")
        union = sorted(held)
        f.write("*NSET,NSET=SUPALL\n")
        for j in range(0, len(union), 12):
            f.write(",".join(str(v) for v in union[j : j + 12]) + "\n")
        f.write("*MATERIAL,NAME=M\n*ELASTIC\n")
        f.write(f"{mat['youngs_modulus_mpa']:.10g},{mat['poisson']:.10g}\n")
        if spec.analysis == "modal":
            f.write(f"*DENSITY\n{mat['density_kg_m3'] * 1e-12:.10g}\n")  # tonne/mm^3
        f.write("*SOLID SECTION,ELSET=EALL,MATERIAL=M\n*STEP\n")
        f.write("*STATIC\n" if spec.analysis == "static" else f"*FREQUENCY\n{spec.modes}\n")
        f.write("*BOUNDARY\n")
        for name, (_, dofs) in zip(sets, model.supports, strict=True):
            for axis in dofs:
                f.write(f"{name},{_DOF[axis]},{_DOF[axis]},0\n")
        if spec.analysis == "static" and forces:
            f.write("*CLOAD\n")
            for node, vec in sorted(forces.items()):
                for c in range(3):
                    if vec[c] == 0.0:
                        continue
                    if c in held.get(node, ()):
                        direct[c] += float(vec[c])
                    else:
                        free_load += abs(float(vec[c]))
                        f.write(f"{node},{c + 1},{vec[c]:.12g}\n")
        f.write("*NODE FILE\nU\n")
        if spec.analysis == "static":
            f.write("*EL FILE\nS\n")
            f.write("*NODE PRINT,NSET=SUPALL\nRF\n")
        f.write("*END STEP\n")
    return held, direct, free_load


def _frd_blocks(path: str, name: str, ncomp: int) -> list[dict[int, list[float]]]:
    blocks: list[dict[int, list[float]]] = []
    current: dict[int, list[float]] | None = None
    with open(path, encoding="ascii", errors="replace") as f:
        for line in f:
            if line.startswith(" -4"):
                current = {} if line.split()[1] == name else None
                if current is not None:
                    blocks.append(current)
            elif current is not None and line.startswith(" -1"):
                current[int(line[3:13])] = [
                    float(line[13 + 12 * k : 25 + 12 * k]) for k in range(ncomp)
                ]
            elif line.startswith(" -3"):
                current = None
    return blocks


_NUM = r"[-+]?\d*\.?\d+(?:[EeDd][-+]?\d+)?"


def _held_reactions(dat: str, held: dict[int, set[int]]) -> list[float] | None:
    """Sum of the nodal reaction forces in the held directions only.

    CalculiX prints the internal force of every listed node in all three directions; in a
    direction that is not held it simply equals the load applied there, so it is not a reaction.
    """
    i = dat.find("forces (fx,fy,fz) for set SUPALL")
    if i < 0:
        return None
    total = [0.0, 0.0, 0.0]
    seen = 0
    for line in dat[i:].splitlines()[1:]:
        parts = line.split()
        if len(parts) == 4 and parts[0].isdigit():
            node = int(parts[0])
            vals = [float(v.replace("D", "E")) for v in parts[1:]]
            for c in held.get(node, ()):
                total[c] += vals[c]
            seen += 1
        elif seen and not line.strip():
            break
    return total if seen else None


def _frequencies(dat: str) -> list[float]:
    i = dat.find("E I G E N V A L U E   O U T P U T")
    if i < 0:
        return []
    freqs = []
    for line in dat[i:].splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 4 and parts[0].isdigit():
            freqs.append(float(parts[3]))
        elif freqs and not line.strip():
            break
    return freqs


# ---- one solve -----------------------------------------------------------------------------


def _von_mises(s: Any) -> Any:
    import numpy as np

    sx, sy, sz, sxy, syz, szx = (s[:, k] for k in range(6))
    return np.sqrt(
        0.5 * ((sx - sy) ** 2 + (sy - sz) ** 2 + (sz - sx) ** 2) + 3 * (sxy**2 + syz**2 + szx**2)
    )


# gmsh tet10 mid-side nodes 4..9 sit on edges (0,1) (1,2) (2,0) (3,0) (3,2) (3,1)
_TET10_EDGES = ((0, 1), (1, 2), (0, 2), (0, 3), (2, 3), (1, 3))
# a degree-3 rule on the tetrahedron (barycentric points, weights summing to 1); det J of a
# quadratic tetrahedron is a cubic, so the curved-element volume is integrated exactly
_TET_RULE = (
    (0.25, 0.25, 0.25, 0.25, -0.8),
    *((*(0.5 if i == k else 1.0 / 6.0 for i in range(4)), 0.45) for k in range(4)),
)


def _tet_volume(mesh: Mesh, index: Any) -> float:
    """Volume of the curved (second-order) elements: their mid-side nodes lie on the true
    geometry, so a round part's volume is not short by the chord error of straight tets."""
    import numpy as np

    p = mesh.xyz[index[mesh.tets]]  # (m, 10, 3)
    mid = {e: 4 + k for k, e in enumerate(_TET10_EDGES)}
    total = np.zeros(len(p))
    for *lam, w in _TET_RULE:
        grads = []
        for a in range(4):  # ∂x/∂L_a with the L treated as independent
            g = (4 * lam[a] - 1) * p[:, a]
            for b in range(4):
                if b != a:
                    g = g + 4 * lam[b] * p[:, mid[(min(a, b), max(a, b))]]
            grads.append(g)
        jac = np.stack([grads[k] - grads[0] for k in (1, 2, 3)], axis=2)
        total += w * np.linalg.det(jac)
    return float(np.abs(total).sum() / 6.0)


def _solve(
    model: Model, spec: FeaSpec, mat: dict[str, Any], ctx: JobContext, scale: float, tag: str
) -> dict[str, Any]:
    import numpy as np

    mesh = _mesh(model, model.mesh_size * scale, scale, ctx.job_dir)
    index = np.zeros(int(mesh.ids.max()) + 1, dtype=np.int64)
    index[mesh.ids] = np.arange(len(mesh.ids))
    forces, applied = _nodal_loads(model, mesh, index) if spec.analysis == "static" else ({}, None)
    deck = f"{tag}.inp"
    held, direct, free_load = _write_deck(f"{ctx.job_dir}/{deck}", model, mesh, mat, spec, forces)
    ctx.run_solver("ccx", ["-i", tag], ctx.solver_timeout_s)
    with open(f"{ctx.job_dir}/{tag}.dat", encoding="ascii", errors="replace") as f:
        dat = f.read()
    out: dict[str, Any] = {
        "mesh": {
            "nodes": len(mesh.ids),
            "elements": len(mesh.tets),
            "element": "C3D10 (10-node tetrahedron)",
            "size_mm": mesh.size,
            "volume_mm3": _tet_volume(mesh, index),
        },
        "_mesh": mesh,
        "_index": index,
        "deck": deck,
    }
    disp_blocks = _frd_blocks(f"{ctx.job_dir}/{tag}.frd", "DISP", 3)
    if spec.analysis == "static":
        if not disp_blocks:
            raise OperationError("solver_failed", "CalculiX wrote no displacements")
        u = np.zeros((len(mesh.ids), 3))
        for n, v in disp_blocks[-1].items():
            if n < len(index):
                u[index[n]] = v
        s = np.zeros((len(mesh.ids), 6))
        stress_blocks = _frd_blocks(f"{ctx.job_dir}/{tag}.frd", "STRESS", 6)
        for n, v in stress_blocks[-1].items() if stress_blocks else []:
            if n < len(index):
                s[index[n]] = v
        vm = _von_mises(s)
        umag = np.linalg.norm(u, axis=1)
        # only faces held in every direction (clamps) make singular stresses; a symmetry or
        # roller face held in one direction does not, so it is not excluded
        held_by_face: dict[str, set[str]] = {}
        for sel, dofs in model.supports:  # one face may be held by several entries (x + yz)
            held_by_face.setdefault(sel, set()).update(dofs)
        clamps = [sel for sel, dofs in held_by_face.items() if set("xyz") <= dofs]
        sup_nodes = (
            np.unique(np.concatenate([mesh.groups[sel].reshape(-1) for sel in clamps]))
            if clamps
            else np.zeros(0, dtype=int)
        )
        sup_xyz = mesh.xyz[index[sup_nodes]]
        near = np.zeros(len(mesh.ids), dtype=bool)
        radius = 1.5 * mesh.size
        # chunked so the temporary nodes x chunk x 3 array stays near 120 MB on any mesh
        step = max(1, int(5_000_000 // max(1, len(mesh.xyz))))
        for j in range(0, len(sup_xyz), step):
            chunk = sup_xyz[j : j + step]
            d = np.linalg.norm(mesh.xyz[:, None, :] - chunk[None, :, :], axis=2).min(axis=1)
            near |= d < radius
        away = np.where(~near)[0]
        iu, iv = int(np.argmax(umag)), int(np.argmax(vm))
        ia = int(away[np.argmax(vm[away])]) if len(away) else iv
        rf = _held_reactions(dat, held)
        # force the supports exert on the body: CalculiX's reaction plus loads on held directions
        total_r = None if rf is None else np.asarray(rf) - np.asarray(direct)
        out.update(
            u=u,
            s=s,
            vm=vm,
            max_displacement_mm=float(umag[iu]),
            max_displacement_at_mm=[float(x) for x in mesh.xyz[iu]],
            max_von_mises_mpa=float(vm[iv]),
            max_von_mises_at_mm=[float(x) for x in mesh.xyz[iv]],
            max_von_mises_at_support=bool(near[iv]),
            max_von_mises_away_from_supports_mpa=float(vm[ia]),
            max_von_mises_away_at_mm=[float(x) for x in mesh.xyz[ia]],
            support_exclusion_radius_mm=radius,
            applied_force_n=[float(x) for x in (applied if applied is not None else [])],
            load_on_held_directions_n=[float(x) for x in direct],
            total_reaction_n=None if total_r is None else [float(x) for x in total_r],
            _loaded_force_sum=float(sum(np.abs(v).sum() for v in forces.values())),
            _free_load_sum=float(free_load),
        )
    else:
        freqs = _frequencies(dat)
        if not freqs:
            raise OperationError("solver_failed", "CalculiX reported no eigenfrequencies")
        modes = []
        for b in disp_blocks[: len(freqs)]:
            m = np.zeros((len(mesh.ids), 3))
            for n, v in b.items():
                if n < len(index):
                    m[index[n]] = v
            peak = np.linalg.norm(m, axis=1).max()
            modes.append(m / peak if peak > 0 else m)
        out.update(frequencies_hz=freqs, modes=modes)
    return out


# ---- references ----------------------------------------------------------------------------


def _reference(model: Model, mat: dict[str, Any], res: dict[str, Any], spec: FeaSpec) -> Any:
    import numpy as np

    ref = model.reference
    if ref is None or ref["template"] == "arm6_upper_arm":  # no closed form for this geometry
        return None
    e, nu = mat["youngs_modulus_mpa"], mat["poisson"]
    if ref["template"] == "cantilever":
        length, b, h = ref["length"], ref["width"], ref["height"]
        inertia, area = b * h**3 / 12.0, b * h
        if spec.analysis == "modal":
            rho = mat["density_kg_m3"] * 1e-12
            f1 = (1.8751041**2 / (2 * math.pi)) * math.sqrt(
                e * min(inertia, h * b**3 / 12.0) / (rho * area * length**4)
            )
            got = res["frequencies_hz"][0]
            return {
                "quantity": "first bending frequency (Hz)",
                "formula": "Euler-Bernoulli: f1 = (1.8751^2 / 2π) √(EI / (ρ A L^4))",
                "expected": f1,
                "computed": got,
                "difference_pct": 100 * (got - f1) / f1,
                "tolerance_pct": 3.0,
                "note": "shear and rotary inertia lower a 3D beam's frequency slightly",
            }
        p = ref["load_n"]
        g = e / (2 * (1 + nu))
        eb = p * length**3 / (3 * e * inertia)
        timo = eb + p * length / (5.0 / 6.0 * g * area)
        mesh = res["_mesh"]
        tip = float(-res["u"][:, 2].min())
        mid = np.where(
            (np.abs(mesh.xyz[:, 0] - length / 2) < mesh.size * 0.6)
            & (np.abs(mesh.xyz[:, 2] - h / 2) < 1e-6)
        )[0]
        sx = float(res["s"][mid, 0].mean()) if len(mid) else float("nan")
        sref = p * (length / 2) * (h / 2) / inertia
        return {
            "quantity": "tip deflection (mm) and mid-span bending stress (MPa)",
            "formula": "Timoshenko δ = PL³/3EI + PL/(κGA), κ = 5/6; σ = M c / I at L/2",
            "expected": timo,
            "computed": tip,
            "euler_bernoulli_mm": eb,
            "difference_pct": 100 * (tip - timo) / timo,
            "tolerance_pct": 2.0,
            "stress_expected_mpa": sref,
            "stress_computed_mpa": sx,
            "stress_difference_pct": 100 * (sx - sref) / sref,
            "stress_tolerance_pct": 2.0,
            "note": "a fully clamped 3D root is slightly stiffer than beam theory assumes",
        }
    if spec.analysis == "modal":
        return None
    if ref["template"] == "nafems_le1":
        mesh = res["_mesh"]
        tol = 1e-3
        at_d = np.where((np.abs(mesh.xyz[:, 0] - 2000.0) < tol) & (np.abs(mesh.xyz[:, 1]) < tol))[0]
        got = float(res["s"][at_d, 1].mean()) if len(at_d) else float("nan")
        target = 92.7
        return {
            "quantity": "σyy at point D (x 2000, y 0 mm), MPa",
            "formula": "NAFEMS LE1 target value 92.7 MPa (NAFEMS R0015, 1990)",
            "expected": target,
            "basis": "NAFEMS reference value",
            "computed": got,
            "difference_pct": 100 * (got - target) / target,
            "tolerance_pct": 3.0,
            "note": f"mean of the {len(at_d)} nodes through the thickness at D; NAFEMS judges "
            "results within 2-3 % of the target as good for coarse meshes",
        }
    w, d, sigma = ref["width"], ref["hole_diameter"], ref["stress_mpa"]
    net = sigma * w / (w - d)
    kt = 2.0 + (1.0 - d / w) ** 3
    got = res["max_von_mises_away_from_supports_mpa"] / net
    return {
        "quantity": "stress concentration factor at the hole (net section)",
        "formula": "Heywood: Kt,n = 2 + (1 - d/W)^3 (Peterson's Stress Concentration Factors)",
        "expected": kt,
        "computed": got,
        "difference_pct": 100 * (got - kt) / kt,
        "tolerance_pct": 5.0,
        "note": "peak von Mises at the hole edge (uniaxial there) over the net-section stress",
    }


# ---- display -------------------------------------------------------------------------------


def _b64(a: Any, dtype: str) -> str:
    import numpy as np

    return base64.b64encode(np.ascontiguousarray(a, dtype=dtype).tobytes()).decode()


def _display(res: dict[str, Any], analysis: str) -> dict[str, Any] | None:
    import numpy as np

    mesh, index = res["_mesh"], res["_index"]
    # each six-node triangle is drawn as four, so holes look round
    tris = mesh.surface[:, [[0, 3, 5], [3, 1, 4], [5, 4, 2], [3, 4, 5]]].reshape(-1, 3)
    parts = 4
    if len(tris) > DISPLAY_TRIANGLES:
        tris, parts = mesh.surface[:, :3], 1
    if len(tris) > DISPLAY_TRIANGLES:
        return None
    used, inv = np.unique(tris.reshape(-1), return_inverse=True)
    rows = index[used]
    xyz = mesh.xyz[rows].copy()
    for i, tag in enumerate(used.tolist()):
        xyz[i] = mesh.drawn.get(tag, xyz[i])
    out: dict[str, Any] = {
        "unit": "mm",
        "vertices": len(used),
        "triangles": len(tris),
        "triangles_per_element_face": parts,
        "positions_b64": _b64(xyz, "<f4"),
        "indices_b64": _b64(inv.reshape(-1), "<u4"),
    }
    if analysis == "static":
        out["displacement_b64"] = _b64(res["u"][rows], "<f4")
        out["von_mises_b64"] = _b64(res["vm"][rows], "<f4")
    else:
        out["modes_b64"] = [_b64(m[rows], "<f4") for m in res["modes"][:6]]
    return out


# ---- operation -----------------------------------------------------------------------------


def _check(name: str, ok: bool, detail: str) -> dict[str, Any]:
    return {"name": name, "status": "passed" if ok else "failed", "detail": detail}


def op_solve(args: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
    import cadquery as cq
    import gmsh

    spec = FeaSpec.model_validate(args.get("fea"))
    ctx.engines["gmsh"] = str(gmsh.__version__)
    ctx.engines["cadquery"] = cq.__version__
    ctx.engines["calculix"] = "ccx (CalculiX)"
    model = _model(spec)
    mat = _material(spec)
    if spec.analysis == "modal" and not mat["density_kg_m3"]:
        raise OperationError("invalid_spec", "a modal analysis needs the material density")
    exact_volume = float(model.shape.Volume())
    res = _solve(model, spec, mat, ctx, 1.0, "fea")
    ctx.keep("fea.inp")
    ctx.keep("fea.frd")
    checks = []
    vol = res["mesh"]["volume_mm3"]
    dv = abs(vol - exact_volume) / exact_volume
    checks.append(
        _check(
            "mesh_volume",
            dv < 0.01,
            f"tetrahedra {vol:.6g} mm³ vs exact B-rep {exact_volume:.6g} mm³ "
            f"({100 * dv:.3f} %, tolerance 1 %)",
        )
    )
    summary: dict[str, Any] = {}
    if spec.analysis == "static":
        applied = res["applied_force_n"]
        total = res["total_reaction_n"]
        if total is None:
            checks.append(_check("equilibrium", False, "no reaction totals in the solver output"))
        else:
            resid = math.dist([a + r for a, r in zip(applied, total, strict=True)], [0, 0, 0])
            scale = max(math.hypot(*applied), res["_loaded_force_sum"], 1e-12)
            checks.append(
                _check(
                    "equilibrium",
                    resid / scale < 1e-4,
                    f"applied {[round(x, 6) for x in applied]} N, support reactions "
                    f"{[round(x, 6) for x in total]} N (all supports together), residual "
                    f"{resid / scale:.2e} (≤ 1e-4)",
                )
            )
        # a load that lands only on held directions (e.g. a clamped face that is also the loaded
        # face) deforms nothing: zero response must never read as a verified analysis
        loaded = res["_loaded_force_sum"]
        moves = res["max_displacement_mm"] > 0.0 and res["_free_load_sum"] > 1e-9 * max(loaded, 1)
        checks.append(
            _check(
                "load_path",
                moves,
                f"{res['_free_load_sum']:.6g} N of {loaded:.6g} N nodal load acts on free "
                f"directions; max displacement {res['max_displacement_mm']:.6g} mm"
                + ("" if moves else " — the loads act only on supported directions"),
            )
        )
        ys = mat["yield_strength_mpa"]
        peak = res["max_von_mises_away_from_supports_mpa"]
        summary = {
            "max_displacement_mm": res["max_displacement_mm"],
            "max_displacement_at_mm": res["max_displacement_at_mm"],
            "max_von_mises_mpa": res["max_von_mises_mpa"],
            "max_von_mises_at_mm": res["max_von_mises_at_mm"],
            "max_von_mises_at_support": res["max_von_mises_at_support"],
            "max_von_mises_away_from_supports_mpa": peak,
            "max_von_mises_away_at_mm": res["max_von_mises_away_at_mm"],
            "support_exclusion_radius_mm": res["support_exclusion_radius_mm"],
            "safety_factor_yield": (ys / peak) if ys and peak > 0 else None,
            # including the stress concentration where the model is held (a modelling artefact
            # of a rigid hold, shown so the excluded region is not hidden)
            "safety_factor_yield_incl_support": (
                ys / res["max_von_mises_mpa"] if ys and res["max_von_mises_mpa"] > 0 else None
            ),
            "applied_force_n": applied,
            "support_reaction_n": res["total_reaction_n"],
            "load_on_held_directions_n": res["load_on_held_directions_n"],
        }
    else:
        summary = {"frequencies_hz": res["frequencies_hz"]}
    convergence = None
    if spec.convergence:
        # the arm link case runs three meshes (h, h/1.3, h/1.69) and needs < 5 % between the two
        # finest; the benchmarks compare two meshes
        three = spec.template == "arm6_upper_arm"
        step = 1.3 if three else 1.5

        def finer(scale: float, tag: str) -> dict[str, Any]:
            run = _solve(model, spec, mat, ctx, scale, tag)
            run.pop("_mesh", None)  # only the first mesh is displayed; free the others
            run.pop("_index", None)
            return run

        runs = [res, finer(1 / step, "fea_fine")]
        if three:
            runs.append(finer(1 / step**2, "fea_finest"))
        if spec.analysis == "static":
            quantities = [
                ("max displacement", "max_displacement_mm", 5.0 if three else 2.0),
                (
                    "peak von Mises away from supports",
                    "max_von_mises_away_from_supports_mpa",
                    5.0 if three else 10.0,
                ),
            ]
            values = {label: [r[key] for r in runs] for label, key, _ in quantities}
        else:
            quantities = [("first frequency", "", 2.0)]
            values = {"first frequency": [r["frequencies_hz"][0] for r in runs]}
        rows = []
        for label, _, tol in quantities:
            vals = values[label]
            a, b = vals[-2], vals[-1]
            change = 100 * abs(b - a) / max(abs(b), 1e-30)
            rows.append(
                {
                    "quantity": label,
                    "coarse": vals[0],
                    "fine": b,
                    "values": vals,
                    "change_pct": change,
                    "tolerance_pct": tol,
                }
            )
        convergence = {
            "coarse_nodes": res["mesh"]["nodes"],
            "fine_nodes": runs[-1]["mesh"]["nodes"],
            "nodes": [r["mesh"]["nodes"] for r in runs],
            "sizes_mm": [r["mesh"]["size_mm"] for r in runs],
            "rows": rows,
        }
        ys = mat["yield_strength_mpa"]
        if three and spec.analysis == "static" and ys:
            # the safety factor uses the highest peak of the three meshes (conservative)
            worst = max(values["peak von Mises away from supports"])
            summary["safety_factor_yield"] = ys / worst if worst > 0 else None
            summary["safety_factor_basis"] = (
                f"yield {ys} MPa / highest peak of the {len(runs)} meshes {worst:.4g} MPa"
            )
        checks.append(
            _check(
                "mesh_convergence",
                all(r["change_pct"] <= r["tolerance_pct"] for r in rows),
                f"{len(runs)} meshes ({', '.join(str(n) for n in convergence['nodes'])} nodes); "
                + "; ".join(
                    f"{r['quantity']}: {r['change_pct']:.2f} % between the two finest "
                    f"(≤ {r['tolerance_pct']:g} %)"
                    for r in rows
                ),
            )
        )
    reference = _reference(model, mat, res, spec)
    if reference is not None:
        ok = abs(reference["difference_pct"]) <= reference["tolerance_pct"]
        detail = (
            f"{reference['quantity']}: computed {reference['computed']:.6g}, "
            f"{reference.get('basis', 'closed form')} {reference['expected']:.6g} "
            f"({reference['difference_pct']:+.2f} %, tolerance "
            f"{reference['tolerance_pct']:g} %)"
        )
        if "stress_difference_pct" in reference:
            ok = ok and abs(reference["stress_difference_pct"]) <= reference["stress_tolerance_pct"]
            detail += (
                f"; mid-span stress {reference['stress_computed_mpa']:.6g} vs "
                f"{reference['stress_expected_mpa']:.6g} MPa "
                f"({reference['stress_difference_pct']:+.2f} %)"
            )
        checks.append(_check("reference", ok, detail))
        # a reference point with no mesh node gives NaN: report it as missing (the check above
        # already failed), never as a non-JSON number that would crash the worker's reply
        reference = {
            k: None if isinstance(v, float) and not math.isfinite(v) else v
            for k, v in reference.items()
        }
    basis = (reference or {}).get("basis", "closed-form reference")
    return {
        "name": model.name,
        "analysis": spec.analysis,
        "template": spec.template,
        "material": mat,
        "mesh": res["mesh"],
        **summary,
        "convergence": convergence,
        "load_case": (model.reference or {}).get("load_case"),
        "load_basis": {
            k: v
            for k, v in (model.reference or {}).items()
            if k in ("distal_mass_kg", "j2_moment_nm", "end_force_n")
        }
        or None,
        "reference": reference,
        "checks": checks,
        "verified": all(c["status"] == "passed" for c in checks),
        "evidence": f"{basis} + numerical checks"
        if reference
        else "numerical checks only (mesh volume, load path, equilibrium bookkeeping, mesh "
        "convergence); no closed-form reference exists for this geometry",
        "display": _display(res, spec.analysis),
        "files": {"deck": "fea.inp", "results": "fea.frd"},
        "method": "gmsh second-order tetrahedra (C3D10), CalculiX linear "
        + ("static" if spec.analysis == "static" else "eigenfrequency (Lanczos)")
        + " solve; loads as consistent nodal forces of a uniform traction; nodal stresses "
        "extrapolated and averaged by CalculiX",
    }


OPS = [
    Operation(
        "fea.solve",
        op_solve,
        preload=("cadquery", "numpy", "gmsh"),
        summary="3D static or modal FEA",
    ),
]
