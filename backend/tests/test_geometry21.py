"""Day 21: geometry and CAD intelligence V0 (``vector.geometry``).

The library is pure: idealised primitives in a hierarchy of coordinate frames, mates for
relative placement, interference and clearance checks that state the method behind each result
(bounding boxes vs. exact or certified distances), a glTF visualisation export, version
history and staleness against the source design. These tests cover primitives, units,
transforms and their composition and inverses, hierarchy, relative positioning, component
identity, invalid and missing dimensions, bounding-volume intersection vs. interference,
clearance, stale detection and explicit regeneration, export consistency, provenance,
Guardian, the API, the base install without CAD packages, and the environmental-monitor
challenge end to end.
"""

from __future__ import annotations

import asyncio
import base64
import json
import math
import struct
import subprocess
import sys
import textwrap
import time
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from tests.test_design20 import P, challenge_changes, design_env, monitor_concept, ok
from vector.geometry import (
    TOOL_IDS,
    assembly,
    checks,
    collide,
    convert,
    export,
    project,
    report,
)
from vector.geometry import shapes as sh
from vector.geometry import transform as tf
from vector.geometry.spec import MAX_PARTS, GeometrySpec
from vector.tools import GeometryService, ToolError

OWNER = "user:owner"
AGENT = "agent:engineering"
SYN = {"kind": "synthetic", "note": "synthetic test value; not data about a real part"}


def D(value: float | None, unit: str = "mm", origin: str = "assumed") -> dict[str, Any]:
    if value is None:
        return {"value": None, "required_source": "datasheet"}
    return {"value": value, "unit": unit, "origin": origin, "source": SYN}


def part(pid: str, kind: str, dims: dict[str, Any], **kw: Any) -> dict[str, Any]:
    base = {"id": pid, "name": pid, "kind": kind, "dims": dims,
            "placement": {"translation": [0, 0, 0]}}  # fmt: skip
    base.update(kw)
    return base


def spec_of(parts: list[dict[str, Any]], **kw: Any) -> dict[str, Any]:
    return {"schema": "geometry.spec.v0", "title": "test", "parts": parts, **kw}


def at(x: float, y: float = 0.0, z: float = 0.0, rot: Any = (0, 0, 0)) -> dict[str, Any]:
    return {"translation": [x, y, z], "rotation_deg": list(rot)}


def run(e: Any, tool: str, args: dict[str, Any], actor: str = OWNER) -> Any:
    """A tool call through the Guardian-checked tool service (as the owner by default)."""
    return e.run(tool, args, actor=actor)


def run_checks(s: dict[str, Any]) -> dict[str, Any]:
    v = project.validate(s)
    return checks.check(v, assembly.resolve(v))


def geometry_env(tmp: Path) -> tuple[Any, Any, Any, GeometryService]:
    e, csvc, d = design_env(tmp)
    g = GeometryService(e.db)
    g.tools = e.svc
    e.svc.base.geometry = g
    return e, csvc, d, g


def enclosure_spec() -> dict[str, Any]:
    """A hollow enclosure with a board and a cell placed by mates."""
    return spec_of(
        [
            part("enc", "hollow_box", {"x": D(100), "y": D(60), "z": D(40), "wall": D(3)},
                 role="envelope"),
            part("board", "box", {"x": D(50), "y": D(20), "z": D(1.6)},
                 placement={"translation": None}),
            part("cell", "cylinder", {"radius": D(9), "height": D(65)},
                 placement={"translation": None, "rotation_deg": [0, 90, 0]}),
        ],
        assemblies=[{"id": "dev", "name": "device", "envelope": "enc"}],
        mates=[
            {"id": "m1", "part": "board", "target": "enc", "target_anchor": "inner-z",
             "gap": {"value": 5, "unit": "mm"}, "offset": [20, -12, 0]},
            {"id": "m2", "part": "cell", "anchor": "+x", "target": "enc",
             "target_anchor": "inner-z", "offset": [-10, 14, 0]},
        ],
        rules=[{"id": "r1", "a": "cell", "b": "board", "min": 2, "unit": "mm"}],
    )  # fmt: skip


def _dev(s: dict[str, Any]) -> dict[str, Any]:
    for p in s["parts"]:
        p["assembly"] = "dev"
    return s


# ---- primitives and units --------------------------------------------------------------------


def test_primitives_volume_bounds_and_closed_meshes() -> None:
    cases = {
        "box": ({"x": 2.0, "y": 3.0, "z": 4.0}, 24.0, (1.0, 1.5, 2.0)),
        "hollow_box": ({"x": 4.0, "y": 4.0, "z": 4.0, "wall": 1.0}, 64.0 - 8.0, (2.0, 2.0, 2.0)),
        "cylinder": ({"radius": 1.0, "height": 2.0}, 2 * math.pi, (1.0, 1.0, 1.0)),
        "sphere": ({"radius": 2.0}, 32 / 3 * math.pi, (2.0, 2.0, 2.0)),
        "cone": ({"radius": 2.0, "top_radius": 1.0, "height": 3.0}, 7 * math.pi, (2.0, 2.0, 1.5)),
    }
    for kind, (d, vol, he) in cases.items():
        s = sh.Shape(kind, kind, d)
        assert sh.volume(s) == pytest.approx(vol), kind
        lo, hi = sh.aabb(s)
        assert hi == pytest.approx(he) and lo == pytest.approx(tuple(-x for x in he)), kind
        _pos, idx = sh.mesh(s, 16)
        edges: dict[tuple[int, int], int] = {}
        for i in range(0, len(idx), 3):
            t = idx[i : i + 3]
            for a, b in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
                edges[(a, b)] = edges.get((a, b), 0) + 1
        # closed and consistently oriented: every directed edge has exactly one reverse
        assert all(edges.get((b, a)) == 1 for (a, b) in edges), kind
    # an L-shaped (non-convex) extrusion, centred on its bounding box
    L = ((0.0, 0.0), (2.0, 0.0), (2.0, 1.0), (1.0, 1.0), (1.0, 2.0), (0.0, 2.0))
    prism = sh.Shape("L", "prism", {"height": 1.0}, polygon=tuple((x - 1, y - 1) for x, y in L))
    assert sh.volume(prism) == pytest.approx(3.0)
    assert not prism.exact_convex and sh.simple(prism.polygon) and not sh.is_convex(prism.polygon)
    assert len(sh.triangulate(prism.polygon)) == 4


