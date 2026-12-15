"""Mesh CAD: CSG booleans, sketch profiles, extrude/revolve, mass properties, mesh exchange
formats and the parametric plate workflow (``vector.geometry`` solid/csg/sketch/meshio/cad).

Every boolean result is checked against an independent reference: closed-form volumes (with
the tessellation factor of a regular n-gon where curves are involved), the same solid built
without booleans, inertia formulas, and structural invariants (watertight, consistently
oriented, outward, shells, genus = number of through holes).
"""

from __future__ import annotations

import base64
import json
import math
import struct
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from tests.test_tools import make_env
from vector.geometry import cad, csg, meshio, sketch
from vector.geometry import solid as so
from vector.geometry import transform as tf

OWNER = "user:owner"
AGENT = "agent:engineering"


def vol(s: so.Solid) -> float:
    return float(so.mass_properties(s)["volume"])


def assert_closed(s: so.Solid, *, shells: int = 1, genus: int | None = None) -> dict[str, Any]:
    v = so.validate(s)
    assert v["valid"], v["problems"]
    assert v["watertight"] and v["consistently_oriented"] and v["outward"]
    assert v["manifold_vertices"] and v["degenerate_triangles"] == 0
    assert v["shells"] == shells
    if genus is not None:
        assert v["genus"] == genus
    return v


# ---- mass properties against closed forms -----------------------------------------------------


def test_mass_properties_of_a_box_match_closed_forms() -> None:
    a, b, c = 2.0, 3.0, 5.0
    s = so.box(a, b, c, (1.0, -2.0, 0.5))
    mp = so.mass_properties(s, density=7.0)
    m = 7.0 * a * b * c
    assert mp["volume"] == pytest.approx(a * b * c, rel=1e-12)
    assert mp["surface_area"] == pytest.approx(2 * (a * b + b * c + a * c), rel=1e-12)
    assert mp["centroid"] == pytest.approx([1.0, -2.0, 0.5], abs=1e-12)
    ic = mp["inertia_centroid"]
    assert ic[0][0] == pytest.approx(m * (b * b + c * c) / 12, rel=1e-12)
    assert ic[1][1] == pytest.approx(m * (a * a + c * c) / 12, rel=1e-12)
    assert ic[2][2] == pytest.approx(m * (a * a + b * b) / 12, rel=1e-12)
    assert abs(ic[0][1]) < 1e-9 and abs(ic[1][2]) < 1e-9
    # parallel-axis theorem for the tensor about the origin
    io = mp["inertia_origin"]
    assert io[2][2] == pytest.approx(ic[2][2] + m * (1.0**2 + 2.0**2), rel=1e-12)
    assert io[0][1] == pytest.approx(-m * 1.0 * -2.0, rel=1e-12)
    assert mp["principal_moments"] == pytest.approx(sorted([ic[0][0], ic[1][1], ic[2][2]]))


def test_principal_moments_are_rotation_invariant() -> None:
    s = so.box(1.0, 2.0, 4.0)
    r = s.transformed(tf.make((0.3, 0.1, -0.2), (30.0, 45.0, 10.0)))
    a = so.mass_properties(s)["principal_moments"]
    b = so.mass_properties(r)["principal_moments"]
    assert b == pytest.approx(a, rel=1e-9)
    assert so.mass_properties(r)["centroid"] == pytest.approx([0.3, 0.1, -0.2], abs=1e-12)


@pytest.mark.parametrize("n", [16, 32, 64])
def test_cylinder_and_sphere_converge_with_tessellation(n: int) -> None:
    r, h = 0.5, 2.0
    c = so.cylinder(r, h, n)
    assert_closed(c)
    assert vol(c) == pytest.approx(math.pi * r * r * h * so.polygon_area_factor(n), rel=1e-12)
    sp = so.sphere(r, n)
    assert_closed(sp)
    exact = 4 / 3 * math.pi * r**3
    err = abs(vol(sp) - exact) / exact
    assert 0 < err < 8 / n**2 * math.pi**2 / 3  # inscribed: smaller, O(1/n^2)


def test_validation_detects_open_flipped_and_non_manifold_meshes() -> None:
    b = so.box(1, 1, 1)
    hole = so.Solid(b.positions, b.triangles[:-1])
    v = so.validate(hole)
    assert not v["valid"] and v["boundary_edges"] == 3 and not v["watertight"]
    flipped = so.validate(b.flipped())
    assert flipped["watertight"] and not flipped["outward"] and not flipped["valid"]
    one = so.Solid(b.positions, [*b.triangles[:-1], (b.triangles[-1][0], b.triangles[-1][2],
                                                     b.triangles[-1][1])])  # fmt: skip
    v1 = so.validate(one)
    assert v1["watertight"] and not v1["consistently_oriented"]
    two = b.merged(b)  # two coincident copies sharing nothing: two shells
    welded = so.validate(so.weld(two))
    assert welded["non_manifold_edges"] > 0 and not welded["valid"]
    bad = so.validate(so.Solid([(0.0, 0.0, 0.0)], [(0, 1, 2)]))
    assert not bad["valid"] and "out of range" in bad["problems"][0]
    nan = so.validate(so.Solid([(math.nan, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)]))
    assert not nan["finite"]