def test_units_are_converted_and_invalid_dimensions_refused() -> None:
    s = project.validate(spec_of([
        part("a", "box", {"x": D(1, "in"), "y": D(2, "cm"), "z": D(0.003, "m")}),
    ]))  # fmt: skip
    r = assembly.resolve(s)
    assert r["shapes"]["a"].d == pytest.approx({"x": 0.0254, "y": 0.02, "z": 0.003})
    for bad in (D(0), D(-5), D(5, "kg"), D(5, "s"), {"value": 2}):
        with pytest.raises(ValidationError):
            GeometrySpec.model_validate(
                spec_of([part("a", "box", {"x": bad, "y": D(1), "z": D(1)})])
            )
    with pytest.raises(ValidationError):  # an unknown dimension cannot carry a value
        GeometrySpec.model_validate(spec_of([part("a", "sphere", {"radius": {
            "value": 3, "unit": "mm", "origin": "unknown"}})]))  # fmt: skip
    with pytest.raises(ValidationError):  # a measured value needs a reference
        GeometrySpec.model_validate(spec_of([part("a", "sphere", {"radius": {
            "value": 3, "unit": "mm", "origin": "measured", "source": {"kind": "measurement"}}})]))  # fmt: skip
    with pytest.raises(ValidationError):
        GeometrySpec.model_validate(spec_of([part(f"p{i}", "sphere", {"radius": D(1)})
                                             for i in range(MAX_PARTS + 1)]))  # fmt: skip
    with pytest.raises(ValidationError):  # ids are bounded identifiers, "root" is reserved
        GeometrySpec.model_validate(spec_of([part("root", "sphere", {"radius": D(1)})]))
    # a hollow box whose walls meet is a problem, not a shape
    c = run_checks(spec_of([part("h", "hollow_box", {"x": D(10), "y": D(10), "z": D(10),
                                                     "wall": D(5)})]))  # fmt: skip
    assert not c["valid"] and any("wall" in p for p in c["problems"])


# ---- transforms, composition and hierarchy ---------------------------------------------------


def test_transform_composition_inverse_and_quaternions() -> None:
    a = tf.make((1.0, 2.0, 3.0), (30.0, -45.0, 60.0))
    b = tf.make((-4.0, 0.5, 2.0), (10.0, 20.0, -170.0))
    c = tf.make((0.0, 0.0, 1.0), (0.0, 0.0, 90.0))
    p = (0.3, -0.7, 1.1)
    assert tf.apply(tf.compose(a, b), p) == pytest.approx(tf.apply(a, tf.apply(b, p)))
    assert tf.close(tf.compose(tf.compose(a, b), c), tf.compose(a, tf.compose(b, c)))
    assert tf.close(tf.compose(a, tf.inverse(a)), tf.IDENTITY)
    assert tf.close(tf.compose(tf.inverse(b), b), tf.IDENTITY)
    assert tf.apply(tf.inverse(a), tf.apply(a, p)) == pytest.approx(p)
    assert tf.valid(a)[0] and tf.det(a[0]) == pytest.approx(1.0)
    # rotations about fixed X, then Y, then Z; exact quarter turns
    assert tf.apply(tf.make((0, 0, 0), (0, 0, 90)), (1.0, 0.0, 0.0)) == (0.0, 1.0, 0.0)
    assert tf.apply(tf.make((0, 0, 0), (90, 0, 0)), (0.0, 1.0, 0.0)) == (0.0, 0.0, 1.0)
    xyz = tf.make((0, 0, 0), (90, 0, 90))  # X first: y -> z; then Z: z stays
    assert tf.apply(xyz, (0.0, 1.0, 0.0)) == pytest.approx((0.0, 0.0, 1.0))
    for t in (a, b, c):
        q = tf.quaternion(t[0])
        assert q[3] >= 0 and math.fsum(x * x for x in q) == pytest.approx(1.0)
        back = tf.from_quaternion(q)
        assert all(back[i][j] == pytest.approx(t[0][i][j], abs=1e-12) for i in range(3)
                   for j in range(3))  # fmt: skip
    bad = (((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, -1.0)), (0.0, 0.0, 0.0))
    assert not tf.valid(bad)[0]  # a reflection is not a rigid placement
    skew = (((1.0, 0.1, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)), (0.0, 0.0, 0.0))
    assert not tf.valid(skew)[0]


def test_hierarchy_world_placements_and_reference_errors() -> None:
    s = spec_of(
        [part("p", "box", {"x": D(10), "y": D(10), "z": D(10)}, assembly="inner",
              placement=at(5, 0, 0))],
        assemblies=[
            {"id": "outer", "name": "outer", "placement": at(100, 0, 0, (0, 0, 90))},
            {"id": "inner", "name": "inner", "parent": "outer", "placement": at(0, 50, 0)},
        ],
    )  # fmt: skip
    r = assembly.resolve(project.validate(s))
    # inner sits at outer∘(0,50,0): the rotation maps +y to -x; the part's +5 x maps to +y
    assert r["part_world"]["p"][1] == pytest.approx((0.05, 0.005, 0.0))
    model = export.model(project.validate(s), r)
    assert model["tree"] == {"root": ["outer"], "outer": ["inner"], "inner": ["p"]}
    assert model["parts"][0]["world"]["translation_mm"] == pytest.approx([50.0, 5.0, 0.0])
    # undefined assembly, cycle, undefined mate target and envelope are problems
    cyc = spec_of([part("p", "sphere", {"radius": D(1)}, assembly="a")],
                  assemblies=[{"id": "a", "name": "a", "parent": "b"},
                              {"id": "b", "name": "b", "parent": "a"}])  # fmt: skip
    assert any("cycle" in x or "circular" in x for x in run_checks(cyc)["problems"])
    und = spec_of([part("p", "sphere", {"radius": D(1)}, assembly="nowhere")],
                  mates=[{"id": "m", "part": "p", "target": "ghost"}],
                  assemblies=[{"id": "a", "name": "a", "envelope": "ghost2"}])  # fmt: skip
    c = run_checks(und)
    assert not c["valid"] and c["verdict"] == "invalid"
    text = " ".join(c["problems"])
    assert "nowhere" in text and "ghost" in text and "ghost2" in text


def test_mates_place_relative_to_targets_and_check_constraints() -> None:
    s = _dev(enclosure_spec())
    v = project.validate(s)
    r = assembly.resolve(v)
    board, cell = r["shapes"]["board"], r["shapes"]["cell"]
    # board: 5 mm above the cavity floor (-20 + 3), shifted (20, -12) mm in the enclosure
    assert sh.aabb(board)[0] == pytest.approx((-0.005, -0.022, -0.012))
    # cell: lying along x (rotated about y), its +x anchor (now facing down) on the floor
    lo, hi = sh.aabb(cell)
    assert lo[2] == pytest.approx(-0.017) and hi[2] == pytest.approx(0.001)
    assert hi[0] - lo[0] == pytest.approx(0.065)
    assert r["parts"]["cell"]["placed_by"] == "mate:m2"
    # misaligned anchors are reported, an extra mate becomes a constraint
    s2 = _dev(enclosure_spec())
    s2["mates"][1]["anchor"] = "-z"  # faces sideways after the rotation
    s2["mates"].append({"id": "m3", "part": "board", "target": "enc", "target_anchor": "inner-z",
                        "gap": {"value": 6, "unit": "mm"}, "offset": [20, -12, 0]})  # fmt: skip
    c = run_checks(s2)
    st = {m["id"]: m for m in c["mates"]}
    assert st["m2"]["status"] == "misaligned" and st["m3"]["status"] == "violated"
    assert st["m3"]["residual_m"] == pytest.approx(0.001)
    # an inner anchor needs a hollow box
    s3 = _dev(enclosure_spec())
    s3["mates"][0]["target"] = "cell"
    c3 = run_checks(s3)
    assert any("needs a hollow box" in p for p in c3["problems"])


# ---- interference, clearance and containment -----------------------------------------------


def test_bounding_box_overlap_is_not_reported_as_collision() -> None:
    s = spec_of([
        part("a", "sphere", {"radius": D(10)}),
        part("b", "sphere", {"radius": D(10)}, placement=at(16, 16, 0)),  # AABBs overlap
        part("c", "sphere", {"radius": D(10)}, placement=at(0, 0, 50)),
        part("d", "sphere", {"radius": D(10)}, placement=at(0, 0, 65)),  # truly overlapping
    ])  # fmt: skip
    c = run_checks(s)
    pairs = {(p["a"], p["b"]): p for p in c["pairs"]}
    ab = pairs[("a", "b")]
    assert ab["aabb_overlap"] and ab["outcome"] == "separated"
    assert ab["distance_mm"][0] == pytest.approx(16 * math.sqrt(2) - 20, abs=1e-3)
    assert ("a", "b") in [tuple(x) for x in c["aabb_overlap_without_interference"]]
    cd = pairs[("c", "d")]
    assert cd["outcome"] == "overlapping" and cd["method"] != "aabb"
    assert c["verdict"] == "interference" and len(c["interference"]) == 1
    assert "bounding" in checks.NOTE.lower()
    # exact separating-axis result for boxes: diagonal neighbours whose boxes overlap
    bx = run_checks(spec_of([
        part("p", "box", {"x": D(10), "y": D(10), "z": D(10)}),
        part("q", "box", {"x": D(10), "y": D(10), "z": D(10)}, placement=at(10, 10, 0, (0, 0, 45))),
    ]))  # fmt: skip
    pq = bx["pairs"][0]
    assert pq["aabb_overlap"] and pq["exact"] and pq["outcome"] == "separated"
    assert pq["distance_mm"][0] == pytest.approx(5 * math.sqrt(2) - 5, abs=1e-6)
    touch = run_checks(spec_of([
        part("p", "box", {"x": D(10), "y": D(10), "z": D(10)}),
        part("q", "box", {"x": D(10), "y": D(10), "z": D(10)}, placement=at(10, 0, 0)),
    ]))  # fmt: skip
    assert touch["pairs"][0]["outcome"] == "touching" and touch["verdict"] != "interference"


def test_convex_overlap_and_contact_are_proven_not_guessed() -> None:
    def sp(x: float, r: float = 0.004) -> sh.Shape:
        return sh.Shape("s", "sphere", {"radius": r}, T=tf.make((x, 0.0, 0.0)))

    # spheres overlapping by 0.2 mm: GJK certifies all six shifted copies meet, so the depth is
    # at least tau/sqrt(3) and at most the sampled bound
    a, b = sp(0.0), sp(0.0078)
    ub = collide.depth_upper_bound(a, b)
    lb = collide.depth_lower_bound(a, b, ub)
    assert 0 < lb <= 0.0002 + 1e-12 and ub >= 0.0002 - 1e-12
    assert collide.depth_lower_bound(a, sp(0.009), 0.001) == 0.0  # apart: nothing proven
    tangent = collide.pair(a, sp(0.008))
    assert tangent["outcome"] == "touching" and tangent["exact"]
    # a cone beside a cylinder (parallel axes) whose base rim enters the cylinder's side by
    # 0.1 mm: neither centre is inside the other and they are not boxes, yet it is proven
    cyl = sh.Shape("c", "cylinder", {"radius": 0.004, "height": 0.02}, T=tf.make((0, 0, 0)))
    cone = sh.Shape("k", "cone", {"radius": 0.004, "height": 0.008}, T=tf.make((0.0079, 0, 0)))
    rel = collide.pair(cyl, cone)
    assert rel["outcome"] == "overlapping" and rel["exact"]
    assert rel["method"] in ("interior_point", "gjk_minkowski_octahedron")
    apart = collide.pair(cyl, cone.at(tf.make((0.0081, 0, 0))))
    assert apart["outcome"] == "separated"
    assert apart["distance"][0] == pytest.approx(0.0001, abs=1e-9)


def test_hollow_enclosure_cavity_wall_and_containment() -> None:
    def with_cube(x: float) -> dict[str, Any]:
        return run_checks(spec_of([
            part("h", "hollow_box", {"x": D(20), "y": D(20), "z": D(20), "wall": D(2)}),
            part("k", "box", {"x": D(4), "y": D(4), "z": D(4)}, placement=at(x, 0, 0)),
        ]))  # fmt: skip

    inside, wall, outside = with_cube(0), with_cube(9), with_cube(15)
    assert inside["pairs"][0]["outcome"] == "separated"
    assert inside["pairs"][0]["relation"] == "inside_cavity" and inside["pairs"][0]["aabb_overlap"]
    assert wall["pairs"][0]["outcome"] == "overlapping"
    assert outside["pair_counts"] == {"separated": 1} and not outside["pairs"]  # boxes apart
    s = _dev(enclosure_spec())
    s["parts"][2]["dims"]["height"] = D(110)  # a cell longer than the cavity
    c = run_checks(s)
    env = {r["id"]: r for r in c["rules"] if r.get("implied")}
    assert (
        env["ENV.dev.cell"]["status"] == "violated"
        and env["ENV.dev.board"]["status"] == "satisfied"
    )
    assert any(p["a"] == "enc" or p["b"] == "enc" for p in c["interference"])
    # an external part (e.g. a panel on the lid) is not required to be inside
    s2 = _dev(enclosure_spec())
    s2["parts"].append(
        part(
            "panel",
            "box",
            {"x": D(60), "y": D(40), "z": D(2)},
            assembly="dev",
            role="external",
            placement={"translation": None},
        )
    )
    s2["mates"].append({"id": "m4", "part": "panel", "target": "enc", "target_anchor": "+z"})
    c2 = run_checks(s2)
    assert not any(r["a"] == "panel" for r in c2["rules"] if r.get("implied"))
    assert c2["verdict"] == "consistent_in_model", c2["problems"]