# ---- booleans against analytic expectations -------------------------------------------------


def test_overlapping_boxes_union_difference_intersection() -> None:
    a = so.box(2, 2, 2)
    b = so.box(2, 2, 2, (1.0, 1.0, 1.0))  # overlap is the unit cube [0,1]^3
    inter = csg.boolean(a, b, "intersection")
    assert_closed(inter)
    assert vol(inter) == pytest.approx(1.0, rel=1e-12)
    lo, hi = inter.bbox()
    assert lo == pytest.approx((0, 0, 0), abs=1e-12) and hi == pytest.approx((1, 1, 1), abs=1e-12)
    assert so.mass_properties(inter)["centroid"] == pytest.approx([0.5, 0.5, 0.5], abs=1e-12)
    uni = csg.boolean(a, b, "union")
    assert_closed(uni)
    assert vol(uni) == pytest.approx(8 + 8 - 1, rel=1e-12)
    diff = csg.boolean(a, b, "difference")
    assert_closed(diff)
    assert vol(diff) == pytest.approx(8 - 1, rel=1e-12)
    # inclusion-exclusion and the partition of A into (A−B) and (A∩B)
    assert vol(uni) == pytest.approx(vol(a) + vol(b) - vol(inter), rel=1e-12)
    assert vol(diff) + vol(inter) == pytest.approx(vol(a), rel=1e-12)
    # area: the union's surface is both surfaces minus the hidden parts (3 unit squares each)
    area = so.mass_properties(uni)["surface_area"]
    assert area == pytest.approx(24 + 24 - 2 * 3, rel=1e-12)


def test_disjoint_and_touching_solids() -> None:
    a = so.box(1, 1, 1)
    far = so.box(1, 1, 1, (5.0, 0.0, 0.0))
    u = csg.boolean(a, far, "union")
    assert_closed(u, shells=2)
    assert vol(u) == pytest.approx(2.0, rel=1e-12)
    assert csg.boolean(a, far, "intersection").triangles == []
    assert vol(csg.boolean(a, far, "difference")) == pytest.approx(1.0, rel=1e-12)
    touching = so.box(1, 1, 1, (1.0, 0.0, 0.0))  # shares the face x = 0.5
    t = csg.boolean(a, touching, "union")
    assert_closed(t)
    assert vol(t) == pytest.approx(2.0, rel=1e-12)
    assert so.mass_properties(t)["surface_area"] == pytest.approx(10.0, rel=1e-12)
    # a box minus an identical box leaves nothing; their intersection is the box
    assert csg.boolean(a, so.box(1, 1, 1), "difference").triangles == []
    same = csg.boolean(a, so.box(1, 1, 1), "intersection")
    assert vol(same) == pytest.approx(1.0, rel=1e-12)


@pytest.mark.parametrize("n", [16, 32, 48])
def test_cube_minus_cylinder_matches_a3_minus_pi_r2_a(n: int) -> None:
    a, r = 1.0, 0.3
    cube = so.box(a, a, a)
    cyl = so.cylinder(r, 2 * a, n)  # longer than the cube: a through hole
    d = csg.boolean(cube, cyl, "difference")
    assert_closed(d, genus=1)
    exact = a**3 - math.pi * r * r * a
    tess = a**3 - math.pi * r * r * a * so.polygon_area_factor(n)
    assert vol(d) == pytest.approx(tess, rel=1e-11)  # exact for the n-gon prism
    bound = math.pi * r * r * a * (1 - so.polygon_area_factor(n))
    assert abs(vol(d) - exact) <= bound * (1 + 1e-9)  # within the tessellation error
    # intersection is the hole's material; the two partition the cube
    i = csg.boolean(cube, cyl, "intersection")
    assert_closed(i)
    assert vol(i) + vol(d) == pytest.approx(a**3, rel=1e-11)
    u = csg.boolean(cube, cyl, "union")
    assert_closed(u)
    assert vol(u) == pytest.approx(vol(cube) + vol(cyl) - vol(i), rel=1e-11)


def test_blind_hole_sphere_and_nested_operations() -> None:
    cube = so.box(2, 2, 2)
    # blind hole: a cylinder entering 0.5 from the top
    blind = so.cylinder(0.4, 1.0, 32, (0.0, 0.0, 1.0))
    d = csg.boolean(cube, blind, "difference")
    assert_closed(d, genus=0)
    assert vol(d) == pytest.approx(8 - vol(blind) / 2, rel=1e-11)
    # sphere fully inside: difference makes a void (two shells), intersection is the sphere
    sp = so.sphere(0.5, 24)
    hollow = csg.boolean(cube, sp, "difference")
    assert_closed(hollow, shells=2)
    assert vol(hollow) == pytest.approx(8 - vol(sp), rel=1e-11)
    assert vol(csg.boolean(cube, sp, "intersection")) == pytest.approx(vol(sp), rel=1e-11)
    # a sphere cut by a box through its centre: half the sphere's volume
    half = csg.boolean(so.sphere(1.0, 32), so.box(4, 4, 2, (0.0, 0.0, -1.0)), "difference")
    assert_closed(half)
    assert vol(half) == pytest.approx(vol(so.sphere(1.0, 32)) / 2, rel=1e-11)
    # (A ∪ B) − C composed of several steps stays a valid solid
    ab = csg.boolean(so.box(2, 1, 1), so.box(1, 2, 1), "union")
    abc = csg.boolean(ab, so.cylinder(0.2, 3, 24), "difference")
    assert_closed(abc, genus=1)
    assert vol(ab) == pytest.approx(3.0, rel=1e-12)
    assert vol(abc) == pytest.approx(3.0 - math.pi * 0.04 * so.polygon_area_factor(24), rel=1e-11)


def test_boolean_is_scale_invariant_and_handles_rotated_operands() -> None:
    for k in (1e-3, 1.0, 1e3):
        cube = so.box(k, k, k)
        cyl = so.cylinder(0.25 * k, 2 * k, 24).transformed(tf.make((0, 0, 0), (90.0, 0.0, 0.0)))
        d = csg.boolean(cube, cyl, "difference")
        assert_closed(d, genus=1)
        expect = k**3 * (1 - math.pi * 0.0625 * so.polygon_area_factor(24))
        assert vol(d) == pytest.approx(expect, rel=1e-10)


def test_cross_holes_make_genus_and_volume_by_inclusion_exclusion() -> None:
    cube = so.box(2, 2, 2)
    cx = so.cylinder(0.3, 3, 32).transformed(tf.make((0, 0, 0), (0.0, 90.0, 0.0)))
    cz = so.cylinder(0.3, 3, 32)
    tool = csg.boolean(cx, cz, "union")
    assert_closed(tool)
    both = csg.boolean(cube, tool, "difference")
    v = assert_closed(both)
    # two perpendicular through holes crossing in the middle: genus 3 (x, z, and the junction)
    assert v["genus"] == 3
    i = csg.boolean(cube, tool, "intersection")
    assert vol(both) + vol(i) == pytest.approx(8.0, rel=1e-10)


# ---- sketch profiles, extrude, revolve ---------------------------------------------------------


def test_profile_shapes_exact_areas_and_tessellation() -> None:
    assert sketch.circle(2.0).exact_area() == pytest.approx(4 * math.pi, rel=1e-14)
    assert sketch.rectangle(10, 6, 2).exact_area() == pytest.approx(60 - (4 - math.pi) * 4)
    assert sketch.slot(8, 2, (1, 1), 0.7).exact_area() == pytest.approx(16 + math.pi, rel=1e-14)
    assert sketch.rectangle(4, 2, 1).exact_area() == pytest.approx(8 - (4 - math.pi))  # full
    for n in (8, 32, 128):
        pts = sketch.circle(1.0).points(n)
        assert len(pts) == n
        assert sketch.signed_area(pts) == pytest.approx(math.pi * so.polygon_area_factor(n))
    # a general line/arc loop: a "D" shape (half disc on a rectangle)
    d = sketch.Loop((0, 0), [sketch.Line((2, 0)), sketch.Arc((2, 2), (2, 1), True),
                             sketch.Line((0, 2)), sketch.Line((0, 0))])  # fmt: skip
    assert not d.check(1e-12)
    assert d.exact_area() == pytest.approx(4 + math.pi / 2, rel=1e-14)
    cw = sketch.Loop((0, 0), [sketch.Line((0, 2)), sketch.Line((2, 2)),
                              sketch.Arc((2, 0), (2, 1), False), sketch.Line((0, 0))])  # fmt: skip
    assert cw.exact_area() == pytest.approx(-(4 + math.pi / 2), rel=1e-14)  # the D, clockwise


def test_profile_validation_catches_bad_sketches() -> None:
    open_ = sketch.Loop((0, 0), [sketch.Line((1, 0)), sketch.Line((1, 1))])
    assert "not closed" in sketch.Region(open_).check()[0]
    bad_arc = sketch.Loop((0, 0), [sketch.Arc((3, 0), (1, 0)), sketch.Line((0, 0))])
    assert "not on one circle" in " ".join(sketch.Region(bad_arc).check())
    bow = sketch.polygon([(0, 0), (2, 2), (2, 0), (0, 1)])
    assert "intersects itself" in " ".join(sketch.Region(bow).check())
    outside = sketch.Region(sketch.rectangle(10, 10), [sketch.circle(2, (6, 0))])
    assert "not strictly inside" in " ".join(outside.check())
    overlap = sketch.Region(sketch.rectangle(10, 10), [sketch.circle(1, (0, 0)),
                                                       sketch.circle(1, (1.5, 0))])  # fmt: skip
    assert "overlap" in " ".join(overlap.check())
    with pytest.raises(sketch.SketchError):
        sketch.rectangle(4, 2, 1.5)  # fillet larger than half the short side
    with pytest.raises(sketch.SketchError):
        sketch.extrude(outside, 1.0)
    ok_ = sketch.Region(sketch.rectangle(10, 10, 1), [sketch.slot(4, 1, (0, 2)),
                                                      sketch.circle(1, (0, -2))])  # fmt: skip
    assert ok_.check() == []