def test_clearance_rules() -> None:
    s = _dev(enclosure_spec())
    c = run_checks(s)
    r1 = next(r for r in c["rules"] if r["id"] == "r1")
    # the cell spans y 5..23 mm, the board y -22..-2 mm: 7 mm apart
    # 7 mm apart; their bounding boxes are already further apart than the 2 mm asked for, so
    # the bounding-box gap (a lower bound on the distance) settles the rule
    assert r1["status"] == "satisfied" and r1["method"] == "aabb" and not r1["exact"]
    lo = r1["distance_mm"][0]
    assert lo == pytest.approx(7.0, abs=1e-6)
    s["rules"][0]["min"] = lo + 1
    assert next(r for r in run_checks(s)["rules"] if r["id"] == "r1")["status"] == "violated"
    s["rules"][0]["min"] = max(lo - 1, 0)
    assert next(r for r in run_checks(s)["rules"] if r["id"] == "r1")["status"] == "satisfied"
    # a rule on an unplaced or incomplete part is unknown, never assumed satisfied
    s["parts"][1]["dims"]["x"] = D(None)
    r = next(r for r in run_checks(s)["rules"] if r["id"] == "r1")
    assert r["status"] == "unknown"


# ---- missing geometry and component identity -------------------------------------------------


def test_missing_dimensions_stay_unknown_and_are_not_drawn() -> None:
    s = _dev(enclosure_spec())
    s["parts"][1]["dims"]["z"] = D(None)
    v = project.validate(s)
    r = assembly.resolve(v)
    c = checks.check(v, r)
    assert "board" not in r["shapes"] and r["parts"]["board"]["status"] == "missing_dimensions"
    assert c["missing_dimensions"] == [{"part": "board", "dimension": "z", "parameter": None,
                                        "required_source": "datasheet"}]  # fmt: skip
    assert c["verdict"] == "unresolved" and not c["complete"]
    doc, summary = export.gltf(v, r)
    assert summary["parts_not_drawn"] == ["board"] and "board" not in summary["parts_drawn"]
    node = next(
        n for n in doc["nodes"] if n.get("extras", {}).get("vector", {}).get("id") == "board"
    )
    assert "mesh" not in node and node["extras"]["vector"]["status"] == "missing_dimensions"
    # a required dimension that is left out is filled as unknown, never guessed
    s2 = spec_of([part("cyl", "cylinder", {"radius": D(3)})])
    assert project.validate(s2)["parts"][0]["dims"]["height"]["value"] is None


def test_design_components_become_parts_with_bound_provenance(tmp_path: Path) -> None:
    e, csvc, d, g = geometry_env(tmp_path)
    did = _monitor_design(e, csvc)
    out = ok(run(e, "geometry.create", {"design_id": did, "configuration": "K01",
                                        "bindings": BINDINGS}, actor=AGENT))  # fmt: skip
    st = g.require(out["geometry_id"]).state
    comps = {c["id"] for c in d.require(did).state["spec"]["components"]}
    parts = {p["component_id"]: p for p in st["spec"]["parts"]}
    assert set(parts) == comps - {"A3.C5"}  # no harvester in K01 (its size is 0)
    assert any("A3.C5" in n and "absent" in n for n in out["data"]["notes"])
    enc = parts["A3.C8"]
    assert enc["kind"] == "hollow_box" and enc["role"] == "envelope" and enc["assembly"] == "device"
    assert parts["A3.C1"]["assembly"] == "asm_information_and_control"
    cell = parts["A3.C6"]
    assert cell["kind"] == "cylinder"
    r = cell["dims"]["radius"]
    assert r["value"] == pytest.approx(9.0) and r["parameter"] == "C6_diameter"
    assert "× 0.5" in r["note"] and "cell_small" in r["note"]
    assert r["origin"] == "assumed" and r["source"]["kind"] == "synthetic"
    assert r["source"]["ref"].startswith(f"design {did} v")
    assert st["links"] == {"design_id": did, "design_version": d.require(did).state["version"],
                           "configuration": "K01", "concept_id": d.require(did).concept_id}  # fmt: skip
    assert st["bound"]["C6_diameter"] == {"value": 18, "unit": "mm", "origin": "assumed"}
    # without geometry parameters in the design, every size is unknown with its source
    bare = ok(run(e, "geometry.create", {"design_id": did}, actor=AGENT))
    bst = g.require(bare["geometry_id"]).state
    unknown = next(p for p in bst["spec"]["parts"] if p["component_id"] == "A3.C6")["dims"]
    assert all(x["value"] is None and x["required_source"] for x in unknown.values())


# ---- versions, staleness and regeneration ----------------------------------------------------


def test_versions_and_changes(tmp_path: Path) -> None:
    e, _c, _d, g = geometry_env(tmp_path)
    gid = ok(run(e, "geometry.create", {"spec": _dev(enclosure_spec())}))["geometry_id"]
    ok(run(e, "geometry.check", {"geometry_id": gid}))
    assert g.require(gid).status == "checked"
    up = ok(run(e, "geometry.update", {"geometry_id": gid, "reason": "longer board",
                                      "changes": {"dims": {"board": {"x": D(55)}}}}))  # fmt: skip
    assert up["spec_version"] == 2 and up["status"] == "draft"
    assert up["data"]["diff"] == {"parts": {"added": [], "removed": [], "changed": ["board"]}}
    assert "checks" not in g.require(gid).state  # derived results are cleared
    same = run(e, "geometry.update", {"geometry_id": gid, "reason": "x",
                                     "changes": {"dims": {"board": {"x": D(55)}}}})  # fmt: skip
    assert same.status == "failed" and "unchanged" in same.error["message"]
    rm = ok(run(e, "geometry.update", {"geometry_id": gid, "reason": "no cell",
                                      "changes": {"remove": ["cell"]}}))  # fmt: skip
    spec = g.require(gid).state["spec"]
    assert rm["spec_version"] == 3 and not spec["rules"] and len(spec["mates"]) == 1
    hist = ok(run(e, "geometry.inspect", {"geometry_id": gid, "section": "versions"}))["data"]
    assert [h["spec_version"] for h in hist] == [1, 2, 3]
    assert [v.spec_version for v in g.versions(gid)] == [1, 2, 3]


def test_stale_detection_and_explicit_sync(tmp_path: Path) -> None:
    e, csvc, d, g = geometry_env(tmp_path)
    did = _monitor_design(e, csvc)
    gid = ok(run(e, "geometry.create", {"design_id": did, "configuration": "K01",
                                        "bindings": BINDINGS}))["geometry_id"]  # fmt: skip
    ok(run(e, "geometry.update", {"geometry_id": gid, "reason": "layout", "changes": LAYOUT},
             actor=AGENT))  # fmt: skip
    assert ok(run(e, "geometry.status", {"geometry_id": gid}))["data"]["status"] == "current"
    spec_before = g.require(gid).state["spec"]
    # the design changes: a thicker enclosure wall
    ok(run(e, "design.update", {"design_id": did, "reason": "thicker wall",
                               "changes": {"set": {"C8_wall": {"value": 4, "origin": "assumed", "source": SYN}}}}, actor=OWNER))  # fmt: skip
    st = ok(run(e, "geometry.status", {"geometry_id": gid}))["data"]
    assert st["stale"] and st["status"] == "stale" and st["geometry_relevant"]
    assert [c["parameter"] for c in st["changed_parameters"]] == ["C8_wall"]
    assert st["configuration_unavailable"] == "K01"  # configurations are per design version
    assert "C6_diameter" in st["not_compared"]  # set by an option of the missing configuration
    assert g.require(gid).state["spec"] == spec_before  # never updated silently
    # syncing needs the configuration to exist in the current design version
    bad = run(e, "geometry.sync", {"geometry_id": gid})
    assert bad.status == "failed" and bad.error["code"] == "configuration_unavailable"
    ok(run(e, "design.generate", {"design_id": did}))
    synced = ok(run(e, "geometry.sync", {"geometry_id": gid}, actor=AGENT))
    assert synced["data"]["changed_dimensions"] == ["A3.C8.wall"]
    assert synced["data"]["provenance_updated"] == 20  # same values, now citing the new version
    nst = g.require(gid).state
    wall = next(p for p in nst["spec"]["parts"] if p["id"] == "A3.C8")["dims"]["wall"]
    assert wall["value"] == 4 and wall["parameter"] == "C8_wall"
    assert nst["links"]["design_version"] == d.require(did).state["version"]
    assert nst["spec"]["mates"] == spec_before["mates"]  # placements are kept
    assert nst["versions"][-1]["synced_from"]["to"] == nst["links"]["design_version"]
    assert ok(run(e, "geometry.status", {"geometry_id": gid}))["data"]["status"] == "current"
    again = run(e, "geometry.sync", {"geometry_id": gid})
    assert again.status == "failed" and again.error["code"] == "invalid_state"
    # a deleted design is reported, the geometry is kept
    d.delete(did, actor=OWNER)
    gone = ok(run(e, "geometry.status", {"geometry_id": gid}))["data"]
    assert gone["status"] == "design_missing" and g.require(gid).state["spec"]


# ---- export ----------------------------------------------------------------------------------


def _accessor(doc: dict[str, Any], i: int) -> list[Any]:
    acc = doc["accessors"][i]
    view = doc["bufferViews"][acc["bufferView"]]
    raw = base64.b64decode(doc["buffers"][0]["uri"].split(",", 1)[1])
    chunk = raw[view["byteOffset"] : view["byteOffset"] + view["byteLength"]]
    if acc["componentType"] == 5126:
        vals = struct.unpack(f"<{acc['count'] * 3}f", chunk)
        return [vals[k : k + 3] for k in range(0, len(vals), 3)]
    return list(struct.unpack(f"<{acc['count']}I", chunk))


def test_gltf_export_structure_determinism_and_bounds() -> None:
    v = project.validate(_dev(enclosure_spec()))
    r = assembly.resolve(v)
    doc, summary = export.gltf(v, r, meta={"geometry_spec_version": 1})
    doc2, summary2 = export.gltf(v, r, meta={"geometry_spec_version": 1})
    assert summary["sha256"] == summary2["sha256"] and doc == doc2
    assert doc["asset"]["version"] == "2.0" and doc["asset"]["extras"]["vector"]["units"] == "m"
    assert doc["nodes"][0]["rotation"] == pytest.approx([-math.sqrt(0.5), 0, 0, math.sqrt(0.5)])
    assert "not a CAD model" in doc["asset"]["extras"]["vector"]["note"]
    ids = {n["extras"]["vector"]["id"]: n for n in doc["nodes"][1:]}
    assert set(ids) == {"dev", "enc", "board", "cell"}
    assert ids["dev"]["extras"]["vector"]["kind"] == "assembly"
    assert [doc["nodes"][i]["extras"]["vector"]["id"] for i in doc["nodes"][0]["children"]] == [
        "dev"
    ]
    board = ids["board"]
    assert board["extras"]["vector"]["dimensions"]["x"]["origin"] == "assumed"
    assert board["translation"] == pytest.approx([0.02, -0.012, -0.0112])  # its centre
    # every index refers to a vertex; accessor bounds match the data
    for m in doc["meshes"]:
        prim = m["primitives"][0]
        pos = _accessor(doc, prim["attributes"]["POSITION"])
        idx = _accessor(doc, prim["indices"])
        assert max(idx) < len(pos) and len(idx) % 3 == 0
        acc = doc["accessors"][prim["attributes"]["POSITION"]]
        assert [min(p[k] for p in pos) for k in range(3)] == pytest.approx(acc["min"])
    assert summary["triangles"] == sum(doc["accessors"][m["primitives"][0]["indices"]]["count"]
                                       for m in doc["meshes"]) // 3  # fmt: skip
    assert len(json.dumps(doc, sort_keys=True, separators=(",", ":"))) == summary["document_bytes"]
    # a model too large even at the coarsest tessellation is refused, not truncated
    many = spec_of([part(f"s{i}", "sphere", {"radius": D(1)}, placement=at(3 * i, 0, 0))
                    for i in range(MAX_PARTS)], segments=64)  # fmt: skip
    vm = project.validate(many)
    _d, sm = export.gltf(vm, assembly.resolve(vm))
    assert sm["segments"] < 64 and sm["triangles"] <= export.MAX_TRIANGLES
    old = export.MAX_TRIANGLES
    try:
        export.MAX_TRIANGLES = 100
        with pytest.raises(ValueError, match="too large"):
            export.gltf(vm, assembly.resolve(vm))
    finally:
        export.MAX_TRIANGLES = old


def test_export_tool_document_and_report(tmp_path: Path) -> None:
    e, _c, _d, g = geometry_env(tmp_path)
    gid = ok(run(e, "geometry.create", {"spec": _dev(enclosure_spec())}))["geometry_id"]
    with pytest.raises(ToolError):
        g.document(gid)  # nothing exported yet
    ok(run(e, "geometry.check", {"geometry_id": gid}))
    ex = ok(run(e, "geometry.export", {"geometry_id": gid, "include_document": True}))
    summ = ex["data"]["summary"]
    assert ex["status"] == "exported" and ex["data"]["document"]["asset"]["version"] == "2.0"
    doc, s2 = g.document(gid)
    assert s2["sha256"] == summ["sha256"] and doc == ex["data"]["document"]
    md = ok(run(e, "geometry.report", {"geometry_id": gid}))["data"]["markdown"]
    for t in report.TITLES:
        assert t in md
    assert summ["sha256"] in md and "not a CAD" in md and "manufactur" in md
    for claim in ("ready for manufacturing", "manufacturing-ready", "is manufacturable"):
        assert claim not in md


# ---- Guardian, agents, limits ----------------------------------------------------------------