def test_extrude_with_holes_volume_topology_and_orientation() -> None:
    n = 32
    holes = [sketch.circle(0.5, (x, 0.0)) for x in (-3.0, 0.0, 3.0)] + [sketch.slot(2, 0.6, (0, 2))]
    region = sketch.Region(sketch.rectangle(10, 6, 1.0), holes)
    s = sketch.extrude(region, 2.0, segments=n)
    assert_closed(s, genus=4)
    rings = region.rings(n)
    tess = sketch.signed_area(rings[0]) + sum(sketch.signed_area(h) for h in rings[1:])
    assert vol(s) == pytest.approx(2.0 * tess, rel=1e-12)
    assert abs(vol(s) - 2.0 * region.exact_area()) / vol(s) < 2e-3  # tessellation error
    # non-convex outline (an L) without holes
    ell = sketch.extrude(sketch.Region(sketch.polygon([(0, 0), (3, 0), (3, 1), (1, 1), (1, 3),
                                                        (0, 3)])), 1.0)  # fmt: skip
    assert_closed(ell)
    assert vol(ell) == pytest.approx(5.0, rel=1e-12)
    assert so.mass_properties(ell)["centroid"] == pytest.approx([1.1, 1.1, 0.5], rel=1e-12)


def test_revolve_full_partial_and_on_axis() -> None:
    ring = [(1.0, 0.0), (2.0, 0.0), (2.0, 1.0), (1.0, 1.0)]  # washer: genus 1
    n = 48
    w = sketch.revolve(ring, segments=n)
    assert_closed(w, genus=1)
    assert vol(w) == pytest.approx(math.pi * 3 * so.polygon_area_factor(n), rel=1e-12)
    assert vol(w) == pytest.approx(sketch.pappus_volume(ring) * so.polygon_area_factor(n))
    # on the axis: a solid cylinder, genus 0, and a cone
    cyl = sketch.revolve([(0.0, 0.0), (1.0, 0.0), (1.0, 2.0), (0.0, 2.0)], segments=n)
    assert_closed(cyl, genus=0)
    cone = sketch.revolve([(0.0, 0.0), (1.0, 0.0), (0.0, 3.0)], segments=n)
    assert_closed(cone, genus=0)
    assert vol(cone) == pytest.approx(math.pi * 1 * 3 / 3 * so.polygon_area_factor(n))
    # partial revolution, capped: a quarter washer
    q = sketch.revolve(ring, angle_deg=90, segments=n)
    assert_closed(q)
    m = n // 4
    assert vol(q) == pytest.approx(m * math.sin(math.pi / 2 / m) * 1.5, rel=1e-12)  # Σ sinδ ∫r dA
    # a semicircle revolved is a sphere (within the tessellation of both directions)
    semi = [(0.0, -1.0)] + [(math.sin(math.pi * k / 32), -math.cos(math.pi * k / 32))
                            for k in range(1, 32)] + [(0.0, 1.0)]  # fmt: skip
    sp = sketch.revolve(semi, segments=64)
    assert_closed(sp)
    assert vol(sp) == pytest.approx(4 / 3 * math.pi, rel=5e-3)
    with pytest.raises(sketch.SketchError, match="crosses the axis"):
        sketch.revolve([(-1.0, 0.0), (1.0, 0.0), (1.0, 1.0)])


# ---- exchange formats ------------------------------------------------------------------------


def _plate_with_hole() -> so.Solid:
    return csg.boolean(so.box(0.04, 0.03, 0.005), so.cylinder(0.005, 0.01, 32), "difference")


def test_stl_binary_and_ascii_round_trip_with_units() -> None:
    s = _plate_with_hole()
    v0 = vol(s)
    b = meshio.stl_binary(s, unit="mm")
    (count,) = struct.unpack_from("<I", b, 80)
    assert len(b) == 84 + 50 * count and count == len(s.triangles)
    back, rep = meshio.read_stl(b, unit="mm")
    assert rep["format"] == "stl_binary" and rep["triangles"] == len(s.triangles)
    assert_closed(back, genus=1)
    assert vol(back) == pytest.approx(v0, rel=1e-5)  # float32 coordinates
    a = meshio.stl_ascii(s, unit="mm", name="plate")
    assert a.startswith(b"solid plate") and a.rstrip().endswith(b"endsolid plate")
    back2, rep2 = meshio.read_stl(a, unit="mm")
    assert rep2["format"] == "stl_ascii"
    assert_closed(back2, genus=1)
    assert vol(back2) == pytest.approx(v0, rel=1e-7)
    # the same bytes read as metres are 1000× larger: units are explicit, never guessed
    big, _ = meshio.read_stl(a, unit="m")
    assert vol(big) == pytest.approx(v0 * 1e9, rel=1e-7)
    # deterministic output
    assert meshio.sha256(meshio.stl_binary(s)) == meshio.sha256(b)
    # a binary file whose header starts with "solid" is still read as binary (by its size)
    tricky = b"solid trick".ljust(80, b" ") + b[80:]
    assert meshio.read_stl(tricky)[1]["format"] == "stl_binary"