def test_guardian_tools_and_agent_cannot_invent_dimensions(tmp_path: Path) -> None:
    e, csvc, _d, g = geometry_env(tmp_path)
    defs = {t.definition.id: t.definition for t in e.registry.list()}
    assert set(TOOL_IDS) <= set(defs) and len(TOOL_IDS) == 8
    for tid in TOOL_IDS:
        df = defs[tid]
        assert df.category == "geometry" and df.risk == 0
        assert df.required_capabilities == ("geometry.analysis",)
        assert df.input_schema["additionalProperties"] is False
    bad = run(e, "geometry.create", {"spec": enclosure_spec(), "exec": "ls"})
    assert bad.status == "refused" and bad.error["code"] == "invalid_arguments"
    # an agent may not supply a geometry with sizes of its own
    r = run(e, "geometry.create", {"spec": enclosure_spec()}, actor=AGENT)
    assert r.status == "failed" and r.error["code"] == "user_decision_required"
    did = _monitor_design(e, csvc)
    rb = run(e, "geometry.create", {"design_id": did, "bindings": {"A3.C6": {
        "kind": "sphere", "dims": {"radius": D(10)}}}}, actor=AGENT)  # fmt: skip
    assert rb.status == "failed" and rb.error["code"] == "user_decision_required"
    gid = ok(run(e, "geometry.create", {"design_id": did, "configuration": "K01",
                                        "bindings": BINDINGS}, actor=AGENT))["geometry_id"]  # fmt: skip
    ch = run(e, "geometry.update", {"geometry_id": gid, "reason": "fill",
                                   "changes": {"dims": {"A3.C1": {"x": D(99)}}}}, actor=AGENT)  # fmt: skip
    assert ch.status == "failed" and ch.error["code"] == "user_decision_required"
    add = run(e, "geometry.update", {"geometry_id": gid, "reason": "extra",
                                    "changes": {"add": {"parts": [part("X1", "sphere", {"radius": D(5)})]}}},
                actor=AGENT)  # fmt: skip
    assert add.status == "failed" and add.error["code"] == "user_decision_required"
    # agents may place parts and add parts whose sizes stay unknown
    ok(run(e, "geometry.update", {"geometry_id": gid, "reason": "layout", "changes": LAYOUT},
             actor=AGENT))  # fmt: skip
    ok(run(e, "geometry.update", {"geometry_id": gid, "reason": "antenna", "changes": {"add": {
        "parts": [part("ANT", "cylinder", {"radius": D(None)}, assembly="device",
                       role="external", placement={"translation": None})]}}}, actor=AGENT))  # fmt: skip
    miss = ok(run(e, "geometry.inspect", {"geometry_id": gid, "section": "missing"}, actor=AGENT))
    assert {(m["part"], m["dimension"]) for m in miss["data"]} == {
        ("ANT", "radius"),
        ("ANT", "height"),
    }
    # deleting and memory references are user-only
    with pytest.raises(ToolError):
        g.delete(gid, actor=AGENT)
    with pytest.raises(ToolError):
        g.remember(gid, project_id="p", actor=AGENT)
    nf = run(e, "geometry.inspect", {"geometry_id": "nope"})
    assert nf.status == "failed" and nf.error["code"] == "not_found"


def test_volume_cross_check_is_a_nested_guardian_call(tmp_path: Path) -> None:
    e, _c, _d, g = geometry_env(tmp_path)
    gid = ok(run(e, "geometry.create", {"spec": _dev(enclosure_spec())}))["geometry_id"]
    out = ok(run(e, "geometry.check", {"geometry_id": gid, "volume_check": True}))
    vc = out["data"]["volume_check"]
    assert vc["status"] == "agrees" and vc["max_relative_difference"] <= 1e-9
    assert {c["kind"] for c in vc["calls"]} == {"box", "cylinder", "hollow_box"}
    for c in vc["calls"]:
        rec = e.svc.get_record(c["execution_id"])
        assert rec.tool_id == "science.evaluate_model" and rec.origin["parent_execution"]
    # cancellation stops the nested calls
    cancel = asyncio.Event()
    cancel.set()
    with pytest.raises(ToolError):
        asyncio.run(g.check(gid, actor=OWNER, execution_id=None, volume_check=True, cancel=cancel))