def test_stl_reader_rejects_bad_and_oversized_input() -> None:
    s = so.box(1, 1, 1)
    b = meshio.stl_binary(s, unit="m")
    for bad, msg in (
        (b[:-7], "not an STL"),
        (b"", "not an STL"),
        (b"solid x\nfacet normal 0 0 1\n outer loop\n vertex 0 0 0\n", "three vertices"),
        (b"solid x\nfacet normal 0 0 1 outer loop vertex 0 0 0 vertex 1 0 0 vertex 0 1 nan "
         b"endloop endfacet endsolid", "non-finite"),
        (b"solid x\nfacet normal 0 0 1 outer loop vertex 0 0 0 vertex 1 0 0 vertex 0 1 0 "
         b"endloop endfacet", "endsolid"),
        (b"solid x\nendsolid x", "no triangles"),
        (b"solid \xff", "non-ASCII"),
    ):  # fmt: skip
        with pytest.raises(meshio.MeshFormatError, match=msg):
            meshio.read_stl(bad, unit="m")
    with pytest.raises(meshio.MeshFormatError, match="limit"):
        meshio.read_stl(b, unit="m", max_bytes=100)
    with pytest.raises(meshio.MeshFormatError, match="limit"):
        meshio.read_stl(b, unit="m", max_triangles=5)
    nan = bytearray(b)
    struct.pack_into("<f", nan, 84 + 12, math.inf)
    with pytest.raises(meshio.MeshFormatError, match="non-finite"):
        meshio.read_stl(bytes(nan), unit="m")
    with pytest.raises(meshio.MeshFormatError, match="length unit"):
        meshio.read_stl(b, unit="kg")
    # an open mesh is read but reported invalid, never silently "fixed"
    opened = meshio.stl_binary(so.Solid(s.positions, s.triangles[:-2]), unit="m")
    got, _ = meshio.read_stl(opened, unit="m")
    v = so.validate(got)
    assert not v["valid"] and v["boundary_edges"] > 0


def test_obj_and_gltf_documents_decode_back_to_the_solid() -> None:
    s = _plate_with_hole()
    text = meshio.obj(s, unit="mm").decode()
    vs = [tuple(float(x) / 1000 for x in ln.split()[1:]) for ln in text.splitlines()
          if ln.startswith("v ")]  # fmt: skip
    fs = [tuple(int(x) - 1 for x in ln.split()[1:]) for ln in text.splitlines()
          if ln.startswith("f ")]  # fmt: skip
    back = so.Solid(vs, fs)  # type: ignore[arg-type]
    assert_closed(back, genus=1)
    assert vol(back) == pytest.approx(vol(s), rel=1e-7)
    doc = json.loads(meshio.gltf(s, name="plate", extras={"k": 1}))
    assert doc["asset"]["version"] == "2.0" and doc["extras"]["vector"]["unit"] == "m"
    uri = doc["buffers"][0]["uri"]
    assert uri.startswith("data:application/octet-stream;base64,")
    raw = base64.b64decode(uri.split(",", 1)[1])
    assert len(raw) == doc["buffers"][0]["byteLength"]
    pa, ia = doc["accessors"]
    pv, iv = doc["bufferViews"][pa["bufferView"]], doc["bufferViews"][ia["bufferView"]]
    assert pa["componentType"] == 5126 and ia["componentType"] == 5125
    assert pv["byteOffset"] % 4 == 0 and iv["byteOffset"] % 4 == 0
    pos = struct.unpack_from(f"<{3 * pa['count']}f", raw, pv["byteOffset"])
    idx = struct.unpack_from(f"<{ia['count']}I", raw, iv["byteOffset"])
    for k in range(3):
        assert min(pos[k::3]) == pa["min"][k] and max(pos[k::3]) == pa["max"][k]
    g = so.Solid([tuple(pos[i : i + 3]) for i in range(0, len(pos), 3)],  # type: ignore[misc]
                 [tuple(idx[i : i + 3]) for i in range(0, len(idx), 3)])  # type: ignore[misc]  # fmt: skip
    assert_closed(g, genus=1)
    assert vol(g) == pytest.approx(vol(s), rel=1e-6)
    assert doc["nodes"][0]["rotation"] == list(meshio.Z_UP_TO_Y_UP)


# ---- expressions and the plate workflow ---------------------------------------------------------


def test_solid_expressions_units_placement_and_limits() -> None:
    expr = cad.SolidIn.model_validate({
        "kind": "boolean", "op": "difference",
        "a": {"kind": "extrude", "height": 10,
              "region": {"outer": {"kind": "rectangle", "width": 40, "height": 30}}},
        "b": {"kind": "cylinder", "radius": 5, "height": 30, "translate": [0, 0, 5]},
    })  # fmt: skip
    s = cad.evaluate(expr, unit="mm", segments=32)
    assert_closed(s, genus=1)
    expect = (40 * 30 * 10 - math.pi * 25 * 10 * so.polygon_area_factor(32)) * 1e-9
    assert vol(s) == pytest.approx(expect, rel=1e-11)
    props = cad.properties(s, unit="mm", density=2700.0)
    assert props["display"]["volume"] == pytest.approx(expect * 1e9, rel=1e-10)
    assert props["si"]["mass_kg"] == pytest.approx(2700 * expect, rel=1e-10)
    assert props["display"]["size"] == pytest.approx([40, 30, 10], rel=1e-12)
    # an open inline mesh is refused as a boolean operand
    b = so.box(1, 1, 1)
    open_mesh = {"kind": "mesh", "positions": [list(p) for p in b.positions],
                 "triangles": [list(t) for t in b.triangles[:-1]]}  # fmt: skip
    bad = cad.SolidIn.model_validate({"kind": "boolean", "op": "union", "a": open_mesh,
                                      "b": {"kind": "box", "size": [1, 1, 1]}})  # fmt: skip
    with pytest.raises(cad.CADError, match=r"solid\.a is not a closed"):
        cad.evaluate(bad, unit="m")
    with pytest.raises(ValidationError):
        cad.SolidIn.model_validate({"kind": "cylinder", "radius": 1})
    with pytest.raises(ValidationError):
        cad.SolidIn.model_validate({"kind": "box", "size": [1, 1, -1]})
    deep: dict[str, Any] = {"kind": "box", "size": [1, 1, 1]}
    for _ in range(12):
        deep = {
            "kind": "boolean",
            "op": "union",
            "a": deep,
            "b": {"kind": "box", "size": [1, 1, 1]},
        }
    with pytest.raises(cad.CADError, match="too large"):
        cad.evaluate(cad.SolidIn.model_validate(deep))


def test_plate_workflow_report_and_cross_checks() -> None:
    req = cad.PlateRequirements(length=120, width=80, thickness=8, hole_count=4,
                                hole_diameter=10, pitch=25, rows=2, row_pitch=40,
                                density_kg_m3=2700)  # fmt: skip
    s, rep, files = cad.plate(req, ("stl_binary", "gltf"))
    assert rep["verdict"] == "valid"
    assert_closed(s, genus=8)
    exact = 8 * (120 * 80 - 8 * math.pi * 25)  # mm³
    assert rep["properties"]["display"]["volume"] == pytest.approx(exact, rel=1e-3)
    assert {c["check"]: c["passed"] for c in rep["cross_checks"]} == {
        "boolean_vs_direct_extrusion": True,
        "volume_equals_thickness_times_tessellated_area": True,
        "volume_vs_exact_geometry": True,
        "topology": True,
        "centroid_on_symmetry_axes": True,
        "polar_moment_vs_closed_form": True,
    }
    assert set(files) == {"stl_binary", "gltf"}
    stl = next(e for e in rep["exports"] if e["format"] == "stl_binary")
    assert stl["reread"]["watertight"] and stl["reread"]["relative_difference"] < 1e-5
    md = rep["markdown"]
    assert "Verdict: **valid**" in md and "not a B-rep CAD model" in md
    assert "ready for manufacturing" not in md
    # fillets: the polar-moment closed form does not apply, everything else still checks
    req2 = req.model_copy(update={"corner_fillet": 6.0, "rows": 1, "row_pitch": None})
    s2, rep2, _ = cad.plate(req2)
    assert rep2["verdict"] == "valid"
    assert_closed(s2, genus=4)
    # infeasible requirements are refused with the failing checks named
    with pytest.raises(cad.CADError, match="ligament_x"):
        cad.plate(req.model_copy(update={"pitch": 9.0}))
    with pytest.raises(cad.CADError, match="edge_margin_x"):
        cad.plate(req.model_copy(update={"pitch": 40.0}))
    with pytest.raises(ValidationError):
        cad.PlateRequirements(length=10, width=10, thickness=1, hole_count=2, hole_diameter=1)
    with pytest.raises(ValidationError):
        cad.PlateRequirements(length=10, width=10, thickness=1, segments=30)


# ---- tools through the Guardian-checked tool service, and the API ------------------------------


def test_cad_tools_are_registered_and_guardian_checked(tmp_path: Path) -> None:
    e = make_env(tmp_path)
    defs = {t.definition.id: t.definition for t in e.registry.list()}
    assert set(cad.CAD_TOOL_IDS) <= set(defs)
    for tid in cad.CAD_TOOL_IDS:
        d = defs[tid]
        assert d.category == "geometry" and "geometry.analysis" in d.required_capabilities
        assert d.input_schema["additionalProperties"] is False
    assert defs["geometry.export_mesh"].required_capabilities == ("geometry.analysis", "fs.write")
    assert defs["geometry.export_mesh"].side_effect == "local_write"
    assert defs["geometry.boolean"].risk == 0 and defs["geometry.boolean"].side_effect == "compute"
    box = {"kind": "box", "size": [20, 20, 20]}
    cyl = {"kind": "cylinder", "radius": 5, "height": 40}
    r = e.run("geometry.boolean", {"op": "difference", "a": box, "b": cyl,
                                   "include_mesh": True, "include_buffers": True}, actor=OWNER)  # fmt: skip
    assert r.status == "completed", r.error
    out = r.result["output"]
    assert out["verdict"] == "valid"
    v = out["data"]["properties"]["display"]["volume"]
    assert v == pytest.approx(8000 - math.pi * 25 * 20 * so.polygon_area_factor(32), rel=1e-10)
    m = out["data"]["mesh"]
    back = so.Solid([tuple(p) for p in m["positions"]], [tuple(t) for t in m["triangles"]])  # type: ignore[misc]
    assert vol(back) == pytest.approx(v, rel=1e-9)
    assert out["data"]["buffers"]["encoding"] == "base64-le"
    # extrude and revolve
    ex = e.run("geometry.extrude", {"height": 5, "region": {
        "outer": {"kind": "rectangle", "width": 30, "height": 20, "fillet": 3},
        "holes": [{"kind": "slot", "length": 10, "width": 4}]}}, actor=AGENT)  # fmt: skip
    assert ex.status == "completed", ex.error
    assert ex.result["output"]["data"]["properties"]["validation"]["genus"] == 1
    rv = e.run("geometry.revolve", {"profile": [[0, 0], [10, 0], [10, 5], [0, 5]],
                                    "segments": 64}, actor=AGENT)  # fmt: skip
    assert rv.status == "completed", rv.error
    o = rv.result["output"]["data"]
    assert o["properties"]["display"]["volume"] == pytest.approx(
        o["pappus_volume"] * so.polygon_area_factor(64), rel=1e-10)  # fmt: skip
    # bad input is refused by the schema; an invalid sketch fails with a structured error
    bad = e.run("geometry.boolean", {"op": "xor", "a": box, "b": cyl}, actor=OWNER)
    assert bad.status == "refused" and bad.error["code"] == "invalid_arguments"
    hole_out = e.run("geometry.extrude", {"height": 1, "region": {
        "outer": {"kind": "circle", "radius": 1},
        "holes": [{"kind": "circle", "radius": 1, "center": [2, 0]}]}}, actor=OWNER)  # fmt: skip
    assert hole_out.status == "failed" and hole_out.error["code"] == "invalid_geometry"