def test_resource_bounds_and_timing() -> None:
    # the largest allowed assembly resolves, checks and exports quickly in pure Python
    parts = [part(f"b{i}", "box", {"x": D(8), "y": D(8), "z": D(8)},
                  placement=at(10 * (i % 12), 10 * (i // 12), 0, (0, 0, (7 * i) % 360)))
             for i in range(MAX_PARTS)]  # fmt: skip
    v = project.validate(spec_of(parts))
    t = time.perf_counter()
    r = assembly.resolve(v)
    c = checks.check(v, r)
    _doc, summary = export.gltf(v, r)
    elapsed = time.perf_counter() - t
    assert c["valid"] and sum(c["pair_counts"].values()) == MAX_PARTS * (MAX_PARTS - 1) // 2
    assert summary["triangles"] == MAX_PARTS * 12
    assert elapsed < 20, elapsed
    # GJK always terminates with a certified interval
    a = sh.Shape("a", "cone", {"radius": 0.01, "height": 0.02}, T=tf.make((0, 0, 0)))
    b = sh.Shape("b", "sphere", {"radius": 0.01}, T=tf.make((0.0, 0.0, 0.05), (10, 20, 30)))
    dist = collide.distance(a, b)
    assert dist["converged"] and dist["lower"] <= dist["upper"]
    assert dist["upper"] - dist["lower"] < 1e-8 and dist["iterations"] <= collide.MAX_ITER


# ---- the environmental-monitor challenge, end to end ----------------------------------------

GEOMETRY_PARAMS = [  # synthetic sizes (mm), every one labelled assumed with a synthetic source
    P("C8_length", 120, "mm"), P("C8_width", 80, "mm"), P("C8_height", 60, "mm"),
    P("C8_wall", 3, "mm"),
    P("C1_length", 10, "mm"), P("C1_width", 8, "mm"), P("C1_height", 4, "mm"),
    P("C2_length", 12, "mm"), P("C2_width", 10, "mm"), P("C2_height", 4, "mm"),
    P("C3_length", 25, "mm"), P("C3_width", 15, "mm"), P("C3_height", 3, "mm"),
    P("C4_length", 50, "mm"), P("C4_width", 40, "mm"), P("C4_height", 1.6, "mm"),
    P("C7_length", 30, "mm"), P("C7_width", 20, "mm"), P("C7_height", 5, "mm"),
    *({"name": n, "unit": "mm", "origin": "unknown", "required_source": "set by the option"}
      for n in ("C6_diameter", "C6_length", "C5_length", "C5_width", "C5_height")),
]  # fmt: skip
CELLS = {"cell_small": (18, 65), "cell_medium": (26, 65), "cell_large": (38, 120)}
BINDINGS = {"A3.C6": {"kind": "cylinder"}, "A3.C5": {"role": "external"}}
LAYOUT = {
    "placements": {"A3.C6": {"translation": None, "rotation_deg": [0, 90, 0]}},
    "add": {
        "mates": [
            {"id": "M_board", "part": "A3.C4", "target": "A3.C8", "target_anchor": "inner-z",
             "gap": {"value": 5, "unit": "mm"}, "offset": [28, -15, 0], "interface": None},
            {"id": "M_cell", "part": "A3.C6", "anchor": "+x", "target": "A3.C8",
             "target_anchor": "inner-z", "offset": [-20, 20, 0]},
            {"id": "M_power", "part": "A3.C7", "target": "A3.C8", "target_anchor": "inner-z",
             "offset": [-20, -22, 0]},
            {"id": "M_radio", "part": "A3.C3", "target": "A3.C4",
             "gap": {"value": 2, "unit": "mm"}, "offset": [10, 0, 0]},
            {"id": "M_temp", "part": "A3.C1", "target": "A3.C4", "offset": [-15, 10, 0]},
            {"id": "M_hum", "part": "A3.C2", "target": "A3.C4", "offset": [-15, -10, 0]},
            {"id": "M_pv", "part": "A3.C5", "target": "A3.C8", "target_anchor": "+z"},
        ],
        "rules": [
            {"id": "CL_cell_board", "a": "A3.C6", "b": "A3.C4", "min": 4, "unit": "mm",
             "requirement": "R_keepout", "text": "assumed keep-out between cell and board"},
            {"id": "CL_radio_cell", "a": "A3.C3", "b": "A3.C6", "min": 5, "unit": "mm"},
        ],
    },
}  # fmt: skip


def _monitor_design(e: Any, csvc: Any) -> str:
    cid = monitor_concept(csvc)
    did = ok(run(e, "design.create", {"concept_id": cid, "architecture_id": "A3"}, actor=OWNER))[
        "design_id"
    ]
    changes = challenge_changes()
    changes["add"]["parameters"] += GEOMETRY_PARAMS
    for v in changes["add"]["variables"]:
        for o in v.get("options", []):
            if o["label"] in CELLS:
                dia, length = CELLS[o["label"]]
                o["sets"] += [P("C6_diameter", dia, "mm"), P("C6_length", length, "mm")]
            elif o["label"] == "small_pv":
                o["sets"] += [P("C5_length", 60, "mm"), P("C5_width", 40, "mm"),
                              P("C5_height", 3, "mm")]  # fmt: skip
            elif o["label"] == "none":
                o["sets"] += [P("C5_length", 0, "mm"), P("C5_width", 0, "mm"),
                              P("C5_height", 0, "mm")]  # fmt: skip
    ok(run(e, "design.update", {"design_id": did, "changes": changes,
                               "reason": "synthetic energy, mass and size model"}, actor=OWNER))  # fmt: skip
    ok(run(e, "design.generate", {"design_id": did}))
    return str(did)


def test_environmental_monitor_geometry_challenge(tmp_path: Path) -> None:
    e, csvc, d, g = geometry_env(tmp_path)
    did = _monitor_design(e, csvc)
    configs = {c["id"]: c["values"] for c in d.require(did).state["configurations"]}
    chosen = {"K01": "small cell, no harvester", "K04": "medium cell, small PV",
              "K05": "large cell, no harvester"}  # fmt: skip
    assert configs["K01"]["battery"] == "cell_small" and configs["K04"]["harvesting"] == "small_pv"
    assert configs["K05"]["battery"] == "cell_large"
    results: dict[str, Any] = {}
    for k in chosen:
        gid = ok(run(e, "geometry.create", {"design_id": did, "configuration": k,
                                            "bindings": BINDINGS}, actor=AGENT))["geometry_id"]  # fmt: skip
        ok(run(e, "geometry.update", {"geometry_id": gid, "reason": "layout",
                                     "changes": LAYOUT if configs[k]["harvesting"] == "small_pv"
                                     else _no_pv(LAYOUT)},
                 actor=AGENT))  # fmt: skip
        ch = ok(run(e, "geometry.check", {"geometry_id": gid, "volume_check": True}, actor=AGENT))
        ex = ok(run(e, "geometry.export", {"geometry_id": gid}, actor=AGENT))
        results[k] = (gid, ch["data"]["checks"], ch["data"]["volume_check"], ex["data"]["summary"])
    # K01: everything placed and complete, no interference, every rule satisfied in the model
    _gid, c1, v1, x1 = results["K01"]
    assert c1["verdict"] == "consistent_in_model", (c1["problems"], c1["rules"])
    assert c1["complete"] and not c1["missing_dimensions"] and c1["placed"] == 7
    assert v1["status"] == "agrees"
    assert x1["meshes"] == 7 and not x1["parts_not_drawn"]
    # K04: the medium cell's bounding box is 2 mm from the board's, but the cell is round: the
    # board's top edge is sqrt(15^2 + 6.4^2) - 13 = 3.31 mm from its surface (rule: 4 mm)
    _gid, c4, _v4, x4 = results["K04"]
    rules4 = {r["id"]: r for r in c4["rules"]}
    assert c4["verdict"] == "rule_violations" and not c4["interference"]
    assert rules4["CL_cell_board"]["status"] == "violated"
    true_gap = math.hypot(15, 6.4) - 13
    lo, hi = rules4["CL_cell_board"]["distance_mm"]
    assert lo == pytest.approx(true_gap, abs=1e-6) and hi == pytest.approx(true_gap, abs=1e-6)
    pair = next(p for p in c4["pairs"] if {p["a"], p["b"]} == {"A3.C4", "A3.C6"})
    assert pair["aabb_gap_mm"] == pytest.approx(2.0) and not pair["aabb_overlap"]
    # small cell: its bounding box is 6 mm from the board's (true gap 6.19 mm), enough for 4 mm
    k01 = next(r for r in c1["rules"] if r["id"] == "CL_cell_board")
    assert k01["status"] == "satisfied" and k01["method"] == "aabb"
    assert k01["distance_mm"][0] == pytest.approx(6.0) and math.hypot(15, 2.4) - 9 > 6.0
    assert "ENV.device.A3.C5" not in rules4 and x4["meshes"] == 8
    # K05: the large cell (120 mm) does not fit the 114 mm cavity: wall interference
    _gid, c5, _v5, _x5 = results["K05"]
    assert c5["verdict"] == "interference"
    hits = {frozenset((p["a"], p["b"])) for p in c5["interference"]}
    assert frozenset(("A3.C6", "A3.C8")) in hits
    assert next(r for r in c5["rules"] if r["id"] == "ENV.device.A3.C6")["status"] == "violated"
    # the stored export is reproducible from the stored specification (same SHA-256)
    for k, (gid_k, _c, _v, summary_k) in results.items():
        assert g.document(gid_k)[1]["sha256"] == summary_k["sha256"], k
    # hierarchy, identity and design-to-geometry traceability
    gid1 = results["K01"][0]
    model = ok(run(e, "geometry.inspect", {"geometry_id": gid1, "section": "model"}))["data"]
    assert model["tree"]["root"] == ["device"]
    assert set(model["tree"]["device"]) >= {"asm_energy", "asm_information_and_control", "A3.C8"}
    for p in model["parts"]:
        assert p["component_id"] == p["id"] and p["component_id"].startswith("A3.C")
        for dim in p["dimensions"].values():
            assert dim["parameter"] and dim["source"]["ref"].startswith(f"design {did} v")
            assert dim["origin"] == "assumed" and dim["source"]["kind"] == "synthetic"
    ov = ok(run(e, "geometry.inspect", {"geometry_id": gid1}))["data"]
    assert ov["design_id"] == did and ov["concept_id"] == d.require(did).concept_id
    assert ov["configuration"] == "K01" and ov["status"] == "exported"
    md = ok(run(e, "geometry.report", {"geometry_id": gid1}))["data"]["markdown"]
    for t in report.TITLES:
        assert t in md
    assert "assumed" in md and "not a CAD model" in md
    assert "ready for manufacturing" not in md and "manufacturing-ready" not in md
    # every volume re-computation was a nested, Guardian-checked and recorded tool call
    for _k, (_g, _c, vc, _x) in results.items():
        for call in vc["calls"]:
            rec = e.svc.get_record(call["execution_id"])
            assert rec.status == "completed" and rec.origin["parent_execution"]


def _no_pv(layout: dict[str, Any]) -> dict[str, Any]:
    out = json.loads(json.dumps(layout))
    out["add"]["mates"] = [m for m in out["add"]["mates"] if m["part"] != "A3.C5"]
    return out


# ---- API, memory and base install ------------------------------------------------------------


def test_geometry_api_export_download_and_memory(
    client: Any, auth: dict[str, str], ctx: Any
) -> None:
    caps = client.get("/api/v1/geometry/capabilities", headers=auth).json()
    assert caps["tools"] == list(TOOL_IDS) and "STEP" in caps["not_supported"]
    assert caps["export_formats"] == ["gltf"] and caps["conventions"]["axes"].endswith("Z up")
    made = client.post("/api/v1/geometry/models", headers=auth,
                       json={"spec": _dev(enclosure_spec())})  # fmt: skip
    assert made.status_code == 201, made.text
    gid = made.json()["output"]["geometry_id"]
    assert client.get(f"/api/v1/geometry/models/{gid}/export.gltf", headers=auth).status_code == 409
    for path in ("check", "export"):
        r = client.post(f"/api/v1/geometry/models/{gid}/{path}", headers=auth, json={})
        assert r.status_code == 200 and r.json()["execution"]["status"] == "completed", r.text
    dl = client.get(f"/api/v1/geometry/models/{gid}/export.gltf", headers=auth)
    assert dl.status_code == 200 and dl.headers["content-type"].startswith("model/gltf+json")
    got = client.get(f"/api/v1/geometry/models/{gid}", headers=auth).json()
    assert dl.headers["x-content-sha256"] == got["state"]["export"]["sha256"]
    assert json.loads(dl.content)["asset"]["version"] == "2.0"
    st = client.get(f"/api/v1/geometry/models/{gid}/status", headers=auth).json()
    assert st["status"] == "not_linked"
    up = client.post(f"/api/v1/geometry/models/{gid}/update", headers=auth,
                     json={"reason": "wider", "changes": {"dims": {"board": {"x": D(52)}}}})  # fmt: skip
    assert up.status_code == 200 and up.json()["output"]["spec_version"] == 2
    # the export no longer matches the current specification: export again
    assert client.get(f"/api/v1/geometry/models/{gid}/export.gltf", headers=auth).status_code == 409
    assert client.get(f"/api/v1/geometry/models/{gid}/versions", headers=auth).json()["items"]
    rep = client.get(f"/api/v1/geometry/models/{gid}/report", headers=auth)
    assert rep.status_code == 200 and "## 14. Version history" in rep.text
    assert client.get("/api/v1/geometry/models/zz", headers=auth).status_code == 404
    project_ = client.post("/api/v1/projects", headers=auth, json={"name": "P"}).json()
    mem = client.post(f"/api/v1/geometry/models/{gid}/memory", headers=auth,
                      json={"project_id": project_["id"]})  # fmt: skip
    assert mem.status_code == 200, mem.text
    actions = [a.action for a in ctx.guardian.audit.recent(80)]
    assert "geometry.create.request" in actions and "geometry.memory" in actions
    assert client.delete(f"/api/v1/geometry/models/{gid}", headers=auth).status_code == 204
    assert client.get("/api/v1/geometry/models", headers=auth).json()["items"] == []


def test_geometry_library_without_optional_or_cad_packages() -> None:
    code = textwrap.dedent(
        f"""
        import importlib.abc, sys, json
        BLOCK = {{"sympy", "mpmath", "numpy", "scipy", "pint", "OCP", "cadquery", "build123d",
                 "trimesh", "pygltflib", "manifold3d", "vtk"}}
        class Block(importlib.abc.MetaPathFinder):
            def find_spec(self, name, path=None, target=None):
                if name.split(".")[0] in BLOCK:
                    raise ImportError("blocked " + name)
        sys.meta_path.insert(0, Block())
        from vector.geometry import project, assembly, checks, export, report
        spec = project.validate(json.loads({json.dumps(_dev(enclosure_spec()))!r}))
        r = assembly.resolve(spec)
        c = checks.check(spec, r)
        doc, s = export.gltf(spec, r)
        st = project.new(spec, actor="user:owner", at="t", reason="r", links={{}}, bound={{}})
        st["checks"], st["export"] = c, s
        md = report.markdown(st)
        loaded = sorted(m for m in sys.modules if m.split(".")[0] in BLOCK)
        print(json.dumps([c["valid"], s["meshes"], len(md) > 0, loaded]))
        """
    )
    out = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60
    )
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout.strip().splitlines()[-1]) == [True, 3, True, []]


def test_capabilities_registry_and_engineering_agent() -> None:
    from vector.agents.definitions import CATALOGUE
    from vector.kernel.capabilities import CapabilityRegistry

    eng = next(a for a in CATALOGUE if a.id == "engineering")
    assert set(TOOL_IDS) <= set(eng.tools) and eng.version == "0.7.0"
    cap = CapabilityRegistry.load().get("geometry.engine")
    assert cap is not None and cap.maturity == "M2"
    assert convert.CONVENTION["cylinder"]["radius"] == ("radius", "diameter")