def test_export_and_import_only_inside_the_workspace(tmp_path: Path) -> None:
    e = make_env(tmp_path)
    expr = {"kind": "boolean", "op": "difference", "a": {"kind": "box", "size": [20, 20, 5]},
            "b": {"kind": "cylinder", "radius": 4, "height": 10}}  # fmt: skip
    (e.ws / "cad").mkdir()
    w = e.run("geometry.export_mesh", {"solid": expr, "format": "stl_binary",
                                       "path": "cad/part.stl"}, actor=OWNER)  # fmt: skip
    assert w.status == "completed", w.error
    f = w.result["output"]["files"][0]
    data = (e.ws / "cad" / "part.stl").read_bytes()
    assert f["path"] == "cad/part.stl" and f["sha256"] == meshio.sha256(data)
    assert {c["name"] for c in w.capabilities} >= {"fs.write", "geometry.analysis"}
    # never overwritten; never outside the workspace; never a sensitive or wrong-type name
    again = e.run("geometry.export_mesh", {"solid": expr, "path": "cad/part.stl"}, actor=OWNER)
    assert again.status == "failed" and again.error["code"] == "already_exists"
    for path, code in (("../out.stl", "path_traversal"), ("/tmp/x.stl", "path_outside_workspace"),
                       (".ssh/x.stl", "sensitive_path"), ("cad/part.txt", "unsupported_file_type")):  # fmt: skip
        r = e.run("geometry.export_mesh", {"solid": expr, "path": path}, actor=OWNER)
        assert r.status in ("refused", "failed") and r.error["code"] == code, (path, r.error)
    assert not (tmp_path / "out.stl").exists()
    for fmt, name in (("stl_ascii", "a.stl"), ("obj", "a.obj"), ("gltf", "a.gltf")):
        r = e.run("geometry.export_mesh", {"solid": expr, "format": fmt, "path": f"cad/{name}"},
                  actor=OWNER)  # fmt: skip
        assert r.status == "completed", r.error
    # an agent's write is decided by Guardian like file.write: an R1 fs.write scoped to the
    # one target path inside the workspace
    ag = e.run("geometry.export_mesh", {"solid": expr, "path": "cad/agent.stl"}, actor=AGENT)
    assert ag.status == "completed", ag.error
    assert [c["scope"] for c in ag.capabilities if c["name"] == "fs.write"] == [
        str(e.ws / "cad" / "agent.stl")
    ]
    # import what was written: binary and ASCII
    for name in ("part.stl", "a.stl"):
        i = e.run("geometry.import_stl", {"path": f"cad/{name}", "density_kg_m3": 1000},
                  actor=AGENT)  # fmt: skip
        assert i.status == "completed", i.error
        d = i.result["output"]["data"]
        assert (
            d["properties"]["validation"]["valid"] and d["properties"]["validation"]["genus"] == 1
        )
        exp = 400 * 5 - math.pi * 16 * 5 * so.polygon_area_factor(32)
        assert d["properties"]["display"]["volume"] == pytest.approx(exp, rel=1e-5)
        assert d["file"]["format"] in ("stl_binary", "stl_ascii")
    (e.ws / "cad" / "junk.stl").write_bytes(b"not an stl at all")
    j = e.run("geometry.import_stl", {"path": "cad/junk.stl"}, actor=OWNER)
    assert j.status == "failed" and j.error["code"] == "invalid_mesh_file"
    n = e.run("geometry.import_stl", {"path": "cad/a.obj"}, actor=OWNER)
    assert n.status == "refused" and n.error["code"] == "unsupported_file_type"


def test_plate_tool_writes_files_through_the_workspace(tmp_path: Path) -> None:
    e = make_env(tmp_path)
    (e.ws / "out").mkdir()
    args = {"requirements": {"name": "bracket", "length": 100, "width": 50, "thickness": 6,
                             "hole_count": 3, "hole_diameter": 8, "pitch": 30,
                             "corner_fillet": 5, "density_kg_m3": 7850},
            "export": {"directory": "out", "formats": ["stl_binary", "stl_ascii", "obj", "gltf"]},
            "include_buffers": True}  # fmt: skip
    r = e.run("geometry.cad_plate", args, actor=OWNER)
    assert r.status == "completed", r.error
    out = r.result["output"]
    assert out["verdict"] == "valid"
    paths = sorted(f["path"] for f in out["files"])
    assert paths == ["out/bracket.ascii.stl", "out/bracket.gltf", "out/bracket.obj",
                     "out/bracket.report.md", "out/bracket.stl"]  # fmt: skip
    writes = sorted(c["scope"] for c in r.capabilities if c["name"] == "fs.write")
    assert len(writes) == 5 and all(str(e.ws / "out") in w for w in writes)
    md = (e.ws / "out" / "bracket.report.md").read_text()
    assert "Verdict: **valid**" in md and "boolean_vs_direct_extrusion: pass" in md
    stl = (e.ws / "out" / "bracket.stl").read_bytes()
    back, _ = meshio.read_stl(stl)
    assert_closed(back, genus=3)
    exact_mm3 = 6 * (100 * 50 - (4 - math.pi) * 25 - 3 * math.pi * 16)
    assert vol(back) * 1e9 == pytest.approx(exact_mm3, rel=2e-3)
    rep = out["data"]["report"]
    assert rep["properties"]["si"]["mass_kg"] == pytest.approx(7850 * vol(s := back), rel=1e-4)
    assert s.triangles
    # running again would overwrite: refused before anything is written
    again = e.run("geometry.cad_plate", args, actor=OWNER)
    assert again.status == "failed" and again.error["code"] == "already_exists"
    # without export: pure computation, only the analysis capability
    calc = e.run("geometry.cad_plate", {"requirements": args["requirements"]}, actor=AGENT)
    assert calc.status == "completed" and calc.result["output"]["files"] == []
    assert [c["name"] for c in calc.capabilities] == ["geometry.analysis"]
    # outside the workspace is refused before computing
    out_ = e.run("geometry.cad_plate", {**args, "export": {"directory": "../x"}}, actor=OWNER)
    assert out_.status in ("refused", "failed") and out_.error["code"] == "path_traversal"


def test_cad_api_routes(client: Any, auth: dict[str, str], workspace: Path) -> None:
    caps = client.get("/api/v1/geometry/cad/capabilities", headers=auth).json()
    assert caps["tools"] == list(cad.CAD_TOOL_IDS) and "stl_binary" in caps["export_formats"]
    body = {"op": "intersection", "a": {"kind": "box", "size": [2, 2, 2]},
            "b": {"kind": "box", "size": [2, 2, 2], "translate": [1, 1, 1]}, "unit": "m"}  # fmt: skip
    r = client.post("/api/v1/geometry/cad/boolean", headers=auth, json=body)
    assert r.status_code == 200, r.text
    out = r.json()["output"]
    assert out["data"]["properties"]["display"]["volume"] == pytest.approx(1.0, rel=1e-12)
    pl = client.post("/api/v1/geometry/cad/plate", headers=auth, json={
        "requirements": {"length": 50, "width": 30, "thickness": 4, "hole_count": 2,
                         "hole_diameter": 6, "pitch": 20},
        "export": {"formats": ["gltf"]}})  # fmt: skip
    assert pl.status_code == 200, pl.text
    assert pl.json()["execution"]["status"] == "completed"
    assert (workspace / "plate.gltf").is_file() and (workspace / "plate.report.md").is_file()
    imp = client.post("/api/v1/geometry/cad/import-stl", headers=auth, json={"path": "nope.stl"})
    assert imp.status_code == 200 and imp.json()["execution"]["status"] in ("failed", "refused")
    bad = client.post("/api/v1/geometry/cad/extrude", headers=auth, json={"height": -1})
    assert bad.status_code == 422


def test_cad_library_without_optional_packages() -> None:
    code = textwrap.dedent(
        """
        import importlib.abc, sys, json
        BLOCK = {"sympy", "mpmath", "numpy", "scipy", "trimesh", "manifold3d", "OCP",
                 "cadquery", "pygltflib", "numpy-stl", "stl"}
        class Block(importlib.abc.MetaPathFinder):
            def find_spec(self, name, path=None, target=None):
                if name.split(".")[0] in BLOCK:
                    raise ImportError("blocked " + name)
        sys.meta_path.insert(0, Block())
        from vector.geometry import cad
        r = cad.PlateRequirements(length=40, width=20, thickness=3, hole_count=1, hole_diameter=5)
        s, rep, files = cad.plate(r, ("stl_binary",))
        loaded = sorted(m for m in sys.modules if m.split(".")[0] in BLOCK)
        print(json.dumps([rep["verdict"], len(files["stl_binary"]) > 84, loaded]))
        """
    )
    out = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60
    )
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout.strip().splitlines()[-1]) == ["valid", True, []]
